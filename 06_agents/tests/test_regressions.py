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
