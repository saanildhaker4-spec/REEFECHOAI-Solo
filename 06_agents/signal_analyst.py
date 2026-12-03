"""
Agent 3 · Signal Analyst (detect)

Receives: clean_manifest.csv from Integrity Auditor.
Decides:  per 10-s clip, shrimp-snap count, fish-call candidates and noise flags,
          using the detector version in the registry (02_code/leviathan_pipeline.py).
Passes:   the feature table and event tables to Verifier gate 1, then Ecologist.
          signal/tables/files.csv maps each recording ID to the audio that was analysed.
"""
import csv, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "02_code"))
from ledger import Ledger, sha256
import leviathan_pipeline as lp


def audio_paths(root, run_dir):
    """{recording ID: audio file that was analysed}, from this run's files.csv."""
    rows = csv.DictReader(open(os.path.join(run_dir, "signal", "tables", "files.csv"), encoding="utf-8"))
    return {r["file"]: os.path.join(root, r["path"]) for r in rows}


def run(root, run_dir, attempt=1, upstream=None):
    L = Ledger(run_dir)
    man = os.path.join(run_dir, "clean_manifest.csv")
    L.ticket("signal_analyst", [man], expects="signal/tables/windows.csv", attempt=attempt, upstream_findings=upstream or [])
    rows = [r for r in csv.DictReader(open(man, encoding="utf-8")) if r["decision"] == "include"]
    # only manifest files, each checked against its checksum before any work
    recs, bad = {}, []
    for r in rows:
        src = os.path.join(root, r["analysis_path"])
        if not os.path.isfile(src) or sha256(src) != r["analysis_sha256"]:
            bad.append(r["analysis_path"]); continue
        recs[r["id"]] = src
    if bad:
        L.reply("signal_analyst", "failed", warnings=["bad_input: checksum mismatch " + ", ".join(bad)])
        return None
    out = os.path.join(run_dir, "signal")
    df, ev, files = lp.analyze(root, out, recordings=recs)
    win = lp.out_path(out, "windows.csv")
    L.reply("signal_analyst", "done",
            outputs=[win, lp.out_path(out, "fish_events.csv"), lp.out_path(out, "tonal_noise.json"), lp.out_path(out, "files.csv")],
            decisions=[f"{len(files)} recordings, {len(df)} clips analysed with detectors from leviathan_pipeline.py",
                       f"{int(round(df.snap_rate.sum() * lp.WIN_S)):,} shrimp snaps, {len(ev)} fish-call candidates",
                       f"noise flags: {int(df.flag_tonal.sum())} machine-tone, {int(df.flag_flow.sum())} rumble, {int(df.flag_clip.sum())} distortion; {int(df.clean.sum())} clean clips"])
    return df


if __name__ == "__main__":
    root, run_dir = sys.argv[1:3]
    run(root, run_dir)
    print(json.dumps(Ledger(run_dir).entries()[-1], indent=1))
