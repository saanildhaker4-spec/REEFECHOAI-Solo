"""
The Leviathan Protocol - AI Audio Engine (prototype)
=====================================================
Stage 1 CAPTURE  : load PAM hydrophone recordings (BWF .WAV, 32 kHz float)
Stage 2 ANALYZE  : window the audio, extract eco-acoustic features, detect
                   biological events (snapping shrimp, fish calls) and
                   anthropogenic noise (tonal machinery, low-freq flow/handling),
                   score reef "acoustic health", and train ML models that
                   tell sites apart from their soundscape alone.
Stage 3 BLUEPRINT: (see blueprint.py) assemble a cleaned, loopable
                   "healthy reef" playback soundscape for RAPS.

Usage:  python leviathan_pipeline.py [data_dir] [out_dir]
        (defaults: ../01_raw_audio and ../03_results, relative to this script)
Dependencies: numpy, scipy, pandas, scikit-learn (no GPU / deep-learning stack).
Note: recordings are uncalibrated (dBFS, not dB re 1 uPa), so absolute levels are
relative only; rate- and ratio-based features are preferred where possible.
"""
import sys, glob, os, json, struct, warnings
import numpy as np, pandas as pd
from scipy.io import wavfile
from scipy import signal
from scipy.ndimage import median_filter

warnings.simplefilter("ignore")
WIN_S = 10.0          # analysis window (s)
SR_EXPECT = 32000

# ---------------------------------------------------------------- helpers
def read_bwf_time(path):
    b = open(path, "rb").read(4096)
    i = b.find(b"bext")
    if i < 0:
        return None
    bx = b[i + 8:i + 8 + 602]
    return (bx[320:330] + b" " + bx[330:338]).decode(errors="ignore")

SOS_HP_SNAP = None
def butter(kind, f, sr):
    return signal.butter(4, f, kind, fs=sr, output="sos")

LOG_BANDS = np.geomspace(50, 15000, 25)

# ---------------------------------------------------------------- project layout
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATA = os.path.join(HERE, "..", "01_raw_audio")
DEFAULT_OUT = os.path.join(HERE, "..", "03_results")
KIND = {".csv": "tables", ".json": "tables", ".wav": "audio", ".png": "figures"}

def out_path(out_dir, name):
    """Results go to <out_dir>/tables, /audio or /figures by file type."""
    d = os.path.join(out_dir, KIND.get(os.path.splitext(name)[1].lower(), ""))
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, name)

def list_recordings(data_dir):
    """All WAVs under data_dir (any sub-folder). Recording id = first two parts
    of the name (e.g. goat_01 from goat_01_20251106_1120.wav); site = first part."""
    paths = sorted(glob.glob(os.path.join(data_dir, "**", "*.[Ww][Aa][Vv]"), recursive=True))
    return {"_".join(os.path.splitext(os.path.basename(p))[0].split("_")[:2]): p for p in paths}   # 24 log-spaced bands, 50 Hz - 15 kHz


# ---------------------------------------------------------------- detectors
def detect_snaps(x, sr):
    """Snapping-shrimp clicks: impulsive broadband peaks above 2 kHz.
    Threshold adapts to the window's own noise floor (median + 10*MAD of the
    envelope), so it is robust to recorder gain differences."""
    hp = signal.sosfilt(butter("highpass", 2000, sr), x)
    env = np.abs(hp)
    med = np.median(env); mad = np.median(np.abs(env - med)) + 1e-12
    thr = med + 10 * 1.4826 * mad
    pk, props = signal.find_peaks(env, height=thr, distance=int(0.004 * sr))
    amps = 20 * np.log10(props["peak_heights"] / (med + 1e-12)) if len(pk) else np.array([])
    return pk, amps


def stft_db(x, sr, nper=2048, hop=512):
    f, t, Z = signal.stft(x, sr, nperseg=nper, noverlap=nper - hop, boundary=None)
    return f, t, np.abs(Z) ** 2


