# Lessons memory

The Orchestrator reads this file at the start of every run and passes each lesson to the agents it concerns, in their tickets (`upstream_findings`). Entries are only added. A lesson is retired by a later entry, never by deleting it.

Each lesson records what went wrong, the rule that now applies, and what enforces it, so the same mistake fails a test instead of reaching a result.

---

### L1 · Integrity Auditor · run 2026-12-03_full-run
**What happened:** Attempt 1 let a duplicate through. Copy test v1 gave the real copy a score of r 0.661, but unrelated reef audio scores r 0.641 by chance. The test could not decide, and both files were included.
**Rule now:** When two files from one recorder overlap in time, they are never both included. If the copy test cannot decide, the shorter file is quarantined until a better test or a person clears it.
**Enforced by:** a contract assertion in `integrity.py`; regression test *an overlapping pair is never both included*.

### L2 · Integrity Auditor · run 2026-12-03_full-run
**What happened:** Copy test v1's correlation threshold fell inside the range that chance alone reaches on audio dominated by snapping shrimp.
**Rule now:** A copy test is judged against an unrelated baseline. Its matches must also appear in order. Copy test v2 requires at least 6 checkpoints, all in order, with a median r of at least 0.8. Its checkpoint spacing shrinks for short files.
**Enforced by:**
- copy-test challenger v2: benchmark 5/5 copies caught, 0/50 false alarms; shadow run 1 of 2.
- regression tests *a trimmed copy is caught* and *unrelated recordings are not copies*.

### L3 · Verifier (gate 1) · run 2026-12-03_full-run
**What happened:** The snap-leak rule fired. 23.8% of fish events rose more than 6 dB in the 1.5–8 kHz band, above the 5% limit. But random windows of the same length rise that much 38.5% of the time. The rule could not tell a leak from ordinary snapping.
**Rule now:** Any "share of events above a threshold" rule is compared with random windows from the same audio. A leak is an excess over chance: snap-leak v2 calls a leak only above 5 points over random windows.
**Enforced by:**
- snap-leak challenger v2: real events −14.7 points, not flagged; fake events +60.3 points, flagged; shadow run 1 of 2.
- gate 1's self-check, until v2 is promoted.
- regression test *the snap-leak rule is relative to random windows*.

### L4 · Integrity Auditor · run 2026-12-03_full-run
**What happened:** All 19 files in `04_test_data` are byte-identical to recordings in the dataset.
**Rule now:** A test set is used only if none of its files appear in the data it would test. Otherwise it is refused, and no accuracy figure is reported.
**Enforced by:** `test_overlap` in `integrity.py`; regression test *an overlapping test set is refused*.

### L5 · Ecologist · run 2026-12-03_full-run
**What happened:** Early sessions (before 10:45) score higher than late ones:
- median health −0.03 vs −0.56 (p = 0.015);
- snaps 75 vs 67 per second (p = 0.001).

The soundscape types also split by session: Snapping chorus is 58.5% of early clips but 2.3% of late ones. With no device registry, time of day cannot be separated from place or recorder.
**Rule now:** Every comparison between recordings carries this warning. Health differences between recordings are not reported as differences between reefs until they can be time-matched (experiment E3).
**Enforced by:** the permutation tests in `ecologist.py`, which run every run; `analysis_note.md`.

### L6 · Monitor · run 2026-12-03_full-run
**What happened:** 94% of rec_01's clips are masked by low-frequency rumble (10–80 Hz), most likely flow noise on the hydrophone.
**Rule now:** A recording that is at least 50% rumble-masked raises an alert to the field team. Its clips stay in the analysis but never go into a blueprint (the Composer excludes the Rumble-masked type).
**Enforced by:** `field_ops.monitor`; `composer.RECIPE["exclude_types"]`.
**Needs a person:** remount or shield the hydrophone used for rec_01.

### L7 · Verifier (gate 1) · run 2026-12-03_full-run
**What happened:** Of 20 fish events checked by eye, 14 look like calls, 3 are unclear, and 3 look false:
- #10, a broadband burst;
- #11, a busy patch with no distinct call;
- #16, inside a steady 200–300 Hz band.

The gate passed (limit 25% clearly false), but fish counts are probably somewhat high.
**Rule now:** Fish counts are reported as *candidates*. The spot check runs every run. A better detector waits for expert labels (experiment E1). The Verifier's own judgements by eye are not used as benchmark labels, so the system never grades itself.
**Enforced by:** gate 1 spot check.

### L8 · all agents · earlier in this project
**What happened:** A copy to the project folder was cut off when the computer went offline, which left files half-written.
**Rule now:** Before using an input, every agent re-checks its sha256 against the ticket. A mismatch sends the ticket back instead of using the file.
**Enforced by:** `Ledger.verify_inputs`; regression test *half-written input is detected*.

### L9 · Reporter · run 2026-12-03_full-run, found by the Learner's review
**What happened:** On the computer, three media files in the run record did not match their ledger checksums: `blueprint_loop.wav` and the two spot-check PNGs. Each was 5.8 KB larger because it had gained a content-credentials (C2PA) chunk. The samples and pixels are identical, and the copies on GitHub match the ledger exactly. The run's `ledger.jsonl` had not reached the computer at all, because it was finished after the last delivery.
**Rule now:** After every delivery, the Reporter checks the copy against a manifest:
- text and data files must match byte for byte;
- WAV and PNG files must match by their samples or pixels.

A chunk a copy has gained is reported and never removed. A missing or changed file is re-sent and checked again. The ledger is delivered last, after the run closes, and is checked like every other file.
**Enforced by:** `verify_copy.py`; regression test *metadata added on delivery is not a change*. The check only adds safety and changes no decision, so it went live at once, like a new test.

### L10 · all agents · found while building run_chain.py, before any incident
**What happened:** Testing the agents on recordings unlike these 18 showed three ways new data would have gone wrong:
- 16- and 24-bit recordings would have been read at a scale of ±32768 and looked clipped.
- A re-run on the same recordings would have counted as a second trial and promoted a rule.
- A file that a person had set aside in `_excluded` could have been analysed if it passed every check.

**Rule now:** Recordings are converted to 32 kHz mono 32-bit float before analysis. A trial counts only if it brings data not already counted. Files in folders whose names start with `_` are audited but never analysed.
**Enforced by:** these regression tests:
- *other formats are converted before analysis*;
- *a re-run on the same data is not a new trial*;
- *a set-aside file is never analysed*;
- *recording IDs stay the same from run to run*.

### L11 · Ecologist (health index) · found while testing stream_summarize.py, before any incident
**What happened:** The health index spreads each part (snaps, fish calls, complexity) by its median absolute deviation. With few clips, or at a site where most clips have no fish calls, that spread is 0. The index then divided by almost nothing and reached values like 10^8. Your 430 clips never hit this case.
**Rule now:** When the median absolute deviation is 0, the index uses the mean absolute deviation instead. A part with no spread at all counts as 0. Published values are unchanged.
**Enforced by:** regression test *the health index stays finite when most clips have no fish calls*.

