"""
Agent 1 · Intake (capture)

Receives: a device scan (path, size, SHA-256, recorder header) of every WAV in the
upload area, plus the device registry when one exists.
Decides:  accept / convert / reject each file; checks the neutral ID scheme; links
          each file to its deployment from device metadata, never from its name;
          marks files in 04_test_data as role "test".
Passes:   catalog.csv to Integrity Auditor.
"""
import csv, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger import Ledger, sha256

NAME = re.compile(r"^rec_\d{2}_\d{8}_\d{4}\.wav$")


def run(root, run_dir, scan_path, registry=None):
    L = Ledger(run_dir)
    L.ticket("intake", [scan_path], expects="catalog.csv",
             upstream_findings=["no device registry: deployments cannot be assigned"] if not registry else [])
    rows, decisions, warnings = [], [], []
    for line in open(scan_path):
        s = json.loads(line)
        role = "test" if s["path"].startswith("04_test_data/") else "recording"
        excluded_folder = "/_" in s["path"]
        r = dict(path=s["path"], role=role, bytes=s["bytes"], sha256=s["sha256"],
                 start=s.get("start", ""), duration_s=s.get("duration_s", ""), device=s.get("originator", ""),
                 deployment=(registry or {}).get(s.get("originator", ""), "unregistered"))
        # decision
        if "error" in s:
            r["decision"], r["reason"] = "reject", s["error"]
        elif role == "recording" and s.get("duration_s", 0) < 10:
            r["decision"], r["reason"] = "reject", "shorter than 10 s"
        elif role == "recording" and (s.get("sample_rate") != 32000 or s.get("channels") != 1):
            r["decision"], r["reason"] = "convert", "resample to 32 kHz mono"
        else:
            r["decision"], r["reason"] = "accept", ""
        if role == "recording" and not excluded_folder and not NAME.match(os.path.basename(s["path"])):
            warnings.append(f"{s['path']}: name does not follow rec_NN_YYYYMMDD_HHMM.wav")
        if excluded_folder:
            r["note"] = "found in an _excluded folder; re-audited like any other file"
        # the heavy computing uses a workspace copy: it must be byte-identical
        local = os.path.join(root, s["path"])
        if os.path.exists(local):
            r["workspace_copy"] = "identical" if sha256(local) == s["sha256"] else "MISMATCH"
        rows.append(r)
    mism = [r["path"] for r in rows if r.get("workspace_copy") == "MISMATCH"]
    if mism:
        warnings.append("workspace copies differ from the computer's files: " + ", ".join(mism))
    out = os.path.join(run_dir, "catalog.csv")
    keys = ["path", "role", "decision", "reason", "bytes", "sha256", "start", "duration_s", "device", "deployment", "workspace_copy", "note"]
    with open(out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys); w.writeheader(); w.writerows(rows)
    n = {k: sum(r["decision"] == k for r in rows) for k in ("accept", "convert", "reject")}
    decisions += [f"{n['accept']} accepted, {n['convert']} to convert, {n['reject']} rejected",
                  f"{sum(r['role'] == 'test' for r in rows)} files in 04_test_data marked as role 'test'",
                  "deployment for every file: " + ("from registry" if registry else "unregistered (no device registry)"),
                  "devices seen: " + ", ".join(sorted({r['device'] for r in rows if r['device']}))]
    status = "failed" if mism else "done"
    L.reply("intake", status, outputs=[out], decisions=decisions, warnings=warnings)
    return out, rows


if __name__ == "__main__":
    root, run_dir, scan = sys.argv[1:4]
    out, rows = run(root, run_dir, scan)
    print(json.dumps(Ledger(run_dir).entries()[-1], indent=1))
