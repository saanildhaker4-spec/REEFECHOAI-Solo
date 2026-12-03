"""
Renames recordings to the neutral scheme in rename_log.csv (rec_01 ... rec_18,
in recording order) and moves the duplicate file into 01_raw_audio/_excluded/.

Finds each recording anywhere under the folder you give it, whether it still has
its original name (goat_01.WAV) or the earlier one (goat_01_20251106_1120.wav).
Empty goat/ and myora/ folders are left for you to delete.

Usage (from the repo root):
    python 02_code/rename_recordings.py [folder]      # default: 01_raw_audio
Add --dry-run to see what would move without changing anything.
"""
import csv, os, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
args = [a for a in sys.argv[1:] if not a.startswith("--")]
dry = "--dry-run" in sys.argv
src = os.path.abspath(args[0]) if args else os.path.join(ROOT, "01_raw_audio")
dest_root = os.path.join(ROOT, "01_raw_audio")

found = {}
for d, _, files in os.walk(src):
    for f in files:
        if f.lower().endswith(".wav"):
            found.setdefault(f, os.path.join(d, f))

moved = 0
for row in csv.DictReader(open(os.path.join(ROOT, "rename_log.csv"))):
    stem = os.path.splitext(row["original"])[0]            # e.g. goat_01
    target = os.path.join(dest_root, row["new"])
    if os.path.exists(target):
        continue
    match = next((p for name, p in found.items() if os.path.splitext(name)[0] == stem or name.startswith(stem + "_")), None)
    if not match:
        print("not found:", row["original"]); continue
    print(("would move " if dry else "moving ") + os.path.relpath(match, ROOT) + " -> " + os.path.relpath(target, ROOT))
    if not dry:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        os.rename(match, target)
    moved += 1
print(f"{moved} file(s) {'to move' if dry else 'moved'}.")
