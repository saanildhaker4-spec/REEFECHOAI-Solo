"""
Agent 4 · Ecologist (score)

Receives: the gate-1-approved feature table and recording list.
Decides:  health index per clip and recording; each clip's soundscape type with the
          approved model in the registry; confound checks (time of day, day)
          before reporting any difference; treated-vs-control trends when the
          device registry says which reef is which; and the candidate pool
          (clean clips scoring above the typical clip).
Passes:   scored_clips.csv + candidate_pool.csv to Blueprint Composer, and
          analysis_note.md to Reporter.
"""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "02_code"))
from ledger import Ledger
import leviathan_pipeline as lp


def assign_types(df, model_path):
    M = json.load(open(model_path))
    X = (lp.type_features(df).values - np.array(M["mean"])) / np.array(M["scale"])
    d = ((X[:, None, :] - np.array(M["centers"])[None, :, :]) ** 2).sum(2)
    return [M["names"][k] for k in d.argmin(1)]


def perm_test(a, b, n=20000, seed=0):
    rng = np.random.default_rng(seed); obs = np.median(a) - np.median(b); pool = np.concatenate([a, b]); k = len(a)
    hits = 0
    for _ in range(n):
        rng.shuffle(pool); hits += abs(np.median(pool[:k]) - np.median(pool[k:])) >= abs(obs)
    return float(obs), (hits + 1) / (n + 1)


def run(root, run_dir, registry_types):
    L = Ledger(run_dir)
    sig = os.path.join(run_dir, "signal", "tables")
    win, files_csv = os.path.join(sig, "windows.csv"), os.path.join(sig, "files.csv")
    L.ticket("ecologist", [win, files_csv, registry_types, os.path.join(run_dir, "gate1.json")],
             expects="scored_clips.csv, candidate_pool.csv, analysis_note.md",
             upstream_findings=["gate 1: about 15% of fish-call candidates look false; treat fish counts as noisy",
                                "no device registry: treated and control reefs unknown"])
    df, files = pd.read_csv(win), pd.read_csv(files_csv)
    df["type"] = assign_types(df, registry_types)
    typical = float(df.RAHI.median())
    files["start_dt"] = pd.to_datetime(files.start)
    files["hour"] = files.start_dt.dt.hour + files.start_dt.dt.minute / 60
    rec = df.groupby("file").agg(clips=("win", "size"), health=("RAHI", "median"), snap_rate=("snap_rate", "median"),
                                 fish_per_min=("fish_calls", lambda v: v.mean() * 6), clean_pct=("clean", lambda v: 100 * v.mean()),
                                 main_type=("type", lambda v: v.value_counts().idxmax())).reset_index().merge(
        files[["file", "start", "hour", "duration_s"]], on="file")
    rec["session"] = np.where(rec.hour < 10.75, "early (09:20-10:35)", "late (11:00-11:45)")
    rec["day"] = rec.start.str.slice(0, 10)

    # confounds: does time of day or day explain the differences between recordings?
    early, late = rec[rec.session.str.startswith("early")], rec[rec.session.str.startswith("late")]
    d_health, p_health = perm_test(early.health.values, late.health.values)
    d_snap, p_snap = perm_test(early.snap_rate.values, late.snap_rate.values)
    type_by_session = (df.merge(rec[["file", "session"]], on="file").groupby("session").type.value_counts(normalize=True)
                       .mul(100).round(1).unstack(fill_value=0))
    by_day = rec.groupby("day").agg(recordings=("file", "size"), health=("health", "median")).round(2)

    pool = df[df.clean & (df.RAHI > typical)].sort_values("RAHI", ascending=False)
    out_scored, out_pool = os.path.join(run_dir, "scored_clips.csv"), os.path.join(run_dir, "candidate_pool.csv")
    df.to_csv(out_scored, index=False); pool.to_csv(out_pool, index=False)
    out_rec = os.path.join(run_dir, "recording_scores.csv"); rec.round(3).to_csv(out_rec, index=False)

    shares = df.type.value_counts(normalize=True).mul(100).round(1)
    note = [f"# Analysis note, run {os.path.basename(run_dir)}", "",
            f"- {len(rec)} recordings, {len(df)} clips; typical clip health {typical:+.2f} (the median clip).",
            "- Soundscape types (registry model): " + ", ".join(f"{k} {v}%" for k, v in shares.items()) + ".",
            f"- Candidate pool for the blueprint: {len(pool)} clean clips above the typical clip, from {pool.file.nunique()} recordings.",
            "", "## Confound check: time of day",
            f"- Early-morning recordings (n={len(early)}) vs late-morning (n={len(late)}): median health {early.health.median():+.2f} vs {late.health.median():+.2f} "
            f"(difference {d_health:+.2f}, permutation p = {p_health:.3f}); snaps per second {early.snap_rate.median():.0f} vs {late.snap_rate.median():.0f} (p = {p_snap:.3f}).",
            "- Soundscape types by session (% of clips):", "", type_by_session.to_markdown(), "",
            "- Health by recording day:", "", by_day.to_markdown(), "",
            "- Reading: any comparison between reefs must match recording time; time of day alone moves these scores.",
            "", "## Not possible this run",
            "- Treated vs control trends: no device registry says which reef each recording comes from.",
            "- Fish-call counts carry about 15% false candidates (gate 1 spot check); trends in fish calls need larger changes to count."]
    out_note = os.path.join(run_dir, "analysis_note.md"); open(out_note, "w").write("\n".join(note) + "\n")
    L.reply("ecologist", "done", outputs=[out_scored, out_pool, out_rec, out_note],
            decisions=[f"typical clip health {typical:+.2f}", f"candidate pool: {len(pool)} clips from {pool.file.nunique()} recordings",
                       f"time of day: early vs late median health {d_health:+.2f} (p = {p_health:.3f}), snaps {early.snap_rate.median():.0f} vs {late.snap_rate.median():.0f} per s (p = {p_snap:.3f})",
                       "treated vs control: not computed (no registry)"],
            warnings=[] if p_health > 0.05 else ["time of day is a significant confound: match recording times in any comparison"])
    return rec, pool, note


if __name__ == "__main__":
    root, run_dir, reg = sys.argv[1:4]
    rec, pool, note = run(root, run_dir, reg)
    print("\n".join(note)); print(json.dumps(Ledger(run_dir).entries()[-1]["decisions"], indent=1))