def detect_fish(f, t, P):
    """Fish calls (grunts, pops, knocks, choruses): 80-1000 Hz energy events that
    stand well above that band's background AND are not just broadband clicks
    (low-band energy must dominate the 2-8 kHz band relative to its baseline)."""
    lo = (f >= 80) & (f < 1000); mid = (f >= 1500) & (f < 4000); hi = (f >= 4000) & (f < 10000)
    El = 10 * np.log10(P[lo].sum(0) + 1e-20)
    Em = 10 * np.log10(P[mid].sum(0) + 1e-20)
    Eh = 10 * np.log10(P[hi].sum(0) + 1e-20)
    zl = El - np.median(El); zm = Em - np.median(Em); zh = Eh - np.median(Eh)
    # band-limited: low band rises >=8 dB while 1.5-10 kHz (snap band) stays near baseline
    active = (zl > 8) & (zl - zm > 8) & (zl - zh > 8)
    # group consecutive frames into events, keep 48 ms - 2 s
    dt = t[1] - t[0]
    ev, start = [], None
    for i, a in enumerate(np.append(active, False)):
        if a and start is None:
            start = i
        elif not a and start is not None:
            dur = (i - start) * dt
            if 0.08 <= dur <= 2.0:
                seg = P[lo][:, start:i].sum(1)
                ev.append((t[start], dur, float(f[lo][np.argmax(seg)]), float(zl[start:i].max())))
            start = None
    return ev


