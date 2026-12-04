"""
The Leviathan Protocol - AI Audio Engine (prototype)
=====================================================
Stage 1 CAPTURE  : load PAM hydrophone recordings (BWF .WAV, 32 kHz float)
Stage 2 ANALYZE  : window the audio, extract eco-acoustic features, detect
                   biological events (snapping shrimp, fish calls) and
                   anthropogenic noise (tonal machinery, low-freq flow/handling),
                   score reef "acoustic health", and sort clips into soundscape
                   types with unsupervised machine learning (k-means).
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
    """All WAVs under data_dir, in any sub-folder except ones starting with "_"
    (e.g. _excluded). Recording id = first two parts of the name
    (rec_01 from rec_01_20251106_0939.wav)."""
    paths = sorted(p for p in glob.glob(os.path.join(data_dir, "**", "*.[Ww][Aa][Vv]"), recursive=True)
                   if not any(part.startswith("_") for part in os.path.relpath(p, data_dir).split(os.sep)[:-1]))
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
def recording_features(name, x, sr, t_offset=0.0):
    """Per-10-s-clip features, fish-call events and tonal-noise log for one recording held in
    memory (mono float). t_offset (s) is added to every time, for excerpts taken from longer files."""
    rows, events, tonal_log = [], [], []
    n = int(WIN_S * sr)
    for w, i0 in enumerate(range(0, len(x) - n + 1, n)):
        seg = x[i0:i0 + n]
        t0 = t_offset + i0 / sr
        f, t, P = stft_db(seg, sr)
        pk, amps = detect_snaps(seg, sr)
        fish = detect_fish(f, t, P)
        tones = detect_tonal(seg, sr)
        aci, Hf, Ht, adi = acoustic_indices(f, P)
        bl = band_levels(f, P)
        psd = P.mean(1)
        def lvl(a, b): return 10 * np.log10(psd[(f >= a) & (f < b)].sum() + 1e-20)
        L_flow, L_fish, L_snap = lvl(10, 80), lvl(80, 1000), lvl(2000, 8000)
        r = dict(file=name, win=w, t0=t0,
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
            events.append(dict(file=name, t=t0 + te, dur=d, peak_hz=fp, snr_db=z))
        if tones:
            tonal_log.append(dict(file=name, t0=t0, freqs_hz=[round(v) for v in tones]))
    return rows, events, tonal_log


def score(df):
    """Noise flags and the health index (RAHI), computed across all clips of one analysis."""
    # ---- anthropogenic / quality flags
    df["flag_tonal"] = df.n_tonal >= 1
    df["flag_flow"] = df.flow_minus_fish > 25          # flow/handling swamps the fish band
    df["flag_clip"] = df.clipped > 1e-4
    df["clean"] = ~(df.flag_tonal | df.flag_flow | df.flag_clip)

    # ---- Reef Acoustic Health Index (RAHI): mean of robust z-scores of
    # biophony indicators, pooled across all windows; penalised by noise flags.
    def rz(v):
        d = v - v.median()
        sc = 1.4826 * d.abs().median()
        if not sc > 0:                     # over half the clips share one value (e.g. no fish calls): MAD is 0
            sc = 1.2533 * d.abs().mean()   # mean absolute deviation, scaled to a normal SD
        return d / sc if sc > 0 else d * 0.0
    comp = pd.DataFrame({
        "snap": rz(np.log1p(df.snap_rate)),
        "fish": rz(np.log1p(df.fish_calls)),
        "aci": rz(df.ACI),
    })
    df["RAHI"] = comp.mean(1) - 0.5 * df.flag_tonal - 0.5 * df.flag_flow
    return df


def analyze(data_dir, out_dir, recordings=None):
    """recordings: optional {id: path} to analyse instead of every WAV under data_dir
    (paths in files.csv are then relative to data_dir)."""
    rows, events, tonal_log, files = [], [], [], []
    for name, path in (recordings or list_recordings(data_dir)).items():
        sr, x = wavfile.read(path, mmap=True)
        x = np.asarray(x, dtype=np.float32)
        if x.ndim > 1:
            x = x.mean(1)
        stamp = read_bwf_time(path)
        files.append(dict(file=name, path=os.path.relpath(path, data_dir).replace(os.sep, "/"), start=stamp, duration_s=len(x) / sr,
                          peak=float(np.abs(x).max())))
        r, e, t = recording_features(name, x, sr)
        rows += r; events += e; tonal_log += t
        print(f"  {name}: {len(x)/sr:6.1f}s analyzed", flush=True)

    df = score(pd.DataFrame(rows))
    df.to_csv(out_path(out_dir, "windows.csv"), index=False)
    pd.DataFrame(events).to_csv(out_path(out_dir, "fish_events.csv"), index=False)
    with open(out_path(out_dir, "tonal_noise.json"), "w") as fh:
        json.dump(tonal_log, fh, indent=1)
    pd.DataFrame(files).to_csv(out_path(out_dir, "files.csv"), index=False)
    return df, pd.DataFrame(events), pd.DataFrame(files)


TYPE_FEATURES = ["log_snap_rate", "snap_snr_db", "log_fish_calls", "ACI", "Hf", "Ht", "fish_minus_snap", "flow_minus_fish"]
TYPE_INFO = {
    "Snapping chorus": "dense, clean snapping-shrimp chorus with high acoustic complexity",
    "Fish-active": "the most fish calls and more low-frequency sound relative to the snapping",
    "Sparse snapping": "noticeably fewer shrimp snaps than usual",
    "Rumble-masked": "water-flow or handling rumble sits over the reef sound",
}


def type_features(df):
    return pd.DataFrame({"log_snap_rate": np.log1p(df.snap_rate), "snap_snr_db": df.snap_snr_db,
                         "log_fish_calls": np.log1p(df.fish_calls), "ACI": df.ACI, "Hf": df.Hf, "Ht": df.Ht,
                         "fish_minus_snap": df.fish_minus_snap, "flow_minus_fish": df.flow_minus_fish})[TYPE_FEATURES]


def model(df, out_dir, k=4):
    """Unsupervised soundscape typing. With no labels, k-means (k=4) groups the
    10-s clips by how they sound, using gain-robust features. Each group is named
    from its centre: the one with the most rumble is "Rumble-masked"; of the rest,
    the one with the most fish calls is "Fish-active", the one with the fewest
    snaps is "Sparse snapping", and the last is "Snapping chorus". The silhouette
    score reports how distinct the groups are (reef sound varies continuously, so
    expect overlap)."""
    from sklearn.preprocessing import StandardScaler
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score
    from sklearn.decomposition import PCA

    F = type_features(df)
    sc = StandardScaler().fit(F.values)
    X = sc.transform(F.values)
    km = KMeans(k, n_init=20, random_state=0).fit(X)
    C = pd.DataFrame(sc.inverse_transform(km.cluster_centers_), columns=TYPE_FEATURES)
    left, names = set(range(k)), {}
    for name, col, pick in [("Rumble-masked", "flow_minus_fish", max), ("Fish-active", "log_fish_calls", max),
                            ("Sparse snapping", "log_snap_rate", min)]:
        c = pick(left, key=lambda i: C.loc[i, col]); names[c] = name; left.discard(c)
    for c in left:
        names[c] = "Snapping chorus"
    df["type"] = [names[c] for c in km.labels_]
    df.to_csv(out_path(out_dir, "windows.csv"), index=False)

    profiles = []
    for c in range(k):
        g = df[km.labels_ == c]
        profiles.append(dict(type=names[c], description=TYPE_INFO[names[c]], clips=int(len(g)),
                             share_pct=round(100 * len(g) / len(df), 1), snap_rate=round(float(g.snap_rate.median()), 1),
                             fish_calls_per_min=round(float(g.fish_calls.mean() * 6), 1), ACI=round(float(g.ACI.median()), 1),
                             rumble_flagged_pct=round(100 * float(g.flag_flow.mean()), 1), health=round(float(g.RAHI.median()), 2)))
    order = ["Snapping chorus", "Fish-active", "Sparse snapping", "Rumble-masked"]
    profiles.sort(key=lambda p: order.index(p["type"]))
    sil = float(silhouette_score(X, km.labels_))
    Z = PCA(2, random_state=0).fit_transform(X)
    pd.DataFrame({"file": df.file, "win": df.win, "type": df.type, "pc1": Z[:, 0], "pc2": Z[:, 1]}).round(4).to_csv(out_path(out_dir, "pca.csv"), index=False)
    out = dict(method="k-means on standardised gain-robust features", k=k, features=TYPE_FEATURES,
               silhouette=round(sil, 3), types=profiles)
    with open(out_path(out_dir, "model_results.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    # parameters the web app needs to assign new clips to a type (nearest centre)
    with open(out_path(out_dir, "soundscape_model.json"), "w") as fh:
        json.dump(dict(features=TYPE_FEATURES, mean=sc.mean_.round(6).tolist(), scale=sc.scale_.round(6).tolist(),
                       centers=km.cluster_centers_.round(6).tolist(), names=[names[c] for c in range(k)],
                       descriptions={n: TYPE_INFO[n] for n in TYPE_INFO}), fh, separators=(",", ":"))
    return out


def recording_summary(df, files):
    s = df.groupby("file").agg(clips=("win", "size"), health=("RAHI", "median"), snap_rate=("snap_rate", "median"),
                               fish_calls_per_min=("fish_calls", lambda v: v.mean() * 6), ACI=("ACI", "median"),
                               snap_band_dB=("L_snap", "median"), noise_flagged_pct=("clean", lambda v: 100 * (1 - v.mean())),
                               main_type=("type", lambda v: v.value_counts().idxmax()))
    return files[["file", "start", "duration_s"]].merge(s.reset_index(), on="file")


if __name__ == "__main__":
    data_dir = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DATA
    out_dir = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUT
    print("Stage 1-2: analysing recordings ...")
    df, ev, files = analyze(data_dir, out_dir)
    print("Stage 3: sorting clips into soundscape types ...")
    m = model(df, out_dir)
    print(json.dumps(m, indent=1))
    rs = recording_summary(df, files)
    rs.round(3).to_csv(out_path(out_dir, "recording_summary.csv"), index=False)
    print(rs.round(2).to_string(index=False))
