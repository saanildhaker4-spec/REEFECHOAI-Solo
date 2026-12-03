"""
Run ledger for the Leviathan multi-agent system.

Every handoff is written here as one JSON line: the Orchestrator's task tickets
and each agent's reply (status, outputs with SHA-256 checksums, decisions with
one-line reasons, warnings). Outputs are never overwritten, so any step can be
re-run and checked against the ledger.
"""
import hashlib, json, os, datetime

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def now():
    return datetime.datetime.now(IST).isoformat(timespec="seconds")


def sha256(path, chunk=1 << 22):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


class Ledger:
    def __init__(self, run_dir):
        self.run_dir = run_dir
        os.makedirs(run_dir, exist_ok=True)
        self.path = os.path.join(run_dir, "ledger.jsonl")

    def _write(self, entry):
        entry = {"at": now(), **entry}
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def event(self, kind, **data):
        return self._write({"type": kind, **data})

    def ticket(self, to, inputs, expects, attempt=1, constraints=None, upstream_findings=None, versions=None):
        return self._write({"type": "ticket", "to": to, "attempt": attempt,
                            "inputs": [self._file(p) for p in inputs], "versions": versions or {},
                            "constraints": constraints or {}, "upstream_findings": upstream_findings or [],
                            "expects": expects})

    def reply(self, agent, status, outputs=(), decisions=(), warnings=()):
        return self._write({"type": "reply", "agent": agent, "status": status,
                            "outputs": [self._file(p) for p in outputs],
                            "decisions": list(decisions), "warnings": list(warnings)})

    def _file(self, p):
        rel = os.path.relpath(p, os.path.dirname(os.path.dirname(os.path.abspath(self.run_dir)))).replace(os.sep, "/")
        return {"path": rel, "sha256": sha256(p)} if os.path.isfile(p) else {"path": rel}

    def entries(self):
        if not os.path.exists(self.path):
            return []
        return [json.loads(l) for l in open(self.path, encoding="utf-8")]

    def last_reply(self, agent):
        return next((e for e in reversed(self.entries()) if e["type"] == "reply" and e["agent"] == agent), None)

    def verify_outputs(self, agent):
        """The Orchestrator calls this at each hand-off: outputs whose checksum changed since the reply."""
        rep = self.last_reply(agent) or {"outputs": []}
        root = os.path.dirname(os.path.dirname(os.path.abspath(self.run_dir)))
        return [f["path"] for f in rep["outputs"]
                if "sha256" in f and (not os.path.isfile(os.path.join(root, f["path"])) or sha256(os.path.join(root, f["path"])) != f["sha256"])]

    def verify_inputs(self, ticket):
        """Receiving agents call this first: any checksum mismatch means bad_input."""
        root = os.path.dirname(os.path.dirname(self.run_dir))
        bad = [f["path"] for f in ticket["inputs"]
               if "sha256" in f and sha256(os.path.join(root, f["path"])) != f["sha256"]]
        return bad