def detect_tonal(x, sr):
    """Anthropogenic tonal noise (engines, pumps, electronics): narrowband lines
    >= 8 dB above the local spectral median that persist in >= 70 % of 1-s frames."""
    nper = 8192
    frames = [x[i:i + sr] for i in range(0, len(x) - sr + 1, sr)]
    hits = []
    f = None
    for fr in frames:
        f, Pf = signal.welch(fr, sr, nperseg=nper // 2)
        L = 10 * np.log10(Pf + 1e-20)
        base = median_filter(L, size=41, mode="nearest")
        hits.append((L - base) > 8)
    H = np.array(hits)
    pers = H.mean(0)
    pers[f < 60] = 0                         # ignore flow-dominated region
    lines = f[pers >= 0.7]
    # merge adjacent bins
    merged = []
    for v in lines:
        if not merged or v - merged[-1][-1] > 20:
            merged.append([v])
        else:
            merged[-1].append(v)
    return [float(np.mean(m)) for m in merged]


# ---------------------------------------------------------------- indices
def acoustic_indices(f, P):
    """Standard eco-acoustic indices on the STFT power matrix."""
    S = np.sqrt(P)                                     # amplitude
    band = (f >= 100) & (f < 15000)
    S = S[band]; fb = f[band]
    # ACI (Pieretti 2011): sum over freq of sum|dI| / sum I
    aci = float(np.sum(np.abs(np.diff(S, axis=1)).sum(1) / (S.sum(1) + 1e-20)))
    # spectral entropy Hf and temporal entropy Ht
    spec = S.mean(1); p = spec / spec.sum()
    Hf = float(-(p * np.log2(p + 1e-20)).sum() / np.log2(len(p)))
    env = S.sum(0); q = env / env.sum()
    Ht = float(-(q * np.log2(q + 1e-20)).sum() / np.log2(len(q)))
    # ADI: Shannon diversity of occupied 1-kHz bands (occupancy > -50 dB of max)
    db = 10 * np.log10(P[band] + 1e-20); thr = db.max() - 50
    occ = np.array([(db[(fb >= a) & (fb < a + 1000)] > thr).mean() for a in range(0, 15000, 1000)])
    o = occ / (occ.sum() + 1e-20); adi = float(-(o[o > 0] * np.log(o[o > 0])).sum())
    return aci, Hf, Ht, adi


def band_levels(f, P):
    psd = P.mean(1)
    return [10 * np.log10(psd[(f >= a) & (f < b)].sum() + 1e-20) for a, b in zip(LOG_BANDS[:-1], LOG_BANDS[1:])]


# ---------------------------------------------------------------- main
def analyze(data_dir, out_dir):
    rows, events, tonal_log, files = [], [], [], []
    for name, path in list_recordings(data_dir).items():
        site = name.split("_")[0]
        sr, x = wavfile.read(path, mmap=True)
        x = np.asarray(x, dtype=np.float32)
        if x.ndim > 1:
            x = x.mean(1)
        n = int(WIN_S * sr)
        stamp = read_bwf_time(path)
        files.append(dict(file=name, site=site, path=os.path.relpath(path, data_dir), start=stamp, duration_s=len(x) / sr,
                          peak=float(np.abs(x).max())))
        for w, i0 in enumerate(range(0, len(x) - n + 1, n)):
            seg = x[i0:i0 + n]
            f, t, P = stft_db(seg, sr)
            pk, amps = detect_snaps(seg, sr)
            fish = detect_fish(f, t, P)
            tones = detect_tonal(seg, sr)
            aci, Hf, Ht, adi = acoustic_indices(f, P)
            bl = band_levels(f, P)
            psd = P.mean(1)
            def lvl(a, b): return 10 * np.log10(psd[(f >= a) & (f < b)].sum() + 1e-20)
            L_flow, L_fish, L_snap = lvl(10, 80), lvl(80, 1000), lvl(2000, 8000)
            r = dict(file=name, site=site, win=w, t0=i0 / sr,
                     snap_rate=len(pk) / WIN_S,
                     snap_snr_db=float(np.median(amps)) if len(amps) else 0.0,
                     fish_calls=len(fish),
                     L_flow=L_flow, L_fish=L_fish, L_snap=L_snap,
                     fish_minus_snap=L_fish - L_snap,
                     flow_minus_fish=L_flow - L_fish,
                     ACI=aci, Hf=Hf, Ht=Ht, ADI=adi,
                     n_tonal=len(tones), clipped=float((np.abs(seg) >= 0.999).mean()))
            for k, v in enumerate(bl):
                r[f"b{k:02d}"] = v
            rows.append(r)
            for (te, d, fp, z) in fish:
                events.append(dict(file=name, site=site, t=i0 / sr + te, dur=d, peak_hz=fp, snr_db=z))
            if tones:
                tonal_log.append(dict(file=name, site=site, t0=i0 / sr, freqs_hz=[round(v) for v in tones]))
        print(f"  {name}: {len(x)/sr:6.1f}s analyzed", flush=True)

    df = pd.DataFrame(rows)
    # ---- anthropogenic / quality flags
    df["flag_tonal"] = df.n_tonal >= 1
    df["flag_flow"] = df.flow_minus_fish > 25          # flow/handling swamps the fish band
    df["flag_clip"] = df.clipped > 1e-4
    df["clean"] = ~(df.flag_tonal | df.flag_flow | df.flag_clip)

    # ---- Reef Acoustic Health Index (RAHI): mean of robust z-scores of
    # biophony indicators, pooled across all windows; penalised by noise flags.
    def rz(v): return (v - v.median()) / (1.4826 * (v - v.median()).abs().median() + 1e-9)
    comp = pd.DataFrame({
        "snap": rz(np.log1p(df.snap_rate)),
        "fish": rz(np.log1p(df.fish_calls)),
        "aci": rz(df.ACI),
    })
    df["RAHI"] = comp.mean(1) - 0.5 * df.flag_tonal - 0.5 * df.flag_flow
    df.to_csv(out_path(out_dir, "windows.csv"), index=False)
    pd.DataFrame(events).to_csv(out_path(out_dir, "fish_events.csv"), index=False)
    with open(out_path(out_dir, "tonal_noise.json"), "w") as fh:
        json.dump(tonal_log, fh, indent=1)
    pd.DataFrame(files).to_csv(out_path(out_dir, "files.csv"), index=False)
    return df, pd.DataFrame(events), pd.DataFrame(files)


def model(df, out_dir):
    """Neural-network + forest classifiers: can the soundscape alone identify the
    site? Leave-one-recording-out CV (GroupKFold by file) prevents leakage between
    windows of the same recording. Run twice: raw band levels, and
    level-normalised (each window's bands minus its mean) to show the result is
    not just a recorder-gain difference."""
    from sklearn.model_selection import GroupKFold, cross_val_predict
    from sklearn.neural_network import MLPClassifier
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.metrics import accuracy_score, balanced_accuracy_score
    from sklearn.decomposition import PCA

    bcols = [c for c in df.columns if c.startswith("b") and c[1:].isdigit()]
    y = (df.site == df.site.unique()[0]).astype(int).values
    groups = df.file.values
    B = df[bcols].values
    Bn = B - B.mean(1, keepdims=True)
    idx = df[["snap_rate", "snap_snr_db", "fish_calls", "ACI", "Hf", "Ht", "ADI", "fish_minus_snap"]].values
    sets = {"raw_spectrum+indices": np.hstack([B, idx]),
            "gain_invariant_spectrum+indices": np.hstack([Bn, idx])}
    res = {}
    cv = GroupKFold(n_splits=min(8, df.file.nunique()))
    for nm, X in sets.items():
        for mn, m in {"MLP_neural_net": make_pipeline(StandardScaler(), MLPClassifier((64, 32), alpha=1e-2, max_iter=2000, random_state=0)),
                      "RandomForest": RandomForestClassifier(400, min_samples_leaf=2, random_state=0, n_jobs=-1)}.items():
            p = cross_val_predict(m, X, y, groups=groups, cv=cv)
            # per-recording majority vote
            rec = pd.DataFrame({"f": groups, "y": y, "p": p}).groupby("f").agg(y=("y", "first"), p=("p", "mean"))
            res[f"{mn} | {nm}"] = dict(window_acc=round(accuracy_score(y, p), 3),
                                      window_bal_acc=round(balanced_accuracy_score(y, p), 3),
                                      recording_acc=round(((rec.p > 0.5).astype(int) == rec.y).mean(), 3))
    rf = RandomForestClassifier(400, min_samples_leaf=2, random_state=0, n_jobs=-1).fit(sets["gain_invariant_spectrum+indices"], y)
    names = [f"{LOG_BANDS[i]:.0f}-{LOG_BANDS[i+1]:.0f}Hz" for i in range(len(bcols))] + \
            ["snap_rate", "snap_snr_db", "fish_calls", "ACI", "Hf", "Ht", "ADI", "fish_minus_snap"]
    imp = sorted(zip(names, rf.feature_importances_), key=lambda z: -z[1])[:10]
    Z = PCA(2, random_state=0).fit_transform(StandardScaler().fit_transform(sets["gain_invariant_spectrum+indices"]))
    pd.DataFrame({"file": df.file, "site": df.site, "pc1": Z[:, 0], "pc2": Z[:, 1]}).to_csv(out_path(out_dir, "pca.csv"), index=False)
    out = dict(cv="GroupKFold by recording", results=res, top_features=[(a, round(float(b), 4)) for a, b in imp])
    with open(out_path(out_dir, "model_results.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    return out


if __name__ == "__main__":
    data_dir = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DATA
    out_dir = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUT
    print("Stage 1-2: analysing recordings ...")
    df, ev, files = analyze(data_dir, out_dir)
    print("Stage 2b: training site classifiers ...")
    m = model(df, out_dir)
    print(json.dumps(m, indent=1))
    s = df.groupby("site").agg(windows=("win", "size"), snap_rate=("snap_rate", "median"),
                               fish_calls_per_min=("fish_calls", lambda v: v.mean() * 6),
                               ACI=("ACI", "median"), ADI=("ADI", "median"),
                               tonal_pct=("flag_tonal", "mean"), flow_pct=("flag_flow", "mean"),
                               clean_pct=("clean", "mean"), RAHI=("RAHI", "median"))
    s.to_csv(out_path(out_dir, "site_summary.csv"))
    print(s.round(3).T)
