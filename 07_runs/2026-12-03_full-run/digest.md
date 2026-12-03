# Run digest: 2026-12-03_full-run

**Status: partial.** Everything ran on its own; deployment is held until speakers and permit limits are set up.

## Headline

- 18 recordings, 430 clips analysed; 300,564 shrimp snaps and 412 fish-call candidates.
- Typical clip health -0.14; 84.7% of clips clean.
- Soundscape types: Snapping chorus 35.3%, Rumble-masked 26.7%, Fish-active 19.3%, Sparse snapping 18.6%.
- Approved blueprint loop: 108.0 s, health +0.58 (typical -0.14, quietest 10% -1.42).
- Change since the published results: none in the analysis numbers (same data, same detectors).

## What each agent decided

- **intake** (done): 38 accepted, 0 to convert, 0 rejected; 19 files in 04_test_data marked as role 'test'; deployment for every file: unregistered (no device registry); devices seen: ZOOM Handy Recorder H1n
- **integrity_auditor** (done): 18 recordings included, 0 excluded, 1 quarantined; quarantine 01_raw_audio/_excluded/duplicate_of_rec_06_20251106_1126.wav: overlaps rec_06_20251106_1126.wav on the same recorder (same start second); copy test inconclusive (r_min 0.66 vs unrelated audio 0.64); 04_test_data refused as an independent test set: 19 of 19 files are byte-identical to recordings
- **signal_analyst** (done): 18 recordings, 430 clips analysed with detectors from leviathan_pipeline.py; 300,564 shrimp snaps, 412 fish-call candidates; noise flags: 4 machine-tone, 62 rumble, 0 distortion; 364 clean clips
- **verifier:gate1** (done): gate 1 PASS; feature ranges match history; no snap leak once compared with random windows; spot check 14/20 plausible, 3 unclear, 3 likely false
- **ecologist** (done): typical clip health -0.14; candidate pool: 206 clips from 16 recordings; time of day: early vs late median health +0.53 (p = 0.015), snaps 75 vs 67 per s (p = 0.001); treated vs control: not computed (no registry)
- **blueprint_composer** (done): recipe v1: 12 clips from 5 recordings, 8 Snapping chorus, 3 Fish-active, 1 Sparse snapping; loop length 108.0 s, crossfade 1.0 s, 80 Hz high-pass, peak 0.89
- **verifier:gate2** (done): gate 2 PASS; loop health +0.58 vs typical -0.14 and quietest 10% -1.42; seam: HF energy at the 31.2th percentile; peak 0.89; machine tones in 0 windows; 12 unique sources
- **field_ops** (blocked): no speaker fleet or permit limits registered: deployment held, package ready to push
- **monitor** (done): not applicable: nothing deployed; not possible: no device registry; equipment health checked on 18 recordings: 1 alert(s)

## Waiting on people (nothing else needs you)

- One-time setup: a device registry (which recorder is at which reef, treated or control), the speaker fleet, and permit limits.
- Equipment: rec_01: 94% of clips masked by water or handling rumble; mount or shield the hydrophone

## Quarantined or refused

- 01_raw_audio/_excluded/duplicate_of_rec_06_20251106_1126.wav: overlaps rec_06_20251106_1126.wav on the same recorder (same start second); copy test inconclusive (r_min 0.66 vs unrelated audio 0.64)
- 04_test_data refused as a test set: every file is a copy of a recording.

## For Learner

- make the snap-leak rule relative to random windows of the same length
- fish detector accepts broadband bursts (#10) and events inside steady low-frequency bands (#16); about 15% of candidates look false
- Copy test: inconclusive on the overlapping pair (see integrity_report.json).
- Confound: time of day: early vs late median health +0.53 (p = 0.015), snaps 75 vs 67 per s (p = 0.001).
