# Run digest: 2026-12-03_2226

**Status: partial.** The analysis finished and passed its checks; the steps below are waiting on people.

## Headline

- 18 recordings, 430 clips analysed; 300,564 shrimp snaps and 412 fish-call candidates.
- Typical clip health -0.14; 84.7% of clips clean.
- Soundscape types: Snapping chorus 35.3%, Rumble-masked 26.7%, Fish-active 19.3%, Sparse snapping 18.6%.
- Approved blueprint loop: 108.0 s, health +0.58 (typical -0.14, quietest 10% -1.42).
- Change since the published results: none in the analysis numbers (same data, same detectors)

## What each agent decided

- **intake** (done): 38 accepted, 0 converted, 0 rejected; 19 files in 04_test_data marked as role 'test'; 19 new recording(s) given IDs: rec_01 = 01_raw_audio/rec_01_20251106_0939.wav, rec_02 = 01_raw_audio/rec_02_20251106_0949.wav, rec_03 = 01_raw_audio/rec_03_20251106_1000.wav, rec_04 = 01_raw_audio/rec_04_20251106_1005.wav, rec_05 = 01_raw_audio/rec_05_20251106_1120.wav, x01 = 01_raw_audio/_excluded/duplicate_of_rec_06_20251106_1126.wav, rec_06 = 01_raw_audio/rec_06_20251106_1126.wav, rec_07 = 01_raw_audio/rec_07_20251106_1135.wav, rec_08 = 01_raw_audio/rec_08_20251106_1144.wav, rec_09 = 01_raw_audio/rec_09_20251107_0955.wav, rec_10 = 01_raw_audio/rec_10_20251107_1000.wav, rec_11 = 01_raw_audio/rec_11_20251118_0923.wav, rec_12 = 01_raw_audio/rec_12_20251118_0932.wav, rec_13 = 01_raw_audio/rec_13_20251118_0940.wav, rec_14 = 01_raw_audio/rec_14_20251118_1103.wav, rec_15 = 01_raw_audio/rec_15_20251118_1108.wav, rec_16 = 01_raw_audio/rec_16_20251118_1118.wav, rec_17 = 01_raw_audio/rec_17_20251118_1125.wav, rec_18 = 01_raw_audio/rec_18_20251119_1033.wav; recorders and sites: unregistered (fill in 01_raw_audio/recordings_registry.csv); devices seen: ZOOM Handy Recorder H1n
- **integrity_auditor** (done): 18 recordings included, 0 excluded, 1 quarantined; quarantine 01_raw_audio/_excluded/duplicate_of_rec_06_20251106_1126.wav: overlaps rec_06_20251106_1126.wav on the same recorder (same start second); copy test inconclusive (r_min 0.66 vs unrelated audio 0.64); 04_test_data refused as an independent test set: 19 of 19 files are byte-identical to recordings
- **signal_analyst** (done): 18 recordings, 430 clips analysed with detectors from leviathan_pipeline.py; 300,564 shrimp snaps, 412 fish-call candidates; noise flags: 4 machine-tone, 62 rumble, 0 distortion; 364 clean clips
- **verifier:gate1** (done): gate 1 PASS on the automatic checks; v1 leak rule fired (23.8% over 6 dB) but withdrawn by self-check: random windows cross it 38.5% of the time (excess -14.7 points); snap-leak share 23.8% overall; worst recordings: rec_04 42%, rec_08 40%, rec_09 38%; visual spot check done in 2026-12-03_full-run (the same 20 events): 14 plausible, 3 unclear, 3 likely false
- **ecologist** (done): typical clip health -0.14; candidate pool: 206 clips from 16 recordings; time of day: early vs late median health +0.53 (p = 0.015), snaps 75 vs 67 per s (p = 0.001); sites: treated vs control not computed (no registry)
- **blueprint_composer** (done): recipe v1: 12 clips from 5 recordings, 8 Snapping chorus, 3 Fish-active, 1 Sparse snapping; loop length 108.0 s, crossfade 1.0 s, 80 Hz high-pass, peak 0.89
- **verifier:gate2** (done): gate 2 PASS; loop health +0.58 vs typical -0.14 and quietest 10% -1.42; seam: HF energy at the 31.2th percentile; peak 0.89; machine tones in 0 windows; 12 unique sources
- **field_ops** (blocked): no speaker fleet or permit limits registered: deployment held, package ready to push
- **monitor** (done): not applicable: nothing deployed; not possible: no device registry; equipment health checked on 18 recordings: 1 alert(s)

## Waiting on people

- Speakers and permit limits: copy 06_agents/field_setup.example.json to field_setup.json and fill it in; the loop is packaged and ready
- Recorder and site details missing for 18 of 18 recordings (rec_01, rec_02, rec_03, rec_04, rec_05, rec_06, ...): fill in recorder_id, site and reef_condition in 01_raw_audio/recordings_registry.csv; it lets the system compare reefs and tell recorders apart
- Equipment: rec_01: 94% of clips masked by water or handling rumble; mount or shield the hydrophone

## Set aside, quarantined or rejected

- 01_raw_audio/_excluded/duplicate_of_rec_06_20251106_1126.wav: quarantine, overlaps rec_06_20251106_1126.wav on the same recorder (same start second); copy test inconclusive (r_min 0.66 vs unrelated audio 0.64)
- 04_test_data: refused as a test set: 19 of 19 files are copies of recordings

## For Learner

- copy test: chance correlation of unrelated impulsive audio is as high as a true copy's weakest checkpoint (duplicate_of_rec_06_20251106_1126.wav, rec_06_20251106_1126.wav)
- Copy test inconclusive: duplicate_of_rec_06_20251106_1126.wav vs rec_06_20251106_1126.wav (r_min 0.661 vs unrelated 0.641)
- Confound: time of day: early vs late median health +0.53 (p = 0.015), snaps 75 vs 67 per s (p = 0.001).
