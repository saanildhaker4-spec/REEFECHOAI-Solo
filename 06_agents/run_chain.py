"""
Orchestrator: runs the whole chain with one command.

    python 06_agents/run_chain.py
        Recordings are read from 01_raw_audio and test files from 04_test_data. Use any
        file names and sub-folders; folders whose names start with _ are set aside.

Options:
    --data DIR --test DIR   other folders, relative to the project folder
    --accept-new-range      continue when gate 1 finds the recordings unlike the published data
    --no-learner            skip the Learner's review at the end

Order of agents. Each hand-off is a ticket and a reply in 07_runs/<run>/ledger.jsonl:
    Intake > Integrity Auditor > Signal Analyst > Verifier gate 1 > Ecologist >
    Blueprint Composer <> Verifier gate 2 > Field Ops > Monitor > Reporter >
    Verifier gate 3 > Learner

Handling errors:
- An agent that raises an error is retried once. A second error stops the run ("failed").
- Each hand-off re-checks the checksums of everything the previous agent wrote.
- If more than 30% of files fail integrity, the circuit breaker stops the run before analysis.
- A gate that needs a person stops the run ("held") and says what to do.
- A gate 2 failure goes back to the Composer once, with a recipe change aimed at that failure.

What a run produces:
- a status: complete / partial / held / failed;
- digest.md;
- a publish copy without raw audio in 07_runs/_publish/<run>, with a delivery manifest for
  checking copies of it (verify_copy.py).

Exit code: 0 if complete or partial, 2 if held, 1 if failed.
"""
import argparse, datetime, glob, json, os, re, shutil, subprocess, sys, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "02_code"))
from ledger import Ledger, sha256, IST
import intake, integrity, signal_analyst, verifier, ecologist, composer, field_ops, reporter, learner, verify_copy

AGENT_FILES = ["ledger.py", "intake.py", "integrity.py", "signal_analyst.py", "verifier.py", "ecologist.py", "composer.py",
               "field_ops.py", "reporter.py", "learner.py", "verify_copy.py", "run_chain.py", "registry.json"]
LESSON_AGENT = {"integrity": ["integrity_auditor"], "verifier": ["signal_analyst"], "ecologist": ["ecologist"],
                "monitor": ["blueprint_composer"], "reporter": [], "all": ["integrity_auditor", "signal_analyst", "ecologist", "blueprint_composer"]}
STEPS = ["intake", "integrity_auditor", "signal_analyst", "verifier:gate1", "ecologist", "blueprint_composer",
         "verifier:gate2", "field_ops", "monitor", "reporter", "verifier:gate3", "learner"]


class Stop(Exception):
    def __init__(self, status, stage, reason, todo=""):
        super().__init__(reason); self.status, self.stage, self.reason, self.todo = status, stage, reason, todo


def say(msg):
    print(msg, flush=True)


def lessons():
    """[(id, agent, rule now)] from lessons.md, so each agent's ticket carries the lessons about it."""
    p = os.path.join(HERE, "lessons.md")
    if not os.path.exists(p):
        return []
    out = []
    for block in open(p, encoding="utf-8").read().split("\n### ")[1:]:
        head = block.splitlines()[0]
        m = re.match(r"(L\d+) · (.+?) · ", head)
        rule = re.search(r"\*\*Rule now:\*\* (.+?)(?:\n|$)", block)
        if m and rule:
            out.append((m.group(1), m.group(2).lower(), rule.group(1).split(". ")[0].rstrip(".") + "."))
    return out


def upstream_for(agent, les, extra=()):
    """The lessons that concern an agent, as one line each for its ticket."""
    return [f"{i}: {rule}" for i, who, rule in les
            if agent in [ag for key, ags in LESSON_AGENT.items() if key in who for ag in ags]] + list(extra)


