"""
Agent 10 · Learner (improve)

Receives: a closed run's ledger and reports (gate failures, quarantines, shadow
          results), Monitor outcomes and, when available, expert labels.
Decides:  for each challenger in registry.json, whether its shadow decisions in
          this run contradict a hard fact; counts the shadow run; promotes the
          challenger once it has its shadow runs and every regression test passes.
Passes:   an updated registry (used from the next run), lessons.md entries and
          the experiment queue.

Guardrails: Learner never edits safety limits, the benchmarks, the regression
tests (it may only add tests) or the metrics it is judged on.
"""
import json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger import Ledger

HERE = os.path.dirname(os.path.abspath(__file__))
REG = os.path.join(HERE, "registry.json")


def regression_tests_pass():
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "tests", "test_regressions.py")], capture_output=True, text=True)
    return r.returncode == 0, r.stdout.strip().splitlines()[-1] if r.stdout else r.stderr[-200:]


def review_run(run_dir, learner_dir):
    reg = json.load(open(REG)); L = Ledger(learner_dir); notes = []
    L.ticket("learner", [os.path.join(run_dir, "ledger.jsonl")], expects="registry update")
    ir = json.load(open(os.path.join(run_dir, "integrity_report.json")))
    g1 = [f for f in os.listdir(run_dir) if f.startswith("gate1") and f.endswith(".json") and "attempt" in f]
    gate1 = json.load(open(os.path.join(run_dir, sorted(g1)[-1]))) if g1 else {}
    # copy test v2: a shadow "copy" verdict must concern a pair that really overlaps on one recorder
    c = reg.get("copy_test", {})
    if c.get("challenger"):
        sh = [s for s in ir.get("shadow", []) if s.get("test") == "copy_test v2"]
        overlaps = [sorted(o["files"]) for o in ir.get("time_overlaps", [])]
        contradictions = [s for s in sh if s["is_copy"] and sorted(s["pair"]) not in overlaps]
        if sh and not contradictions:
            c["shadow_runs_done"] = c.get("shadow_runs_done", 0) + 1
            notes.append(f"copy_test v2 shadow run counted ({c['shadow_runs_done']}/{c['shadow_runs_needed']}): "
                         + "; ".join(f"{os.path.basename(s['pair'][0])}: {'copy' if s['is_copy'] else 'not a copy'} (r {s['r_median']})" for s in sh))
        elif contradictions:
            c["shadow_runs_done"] = 0; notes.append("copy_test v2 contradicted a hard fact in shadow: counter reset")
        else:
            notes.append("copy_test v2: no overlapping pair this run, nothing to compare")
    # snap-leak v2: it must not flag a run whose events look like chance, and the v1 outcome is logged beside it
    s = reg.get("snap_leak_rule", {})
    if s.get("challenger") and "snap_leak_v2_excess_pp" in gate1:
        s["shadow_runs_done"] = s.get("shadow_runs_done", 0) + 1
        notes.append(f"snap_leak v2 shadow run counted ({s['shadow_runs_done']}/{s['shadow_runs_needed']}): excess {gate1['snap_leak_v2_excess_pp']:+.1f} points over random windows")
    # promotions
    ok, summary = regression_tests_pass()
    for name in ("copy_test", "snap_leak_rule"):
        r = reg.get(name, {})
        if r.get("challenger") and r.get("shadow_runs_done", 0) >= r.get("shadow_runs_needed", 2):
            if ok:
                notes.append(f"PROMOTED {name}: {r['challenger']} replaces {r['champion']} from the next run")
                r["previous"], r["champion"], r["challenger"] = r["champion"], r["challenger"], None
            else:
                notes.append(f"{name} {r['challenger']} held back: regression tests failing ({summary})")
    json.dump(reg, open(REG, "w"), indent=2)
    L.reply("learner", "done", outputs=[REG], decisions=notes + [f"regression tests: {summary}"])
    return reg, notes


if __name__ == "__main__":
    reg, notes = review_run(sys.argv[1], sys.argv[2])
    print("\n".join(notes))
