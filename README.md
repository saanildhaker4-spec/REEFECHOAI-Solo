# The Leviathan Protocol: AI audio engine for reef restoration

Healthy coral reefs are loud: snapping shrimp crackle, and fish grunt and knock. Fish and coral larvae use that sound to find a place to settle, while degraded "zombie" reefs go quiet. The Leviathan Protocol records healthy reefs, uses AI to analyse and clean the sound, and builds a playback loop that underwater speakers (RAPS) can broadcast on damaged reefs.

This repository is a working prototype of the software engine, run on 19 hydrophone recordings from two sites (goat and myora), about 78 minutes in total:

**Capture → Detect → Score → Blueprint**

| Stage | What it does |
|---|---|
| Capture | Loads the recordings and cuts them into 10-second clips (457 in total) |
| Detect | Counts snapping-shrimp clicks (above 2 kHz) and finds fish calls (80–1,000 Hz pulses lasting 80 ms–2 s). Flags noise: machine tones, water/handling rumble, distortion |
| Score | Reef Acoustic Health Index (0 = typical clip, positive = livelier), plus a neural network that identifies the site from sound alone |
| Blueprint | Picks the best clean clips, filters them, matches their loudness and crossfades them into a seamless loop for playback |

## Results

| | goat | myora |
|---|---|---|
| Snaps per second (median clip) | 63 | 74 |
| Snap-band level 2–8 kHz (dBFS) | −44.2 | −48.6 |
| Fish calls per minute | 5.9 | 5.8 |
| Health index (median) | −0.45 | −0.01 |

- With overall loudness removed, the neural network identifies the site for 85.8% of clips and 94.7% of recordings (18 of 19), tested on recordings it never saw in training.
- The blueprint is a 108-second loop. It scores **+0.64** on the health index, compared with −0.22 for a typical clip and −1.40 for the worst 10% ("zombie") clips.
- `03_results/figures/demo_before_after.png` and `03_results/audio/demo_before_after.wav` compare a zombie clip with the blueprint.

## Repository layout

```
01_raw_audio/        recordings go here: goat/ and myora/ (not in git; see below)
02_code/
  leviathan_pipeline.py   stages 1-3
  blueprint.py            stage 4
  demo.py                 runs everything end to end and makes the before/after demo
  requirements.txt
03_results/
  tables/            per-clip features, fish events, noise log, model results, summaries
  audio/             RAPS_healthy_reef_blueprint.wav, demo_before_after.wav
  figures/           demo_before_after.png
05_app/
  leviathan_console.html  the web app; open it in any browser
  src/                    engine.js (JavaScript port of the pipeline), page source, model, samples, build + check scripts
rename_log.csv       original file names → new names
```

## Run the pipeline

```bash
pip install -r 02_code/requirements.txt
cd 02_code
python demo.py        # about 1 minute; reads ../01_raw_audio, writes ../03_results
```

Recordings are named `<site>_<number>_<YYYYMMDD>_<HHMM>.wav`, for example `goat_02_20251106_1126.wav`. They are 32 kHz mono, 32-bit float WAV from a Zoom H1n. They are kept out of git because of their size (about 600 MB); put them in `01_raw_audio/goat/` and `01_raw_audio/myora/` to rerun.

## Web app: Leviathan Console

Open `05_app/leviathan_console.html` in a browser. Drop in recordings to get the following, all computed in the browser with no install or upload:

- Health score and site guess for each recording
- A spectrogram of each 10-second clip, with fish calls marked
- A clip-by-clip health timeline
- A blueprint loop you can play and download

The app opens with three sample clips.

The JavaScript engine matches the Python pipeline to within 1e-4 on every feature. To check it, run `node 05_app/src/validate.js goat_06 myora_02`. To rebuild the app after changing the model or the code, run `python 05_app/src/build_app.py`.

## Data notes

- `myora_05` is a trimmed copy of `goat_02`. Both have the same start time to the second, and myora_05's audio appears in order inside goat_02, with about 39 s cut out. It is included in the results above but excluded from the web app's classifier.
- The original `TESTDATA` folder (files 10101–10119) holds byte-identical, shuffled copies of the same 19 recordings, so it cannot serve as an independent test set.

## Limitations

- Levels are uncalibrated dBFS, so loudness differences between sites may partly reflect recorder gain.
- Site labels are not reef-health labels. The health index is a relative biophony score, not a validated measure of reef condition.
- The neural network is an MLP on sound features, not a CNN on spectrograms.
- Fish calls are detector candidates and have not been verified by listening.
- This prototype does not test whether playback attracts larvae. That idea rests on published field experiments, for example Gordon et al. (2019), *Nature Communications*.
