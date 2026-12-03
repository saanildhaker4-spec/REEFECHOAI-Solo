"""
Agent 1 · Intake (capture)

Receives: a scan of every WAV under the data folder and the test folder (path, size,
          SHA-256, format, and the recorder name and start time from the file's own
          BWF header), plus recordings_registry.csv, which people can fill in.
Decides:  accept / convert / reject each file; gives each recording a stable ID
          (rec_NN, in recording order; kept from run to run through the registry);
          links each file to its recorder and site from the registry or the file's
          own header, never from its name; marks files in 04_test_data as role "test".
Passes:   catalog.csv to Integrity Auditor. Files to convert are converted here into
          the run folder (32 kHz mono 32-bit float); originals are never changed.
"""
import csv, json, math, os, re, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger import Ledger, sha256

NAME = re.compile(r"^rec_(\d{2,})_\d{8}_\d{4}\.wav$", re.I)
SR = 32000
MIN_S, MAX_S = 10, 3600
REGISTRY_CSV = "01_raw_audio/recordings_registry.csv"     # the Orchestrator points these at --data and --test
TEST_DIR = "04_test_data"
AUTO = ["id", "file", "sha256", "recorded", "duration_s", "recorder_model"]
PEOPLE = ["recorder_id", "site", "reef_condition", "depth_m", "notes"]
CATALOG = ["id", "path", "role", "decision", "reason", "bytes", "sha256", "start", "duration_s", "sample_rate", "channels",
           "format", "bits", "device", "deployment", "condition", "analysis_path", "analysis_sha256", "note"]


def wav_info(path):
    """Header facts read with the standard library: format, channels, sample rate, bits,
    duration, and the BWF 'bext' recorder name and start time when the file has them."""
    size, info, data_bytes = os.path.getsize(path), {}, None
    with open(path, "rb") as fh:
        head = fh.read(12)
        if head[:4] == b"RF64":
            return {"error": "RF64 file (over 4 GB): split it into files of an hour or less"}
        if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            return {"error": "not a WAV file"}
        pos = 12
        while pos + 8 <= size:
            fh.seek(pos); hdr = fh.read(8)
            cid, n = hdr[:4], struct.unpack("<I", hdr[4:8])[0]
            if cid == b"fmt ":
                f = fh.read(min(n, 40))
                tag, ch, sr, _, _, bits = struct.unpack("<HHIIHH", f[:16])
                if tag == 0xFFFE and len(f) >= 26:                      # WAVE_FORMAT_EXTENSIBLE
                    tag = struct.unpack("<H", f[24:26])[0]
                info.update(format={1: "pcm", 3: "float"}.get(tag, f"tag {tag}"), channels=ch, sample_rate=sr, bits=bits)
            elif cid == b"data":
                data_bytes = min(n, size - pos - 8)
            elif cid == b"bext":
                b = fh.read(min(n, 602))
                orig = b[256:288].split(b"\0")[0].decode("latin1").strip()
                date, tm = b[320:330].decode("latin1"), b[330:338].decode("latin1")
                if orig:
                    info["originator"] = orig
                if re.match(r"^\d{4}[-:/]\d{2}[-:/]\d{2}$", date) and re.match(r"^\d{2}[:.-]\d{2}[:.-]\d{2}$", tm):
                    info["start"] = re.sub(r"[:/]", "-", date) + " " + re.sub(r"[.-]", ":", tm)
            pos += 8 + n + (n & 1)
    if "sample_rate" not in info or data_bytes is None:
        return {"error": "WAV file without a format or data chunk"}
    frame = info["channels"] * info["bits"] // 8
    info["duration_s"] = round(data_bytes / frame / info["sample_rate"], 2) if frame and info["sample_rate"] else 0
    return info


def scan(root, folders, out_path):
    """One JSON line per WAV under each folder (relative to root)."""
    rows = []
    for folder in folders:
        base = os.path.join(root, folder)
        for d, dirs, files in os.walk(base):
            dirs[:] = sorted(x for x in dirs if not x.startswith("."))
            for f in sorted(files):
                if f.lower().endswith(".wav"):
                    p = os.path.join(d, f)
                    rows.append({"path": os.path.relpath(p, root).replace(os.sep, "/"), "bytes": os.path.getsize(p),
                                 "sha256": sha256(p), **wav_info(p)})
    with open(out_path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    return rows


def load_registry(root):
    p = os.path.join(root, REGISTRY_CSV)
    return list(csv.DictReader(open(p, encoding="utf-8-sig"))) if os.path.exists(p) else []


def save_registry(root, rows):
    """Writes the registry; columns people fill in are kept as they are. Returns a warning or None."""
    p = os.path.join(root, REGISTRY_CSV); tmp = p + ".tmp"
    try:
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=AUTO + PEOPLE, extrasaction="ignore"); w.writeheader()
            w.writerows(sorted(rows, key=lambda r: (r["id"][0] != "r", len(r["id"]), r["id"])))
        os.replace(tmp, p)
    except OSError as e:
        return f"could not update {REGISTRY_CSV} ({e.__class__.__name__}: is it open in another program?); IDs for new files were not saved"


