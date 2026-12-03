# The Leviathan Protocol: AI audio engine for reef restoration

Healthy coral reefs are loud: snapping shrimp crackle, and fish grunt and knock. Fish and coral larvae use that sound to find a place to settle, while degraded "zombie" reefs go quiet. The Leviathan Protocol records healthy reefs, uses AI to analyse and clean the sound, and builds a playback loop that underwater speakers (RAPS) can broadcast on damaged reefs.

This repository is a working prototype of the software engine. It was run on 18 hydrophone recordings (73 minutes) treated as one dataset:

**Capture → Detect → Score → Blueprint**

| Stage | What it does |
|---|---|
| Capture | Loads the recordings and cuts them into 10-second clips (430 in total) |
| Detect | Counts snapping-shrimp clicks (above 2 kHz) and finds fish calls (80–1,000 Hz pulses lasting 80 ms–2 s). Flags noise: machine tones, water/handling rumble, distortion |
| Score | Reef Acoustic Health Index (0 = typical clip, positive = livelier). Unsupervised machine learning (k-means) sorts every clip into a soundscape type |
| Blueprint | Picks the best clean clips, filters them, matches their loudness and crossfades them into a seamless loop for playback |

## Results

- 300,564 shrimp snaps and 412 fish-call candidates detected. 85% of clips are free of noise problems.
- Four soundscape types, found from the sound alone with no labels:

| Type | Share of clips | Health | Snaps/s | Fish calls/min | What it sounds like |
|---|---|---|---|---|---|
| Snapping chorus | 35.3% | +0.23 | 76 | 5.4 | Dense, clean shrimp chorus, high acoustic complexity |
| Fish-active | 19.3% | −0.36 | 73 | 10.3 | Most fish calls, more low-frequency sound |
| Sparse snapping | 18.6% | −0.97 | 52 | 6.2 | Noticeably fewer snaps |
| Rumble-masked | 26.7% | −0.43 | 71 | 2.6 | Water or handling rumble over the reef sound |

  The types overlap (silhouette score about 0.2): reef sound varies continuously, so treat them as tendencies rather than hard categories.
- The blueprint is a 108-second loop. It scores **+0.60** on the health index, compared with −0.14 for a typical clip and −1.42 for the quietest 10% ("zombie") clips.
- `03_results/figures/demo_before_after.png` and `03_results/audio/demo_before_after.wav` compare a zombie clip with the blueprint.

## Repository layout

```
01_raw_audio/        recordings go here (not in git; see below)
02_code/
  leviathan_pipeline.py   stages 1-3
  blueprint.py            stage 4
  demo.py                 runs everything end to end and makes the before/after demo
  requirements.txt
03_results/
  tables/            per-clip features and soundscape type, per-recording summary, fish events, noise log, type model
  audio/             RAPS_healthy_reef_blueprint.wav, demo_before_after.wav
  figures/           demo_before_after.png
05_app/
  leviathan_console.html  the web app; open it in any browser
  src/                    engine.js (JavaScript port of the pipeline), page source, model, samples, build + check scripts
rename_log.csv       original file names → neutral names (rec_01 … rec_18)
```

## Run the pipeline

```bash
pip install -r 02_code/requirements.txt
cd 02_code
python demo.py        # about 1 minute; reads ../01_raw_audio, writes ../03_results
```

Recordings are named `rec_<number>_<YYYYMMDD>_<HHMM>.wav` in recording order, for example `rec_06_20251106_1126.wav`; `rename_log.csv` maps them to the original file names. They are 32 kHz mono, 32-bit float WAV from a Zoom H1n. They are kept out of git because of their size (about 600 MB); put them in `01_raw_audio/` to rerun. Any sub-folder whose name starts with `_` (such as `_excluded`) is skipped. If your copy still has the original names or the old goat/myora folders, run `python 02_code/rename_recordings.py` once (add `--dry-run` to preview).

## Web app: Leviathan Console

Open `05_app/leviathan_console.html` in a browser. Drop in recordings to get the following, all computed in the browser with no install or upload:

- Health score and soundscape types for each recording
- A spectrogram of each 10-second clip, with fish calls marked
- A clip-by-clip health timeline
- A blueprint loop you can play and download

The app opens with three sample clips.

The JavaScript engine matches the Python pipeline to within 1e-4 on every feature. To check it, run `node 05_app/src/validate.js rec_15 rec_02`. To rebuild the app after changing the model or the code, run `python 05_app/src/build_app.py`.

## Data notes

- One original file was a trimmed copy of another recording (rec_06): same start time to the second, with its audio appearing in order inside rec_06 and about 39 s cut out. It is excluded (`01_raw_audio/_excluded/`), so nothing is counted twice.
- The original `TESTDATA` folder (files 10101–10119) holds byte-identical, shuffled copies of the same 19 recordings, so it cannot serve as an independent test set.

## Limitations

- Levels are uncalibrated dBFS, so loudness differences between recordings may partly reflect recorder gain settings.
- The health index is a relative biophony score, not a validated measure of reef condition.
- Soundscape types come from unsupervised clustering of sound features, not from a CNN on spectrograms.
- Fish calls are detector candidates and have not been verified by listening.
- This prototype does not test whether playback attracts larvae. That idea rests on published field experiments, for example Gordon et al. (2019), *Nature Communications*.
