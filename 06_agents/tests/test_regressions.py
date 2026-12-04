"""
Regression tests: one per incident the system has learned from. Learner may add
tests here but never edit or remove one. Run before any promotion:

    python 06_agents/tests/test_regressions.py

Synthetic signals only, so the tests run without the raw recordings.
"""
import json, os, sys, tempfile
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", "..", "02_code"))
import integrity, verifier, reporter
from ledger import Ledger

SR = 32000


def reef_like(seconds, seed):
    """Impulsive noise: dense random clicks over a noise floor, roughly like snapping shrimp."""
    rng = np.random.default_rng(seed); n = seconds * SR
    x = rng.normal(0, 0.01, n)
    idx = rng.integers(0, n - 64, seconds * 70)
    for i, a in zip(idx, rng.lognormal(-2.5, 0.8, len(idx))):
        x[i:i + 64] += a * np.exp(-np.arange(64) / 8) * rng.choice([-1, 1])
    return x


def test_trimmed_copy_is_caught():                       # incident: the trimmed copy of rec_06
    x = reef_like(120, 1)
    copy = np.concatenate([x[: 40 * SR], x[60 * SR: 105 * SR]]) * 10 ** (-3 / 20)
    copy = np.round(copy * 32767) / 32767
    assert integrity.copy_test_v2(copy, x, SR)["is_copy"]


def test_unrelated_recordings_are_not_copies():          # the chance-correlation trap that fooled v1
    assert not integrity.copy_test_v2(reef_like(90, 2), reef_like(120, 3), SR)["is_copy"]


def test_overlapping_pair_never_both_included():         # incident: both overlapping files let through
    for is_copy in (True, False):
        assert "include" != integrity.pair_decision(is_copy)[0]


def test_overlapping_test_set_is_refused():               # incident: TESTDATA duplicated the recordings
    assert not integrity.test_overlap(["a", "b"], ["b", "c"])["usable_as_independent_test_set"]
    assert integrity.test_overlap(["x"], ["b", "c"])["usable_as_independent_test_set"]


def test_snap_leak_rule_is_relative_to_random_windows():  # incident: gate 1 false alarm
    rng = np.random.default_rng(4)
    null = rng.normal(4.7, 3.5, 5000)
    assert not verifier.snap_leak_v2(rng.normal(3.5, 3.5, 400), null)[1]      # like this run: fewer than chance
    assert verifier.snap_leak_v2(rng.normal(12, 3, 400), null)[1]             # events sitting on loud snaps


def test_local_paths_are_redacted_before_publishing():    # gate 3: no personal data in public files
    t = reporter.redact('{"path": "C:\\\\Users\\\\Someone\\\\OneDrive\\\\Desktop\\\\x.wav", "ws": "/home/claude/proj"}')
    assert "Someone" not in t and "/home/claude" not in t
    assert reporter.redact("rec_06_20251106_1126.wav") == "rec_06_20251106_1126.wav"


def test_half_written_input_is_detected():                # incident: the computer went offline mid-copy
    d = tempfile.mkdtemp(); run = os.path.join(d, "07_runs", "r"); os.makedirs(run)
    f = os.path.join(d, "in.csv"); open(f, "w").write("a,b\n1,2\n")
    L = Ledger(run); t = L.ticket("x", [f], expects="y")
    open(f, "a").write("3,")                               # changed after the ticket was written
    assert L.verify_inputs(t) == ["in.csv"]


