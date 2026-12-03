"""
Agent 6 · Verifier (independent checks)

Sees only an agent's outputs and the spec, never its reasoning.
Gate 1 (detections): feature ranges against history; fish-call events that are
         really close shrimp snaps (energy rising above 1.5 kHz); spectrogram
         spot checks of 20 random events (a montage for visual review).
Gate 2 (loop): re-scored loop beats the typical clip; no seam click; no
         clipping or machine tones; no repeated source clips; speaker band and
         permit level (only when the setup provides them).
Gate 3 (publishing): published numbers match the tables; no raw audio, no
         personal data such as local paths with a user's name.
Each gate returns pass / fail with named failures.
"""
import csv, json, os, re, sys, warnings
import numpy as np, pandas as pd
from scipy import signal
from scipy.io import wavfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "02_code"))
from ledger import Ledger
import leviathan_pipeline as lp

warnings.simplefilter("ignore")
LEAK_DB, LEAK_SHARE, LEAK_EXCESS_PP = 6.0, 0.05, 5.0


def snap_leak_v2(event_rises, null_rises, db=LEAK_DB, max_excess_pp=LEAK_EXCESS_PP):
    """v2: a leak is fish-call events crossing the dB line more often than random windows of the
    same length do, by more than max_excess_pp percentage points. Returns (excess_pp, leak)."""
    e = 100 * float(np.mean(np.asarray(event_rises) > db)) if len(event_rises) else 0.0
    n = 100 * float(np.mean(np.asarray(null_rises) > db)) if len(null_rises) else 0.0
    return round(e - n, 1), (e - n) > max_excess_pp


