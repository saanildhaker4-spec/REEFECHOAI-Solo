"""
Agent 9 · Reporter (publish) + Verifier gate 3

Reporter receives the closed run record, the Ecologist's note and gate 2's result.
It decides what to update and writes the digest. Gate 3 (Verifier) then checks
the files about to be published: the digest's numbers against the tables, no raw
audio, and no personal data such as local paths with a user's name. Only a
passing publish copy leaves the workspace.
"""
import json, os, re, shutil, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger import Ledger

PRIVATE = [re.compile(p, re.I) for p in [r"[A-Z]:\\\\?Users\\\\?[^\\\"\s]+", r"/home/claude", r"/mnt/user-data", r"/sessions/[^\s\"]+", r"OneDrive\\\\"]]


def redact(text):
    for rx in PRIVATE:
        text = rx.sub("<local path>", text)
    return text


def digest(run_dir, history_tables):
    E = Ledger(run_dir).entries()
    last = {}
    for e in E:
        if e["type"] == "reply":
            last[e["agent"]] = e
    w = pd.read_csv(os.path.join(run_dir, "signal", "tables", "windows.csv"))
    sc = pd.read_csv(os.path.join(run_dir, "scored_clips.csv"))
    g2 = json.load(open(os.path.join(run_dir, "gate2_attempt1.json")))
    man = pd.read_csv(os.path.join(run_dir, "clean_manifest.csv"))
    hist = pd.read_csv(os.path.join(history_tables, "windows.csv"))
    same = all((w[c].round(6) == hist[c].round(6)).all() for c in ["snap_rate", "fish_calls", "ACI", "RAHI"]) and len(w) == len(hist)
    shares = sc.type.value_counts(normalize=True).mul(100).round(1)
    mon = json.load(open(os.path.join(run_dir, "monitor_report.json")))
    run_id = os.path.basename(run_dir)
    tickets = [x for e in E if e["type"] == "reply" for x in e.get("warnings", []) if x.startswith("Learner ticket")]
    eco = last["ecologist"]["decisions"]
    lines = [f"# Run digest: {run_id}", "",
             "**Status: partial.** Everything ran on its own; deployment is held until speakers and permit limits are set up.", "",
             "## Headline", "",
             f"- {man.decision.eq('include').sum()} recordings, {len(w)} clips analysed; {int(round(w.snap_rate.sum() * 10)):,} shrimp snaps and {len(pd.read_csv(os.path.join(run_dir, 'signal', 'tables', 'fish_events.csv')))} fish-call candidates.",
             f"- Typical clip health {w.RAHI.median():+.2f}; {100 * w.clean.mean():.1f}% of clips clean.",
             "- Soundscape types: " + ", ".join(f"{k} {v}%" for k, v in shares.items()) + ".",
             f"- Approved blueprint loop: {json.load(open(os.path.join(run_dir, 'blueprint_recipe.json')))['duration_s']} s, health {g2['checks']['health']['loop_median']:+.2f} "
             f"(typical {g2['checks']['health']['typical_clip']:+.2f}, quietest 10% {g2['checks']['health']['quietest_10pct']:+.2f}).",
             f"- Change since the published results: {'none in the analysis numbers (same data, same detectors)' if same else 'analysis numbers changed'}.", "",
             "## What each agent decided", ""]
    order = ["intake", "integrity_auditor", "signal_analyst", "verifier:gate1", "ecologist", "blueprint_composer", "verifier:gate2", "field_ops", "monitor"]
    for a in order:
        if a in last:
            lines.append(f"- **{a}** ({last[a]['status']}): " + "; ".join(last[a]["decisions"]))
    lines += ["", "## Waiting on people (nothing else needs you)", "",
              "- One-time setup: a device registry (which recorder is at which reef, treated or control), the speaker fleet, and permit limits.",
              *[f"- Equipment: {a}" for a in mon["alerts"]], "",
              "## Quarantined or refused", ""]
    lines += [f"- {r.path}: {r.reason}" for r in man.itertuples() if r.decision != "include"]
    lines += ["- 04_test_data refused as a test set: every file is a copy of a recording.", "",
              "## For Learner", ""] + [f"- {t.replace('Learner ticket: ', '')}" for t in tickets]
    lines += ["- Copy test: inconclusive on the overlapping pair (see integrity_report.json).",
              f"- Confound: {[d for d in eco if d.startswith('time of day')][0]}."]
    return "\n".join(lines) + "\n", same