def test_delivery_metadata_is_not_a_change():             # incident: copies on the computer gained a C2PA chunk
    import struct, wave, verify_copy
    d = tempfile.mkdtemp(); src, dst = os.path.join(d, "src"), os.path.join(d, "dst")
    os.makedirs(src); os.makedirs(dst)
    with wave.open(os.path.join(src, "loop.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(np.clip(reef_like(1, 7) * 20000, -32768, 32767).astype("<i2").tobytes())
    open(os.path.join(src, "note.md"), "w").write("health +0.58\n")
    man = verify_copy.manifest(src, ["."])
    b = open(os.path.join(src, "loop.wav"), "rb").read(); extra = b"C2PA" + struct.pack("<I", 6) + b"jumbf!"
    open(os.path.join(dst, "loop.wav"), "wb").write(b[:4] + struct.pack("<I", len(b) - 8 + len(extra)) + b[8:] + extra)
    open(os.path.join(dst, "note.md"), "w").write("health +0.58\n")
    r = verify_copy.check(dst, man)
    assert r["ok"] and r["same_content_metadata_added"] == {"loop.wav": ["C2PA"]}
    c = bytearray(open(os.path.join(dst, "loop.wav"), "rb").read()); c[1000] ^= 1   # one sample changed
    open(os.path.join(dst, "loop.wav"), "wb").write(bytes(c))
    open(os.path.join(dst, "note.md"), "w").write("health +0.59\n")                # one figure changed
    r = verify_copy.check(dst, man)
    assert not r["ok"] and sorted(r["changed"]) == ["loop.wav", "note.md"]


def _wav(path, x, sr=SR):
    from scipy.io import wavfile
    os.makedirs(os.path.dirname(path), exist_ok=True); wavfile.write(path, sr, x)


def test_rerun_on_same_data_is_not_a_new_trial():           # found building run_chain.py: a replay must not promote a rule
    import csv, shutil, learner
    d = tempfile.mkdtemp(); run = os.path.join(d, "07_runs", "r"); os.makedirs(run)
    def make(sha_a, sha_b):
        with open(os.path.join(run, "clean_manifest.csv"), "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["path", "sha256", "decision"]); w.writerow(["a.wav", sha_a, "quarantine"]); w.writerow(["b.wav", sha_b, "include"])
        json.dump({"time_overlaps": [{"files": ["a.wav", "b.wav"]}], "shadow": [{"test": "copy_test v2", "pair": ["a.wav", "b.wav"], "is_copy": True, "r_median": 0.98}]},
                  open(os.path.join(run, "integrity_report.json"), "w"))
        json.dump({"snap_leak_v2_excess_pp": -14.7}, open(os.path.join(run, "gate1_attempt1.json"), "w"))
    reg = os.path.join(d, "registry.json")
    json.dump({"copy_test": {"champion": "v1", "challenger": "v2", "shadow_runs_done": 0, "shadow_runs_needed": 2},
               "snap_leak_rule": {"champion": "v1", "challenger": "v2", "shadow_runs_done": 0, "shadow_runs_needed": 2}}, open(reg, "w"))
    ok = lambda: (True, "skipped inside a test")
    make("aa", "bb"); learner.review_run(run, run, reg, ok); learner.review_run(run, run, reg, ok)   # the same data twice
    r = json.load(open(reg))
    assert r["copy_test"]["shadow_runs_done"] == 1 and r["snap_leak_rule"]["shadow_runs_done"] == 1
    make("cc", "dd"); learner.review_run(run, run, reg, ok)                                         # new data: second trial, promotion
    r = json.load(open(reg))
    assert r["copy_test"]["champion"] == "v2" and r["snap_leak_rule"]["champion"] == "v2"


def test_other_formats_are_converted_before_analysis():     # 16-bit PCM would read as +/-32768 and look clipped
    import intake
    from scipy.io import wavfile
    d = tempfile.mkdtemp(); x = reef_like(3, 11) * 0.5
    st = np.stack([x, 0.8 * x], 1); y = np.round(np.clip(st, -1, 1) * 32767).astype("<i2")
    _wav(os.path.join(d, "in", "phone.wav"), np.interp(np.arange(0, len(x), SR / 44100), np.arange(len(x)), y[:, 0]).astype("<i2"), 44100)
    rows = [{"id": "rec_99", "path": "in/phone.wav", "decision": "convert", "reason": "test"}]
    intake.convert(d, os.path.join(d, "run"), rows)
    sr, z = wavfile.read(os.path.join(d, rows[0]["analysis_path"]))
    assert sr == SR and z.dtype == np.float32 and z.ndim == 1 and abs(len(z) - len(x)) <= 2 and 0.05 < np.abs(z).max() <= 1.0


def test_recording_ids_stay_the_same_from_run_to_run():     # results must not shift when files are added or renamed
    import intake
    reg = [{"id": "rec_01", "sha256": "s1"}, {"id": "rec_02", "sha256": "s2"}]
    recs = [{"path": "01_raw_audio/renamed.wav", "sha256": "s2", "start": "2025-11-06 10:00:00"},
            {"path": "01_raw_audio/new_b.wav", "sha256": "s4", "start": "2025-12-01 09:00:00"},
            {"path": "01_raw_audio/new_a.wav", "sha256": "s3", "start": "2025-12-01 08:00:00"},
            {"path": "01_raw_audio/z/copy.wav", "sha256": "s3", "start": "2025-12-01 08:00:00"},
            {"path": "01_raw_audio/_excluded/old.wav", "sha256": "s5", "start": ""}]
    intake.assign_ids(recs, reg)
    ids = {r["path"].split("/")[-1]: r["id"] for r in recs}
    assert ids == {"renamed.wav": "rec_02", "new_a.wav": "rec_03", "new_b.wav": "rec_04", "copy.wav": "rec_03-dup1", "old.wav": "x01"}


def test_set_aside_file_is_never_analysed():                 # a person's _excluded folder is respected
    import csv
    d = tempfile.mkdtemp(); run = os.path.join(d, "07_runs", "r"); os.makedirs(run)
    rows = []
    for i, rel in enumerate(["01_raw_audio/rec_01_20251201_0900.wav", "01_raw_audio/_excluded/rec_02_20251201_1000.wav"]):
        _wav(os.path.join(d, rel), (reef_like(30, 20 + i) * 0.3).astype(np.float32))
        rows.append(dict(id=f"rec_0{i + 1}", path=rel, role="recording", decision="accept", reason="", sha256=f"s{i}",
                         start=f"2025-12-01 {9 + i:02d}:00:00", duration_s="30", device="H1n", deployment="unregistered", condition="",
                         analysis_path=rel, analysis_sha256=f"s{i}"))
    with open(os.path.join(run, "catalog.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    man, _ = integrity.run(d, run)
    dec = {m["path"].split("/")[-1]: m["decision"] for m in man}
    assert dec == {"rec_01_20251201_0900.wav": "include", "rec_02_20251201_1000.wav": "exclude"}


def test_health_index_stays_finite_when_most_clips_have_no_fish():   # found testing stream_summarize.py: a zero spread blew it up
    import pandas as pd
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "..", "02_code"))
    import leviathan_pipeline as lp
    df = pd.DataFrame({"snap_rate": [60.0, 62, 65, 70, 58, 61], "fish_calls": [0, 0, 0, 0, 3, 0], "ACI": [480.0, 490, 500, 510, 495, 485],
                       "n_tonal": 0, "flow_minus_fish": 10.0, "clipped": 0.0})
    r = lp.score(df).RAHI
    assert np.isfinite(r).all() and r.abs().max() < 10 and r.idxmax() == 4


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t(); print("pass ", t.__name__)
        except AssertionError:
            failed += 1; print("FAIL ", t.__name__)
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
