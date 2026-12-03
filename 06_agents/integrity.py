"""
Agent 2 · Integrity Auditor

Receives: catalog.csv from Intake (plus, in later runs, the history catalog).
Decides:  include / exclude / quarantine each file, with a reason, by checking
          exact duplicates (SHA-256), recordings that overlap in time on one
          recorder, trimmed or re-encoded copies (audio fingerprint), test files
          that duplicate recordings, and clipping, dropouts and level jumps.
Passes:   clean_manifest.csv and integrity_report.json to Signal Analyst.
"""
import csv, json, os, sys, datetime, itertools, warnings
import numpy as np
from scipy.io import wavfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger import Ledger

warnings.simplefilter("ignore")


MANIFEST = ["id", "path", "sha256", "start", "duration_s", "device", "deployment", "condition", "analysis_path", "analysis_sha256",
            "decision", "reason"]
REGISTRY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "registry.json")


def registry():
    return json.load(open(REGISTRY)) if os.path.exists(REGISTRY) else {}


def pair_decision(is_copy):
    """Decisions for (shorter, longer) of two files that overlap in time on one recorder.
    Never include both: a confirmed copy is excluded, an unconfirmed one quarantined."""
    return ("exclude", "include") if is_copy else ("quarantine", "include")


def test_overlap(test_shas, recording_shas):
    hits = [t for t in test_shas if t in set(recording_shas)]
    return {"test_files": len(test_shas), "identical_to_a_recording": len(hits), "usable_as_independent_test_set": len(hits) == 0}