def fish_note(root):
    """What the last visual spot check found, for the Ecologist's cautions."""
    for p in sorted(glob.glob(os.path.join(root, "07_runs", "*", "gate1.json")), reverse=True):
        name = os.path.basename(os.path.dirname(p))
        if name.startswith("_") or name.endswith("_publish"):
            continue
        d = json.load(open(p)).get("spot_check_detail") or {}
        if d.get("reviewed"):
            return (f"Fish-call counts are detector candidates: the last visual spot check ({os.path.basename(os.path.dirname(p))}) "
                    f"found {d['likely_false']} of {d['reviewed']} likely false and {d['unclear']} unclear.")
    return None


def earlier_review(root, run_dir):
    """A visual review of the very same spot-check events (same file checksum) in an earlier run."""
    mine = os.path.join(run_dir, "gate1_spot_check_events.csv")
    if not os.path.exists(mine):
        return None
    h = sha256(mine)
    for p in sorted(glob.glob(os.path.join(root, "07_runs", "*", "gate1.json")), reverse=True):
        d = os.path.dirname(p); name = os.path.basename(d)
        if os.path.abspath(d) == os.path.abspath(run_dir) or name.startswith("_") or name.endswith("_publish"):
            continue
        det, ev = json.load(open(p)).get("spot_check_detail") or {}, os.path.join(d, "gate1_spot_check_events.csv")
        if det.get("reviewed") and os.path.exists(ev) and sha256(ev) == h:
            return name, det
    return None


def call(L, name, fn):
    """fn(attempt) -> result. An error is logged and retried once; a second error stops the run."""
    for attempt in (1, 2):
        try:
            return fn(attempt)
        except Stop:
            raise
        except Exception as e:
            L.event("agent_error", agent=name, attempt=attempt, error=f"{type(e).__name__}: {e}"[:600],
                    trace=[reporter.redact(x) for x in traceback.format_exc().strip().splitlines()[-4:]])
            say(f"   {name}: {type(e).__name__}: {e}" + ("; retrying" if attempt == 1 else ""))
            if attempt == 2:
                raise Stop("failed", name, f"{name} failed twice: {type(e).__name__}: {e}")


def handoff(L, agent):
    bad = L.verify_outputs(agent)
    if bad:
        raise Stop("failed", agent, "outputs changed after the agent wrote them: " + ", ".join(bad))


def recipe_fix(failures):
    """One targeted recipe change per kind of gate 2 failure; None when no change can help."""
    fix = {}
    for f in failures:
        if "does not beat the typical clip" in f:
            fix.update(min_type={}, version="v1-retry: no Fish-active minimum")
        elif "seam" in f:
            fix.update(crossfade_s=2.0)
        elif "clipping" in f:
            fix.update(peak=0.8)
        else:
            return None
    return fix or None


def versions():
    v = {f: sha256(os.path.join(HERE, f))[:12] for f in AGENT_FILES if os.path.exists(os.path.join(HERE, f))}
    v["02_code/leviathan_pipeline.py"] = sha256(os.path.join(ROOT, "02_code", "leviathan_pipeline.py"))[:12]
    try:
        v["git"] = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip() or None
    except Exception:
        v["git"] = None
    return v


def new_run_dir(root):
    base = datetime.datetime.now(IST).strftime("%Y-%m-%d_%H%M")
    run_id, k = base, 2
    while os.path.exists(os.path.join(root, "07_runs", run_id)):
        run_id, k = f"{base}-{k}", k + 1
    return run_id, os.path.join(root, "07_runs", run_id)


