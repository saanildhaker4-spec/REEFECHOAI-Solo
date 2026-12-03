"""
Reporter's delivery check: does a copy hold exactly what was published?

Text and data files must match byte for byte (sha256). WAV and PNG files are compared
by what they carry: the sample data or the image data. Delivery can add a metadata
chunk. Copies sent to the computer gain a content-credentials (C2PA) chunk, which
changes the file's sha256 but not a single sample or pixel. The check reports any chunk
a copy has gained, and never removes one.

    python verify_copy.py manifest <root> <out.json> <path>...   # where the files were made
    python verify_copy.py check <root> <manifest.json>           # where the copy landed

Paths are relative to <root>. Symbolic links are not published, so they are skipped.
Exit code 1 if any file is missing or changed. Uses the standard library only, so it
runs anywhere.
"""
import datetime, hashlib, json, os, struct, sys

MEDIA_KEEP = {"wav": (b"fmt ", b"data"), "png": (b"IHDR", b"PLTE", b"IDAT")}
SKIP_DIRS = {"input", "__pycache__"}          # signal/input is a link view of the raw audio; never published
SKIP_FILES = {"delivery_manifest.json"}


def _chunks(b):
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        kind, i = "wav", 12
        while i + 8 <= len(b):
            cid, n = b[i:i + 4], struct.unpack("<I", b[i + 4:i + 8])[0]
            yield kind, cid, b[i + 8:i + 8 + n]; i += 8 + n + (n & 1)
    elif b[:8] == b"\x89PNG\r\n\x1a\n":
        kind, i = "png", 8
        while i + 8 <= len(b):
            n = struct.unpack(">I", b[i:i + 4])[0]
            yield kind, b[i + 4:i + 8], b[i + 8:i + 8 + n]; i += 12 + n


def describe(path):
    """sha256 of the whole file and, for WAV/PNG, of its samples or pixels, plus its chunk list."""
    with open(path, "rb") as fh:
        b = fh.read()
    out = {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b), "compare": "bytes"}
    parts = list(_chunks(b))
    if parts:
        kind = parts[0][0]; h = hashlib.sha256()
        for _, cid, data in parts:
            if cid in MEDIA_KEEP[kind]:
                h.update(cid + struct.pack("<Q", len(data)) + data)
        out.update(compare="content", content_sha256=h.hexdigest(), chunks=[c.decode("latin1") for _, c, _ in parts])
    return out


def manifest(root, paths):
    files = {}
    for p in paths:
        full = os.path.join(root, p)
        walk = [(os.path.dirname(full), [], [os.path.basename(full)])] if os.path.isfile(full) else os.walk(full)
        for d, dirs, names in walk:
            dirs[:] = sorted(x for x in dirs if not os.path.islink(os.path.join(d, x)) and x not in SKIP_DIRS)
            for n in sorted(names):
                f = os.path.join(d, n)
                if not os.path.islink(f) and n not in SKIP_FILES and not n.endswith(".pyc"):
                    files[os.path.relpath(f, root).replace(os.sep, "/")] = describe(f)
    return {"made": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "files": files}


def check(root, man):
    rep = {"checked": 0, "identical": 0, "same_content_metadata_added": {}, "missing": [], "changed": []}
    for rel, want in man["files"].items():
        f = os.path.join(root, rel)
        if not os.path.isfile(f):
            rep["missing"].append(rel); continue
        got = describe(f); rep["checked"] += 1
        if got["sha256"] == want["sha256"]:
            rep["identical"] += 1
        elif want["compare"] == "content" and got.get("content_sha256") == want["content_sha256"]:
            rep["same_content_metadata_added"][rel] = sorted(set(got["chunks"]) - set(want["chunks"]))
        else:
            rep["changed"].append(rel)
    rep["ok"] = not rep["missing"] and not rep["changed"]
    return rep


if __name__ == "__main__":
    if len(sys.argv) > 4 and sys.argv[1] == "manifest":
        json.dump(manifest(sys.argv[2], sys.argv[4:]), open(sys.argv[3], "w"), indent=1)
    elif len(sys.argv) == 4 and sys.argv[1] == "check":
        r = check(sys.argv[2], json.load(open(sys.argv[3])))
        print(json.dumps(r, indent=1)); sys.exit(0 if r["ok"] else 1)
    else:
        sys.exit(__doc__)