def copy_test_v2(xs, xl, sr, dec=4):
    """v2 (challenger): decimate to sr/4; checkpoints spaced so a file gets at least 8 when it
    is long enough (5 to 30 s apart); a copy needs at least 6 checkpoints whose best matches run
    strictly in order (about 1 in 720 by chance) and a median match r >= 0.8.
    Benchmark: 4/4 copies caught, 0/50 genuine pairs flagged (07_runs/2026-12-03_learner)."""
    from scipy import signal as sg
    a, b = sg.decimate(xs, dec, zero_phase=True), sg.decimate(xl, dec, zero_phase=True)
    every = int(max(5, min(30, (len(xs) / sr - 2) / 8)))   # at least 8 checkpoints when the file allows
    pts = fingerprint_match(a, b, sr // dec, every_s=every)
    offs, rs = [o for _, o, _ in pts], [r for _, _, r in pts]
    in_order = all(q > p_ for p_, q in zip(offs, offs[1:]))
    return {"is_copy": bool(len(pts) >= 6 and in_order and np.median(rs) >= 0.8), "checkpoints": len(pts),
            "in_order": in_order, "r_median": round(float(np.median(rs)), 3)}


def parse_time(s):
    """Recording start from the file header or the registry; None when missing or unreadable."""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.datetime.strptime((s or "").strip(), fmt)
        except ValueError:
            pass
    return None


def set_aside(path):
    """Files in a folder whose name starts with '_' were set aside by a person."""
    return "/_" in "/" + os.path.dirname(path.replace(os.sep, "/"))


def load(path):
    sr, x = wavfile.read(path, mmap=True)
    return sr, np.asarray(x, dtype=np.float64) if x.ndim == 1 else np.asarray(x, dtype=np.float64).mean(1)


def fingerprint_match(short, long_, sr, every_s=30, seg_s=2):
    """Correlate 2-s pieces of `short` against all of `long_`; returns per-checkpoint (offset_in_long, r)."""
    L = int(seg_s * sr); n = 1 << int(np.ceil(np.log2(len(long_) + L)))
    A = np.fft.rfft(long_, n); csum = np.concatenate([[0], np.cumsum(long_ ** 2)])
    out = []
    for off in range(0, int(len(short) / sr) - seg_s, every_s):
        seg = short[off * sr: off * sr + L]
        c = np.fft.irfft(A * np.conj(np.fft.rfft(seg, n)), n)[: len(long_) - L + 1]
        en = np.sqrt(np.maximum(csum[L:] - csum[:-L], 0)) * np.linalg.norm(seg) + 1e-20
        r = c / en; k = int(np.argmax(r)); out.append((off, k / sr, float(r[k])))
    return out


def run(root, run_dir, attempt=1, upstream=None):
    L = Ledger(run_dir)
    cat_path = os.path.join(run_dir, "catalog.csv")
    L.ticket("integrity_auditor", [cat_path], expects="clean_manifest.csv + integrity_report.json", attempt=attempt,
             upstream_findings=upstream or [])
    cat = list(csv.DictReader(open(cat_path, encoding="utf-8")))
    recs = [r for r in cat if r["role"] == "recording" and r["decision"] != "reject"]
    tests = [r for r in cat if r["role"] == "test"]
    report = {"exact_duplicates": [], "time_overlaps": [], "copies": [], "test_overlap": {}, "signal_checks": {}}
    decision = {r["path"]: ("include", "") for r in recs}
    apath = {r["path"]: os.path.join(root, r.get("analysis_path") or r["path"]) for r in recs}   # converted copy when there is one
    bad_time = [r["path"] for r in recs if r["start"] and parse_time(r["start"]) is None]

    # 1. exact duplicates among recordings
    by_sha = {}
    for r in recs:
        by_sha.setdefault(r["sha256"], []).append(r["path"])
    for sha, paths in by_sha.items():
        if len(paths) > 1:
            report["exact_duplicates"].append(paths)
            for p in sorted(paths)[1:]:
                decision[p] = ("exclude", f"byte-identical to {sorted(paths)[0]}")

    # 2. one recorder cannot record two files at once: overlapping intervals are suspicious
    for a, b in itertools.combinations(recs, 2):
        a0, b0 = parse_time(a["start"]), parse_time(b["start"])
        if a["device"] != b["device"] or a0 is None or b0 is None:
            continue
        a1, b1 = a0 + datetime.timedelta(seconds=float(a["duration_s"])), b0 + datetime.timedelta(seconds=float(b["duration_s"]))
        if a0 < b1 and b0 < a1:
            report["time_overlaps"].append({"files": [a["path"], b["path"]], "same_start_second": a0 == b0})

    # 3. audio fingerprint for each overlapping pair: is the shorter one a copy of the longer one?
    sha = {r["path"]: r["sha256"] for r in recs}
    for ov in report["time_overlaps"]:
        p1, p2 = ov["files"]
        if sha[p1] == sha[p2]:
            continue                                      # byte-identical: already settled in step 1
        sr, x1 = load(apath[p1]); _, x2 = load(apath[p2])
        (ps, xs), (pl, xl) = sorted([(p1, x1), (p2, x2)], key=lambda z: len(z[1]))
        pts = fingerprint_match(xs, xl, sr)
        rs = [r for _, _, r in pts]; offs = [o for _, o, _ in pts]
        in_order = all(b >= a for a, b in zip(offs, offs[1:]))
        # baseline: the same pieces against an unrelated recording
        other = next((r["path"] for r in recs if r["path"] not in (p1, p2)), None)
        base = max(r for _, _, r in fingerprint_match(xs, load(apath[other])[1], sr)) if other else 1.0
        is_copy = min(rs) > 0.5 and in_order and min(rs) > 5 * base
        report["copies"].append({"shorter": ps, "longer": pl, "checkpoints": len(pts), "r_min": round(min(rs), 3),
                                 "r_median": round(float(np.median(rs)), 3), "offsets_in_order": in_order,
                                 "unrelated_baseline_r_max": round(base, 3), "is_copy": is_copy,
                                 "seconds_missing": round((len(xl) - len(xs)) / sr, 1)})
        reg = registry().get("copy_test", {})
        if reg.get("champion") == "v2":
            v2 = copy_test_v2(xs, xl, sr); is_copy = v2["is_copy"]; report["copies"][-1].update(test="v2", **{"v2_" + k: v for k, v in v2.items()})
        elif reg.get("challenger") == "v2":
            report.setdefault("shadow", []).append({"test": "copy_test v2", "pair": [ps, pl], **copy_test_v2(xs, xl, sr),
                                                    "note": "shadow result: logged, not used"})
        d_short, d_long = pair_decision(is_copy)
        if d_short == "exclude":
            decision[ps] = ("exclude", f"trimmed copy of {os.path.basename(pl)}: audio matches at every checkpoint, in order")
        else:
            # one recorder cannot record two files at once: never include both (fail small)
            decision[ps] = ("quarantine", f"overlaps {os.path.basename(pl)} on the same recorder"
                            f"{' (same start second)' if ov['same_start_second'] else ''}; copy test inconclusive "
                            f"(r_min {min(rs):.2f} vs unrelated audio {base:.2f})")
            report.setdefault("learner_tickets", []).append(
                {"about": "copy test", "problem": "chance correlation of unrelated impulsive audio is as high as a true copy's weakest checkpoint",
                 "pair": [ps, pl], "r_min": round(min(rs), 3), "baseline": round(base, 3)})
        decision[pl] = ("include", "original, kept over its shorter copy")

    # 4. test files that duplicate recordings
    report["test_overlap"] = test_overlap([t["sha256"] for t in tests], [r["sha256"] for r in recs])
    overl = [t for t in tests if t["sha256"] in {r["sha256"] for r in recs}]

    # 5. signal checks on every included recording
    for r in recs:
        if decision[r["path"]][0] != "include":
            continue
        sr, x = load(apath[r["path"]])
        n = 10 * sr; rms = np.array([np.sqrt(np.mean(x[i:i + n] ** 2)) + 1e-12 for i in range(0, len(x) - n + 1, n)])
        jumps = np.abs(np.diff(20 * np.log10(rms)))
        z = (x == 0).astype(np.int8); runs = np.diff(np.flatnonzero(np.diff(np.concatenate([[0], z, [0]]))))[::2] if z.any() else np.array([0])
        flat = int(np.sum((np.abs(x[1:]) >= 0.999) & (x[1:] == x[:-1])))
        report["signal_checks"][r["path"]] = {"peak": round(float(np.abs(x).max()), 3), "flat_topped_samples": flat,
                                              "longest_zero_run_ms": round(1000 * float(runs.max()) / sr, 1),
                                              "max_level_jump_db_between_10s_windows": round(float(jumps.max()) if len(jumps) else 0, 1),
                                              "dc_offset": round(float(x.mean()), 5)}
        chk = report["signal_checks"][r["path"]]
        if chk["longest_zero_run_ms"] > 100:
            decision[r["path"]] = ("quarantine", "dropout: more than 100 ms of digital silence")
        elif chk["flat_topped_samples"] > 0.001 * len(x):
            decision[r["path"]] = ("quarantine", "clipped: flat-topped peaks")

    # files set aside by a person are audited but never analysed
    for r in recs:
        if set_aside(r["path"]) and decision[r["path"]][0] == "include":
            decision[r["path"]] = ("exclude", "set aside by a person (folder name starts with _); passes every check")

    # contract: no overlapping pair on one recorder may end with both files included
    for ov in report["time_overlaps"]:
        assert not all(decision[p][0] == "include" for p in ov["files"]), f"both overlapping files included: {ov['files']}"

    manifest = [dict(id=r.get("id", ""), path=r["path"], sha256=r["sha256"], start=r["start"], duration_s=r["duration_s"], device=r["device"],
                     deployment=r["deployment"], condition=r.get("condition", ""), analysis_path=r.get("analysis_path") or r["path"],
                     analysis_sha256=r.get("analysis_sha256") or r["sha256"],
                     decision=decision[r["path"]][0], reason=decision[r["path"]][1]) for r in recs]
    man_path = os.path.join(run_dir, "clean_manifest.csv")
    with open(man_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST); w.writeheader(); w.writerows(manifest)
    rep_path = os.path.join(run_dir, "integrity_report.json")
    json.dump(report, open(rep_path, "w"), indent=1)

    inc = [m for m in manifest if m["decision"] == "include"]
    jumps = {p: c["max_level_jump_db_between_10s_windows"] for p, c in report["signal_checks"].items() if c["max_level_jump_db_between_10s_windows"] > 12}
    decisions = [f"{len(inc)} recordings included, {sum(m['decision'] == 'exclude' for m in manifest)} excluded, "
                 f"{sum(m['decision'] == 'quarantine' for m in manifest)} quarantined"]
    decisions += [f"{m['decision']} {m['path']}: {m['reason']}" for m in manifest if m["decision"] != "include"]
    if not tests:
        decisions.append("no test set supplied (04_test_data is empty or missing)")
    elif overl:
        decisions.append(f"04_test_data refused as an independent test set: {len(overl)} of {len(tests)} files are byte-identical to recordings")
    else:
        decisions.append(f"04_test_data usable as a test set: none of its {len(tests)} files duplicates a recording")
    warn = [f"{p}: recording time '{next(r['start'] for r in recs if r['path'] == p)}' is unreadable; time checks skip it" for p in bad_time]
    warn += [f"{p}: level jumps {v} dB between adjacent 10-s windows (handling or a passing noise source?)" for p, v in jumps.items()]
    audited = [m for m in manifest if not set_aside(m["path"])]          # files a person set aside don't count
    circuit = sum(m["decision"] != "include" for m in audited) / max(1, len(audited)) > 0.3
    status = "failed" if circuit else "done"
    if circuit:
        warn.append("circuit breaker: over 30% of files failed integrity; stopping before analysis")
    L.reply("integrity_auditor", status, outputs=[man_path, rep_path], decisions=decisions, warnings=warn)
    return manifest, report


if __name__ == "__main__":
    root, run_dir = sys.argv[1:3]
    attempt = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    run(root, run_dir, attempt, sys.argv[4:] or None)
    e = Ledger(run_dir).entries()[-1]
    print(json.dumps(e, indent=1))
    print(json.dumps(json.load(open(os.path.join(run_dir, "integrity_report.json")))["copies"], indent=1))