def stopped_digest(run_dir, stop, done):
    lines = [f"# Run digest: {os.path.basename(run_dir)}", "", f"**Status: {stop.status}** at {stop.stage}.", "",
             f"- Reason: {stop.reason}", *([f"- What to do: {stop.todo}"] if stop.todo else []), "",
             "## Finished before it stopped", "", *[f"- {a}" for a in done], "",
             "Every step, decision and file checksum is in ledger.jsonl."]
    open(os.path.join(run_dir, "digest.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run the Leviathan multi-agent chain on the project's recordings.")
    ap.add_argument("--root", default=ROOT, help=argparse.SUPPRESS)
    ap.add_argument("--data", default="01_raw_audio"); ap.add_argument("--test", default="04_test_data")
    ap.add_argument("--accept-new-range", action="store_true"); ap.add_argument("--no-learner", action="store_true")
    ap.add_argument("--trigger", default="run_chain.py", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    data, test = a.data.strip("/\\").replace("\\", "/"), a.test.strip("/\\").replace("\\", "/")
    intake.REGISTRY_CSV, intake.TEST_DIR = f"{data}/recordings_registry.csv", test
    hist_dir = os.path.join(root, "03_results", "tables")
    run_id, run_dir = new_run_dir(root)
    L = Ledger(run_dir)
    reg = json.load(open(os.path.join(HERE, "registry.json")))
    les = lessons()
    L.event("run_opened", run_id=run_id, by="orchestrator", trigger=a.trigger, data=data, test=test,
            options={"accept_new_range": a.accept_new_range, "learner": not a.no_learner}, versions=versions(),
            rules_in_force={k: v.get("champion") for k, v in reg.items() if isinstance(v, dict) and "champion" in v},
            lessons_in_force=[i for i, _, _ in les])
    say(f"Run {run_id}: 07_runs/{run_id}")
    status, waiting, done, stop = "partial", [], [], None
    ups = lambda agent, *extra: upstream_for(agent, les, extra)
    try:
        say("[1/10] Intake: scanning the recordings")
        sp = os.path.join(run_dir, "intake_scan.jsonl")
        _, rows = call(L, "intake", lambda n: (intake.scan(root, [data, test], sp), intake.run(root, run_dir, sp))[1])
        handoff(L, "intake"); done.append("intake: " + L.last_reply("intake")["decisions"][0])
        if not [r for r in rows if r["role"] == "recording" and r["decision"] != "reject" and not integrity.set_aside(r["path"])]:
            raise Stop("held", "intake", f"no usable recordings in {data}", f"add WAV recordings (10 s to 1 hour each) to {data}")

        say("[2/10] Integrity Auditor: duplicates, copies, overlaps, dropouts, clipping")
        manifest, _ = call(L, "integrity_auditor", lambda n: integrity.run(root, run_dir, n, ups("integrity_auditor")))
        if L.last_reply("integrity_auditor")["status"] == "failed":
            raise Stop("held", "integrity_auditor", "circuit breaker: over 30% of files failed the integrity checks",
                       "read integrity_report.json; if several recorders of the same model recorded at the same time, "
                       f"give each file its recorder_id in {intake.REGISTRY_CSV}")
        handoff(L, "integrity_auditor"); done.append("integrity: " + L.last_reply("integrity_auditor")["decisions"][0])
        if not any(m["decision"] == "include" for m in manifest):
            raise Stop("held", "integrity_auditor", "no recording passed the integrity checks", "read integrity_report.json")

        say("[3/10] Signal Analyst: snaps, fish calls, noise, per 10-s clip")
        df = call(L, "signal_analyst", lambda n: signal_analyst.run(root, run_dir, n, ups("signal_analyst")))
        if df is None:
            raise Stop("failed", "signal_analyst", "recordings changed during the run (checksum mismatch)", "run again when no program is writing to the files")
        handoff(L, "signal_analyst"); done.append("signal: " + L.last_reply("signal_analyst")["decisions"][0])

        say("[4/10] Verifier gate 1: detector checks")
        res, out1, mont = call(L, "verifier:gate1", lambda n: verifier.gate1(root, run_dir, os.path.join(hist_dir, "windows.csv"), n))
        hard = [f for f in res["failures"] if f not in res.get("range_failures", [])]
        if hard or (res.get("range_failures") and not a.accept_new_range):
            verifier.record(run_dir, 1, "fail", [out1], [f"gate 1 FAIL: {len(res['failures'])} failure(s)"], res["failures"])
            raise Stop("held", "verifier:gate1", "; ".join(res["failures"]),
                       "detector problem: a person checks the Signal Analyst's output" if hard else
                       "these recordings differ from the published data; check a few clips, then run again with --accept-new-range")
        g1 = {"gate": 1, "result": "pass", "checks": res, "spot_check": "gate1_spot_check.png" if mont else None,
              "visual_review": "pending: a person looks at gate1_spot_check.png and notes how many events look false" if mont else "nothing to review"}
        prior = earlier_review(root, run_dir) if mont else None
        if prior:                                             # the same events were already reviewed: reuse, and apply the gate's rule
            name, det = prior
            g1["spot_check_detail"] = dict(det, reviewed_in=name)
            g1["visual_review"] = (f"done in {name} (the same {det['reviewed']} events): {det['plausible_fish']} plausible, "
                                   f"{det['unclear']} unclear, {det['likely_false']} likely false")
            if det["likely_false"] > 0.25 * det["reviewed"]:
                raise Stop("held", "verifier:gate1", f"spot check: {det['likely_false']} of {det['reviewed']} events look false (limit 25%)",
                           "the fish detector needs work before fish counts are used (experiment E1)")
        g1p = os.path.join(run_dir, "gate1.json"); json.dump(g1, open(g1p, "w"), indent=1)
        verifier.record(run_dir, 1, "pass", [g1p, out1] + ([mont] if mont else []),
                        ["gate 1 PASS on the automatic checks", *res["notes"][:3]] + ([f"visual spot check {g1['visual_review']}"] if prior else []),
                        ["visual spot check pending (20 random fish-call candidates in gate1_spot_check.png)"] if mont and not prior else [])
        if mont and not prior:
            waiting.append(f"Gate 1 visual check: look at 07_runs/{run_id}/gate1_spot_check.png and note how many of the {res.get('spot_check_events', 20)} fish-call candidates look false")
        done.append("gate 1: pass" + (" (range check overridden by --accept-new-range)" if res.get("range_failures") else ""))

        say("[5/10] Ecologist: health, soundscape types, time-of-day check")
        call(L, "ecologist", lambda n: ecologist.run(root, run_dir, os.path.join(hist_dir, "soundscape_model.json"), ups("ecologist"), fish_note(root)))
        handoff(L, "ecologist"); done.append("ecologist: " + L.last_reply("ecologist")["decisions"][0])

        sp_path = os.path.join(HERE, "field_setup.json")
        setup = json.load(open(sp_path)) if os.path.exists(sp_path) else {}
        recipe = None
        for attempt in (1, 2):
            say(f"[6/10] Blueprint Composer: building the loop (attempt {attempt})")
            wav, _ = call(L, "blueprint_composer", lambda n: composer.run(root, run_dir, attempt, recipe, ups("blueprint_composer")))
            if wav is None:
                raise Stop("held", "blueprint_composer", "; ".join(L.last_reply("blueprint_composer")["warnings"]), "add recordings with more clean, lively clips")
            handoff(L, "blueprint_composer")
            say(f"[7/10] Verifier gate 2: checking the loop (attempt {attempt})")
            g2 = call(L, "verifier:gate2", lambda n: verifier.gate2(root, run_dir, setup, attempt))
            if g2["result"] == "pass":
                break
            recipe = recipe_fix(g2["failures"]) if attempt == 1 else None
            if recipe is None:
                raise Stop("held", "verifier:gate2", "; ".join(g2["failures"]), "the loop failed its checks; a person reviews the recipe and the candidate clips")
            L.event("sent_back", by="orchestrator", to="blueprint_composer", reasons=g2["failures"], recipe_change=recipe)
        done.append(f"blueprint: gate 2 pass, loop health {g2['checks']['health']['loop_median']:+.2f}")

        say("[8/10] Field Ops and Monitor")
        pkg = call(L, "field_ops", lambda n: field_ops.field_ops(run_dir, setup.get("speaker_fleet"), setup.get("permit_limits"),
                                                                  os.path.join(run_dir, f"gate2_attempt{attempt}.json")))
        if pkg["status"] == "blocked":
            waiting.append("Speakers and permit limits: copy 06_agents/field_setup.example.json to field_setup.json and fill it in; the loop is packaged and ready")
        elif pkg["status"] == "ready":
            waiting.append(f"Copy blueprint_loop.wav to speaker {pkg['schedule']['speakers'][0]} and confirm playback (this script cannot reach speakers)")
        call(L, "monitor", lambda n: field_ops.monitor(run_dir))
        man = [m for m in manifest if m["decision"] == "include"]
        unreg = sorted((m["id"] for m in man if m["deployment"] == "unregistered"), key=lambda i: (len(i), i))
        if unreg:
            waiting.append(f"Recorder and site details missing for {len(unreg)} of {len(man)} recordings"
                           f" ({', '.join(unreg[:6])}{', ...' if len(unreg) > 6 else ''}): fill in recorder_id, site and reef_condition in "
                           f"{intake.REGISTRY_CSV}; it lets the system compare reefs and tell recorders apart")
        status = "complete" if pkg["status"] == "done" and not waiting else "partial"

        say("[9/10] Reporter and Verifier gate 3")
        pub, _ = call(L, "reporter", lambda n: reporter.run(root, run_dir, hist_dir, status, waiting))
        g3 = call(L, "verifier:gate3", lambda n: reporter.gate3(run_dir, pub))
        if g3["result"] != "pass":
            raise Stop("held", "verifier:gate3", "; ".join(g3["failures"]), "nothing was published; a person checks the publish copy")

        if not a.no_learner:
            say("[10/10] Learner")
            _, notes = call(L, "learner", lambda n: learner.review_run(run_dir, run_dir))
            done.append("learner: " + ("; ".join(notes) if notes else "nothing to count"))
    except Stop as s:
        stop, status = s, s.status
        stopped_digest(run_dir, s, done)
    except Exception as e:                                     # a fault in the orchestrator itself
        L.event("agent_error", agent="orchestrator", error=f"{type(e).__name__}: {e}"[:600],
                trace=[reporter.redact(x) for x in traceback.format_exc().strip().splitlines()[-4:]])
        stop, status = Stop("failed", "orchestrator", f"{type(e).__name__}: {e}"), "failed"
        stopped_digest(run_dir, stop, done)
    finally:
        L.event("run_closed", by="orchestrator", status=status, stopped_at=stop.stage if stop else None,
                reason=stop.reason if stop else None, todo=stop.todo if stop else None, waiting_on_people=waiting,
                steps_done=[x["agent"] for x in L.entries() if x["type"] == "reply"])
        pub = os.path.join(root, "07_runs", "_publish", run_id)
        if os.path.isdir(pub):                                  # the ledger goes last, after the run closes
            shutil.copy2(L.path, os.path.join(pub, "ledger.jsonl"))
            m = verify_copy.manifest(pub, ["."])
            json.dump(m, open(os.path.join(pub, "delivery_manifest.json"), "w"), indent=1)
    say("")
    say(open(os.path.join(run_dir, "digest.md"), encoding="utf-8").read().split("## What each agent decided")[0].strip())
    if waiting and stop is None:
        say("\nWaiting on people:\n" + "\n".join(f"- {w}" for w in waiting))
    if stop:
        say(f"\nStopped ({stop.status}) at {stop.stage}: {stop.reason}" + (f"\nWhat to do: {stop.todo}" if stop.todo else ""))
    say(f"\nEverything is in 07_runs/{run_id} (ledger.jsonl has every step).")
    return {"complete": 0, "partial": 0, "held": 2}.get(status, 1)


if __name__ == "__main__":
    sys.exit(main())
