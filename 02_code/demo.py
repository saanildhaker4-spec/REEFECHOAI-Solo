"""
Leviathan Protocol - one-shot demo.
Runs Capture -> Detect -> Score -> Blueprint end to end, then makes a
before/after demo: 10 s of the worst ("zombie") clip, 1 s silence, 10 s of the
RAPS blueprint, as a WAV plus a side-by-side spectrogram image.

Usage: python demo.py [data_dir] [out_dir]   (defaults: ../01_raw_audio, ../03_results)
"""
import sys, os, time, json, warnings
import numpy as np, pandas as pd
from scipy.io import wavfile
from scipy import signal
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import leviathan_pipeline as lp
import blueprint as bp

warnings.simplefilter("ignore")
data = sys.argv[1] if len(sys.argv) > 1 else lp.DEFAULT_DATA
out = sys.argv[2] if len(sys.argv) > 2 else lp.DEFAULT_OUT
T0 = time.time()
def say(s): print(f"[{time.time()-T0:5.1f}s] {s}", flush=True)

say("STAGE 1  CAPTURE + STAGE 2  DETECT")
df, ev, files = lp.analyze(data, out)
say(f"  {len(files)} recordings, {files.duration_s.sum()/60:.1f} min -> {len(df)} ten-second clips")
say(f"  detected {int(df.snap_rate.sum()*lp.WIN_S):,} shrimp snaps, {len(ev):,} fish-call candidates")
say(f"  noise flags: {int(df.flag_tonal.sum())} machine-tone clips, {int(df.flag_flow.sum())} rumble clips; {int(df.clean.sum())} clean")

say("STAGE 3  SCORE")
m = lp.model(df, out)
lp.recording_summary(df, files).round(3).to_csv(lp.out_path(out, "recording_summary.csv"), index=False)
say(f"  soundscape types (k-means, silhouette {m['silhouette']:.2f}):")
for t in m["types"]:
    say(f"    {t['type']:16s} {t['share_pct']:5.1f}% of clips | health {t['health']:+.2f} | {t['snap_rate']:.0f} snaps/s | {t['fish_calls_per_min']:.1f} fish calls/min")
say(f"  overall health index {df.RAHI.median():+.2f} (median clip)")

say("STAGE 4  BLUEPRINT")
path, rep = bp.build(data, out, 12)
say(f"  {rep['duration_s']} s loop from 12 clips -> health index {rep['blueprint']['RAHI']:+.2f} "
    f"(typical {rep['dataset_median']['RAHI']:+.2f}, zombie {rep['bottom10pct_zombie']['RAHI']:+.2f})")

say("DEMO  before / after")
z = df.sort_values("RAHI").iloc[0]
sr, x = wavfile.read(lp.list_recordings(data)[z.file], mmap=True)
before = np.asarray(x[int(z.t0*sr):int(z.t0*sr)+10*sr], np.float64)
_, b = wavfile.read(path); after = b[:10*sr].astype(np.float64) / 32767
def norm(v): return v / (np.abs(v).max() + 1e-12) * 0.89
mix = np.concatenate([norm(before), np.zeros(sr), norm(after)])
wavfile.write(lp.out_path(out, "demo_before_after.wav"), sr, (mix * 32767).astype(np.int16))

import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
fig, ax = plt.subplots(1, 2, figsize=(13, 4.2), sharey=True)
for a, sig, title in [(ax[0], before, f"BEFORE: zombie clip ({z.file} @ {z.t0:.0f}s), health {z.RAHI:+.2f}"),
                      (ax[1], after, f"AFTER: RAPS blueprint, health {rep['blueprint']['RAHI']:+.2f}")]:
    f, t, S = signal.spectrogram(sig, sr, nperseg=1024, noverlap=512)
    a.pcolormesh(t, f / 1000, 10*np.log10(S + 1e-14), vmin=-120, vmax=-55, shading="auto", cmap="magma")
    a.set_title(title, fontsize=10); a.set_xlabel("seconds")
ax[0].set_ylabel("kHz"); plt.tight_layout()
plt.savefig(lp.out_path(out, "demo_before_after.png"), dpi=110)
say(f"  before = {z.file} at {z.t0:.0f}s  |  after = first 10 s of the blueprint")
say("DONE")