def gate1(root, run_dir, history_csv, attempt=1):
    L = Ledger(run_dir)
    sig = os.path.join(run_dir, "signal", "tables")
    win, evp = os.path.join(sig, "windows.csv"), os.path.join(sig, "fish_events.csv")
    L.ticket("verifier:gate1", [win, evp, history_csv], expects="gate1.json", attempt=attempt)
    df = pd.read_csv(win)
    ev = pd.read_csv(evp) if os.path.getsize(evp) > 1 else pd.DataFrame(columns=["file", "t", "dur", "peak_hz", "snr_db"])
    hist = pd.read_csv(history_csv) if os.path.exists(history_csv) else None
    failures, notes, range_failures = [], [], []
    # (a) ranges against history
    for c in ["snap_rate", "fish_calls", "ACI", "Hf", "Ht", "L_snap", "L_flow", "fish_minus_snap"]:
        if df[c].isna().any() or np.isinf(df[c]).any():
            failures.append(f"{c}: missing or infinite values")
        if hist is not None:
            lo, hi = hist[c].quantile(0.05), hist[c].quantile(0.95)
            if not lo <= df[c].median() <= hi:
                range_failures.append(f"{c}: median {df[c].median():.2f} outside history's 5-95% band [{lo:.2f}, {hi:.2f}]")
    if hist is None:
        notes.append("no published history to compare ranges with: range check skipped")
    failures += range_failures
    # (b) snap leak: does the 1.5-8 kHz band rise during a "fish call"?
    files = pd.read_csv(os.path.join(sig, "files.csv"))
    ids = {r.file: os.path.join(root, r.path) for r in files.itertuples()}   # the audio the Signal Analyst analysed
    rises, null = [], []
    rng = np.random.default_rng(1)
    for (fid, w), g in ev.assign(w=(ev.t // lp.WIN_S).astype(int)).groupby(["file", "w"]):
        sr, x = wavfile.read(ids[fid], mmap=True)
        seg = np.asarray(x[int(w * lp.WIN_S * sr): int((w + 1) * lp.WIN_S * sr)], np.float32)
        f, t, P = lp.stft_db(seg, sr)
        band = 10 * np.log10(P[(f >= 1500) & (f < 8000)].sum(0) + 1e-20)
        base = np.median(band); tt = t + w * lp.WIN_S
        for _, e in g.iterrows():
            m = (tt >= e.t - 1e-6) & (tt <= e.t + e.dur + 1e-6)
            rises.append(dict(file=fid, t=round(e.t, 2), dur=round(e.dur, 3), peak_hz=e.peak_hz, rise_db=round(float(band[m].max() - base) if m.any() else 0.0, 1)))
            for _k in range(20):   # random windows of the same length in the same clip
                s0 = rng.uniform(tt[0], tt[-1] - e.dur); mm = (tt >= s0) & (tt <= s0 + e.dur)
                if mm.any():
                    null.append(float(band[mm].max() - base))
    R = pd.DataFrame(rises, columns=["file", "t", "dur", "peak_hz", "rise_db"])
    R.to_csv(os.path.join(run_dir, "gate1_fish_event_check.csv"), index=False)
    share = float((R.rise_db > LEAK_DB).mean()) if len(R) else 0.0
    per_rec = R.assign(leak=R.rise_db > LEAK_DB).groupby("file").leak.mean().round(3).sort_values(ascending=False)
    excess, leak_v2 = snap_leak_v2(R.rise_db.values, null)
    if share > LEAK_SHARE:
        if leak_v2:
            failures.append(f"snap leak: {share:.1%} of fish-call events raise the 1.5-8 kHz band by more than {LEAK_DB:.0f} dB, {excess:+.1f} points above random windows")
        else:
            notes.append(f"v1 leak rule fired ({share:.1%} over {LEAK_DB:.0f} dB) but withdrawn by self-check: random windows cross it {share * 100 - excess:.1f}% of the time (excess {excess:+.1f} points)")
    notes.append(f"snap-leak share {share:.1%} overall; worst recordings: " + ", ".join(f"{k} {v:.0%}" for k, v in per_rec.head(3).items())
                 if len(R) else "no fish-call candidates: snap-leak check and spot check skipped")
    # (c) spot checks: 20 random events for visual review
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    from scipy import signal as sg
    if not len(ev):
        res = {"gate": 1, "attempt": attempt, "result": "fail" if failures else "pass_pending_visual_review", "failures": failures,
               "range_failures": range_failures, "notes": notes, "snap_leak_share": 0.0, "snap_leak_v2_excess_pp": excess, "spot_check_events": 0}
        out = os.path.join(run_dir, f"gate1_attempt{attempt}.json"); json.dump(res, open(out, "w"), indent=1)
        return res, out, None
    pick = ev.sample(min(20, len(ev)), random_state=20261203).reset_index(drop=True)
    fig, ax = plt.subplots(4, 5, figsize=(17, 11))
    for a, (_, e) in zip(ax.flat, pick.iterrows()):
        sr, x = wavfile.read(ids[e.file], mmap=True); i = int(max(0, e.t - 0.6) * sr)
        s = np.asarray(x[i:i + int(1.6 * sr)], np.float32)
        ff, tt, S = sg.spectrogram(s, sr, nperseg=1024, noverlap=896); m = ff < 4000
        a.pcolormesh(tt, ff[m] / 1000, 10 * np.log10(S[m] + 1e-14), vmin=-125, vmax=-55, shading="auto")
        a.axvspan(e.t - max(0, e.t - 0.6), e.t - max(0, e.t - 0.6) + e.dur, color="w", alpha=0.15)
        a.set_title(f"#{_ + 1} {e.file} {e.t:.1f}s {e.peak_hz:.0f}Hz", fontsize=9); a.set_yticks([0, 1, 2, 3])
    fig.suptitle("Gate 1 spot check: 20 random fish-call events (shaded); y = kHz", fontsize=11)
    plt.tight_layout(); mont = os.path.join(run_dir, "gate1_spot_check.png"); plt.savefig(mont, dpi=60); plt.close()
    pick[["file", "t", "dur", "peak_hz", "snr_db"]].assign(n=range(1, len(pick) + 1)).to_csv(os.path.join(run_dir, "gate1_spot_check_events.csv"), index=False)
    res = {"gate": 1, "attempt": attempt, "result": "fail" if failures else "pass_pending_visual_review",
           "failures": failures, "range_failures": range_failures, "notes": notes, "snap_leak_share": round(share, 4),
           "snap_leak_v2_excess_pp": excess, "spot_check_events": len(pick)}
    out = os.path.join(run_dir, f"gate1_attempt{attempt}.json"); json.dump(res, open(out, "w"), indent=1)
    return res, out, mont


def record(run_dir, gate, result, out_files, decisions, warnings_=()):
    Ledger(run_dir).reply(f"verifier:gate{gate}", "done" if result == "pass" else "needs_revision",
                          outputs=out_files, decisions=decisions, warnings=list(warnings_))


if __name__ == "__main__":
    root, run_dir, hist = sys.argv[1:4]
    res, out, mont = gate1(root, run_dir, hist, int(sys.argv[4]) if len(sys.argv) > 4 else 1)
    print(json.dumps(res, indent=1)); print(mont)


def gate2(root, run_dir, setup, attempt=1):
    """Checks the loop and its recipe only."""
    L = Ledger(run_dir)
    wav, rp = os.path.join(run_dir, "blueprint_loop.wav"), os.path.join(run_dir, "blueprint_recipe.json")
    hist = os.path.join(run_dir, "signal", "tables", "windows.csv")
    L.ticket("verifier:gate2", [wav, rp, hist], expects="gate2.json", attempt=attempt, constraints=setup)
    sr, x = wavfile.read(wav); x = x.astype(np.float64) / 32767
    rec, ref = json.load(open(rp)), pd.read_csv(hist)
    failures, checks = [], {}
    # 1. re-score with the same detectors, against this run's typical clip
    n = int(lp.WIN_S * sr); rows = []
    for i0 in range(0, len(x) - n + 1, n):
        seg = x[i0:i0 + n].astype(np.float32); f, t, P = lp.stft_db(seg, sr)
        pk, _ = lp.detect_snaps(seg, sr)
        rows.append(dict(snap=len(pk) / lp.WIN_S, fish=len(lp.detect_fish(f, t, P)), aci=lp.acoustic_indices(f, P)[0],
                         tones=len(lp.detect_tonal(seg, sr))))
    W = pd.DataFrame(rows)
    z = lambda v, r: (v - np.median(r)) / (1.4826 * np.median(np.abs(r - np.median(r))) + 1e-9)
    bio = (z(np.log1p(W.snap), np.log1p(ref.snap_rate)) + z(np.log1p(W.fish), np.log1p(ref.fish_calls)) + z(W.aci, ref.ACI)) / 3
    typical, zombie = float(ref.RAHI.median()), float(ref.nsmallest(max(1, len(ref) // 10), "RAHI").RAHI.median())
    checks["health"] = {"loop_median": round(float(bio.median()), 2), "typical_clip": round(typical, 2), "quietest_10pct": round(zombie, 2)}
    if bio.median() <= typical:
        failures.append(f"loop health {bio.median():+.2f} does not beat the typical clip {typical:+.2f}")
    # 2. seam and joins: high-frequency energy in 20-ms windows at the wrap point and each crossfade, against all 20-ms windows
    hp = signal_hp(x, sr); m = int(0.02 * sr)
    e = np.array([np.mean(hp[i:i + m] ** 2) for i in range(0, len(hp) - m, m)])
    wrapped = np.concatenate([hp[-m // 2:], hp[:m // 2]])
    seam_pct = float((e < np.mean(wrapped ** 2)).mean() * 100)
    jump = abs(x[0] - x[-1]) / (np.median(np.abs(np.diff(x))) + 1e-12)
    checks["seam"] = {"wrap_hf_energy_percentile": round(seam_pct, 1), "wrap_step_vs_median_step": round(float(jump), 2)}
    if seam_pct > 99.5 or jump > 20:
        failures.append(f"audible seam at the loop point (HF energy at the {seam_pct:.1f}th percentile, step {jump:.1f}x median)")
    # 3. clipping and machine tones
    flat = int(np.sum((np.abs(x[1:]) >= 0.99) & (x[1:] == x[:-1])))
    checks["clipping"] = {"peak": round(float(np.abs(x).max()), 3), "flat_topped_samples": flat}
    if np.abs(x).max() >= 0.99 or flat:
        failures.append("clipping in the loop")
    checks["machine_tones"] = {"windows_with_tones": int((W.tones > 0).sum())}
    if (W.tones > 0).any():
        failures.append(f"machine tones remain in {(W.tones > 0).sum()} windows")
    # 4. repeats: every source clip used once
    src = [(s["file"], s["win"]) for s in rec["sources"]]
    checks["repeats"] = {"sources": len(src), "unique": len(set(src))}
    if len(set(src)) != len(src):
        failures.append("a source clip is used twice")
    # 5. speaker band and permit level: only when the setup provides them
    band = (setup.get("speaker_spec") or {}).get("band_hz")
    if band and setup.get("permit_limits"):
        ff, pxx = signal.welch(x, sr, nperseg=4096)
        outside = float(pxx[(ff < band[0]) | (ff > band[1])].sum() / (pxx.sum() + 1e-20))
        checks["speaker_and_permit"] = "checked"
        checks["speaker_band"] = {"band_hz": band, "energy_outside_pct": round(100 * outside, 2)}
        checks["level"] = "set on the speaker: the file's dBFS cannot be turned into dB re 1 uPa without the speaker's calibration"
        if outside > 0.05:
            failures.append(f"{100 * outside:.1f}% of the loop's energy is outside the speaker band {band[0]}-{band[1]} Hz")
    else:
        checks["speaker_and_permit"] = "not checked: speaker spec and permit limits are not set up"
    result = "fail" if failures else "pass"
    res = {"gate": 2, "attempt": attempt, "result": result, "failures": failures, "checks": checks,
           "deployment": "allowed" if result == "pass" and checks["speaker_and_permit"] == "checked" else "on hold until speaker spec and permit limits are set up"}
    out = os.path.join(run_dir, f"gate2_attempt{attempt}.json"); json.dump(res, open(out, "w"), indent=1)
    record(run_dir, 2, result, [out], [f"gate 2 {result.upper()}", f"loop health {bio.median():+.2f} vs typical {typical:+.2f} and quietest 10% {zombie:+.2f}",
                                       f"seam: HF energy at the {seam_pct:.1f}th percentile; peak {np.abs(x).max():.2f}; machine tones in {(W.tones > 0).sum()} windows; {len(set(src))} unique sources"],
           failures + ([res["deployment"]] if res["deployment"] != "allowed" else []))
    return res


def signal_hp(x, sr, fc=4000):
    from scipy import signal as sg
    return sg.sosfilt(sg.butter(4, fc, "highpass", fs=sr, output="sos"), x)
