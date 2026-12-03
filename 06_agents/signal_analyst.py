"""
Agent 3 · Signal Analyst (detect)

Receives: clean_manifest.csv from Integrity Auditor.
Decides:  per 10-s clip, shrimp-snap count, fish-call candidates and noise flags,
          using the detector version in the registry (02_code/leviathan_pipeline.py).
Passes:   the feature table and event tables to Verifier gate 1, then Ecologist.
"""
import csv, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "02_code"))
from ledger import Ledger, sha256
import leviathan_pipeline as lp


def run(root, run_dir, attempt=1, upstream=None):
    L = Ledger(run_dir)
    man = os.path.join(run_dir, "clean_manifest.csv")
    t = L.ticket("signal_analyst", [man], expects="signal/tables/windows.csv", attempt=attempt, upstream_findings=upstream or [])
    rows = [r for r in csv.DictReader(open(man)) if r["decision"] == "include"]
    # only manifest files, each checked against its checksum before any work
    view = os.path.join(run_dir, "signal", "input")
    os.makedirs(view, exist_ok=True)
    bad = []
    for r in rows:
        src = os.path.join(root, r["path"]); dst = os.path.join(view, os.path.basename(r["path"]))
        if sha256(src) != r["sha256"]:
            bad.append(r["path"]); continue
        if not os.path.exists(dst):
            os.symlink(os.path.realpath(src), dst)
    if bad:
        L.reply("signal_analyst", "failed", warnings=["bad_input: checksum mismatch " + ", ".join(bad)])
        return None
    out = os.path.join(run_dir, "signal")
    df, ev, files = lp.analyze(view, out)
    win = lp.out_path(out, "windows.csv")
    L.reply("signal_analyst", "done",
            outputs=[win, lp.out_path(out, "fish_events.csv"), lp.out_path(out, "tonal_noise.json")],
            decisions=[f"{len(files)} recordings, {len(df)} clips analysed with detectors from leviathan_pipeline.py",
                       f"{int(round(df.snap_rate.sum() * lp.WIN_S)):,} shrimp snaps, {len(ev)} fish-call candidates",
                       f"noise flags: {int(df.flag_tonal.sum())} machine-tone, {int(df.flag_flow.sum())} rumble, {int(df.flag_clip.sum())} distortion; {int(df.clean.sum())} clean clips"])
    return df


if __name__ == "__main__":
    root, run_dir = sys.argv[1:3]
    run(root, run_dir)
    print(json.dumps(Ledger(run_dir).entries()[-1], indent=1))
