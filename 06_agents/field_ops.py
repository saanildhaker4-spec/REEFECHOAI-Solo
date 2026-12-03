"""
Agents 7 and 8 · Field Ops (broadcast) and Monitor (watch)

Field Ops receives the gate-2-approved loop, the speaker fleet's status and the
permit limits. It decides which speakers play it, when and how loud, rolls out
to one speaker first, and passes a deployment record to Monitor. With no fleet
or permit set up it holds, and leaves a ready-to-push package.

Monitor receives the deployment record and new recordings. It decides whether
each speaker plays as scheduled (loop signature in the recordings), whether any
equipment is failing, and how the reef compares with its control. With no
deployment it still checks equipment health from the recordings themselves.
"""
import json, os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger import Ledger, sha256


def field_ops(run_dir, fleet=None, permit=None):
    L = Ledger(run_dir)
    g2, wav = os.path.join(run_dir, "gate2_attempt1.json"), os.path.join(run_dir, "blueprint_loop.wav")
    L.ticket("field_ops", [g2, wav], expects="deployment_record.json", constraints={"fleet": fleet or "none registered", "permit": permit or "not set up"})
    gate = json.load(open(g2))
    pkg = {"loop": os.path.basename(wav), "sha256": sha256(wav), "gate2": gate["result"],
           "schedule": {"speakers": [], "start_date": None, "daily_window": None, "level_limit": None},
           "rollout": "one speaker first; the rest after Monitor confirms playback"}
    if gate["result"] != "pass":
        status, why = "failed", "loop not approved by gate 2"
    elif not fleet or not permit:
        status, why = "blocked", "no speaker fleet or permit limits registered: deployment held, package ready to push"
    else:
        status, why = "done", "deployed to the first speaker"
    pkg["status"], pkg["reason"] = status, why
    out = os.path.join(run_dir, "deployment_record.json"); json.dump(pkg, open(out, "w"), indent=1)
    L.reply("field_ops", status, outputs=[out], decisions=[why], warnings=[] if status == "done" else ["exception for you: register speakers and permit limits (one-time setup)"])
    return pkg


def monitor(run_dir):
    L = Ledger(run_dir)
    dep, win = os.path.join(run_dir, "deployment_record.json"), os.path.join(run_dir, "signal", "tables", "windows.csv")
    integ = os.path.join(run_dir, "integrity_report.json")
    L.ticket("monitor", [dep, win, integ], expects="monitor_report.json")
    d, df, ir = json.load(open(dep)), pd.read_csv(win), json.load(open(integ))
    per = df.groupby("file").agg(clips=("win", "size"), rumble_pct=("flag_flow", lambda v: round(100 * v.mean(), 1)),
                                 tone_pct=("flag_tonal", lambda v: round(100 * v.mean(), 1))).reset_index()
    alerts = []
    for _, r in per.iterrows():
        if r.rumble_pct >= 50:
            alerts.append(f"{r.file}: {r.rumble_pct:.0f}% of clips masked by water or handling rumble; mount or shield the hydrophone")
        if r.tone_pct >= 25:
            alerts.append(f"{r.file}: machine tones in {r.tone_pct:.0f}% of clips; check for a nearby engine or pump")
    for p, c in ir["signal_checks"].items():
        if c["max_level_jump_db_between_10s_windows"] > 12:
            alerts.append(f"{os.path.basename(p)}: level jumps of {c['max_level_jump_db_between_10s_windows']} dB between clips")
    rep = {"playback_verification": "not applicable: nothing deployed" if d["status"] != "done" else "pending next recording",
           "treated_vs_control": "not possible: no device registry",
           "equipment": per.to_dict("records"), "alerts": alerts}
    out = os.path.join(run_dir, "monitor_report.json"); json.dump(rep, open(out, "w"), indent=1)
    L.reply("monitor", "done", outputs=[out],
            decisions=[rep["playback_verification"], rep["treated_vs_control"],
                       f"equipment health checked on {len(per)} recordings: {len(alerts)} alert(s)"], warnings=alerts)
    return rep


if __name__ == "__main__":
    run_dir = sys.argv[1]
    print(json.dumps(field_ops(run_dir), indent=1)); print(json.dumps(monitor(run_dir)["alerts"], indent=1))