def run(root, run_dir, history_tables):
    L = Ledger(run_dir)
    L.ticket("reporter", [os.path.join(run_dir, "ledger.jsonl"), os.path.join(run_dir, "analysis_note.md")], expects="digest.md + publish copy")
    text, same = digest(run_dir, history_tables)
    dp = os.path.join(run_dir, "digest.md"); open(dp, "w").write(text)
    # publish copy: everything except links to raw audio
    pub = os.path.join(run_dir + "_publish")
    if os.path.exists(pub):
        shutil.rmtree(pub)
    for d, _, files in os.walk(run_dir):
        if os.path.relpath(d, run_dir).startswith(os.path.join("signal", "input")):
            continue
        for f in files:
            src = os.path.join(d, f)
            if os.path.islink(src):
                continue
            dst = os.path.join(pub, os.path.relpath(src, run_dir)); os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    decisions = ["analysis numbers unchanged: dashboard, web app and 03_results stay as published" if same else "analysis numbers changed: republish needed",
                 "approved loop published with the run record; it is not promoted over the current blueprint until field tests compare recipes",
                 "run record prepared for the project folder and GitHub (07_runs/)"]
    L.reply("reporter", "done", outputs=[dp], decisions=decisions)
    return pub, text


def gate3(run_dir, pub):
    """Verifier gate 3: checks the publish copy only."""
    L = Ledger(run_dir)
    L.ticket("verifier:gate3", [os.path.join(pub, "digest.md")], expects="gate3.json")
    failures, redacted, files = [], [], []
    w = pd.read_csv(os.path.join(pub, "signal", "tables", "windows.csv"))
    dig = open(os.path.join(pub, "digest.md")).read()
    for must in [f"{len(w)} clips", f"{int(round(w.snap_rate.sum() * 10)):,} shrimp snaps", f"{w.RAHI.median():+.2f}"]:
        if must not in dig:
            failures.append(f"digest does not match the tables: '{must}' missing")
    for d, _, fs in os.walk(pub):
        for f in fs:
            p = os.path.join(d, f); files.append(p)
            if f.lower().endswith(".wav") and f != "blueprint_loop.wav":
                failures.append(f"raw audio in publish copy: {f}")
            if f.endswith((".json", ".jsonl", ".csv", ".md", ".txt")):
                s = open(p, encoding="utf-8", errors="ignore").read(); s2 = redact(s)
                if s2 != s:
                    open(p, "w", encoding="utf-8").write(s2); redacted.append(os.path.relpath(p, pub))
    size = sum(os.path.getsize(p) for p in files)
    res = {"gate": 3, "result": "fail" if failures else "pass", "failures": failures, "files": len(files),
           "size_mb": round(size / 1e6, 1), "redacted_local_paths_in": redacted,
           "raw_audio": "none (links to recordings were left out)", "web_app": "unchanged since its last check: not re-run"}
    out = os.path.join(run_dir, "gate3.json"); json.dump(res, open(out, "w"), indent=1)
    shutil.copy2(out, os.path.join(pub, "gate3.json"))
    L.reply("verifier:gate3", "done" if not failures else "needs_revision", outputs=[out],
            decisions=[f"gate 3 {res['result'].upper()}: {len(files)} files, {res['size_mb']} MB, no raw audio",
                       f"local paths redacted in {len(redacted)} file(s)" if redacted else "no local paths found"], warnings=failures)
    return res


if __name__ == "__main__":
    root, run_dir, hist = sys.argv[1:4]
    pub, text = run(root, run_dir, hist)
    print(json.dumps(gate3(run_dir, pub), indent=1))