def assign_ids(recs, reg):
    """Stable IDs: a file keeps the ID the registry gave its content (SHA-256), even if it is
    renamed or moved. New files take their rec_NN from a name in the rec_NN_YYYYMMDD_HHMM scheme
    when that number is free, otherwise the next free number in recording order. Files in
    folders starting with '_' (set aside by a person) get x-numbers so they never use a rec number.
    A byte-identical second copy gets the first copy's ID plus -dupN and is not registered."""
    by_sha = {r["sha256"]: r for r in reg}
    taken = {r["id"] for r in reg}
    num = lambda prefix: max([int(i[len(prefix):]) for i in taken if re.fullmatch(prefix + r"\d+", i)] + [0])
    first, dups, new = {}, [], []
    for s in sorted(recs, key=lambda s: (s.get("start") or "9999", s["path"])):
        (dups.append(s) if s["sha256"] in first else first.__setitem__(s["sha256"], s))
    for s in first.values():
        if s["sha256"] in by_sha:
            s["id"] = by_sha[s["sha256"]]["id"]
        else:
            new.append(s)
    for s in new:
        aside = "/_" in "/" + os.path.dirname(s["path"])
        m = NAME.match(os.path.basename(s["path"]))
        if not aside and m and f"rec_{int(m.group(1)):02d}" not in taken:
            s["id"] = f"rec_{int(m.group(1)):02d}"
        elif aside:
            s["id"] = f"x{num('x') + 1:02d}"
        else:
            s["id"] = f"rec_{num('rec_') + 1:02d}"
        taken.add(s["id"])
    k = {}
    for s in dups:
        k[s["sha256"]] = k.get(s["sha256"], 0) + 1
        s["id"] = f"{first[s['sha256']]['id']}-dup{k[s['sha256']]}"
    return new


def to_float(x):
    import numpy as np
    if x.dtype.kind == "f":
        return x.astype(np.float32)
    scale = {1: 128.0, 2: 32768.0, 4: 2147483648.0}[x.dtype.itemsize]
    return ((x.astype(np.float32) - (128 if x.dtype.kind == "u" else 0)) / scale).astype(np.float32)


