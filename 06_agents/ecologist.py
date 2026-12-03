"""
Agent 4 · Ecologist (score)

Receives: the gate-1-approved feature table, the clean manifest (recording times,
          recorders, sites) and the approved soundscape-type model.
Decides:  health index per clip and recording; each clip's soundscape type with the
          approved model in the registry; confound checks (time of day, day)
          before reporting any difference; health by site and reef condition when
          the registry says which reef is which; and the candidate pool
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


def session_cut(hours, min_gap_h=20 / 60):
    """Where to split recordings into an earlier and a later session: the widest gap between start
    times (time of day) when it is at least 20 minutes, otherwise the median. None if under 4 times."""
    h = np.sort(np.unique(hours[~np.isnan(hours)]))
    if len(h) < 4:
        return None
    gaps = np.diff(h); k = int(np.argmax(gaps))
    return float((h[k] + h[k + 1]) / 2) if gaps[k] >= min_gap_h else float(np.median(h))


def md_table(df):
    d = df.reset_index()
    cols = [str(c) for c in d.columns]
    rows = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    rows += ["| " + " | ".join(f"{v:g}" if isinstance(v, (float, np.floating)) else str(v) for v in r) + " |" for r in d.itertuples(index=False)]
    return "\n".join(rows)


def hhmm(h):
    return f"{int(h):02d}:{int(round((h % 1) * 60)) % 60:02d}"


def run(root, run_dir, registry_types, upstream=None, fish_note=None):
    L = Ledger(run_dir)
    sig = os.path.join(run_dir, "signal", "tables")
    win, man_csv = os.path.join(sig, "windows.csv"), os.path.join(run_dir, "clean_manifest.csv")
    L.ticket("ecologist", [win, man_csv, registry_types, os.path.join(run_dir, "gate1.json")],
             expects="scored_clips.csv, candidate_pool.csv, analysis_note.md", upstream_findings=upstream or [])
    df = pd.read_csv(win)
    man = pd.read_csv(man_csv, dtype=str, keep_default_na=False)
    man = man[man.decision == "include"].rename(columns={"id": "file"})
    df["type"] = assign_types(df, registry_types)
    typical = float(df.RAHI.median())
    try:
        starts = pd.to_datetime(man.set_index("file").start, errors="coerce", format="mixed")
    except (TypeError, ValueError):                       # pandas before 2.0
        starts = pd.to_datetime(man.set_index("file").start, errors="coerce")
    rec = df.groupby("file").agg(clips=("win", "size"), health=("RAHI", "median"), snap_rate=("snap_rate", "median"),
                                 fish_per_min=("fish_calls", lambda v: v.mean() * 6), clean_pct=("clean", lambda v: 100 * v.mean()),
                                 main_type=("type", lambda v: v.value_counts().idxmax())).reset_index()
    rec = rec.merge(man[["file", "start", "duration_s", "device", "deployment", "condition"]], on="file", how="left")
    st = rec.file.map(starts)
    rec["hour"] = st.dt.hour + st.dt.minute / 60
    rec["day"] = st.dt.strftime("%Y-%m-%d")

    # confounds: does time of day or day explain the differences between recordings?
    cut = session_cut(rec.hour.values.astype(float))
    conf_lines, conf_decision, warnings = [], "time of day: not tested (fewer than 4 recordings with a recording time)", []
    if cut is not None:
        early_m, late_m = rec.hour < cut, rec.hour >= cut
        lab = lambda m: f"({hhmm(rec.hour[m].min())}-{hhmm(rec.hour[m].max())})"
        names = {True: "early " + lab(early_m), False: "late " + lab(late_m)}
        rec["session"] = np.where(rec.hour.isna(), "no time", np.where(early_m, names[True], names[False]))
        early, late = rec[early_m], rec[late_m]
        if len(early) >= 2 and len(late) >= 2:
            d_health, p_health = perm_test(early.health.values, late.health.values)
            d_snap, p_snap = perm_test(early.snap_rate.values, late.snap_rate.values)
            type_by_session = (df.merge(rec[["file", "session"]], on="file").groupby("session").type.value_counts(normalize=True)
                               .mul(100).round(1).unstack(fill_value=0))
            conf_decision = (f"time of day: early vs late median health {d_health:+.2f} (p = {p_health:.3f}), "
                             f"snaps {early.snap_rate.median():.0f} vs {late.snap_rate.median():.0f} per s (p = {p_snap:.3f})")
            conf_lines = [f"- Early recordings {lab(early_m)} (n={len(early)}) vs late {lab(late_m)} (n={len(late)}): median health "
                          f"{early.health.median():+.2f} vs {late.health.median():+.2f} (difference {d_health:+.2f}, permutation p = {p_health:.3f}); "
                          f"snaps per second {early.snap_rate.median():.0f} vs {late.snap_rate.median():.0f} (p = {p_snap:.3f}).",
                          "- Soundscape types by session (% of clips):", "", md_table(type_by_session), ""]
            if p_health <= 0.05:
                warnings.append("time of day is a significant confound: match recording times in any comparison")
                conf_lines.append("- Reading: any comparison between reefs must match recording time; time of day alone moves these scores.")
            else:
                conf_lines.append("- Reading: no clear time-of-day effect in this run; keep matching recording times where possible.")
    else:
        rec["session"] = "no time"
    by_day = rec.dropna(subset=["day"]).groupby("day").agg(recordings=("file", "size"), health=("health", "median")).round(2)

    # sites and reef condition, when people have filled in the registry
    registered = rec.deployment.fillna("unregistered").ne("unregistered")
    site_lines = ["- Treated vs control and site comparisons: no device registry says which reef each recording comes from."]
    if registered.any():
        by_site = rec[registered].groupby(["deployment", "condition"]).agg(recordings=("file", "size"), health=("health", "median"),
                                                                          snaps=("snap_rate", "median")).round(2)
        site_lines = ["- Health by site and reef condition (registry; compare only recordings made at similar times):", "", md_table(by_site), ""]

    pool = df[df.clean & (df.RAHI > typical)].sort_values("RAHI", ascending=False)
    out_scored, out_pool = os.path.join(run_dir, "scored_clips.csv"), os.path.join(run_dir, "candidate_pool.csv")
    df.to_csv(out_scored, index=False); pool.to_csv(out_pool, index=False)
    out_rec = os.path.join(run_dir, "recording_scores.csv"); rec.round(3).to_csv(out_rec, index=False)

    shares = df.type.value_counts(normalize=True).mul(100).round(1)
    note = [f"# Analysis note, run {os.path.basename(run_dir)}", "",
            f"- {len(rec)} recordings, {len(df)} clips; typical clip health {typical:+.2f} (the median clip).",
            "- Soundscape types (registry model): " + ", ".join(f"{k} {v}%" for k, v in shares.items()) + ".",
            f"- Candidate pool for the blueprint: {len(pool)} clean clips above the typical clip, from {pool.file.nunique()} recordings.",
            "", "## Confound check: time of day", *(conf_lines or ["- Not tested: fewer than 4 recordings have a recording time."]),
            "", "- Health by recording day:", "", md_table(by_day) if len(by_day) else "(no recording days known)", "",
            "## Sites", *site_lines, "", "## Cautions",
            "- " + (fish_note or "Fish-call counts are detector candidates, not verified calls.")]
    out_note = os.path.join(run_dir, "analysis_note.md"); open(out_note, "w", encoding="utf-8").write("\n".join(note) + "\n")
    L.reply("ecologist", "done", outputs=[out_scored, out_pool, out_rec, out_note],
            decisions=[f"typical clip health {typical:+.2f}", f"candidate pool: {len(pool)} clips from {pool.file.nunique()} recordings",
                       conf_decision, "sites: " + (f"{rec[registered].deployment.nunique()} registered" if registered.any() else "treated vs control not computed (no registry)")],
            warnings=warnings)
    return rec, pool, note


if __name__ == "__main__":
    root, run_dir, reg = sys.argv[1:4]
    rec, pool, note = run(root, run_dir, reg)
    print("\n".join(note)); print(json.dumps(Ledger(run_dir).entries()[-1]["decisions"], indent=1))
