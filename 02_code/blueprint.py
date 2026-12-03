"""
The Leviathan Protocol - Stage 3 BLUEPRINT
==========================================
Builds a "healthy reef" playback soundscape for the Reef Acoustic Playback
System (RAPS) from the best clean windows found by leviathan_pipeline.py.

Steps
 1. Rank windows by the Reef Acoustic Health Index (RAHI); keep only windows
    with no noise flags (tonal machinery, flow/handling, clipping).
 2. Take the top-N windows (default 12 x 10 s = 120 s), at most 3 per recording
    for diversity.
 3. Clean each: 80 Hz high-pass (removes flow / wave / handling rumble), notch
    any persistent tonal lines, and level-match the snap band (2-8 kHz).
 4. Join with 1-s equal-power crossfades and crossfade the tail into the head
    so the file loops seamlessly on the speaker.
 5. Re-analyse the blueprint with the same feature extractors to confirm it
    scores above the dataset's typical and worst ("zombie") windows.

Usage: python blueprint.py [data_dir] [out_dir] [n_windows]  (defaults as in leviathan_pipeline.py)
"""
import sys, os, json, warnings
import numpy as np, pandas as pd
from scipy.io import wavfile
from scipy import signal
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import leviathan_pipeline as lp

warnings.simplefilter("ignore")


def clean_segment(seg, sr):
    y = signal.sosfiltfilt(signal.butter(4, 80, "highpass", fs=sr, output="sos"), seg)
    for f0 in lp.detect_tonal(y, sr):
        b, a = signal.iirnotch(f0, 30, sr)
        y = signal.filtfilt(b, a, y)
    return y


def snap_rms(y, sr):
    return np.sqrt(np.mean(signal.sosfilt(signal.butter(4, [2000, 8000], "bandpass", fs=sr, output="sos"), y) ** 2))


def build(data_dir, out_dir, n=12, xf=1.0):
    df = pd.read_csv(lp.out_path(out_dir, "windows.csv"))
    pool = df[df.clean].sort_values("RAHI", ascending=False)
    pick = pool.groupby("file").head(3).head(n)
    sr = lp.SR_EXPECT
    recs = lp.list_recordings(data_dir)
    segs, target = [], None
    for _, r in pick.iterrows():
        sr, x = wavfile.read(recs[r.file], mmap=True)
        i0 = int(r.t0 * sr)
        y = clean_segment(np.asarray(x[i0:i0 + int(lp.WIN_S * sr)], np.float64), sr)
        g = snap_rms(y, sr)
        target = target or g
        segs.append(y * (target / g))
    L = int(xf * sr)
    fade_in = np.sin(np.linspace(0, np.pi / 2, L)) ; fade_out = np.cos(np.linspace(0, np.pi / 2, L))
    out = segs[0]
    for s in segs[1:]:
        out = np.concatenate([out[:-L], out[-L:] * fade_out + s[:L] * fade_in, s[L:]])
    # seamless loop: blend tail into head, drop tail
    out = np.concatenate([out[-L:] * fade_out + out[:L] * fade_in, out[L:-L]])
    out = out / (np.abs(out).max() + 1e-12) * 0.89          # -1 dBFS peak
    path = lp.out_path(out_dir, "RAPS_healthy_reef_blueprint.wav")
    wavfile.write(path, sr, (out * 32767).astype(np.int16))

    # ---- verification: re-run the same feature extractors on the blueprint
    n_ = int(lp.WIN_S * sr); rows = []
    for i0 in range(0, len(out) - n_ + 1, n_):
        seg = out[i0:i0 + n_].astype(np.float32)
        f, t, P = lp.stft_db(seg, sr)
        pk, _ = lp.detect_snaps(seg, sr)
        rows.append(dict(snap_rate=len(pk) / lp.WIN_S, fish_calls=len(lp.detect_fish(f, t, P)),
                         ACI=lp.acoustic_indices(f, P)[0]))
    bp = pd.DataFrame(rows)
    def rz_ref(v, ref): return (v - ref.median()) / (1.4826 * (ref - ref.median()).abs().median() + 1e-9)
    bp_rahi = pd.concat([rz_ref(np.log1p(bp.snap_rate), np.log1p(df.snap_rate)),
                         rz_ref(np.log1p(bp.fish_calls), np.log1p(df.fish_calls)),
                         rz_ref(bp.ACI, df.ACI)], axis=1).mean(1)
    zombie = df.nsmallest(max(1, len(df) // 10), "RAHI")
    summary = dict(
        windows_used=pick[["file", "t0", "RAHI"]].round(3).to_dict("records"),
        duration_s=round(len(out) / sr, 1),
        blueprint=dict(snap_rate=round(bp.snap_rate.median(), 1), fish_calls_per_min=round(bp.fish_calls.mean() * 6, 1),
                       ACI=round(bp.ACI.median(), 1), RAHI=round(float(bp_rahi.median()), 2)),
        dataset_median=dict(snap_rate=round(df.snap_rate.median(), 1), fish_calls_per_min=round(df.fish_calls.mean() * 6, 1),
                            ACI=round(df.ACI.median(), 1), RAHI=round(df.RAHI.median(), 2)),
        bottom10pct_zombie=dict(snap_rate=round(zombie.snap_rate.median(), 1), fish_calls_per_min=round(zombie.fish_calls.mean() * 6, 1),
                                ACI=round(zombie.ACI.median(), 1), RAHI=round(zombie.RAHI.median(), 2)),
    )
    with open(lp.out_path(out_dir, "blueprint_report.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    return path, summary


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else lp.DEFAULT_DATA
    o = sys.argv[2] if len(sys.argv) > 2 else lp.DEFAULT_OUT
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 12
    p, s = build(d, o, n)
    print(p); print(json.dumps(s, indent=1))