def convert(root, run_dir, rows):
    """Executes the 'convert' decisions: 32 kHz, mono (channel mean), 32-bit float, into
    <run>/converted/<id>.wav. Integer PCM is scaled to +/-1 so levels and clipping read right."""
    import numpy as np
    from scipy.io import wavfile
    from scipy import signal as sg
    out, done = os.path.join(run_dir, "converted"), []
    for r in rows:
        if r["decision"] != "convert":
            continue
        os.makedirs(out, exist_ok=True)
        sr, x = wavfile.read(os.path.join(root, r["path"]))
        x = to_float(x)
        x = x.mean(1) if x.ndim > 1 else x
        if sr != SR:
            g = math.gcd(SR, sr); x = sg.resample_poly(x, SR // g, sr // g).astype(np.float32)
        dst = os.path.join(out, r["id"] + ".wav"); wavfile.write(dst, SR, x)
        r["analysis_path"] = os.path.relpath(dst, root).replace(os.sep, "/"); r["analysis_sha256"] = sha256(dst)
        done.append(f"{r['id']} ({r['path']}): {r['reason']}")
    return done


def run(root, run_dir, scan_path, registry=None, convert_files=True):
    L = Ledger(run_dir)
    reg = list(registry if registry is not None else load_registry(root))
    has_people = any(r.get(k) for r in reg for k in PEOPLE)
    L.ticket("intake", [scan_path] + ([os.path.join(root, REGISTRY_CSV)] if reg else []), expects="catalog.csv",
             upstream_findings=[] if has_people else ["no device registry filled in yet: recorders and sites unknown"])
    scan_rows = [json.loads(l) for l in open(scan_path, encoding="utf-8")]
    is_test = lambda s: s["path"].startswith(TEST_DIR.rstrip("/") + "/")
    keeps = lambda s: MIN_S <= float(s.get("duration_s") or 0) <= MAX_S + 1 and int(s.get("sample_rate") or 0) >= SR
    recs = [s for s in scan_rows if not is_test(s) and "error" not in s and keeps(s)]     # rejected files get no ID
    new = assign_ids(recs, reg)
    by_sha = {r["sha256"]: r for r in reg}
    rows, decisions, warnings = [], [], []
    for s in scan_rows:
        role = "test" if is_test(s) else "recording"
        g = by_sha.get(s["sha256"], {})
        start = s.get("start") or g.get("recorded", "")
        r = dict(id=s.get("id", ""), path=s["path"], role=role, bytes=s["bytes"], sha256=s["sha256"], start=start,
                 duration_s=s.get("duration_s", ""), sample_rate=s.get("sample_rate", ""), channels=s.get("channels", ""),
                 format=s.get("format", ""), bits=s.get("bits", ""),
                 device=g.get("recorder_id") or s.get("originator") or g.get("recorder_model", ""),
                 deployment=g.get("site") or "unregistered", condition=g.get("reef_condition", ""),
                 analysis_path=s["path"], analysis_sha256=s["sha256"], note="")
        dur, sr = float(s.get("duration_s") or 0), int(s.get("sample_rate") or 0)
        if "error" in s:
            r["decision"], r["reason"] = "reject", s["error"]
        elif role == "recording" and dur < MIN_S:
            r["decision"], r["reason"] = "reject", f"shorter than {MIN_S} s"
        elif role == "recording" and dur > MAX_S + 1:
            r["decision"], r["reason"] = "reject", "longer than 1 hour: split it into parts of an hour or less and add them again"
        elif role == "recording" and sr < SR:
            r["decision"], r["reason"] = "reject", f"sample rate {sr} Hz is below 32 kHz: the upper bands the indices use are missing"
        elif role == "recording" and (sr != SR or s.get("channels") != 1 or s.get("format") != "float" or s.get("bits") != 32):
            what = [w for w, bad in [(f"{sr} Hz", sr != SR), (f"{s.get('channels')} channels", s.get("channels") != 1),
                                     (f"{s.get('bits')}-bit {s.get('format')}", s.get("format") != "float" or s.get("bits") != 32)] if bad]
            r["decision"], r["reason"] = "convert", "to 32 kHz mono 32-bit float (was " + ", ".join(what) + ")"
        else:
            r["decision"], r["reason"] = "accept", ""
        if role == "recording" and "/_" in "/" + os.path.dirname(s["path"]):
            r["note"] = "in a folder set aside by a person (name starts with _): audited, never analysed"
        elif role == "recording" and r["decision"] != "reject" and not start:
            warnings.append(f"{s['path']}: no recording time in the file; time checks skip it (add 'recorded' in {REGISTRY_CSV})")
        rows.append(r)
    conv = convert(root, run_dir, rows) if convert_files else []
    # registry: add new files, keep what people wrote, follow files that moved
    for r in rows:
        if r["role"] != "recording" or not r["id"] or "-dup" in r["id"]:
            continue
        g = by_sha.get(r["sha256"])
        if g is None:
            g = {k: "" for k in AUTO + PEOPLE}; reg.append(g); by_sha[r["sha256"]] = g
        g.update(id=r["id"], file=r["path"], sha256=r["sha256"], duration_s=r["duration_s"],
                 recorded=g.get("recorded") or r["start"], recorder_model=g.get("recorder_model") or next(
                     (s.get("originator", "") for s in scan_rows if s["sha256"] == r["sha256"]), ""))
    w = save_registry(root, reg)
    if w:
        warnings.append(w)
    out = os.path.join(run_dir, "catalog.csv")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=CATALOG); wr.writeheader(); wr.writerows(rows)
    n = {k: sum(r["decision"] == k for r in rows) for k in ("accept", "convert", "reject")}
    decisions += [f"{n['accept']} accepted, {n['convert']} converted, {n['reject']} rejected",
                  f"{sum(r['role'] == 'test' for r in rows)} files in {TEST_DIR} marked as role 'test'",
                  f"{len(new)} new recording(s) given IDs: " + (", ".join(f"{s['id']} = {s['path']}" for s in new[:20]) + (" ..." if len(new) > 20 else "") if new else "none"),
                  "recorders and sites: " + ("from the registry where filled in" if has_people else f"unregistered (fill in {REGISTRY_CSV})"),
                  "devices seen: " + ", ".join(sorted({r['device'] for r in rows if r['device']}))]
    decisions += [f"converted {c}" for c in conv][:20]
    decisions += [f"rejected {r['path']}: {r['reason']}" for r in rows if r["decision"] == "reject"][:20]
    L.reply("intake", "done", outputs=[out] + [os.path.join(root, r["analysis_path"]) for r in rows if r["decision"] == "convert"],
            decisions=decisions, warnings=warnings)
    return out, rows


if __name__ == "__main__":
    root, run_dir = sys.argv[1:3]
    sp = os.path.join(run_dir, "intake_scan.jsonl"); scan(root, ["01_raw_audio", "04_test_data"], sp)
    run(root, run_dir, sp)
    print(json.dumps(Ledger(run_dir).entries()[-1], indent=1))
