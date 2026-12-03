"""
Agent 5 · Blueprint Composer

Receives: the candidate pool, the speaker spec and permit limits (when set up),
          and the blueprint recipe.
Decides:  which clips (recipe), their order, filtering (80 Hz high-pass, notches
          for machine tones), loudness matching, crossfades and loop length.
Passes:   blueprint_loop.wav + blueprint_recipe.json to Verifier gate 2.

Recipe v1: rank clean clips by health; at most 3 per recording; no
"Rumble-masked" clips; at least 3 "Fish-active" clips so fish calls are present;
12 clips; 1-s equal-power crossfades; tail blended into head for a seamless loop.
"""
import json, os, sys
import numpy as np, pandas as pd
from scipy.io import wavfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "02_code"))
from ledger import Ledger
import leviathan_pipeline as lp
import blueprint as bp

RECIPE = dict(version="v1", clips=12, max_per_recording=3, exclude_types=["Rumble-masked"],
              min_type={"Fish-active": 3}, crossfade_s=1.0, highpass_hz=80, peak=0.89)


def select(pool, R):
    pool = pool[~pool.type.isin(R["exclude_types"])].sort_values("RAHI", ascending=False)
    picks, per = [], {}
    def take(rows, n):
        for _, r in rows.iterrows():
            if len(picks) >= R["clips"] or n <= 0:
                break
            key = (r.file, r.win)
            if per.get(r.file, 0) >= R["max_per_recording"] or key in {(p.file, p.win) for p in picks}:
                continue
            picks.append(r); per[r.file] = per.get(r.file, 0) + 1; n -= 1
    for t, n in R["min_type"].items():
        take(pool[pool.type == t], n)
    take(pool, R["clips"])
    return pd.DataFrame(picks).sort_values("RAHI", ascending=False)


def assemble(segs, sr, R):
    Lx = int(R["crossfade_s"] * sr)
    fin = np.sin(np.linspace(0, np.pi / 2, Lx)); fout = np.cos(np.linspace(0, np.pi / 2, Lx))
    out = segs[0]
    for s in segs[1:]:
        out = np.concatenate([out[:-Lx], out[-Lx:] * fout + s[:Lx] * fin, s[Lx:]])
    out = np.concatenate([out[-Lx:] * fout + out[:Lx] * fin, out[Lx:-Lx]])
    return out / (np.abs(out).max() + 1e-12) * R["peak"]


def run(root, run_dir, attempt=1, recipe=None, upstream=None):
    R = dict(RECIPE, **(recipe or {}))
    L = Ledger(run_dir)
    pool_path = os.path.join(run_dir, "candidate_pool.csv")
    L.ticket("blueprint_composer", [pool_path], expects="blueprint_loop.wav + blueprint_recipe.json", attempt=attempt,
             constraints={"speaker_spec": "not set up", "permit_limits": "not set up", "recipe": R["version"]},
             upstream_findings=upstream or [])
    pool = pd.read_csv(pool_path)
    picks = select(pool, R) if len(pool) else pool
    if len(picks) < 2:
        L.reply("blueprint_composer", "failed", warnings=[f"only {len(picks)} usable clip(s) in the candidate pool: a loop needs at least 2"])
        return None, None
    files = pd.read_csv(os.path.join(run_dir, "signal", "tables", "files.csv"))
    paths = {r.file: os.path.join(root, r.path) for r in files.itertuples()}   # the audio the Signal Analyst analysed
    segs, sr = [], lp.SR_EXPECT
    target = None
    for _, r in picks.iterrows():
        sr, x = wavfile.read(paths[r.file], mmap=True)
        y = bp.clean_segment(np.asarray(x[int(r.t0 * sr): int(r.t0 * sr) + int(lp.WIN_S * sr)], np.float64), sr)
        g = bp.snap_rms(y, sr); target = target or g; segs.append(y * (target / g))
    loop = assemble(segs, sr, R)
    wav = os.path.join(run_dir, "blueprint_loop.wav"); wavfile.write(wav, sr, (loop * 32767).astype(np.int16))
    rec = {"recipe": R, "duration_s": round(len(loop) / sr, 1), "sample_rate": sr,
           "sources": picks[["file", "win", "t0", "RAHI", "type", "snap_rate", "fish_calls"]].round(3).to_dict("records")}
    rp = os.path.join(run_dir, "blueprint_recipe.json"); json.dump(rec, open(rp, "w"), indent=1)
    mix = picks.type.value_counts().to_dict()
    L.reply("blueprint_composer", "done", outputs=[wav, rp],
            decisions=[f"recipe {R['version']}: {len(picks)} clips from {picks.file.nunique()} recordings, "
                       + ", ".join(f"{v} {k}" for k, v in mix.items()),
                       f"loop length {rec['duration_s']} s, crossfade {R['crossfade_s']} s, {R['highpass_hz']} Hz high-pass, peak {R['peak']}"],
            warnings=["speaker band and permit level unknown: loop cannot be checked against them"])
    return wav, rec


if __name__ == "__main__":
    root, run_dir = sys.argv[1:3]
    wav, rec = run(root, run_dir)
    print(json.dumps(Ledger(run_dir).entries()[-1], indent=1))
    print(pd.DataFrame(rec["sources"]).to_string(index=False))
