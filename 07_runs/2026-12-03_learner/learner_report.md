# Learner report · after run 2026-12-03_full-run

**Reviewed:** run `2026-12-03_full-run`, closed as *partial*: analysis done and gates 1–3 passed, deployment blocked. The run's ledger and its sha256 are recorded in this folder's `ledger.jsonl`.

## 1 · Benchmarks
Both benchmarks are frozen: cases may be added, never removed.

| Rule | Benchmark | Champion (v1) | Challenger (v2) |
|---|---|---|---|
| Copy test | 55 cases: the real duplicate of rec_06, 4 synthetic copies (cut, trimmed, quieter, re-encoded; one from the 61-s rec_09), and 50 same-day pairs that are not copies | missed the real copy (r_min 0.66 vs 0.64 by chance) | caught 5/5, 0/50 false alarms; highest score among non-copies: median r 0.603 |
| Snap-leak rule | 412 real fish events, and 412 fake events placed on the loudest snaps | false alarm on the real events (23.8% over 6 dB) | real events −14.7 points (clear); fake events +60.3 points (flagged) |

## 2 · Shadow run 1: replay of this run (`07_runs/2026-12-03_shadow-replay`)
- **Champions** made the same decisions as the run:
  - all 19 files with the same decision;
  - the duplicate of rec_06 quarantined;
  - gate 1 passed after the self-check.
- **Challengers'** results were logged but not used:
  - Copy test v2 calls the pair a copy (9 checkpoints, all in order, median r 0.978). It would have excluded the file outright rather than quarantining it.
  - Snap-leak v2 finds no leak (−14.7 points), so no self-check would have been needed.
- The replay reused the run's signal tables. It did not recompute them.

## 3 · Registry (`06_agents/registry.json`)
- Copy test v2 and snap-leak v2 are each at **shadow run 1 of 2**.
- `learner.py` promotes them automatically at the end of the next run. That needs no wrong decision in that run's shadow and all regression tests passing.

## 4 · Regression tests (`06_agents/tests/test_regressions.py`)
8 tests added, 8 passing:
- a trimmed copy is caught;
- unrelated recordings are not copies;
- an overlapping pair is never both included;
- an overlapping test set is refused;
- the snap-leak rule is relative to random windows;
- local paths are redacted before publishing;
- half-written input is detected;
- metadata added on delivery is not a change, but a changed sample is.

## 5 · Lessons and experiments
- Lessons L1–L9 added to `06_agents/lessons.md`.
- Experiments E1–E3 queued in `06_agents/experiments.json`. All three are waiting on people:
  - expert labels for fish calls;
  - a speaker fleet and permit limits for the field comparison;
  - a device registry.

## 6 · Delivery check
The Learner compared the run record on the computer with the ledger.
- **Identical:** 22 of the 26 published files match byte for byte.
- **Same content, plus a chunk:** 3 media files (`blueprint_loop.wav` and both spot-check PNGs) have identical samples and pixels, but each gained a 5.8 KB content-credentials (C2PA) chunk on delivery.
- **Missing:** the run's `ledger.jsonl` had not reached the computer. It has now been sent.

New check: `verify_copy.py` runs after every delivery against `delivery_manifest.json` (lesson L9). The result of this delivery's check is the last entry in this folder's `ledger.jsonl`.

## 7 · Code changed after the run
The Learner changed `integrity.py`, `verifier.py` and `reporter.py`, and added `learner.py`, `verify_copy.py`, `registry.json` and `tests/`.
- **Outputs:** `2026-12-03_full-run`'s outputs were made with the agents at commit `5e94509`. To reproduce them exactly, use that commit.
- **Champions:** behave the same as before; the replay shows this.
- **Challengers:** run only in shadow until promoted.
