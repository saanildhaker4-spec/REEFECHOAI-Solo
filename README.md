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
  recordings_registry.csv recording IDs, plus recorder, site and reef condition for you to fill in
02_code/
  leviathan_pipeline.py   stages 1-3
  blueprint.py            stage 4
  demo.py                 runs everything end to end and makes the before/after demo
  stream_summarize.py     measures a public online archive without downloading it
  stream_summarize_colab.ipynb  the same, ready to run in Google Colab
  requirements.txt
03_results/
  tables/            per-clip features and soundscape type, per-recording summary, fish events, noise log, type model
  audio/             RAPS_healthy_reef_blueprint.wav, demo_before_after.wav
  figures/           demo_before_after.png
05_app/
  leviathan_console.html  the web app; open it in any browser
  src/                    engine.js (JavaScript port of the pipeline), page source, model, samples, build + check scripts
06_agents/           the multi-agent system: one script per agent, plus
  run_chain.py            runs the whole chain with one command
  verify_copy.py          checks that a copy of a run matches what was published
  field_setup.example.json  speakers and permit limits, to fill in when they exist
  registry.json           which version of each rule is live, and which are on trial
  lessons.md              what past runs taught the system, and what now enforces each lesson
  experiments.json        improvements waiting on data or people
  tests/                  regression tests, so a past mistake fails a test before it can reach a result
07_runs/             one folder per run, each with its ledger.jsonl (every hand-off, decision and file checksum)
08_external/         tables measured from public archives (from stream_summarize.py)
rename_log.csv       original file names → neutral names (rec_01 … rec_18)
```

## Multi-agent runs

`06_agents/` runs the pipeline as a chain of agents. They run in this order: Intake, Integrity Auditor, Signal Analyst, Verifier gate 1, Ecologist, Blueprint Composer, Verifier gate 2, Field Ops and Monitor, Reporter with Verifier gate 3, and finally the Learner.

- **Ledger:** each agent receives a ticket and writes a reply to the run's ledger. Inputs carry sha256 checksums, so a changed or half-written file is caught before use.
- **Failures:** a gate failure sends the work back to the agent that produced it, with the reason.
- **Learner:** it can only improve a rule through a challenger. The challenger must win on a frozen benchmark, pass every regression test, and then run in shadow for two runs before it is promoted.

The first run is `07_runs/2026-12-03_full-run` (status *partial*: analysis done, deployment waiting on speakers and permit limits). The Learner's review of it is in `07_runs/2026-12-03_learner/learner_report.md`.

### Run everything with one command

```bash
pip install -r 02_code/requirements.txt
python 06_agents/run_chain.py
```

It takes about a minute per hour of audio. Each run gets its own folder in `07_runs/` holding:
- `digest.md`, a summary;
- `ledger.jsonl`, every step and decision.

The run ends with one of these statuses:
- **partial:** the analysis passed every check, and some steps are waiting on people (listed at the end).
- **held:** a check needs a person, and the script says what to do. Exit code 2.
- **failed:** an agent failed twice. Exit code 1.

Other options:
- `--accept-new-range`: continue when gate 1 finds the recordings unlike the published data.
- `--data` and `--test`: use other folders.

### Adding recordings

1. Put the WAV files anywhere under `01_raw_audio/`. Any names, sub-folders, sample rates, bit depths and channel counts are fine.
   - Each file must be between 10 seconds and 1 hour long. Split longer recordings.
   - Files below 32 kHz are rejected.
   - Other formats are converted to 32 kHz mono 32-bit float inside the run folder. Your files are never changed.
   - A folder whose name starts with `_` is set aside: its files are audited but not analysed.
2. Run `python 06_agents/run_chain.py`. New files get the next IDs (`rec_19`, `rec_20`, ...) in recording order. IDs stay fixed from run to run, even if a file is renamed.
3. Fill in `recorder_id`, `site` and `reef_condition` in `01_raw_audio/recordings_registry.csv`. This lets the system:
   - compare reefs;
   - tell apart two recorders of the same model that recorded at the same time.
   
   For files with no time in their header, also fill in `recorded`.

A run never updates `03_results`, the dashboard or the web app. If the numbers change, the digest says so, and the run can then be promoted to become the published results.

To run the regression tests:

```bash
python 06_agents/tests/test_regressions.py
```

## Analyse a public archive without downloading it

`02_code/stream_summarize.py` measures a large online archive and keeps only the tables. For each sampled file it:
1. reads a short excerpt straight from the archive;
2. measures every 10-s clip with the same detectors as above;
3. drops the audio.

It is set up for NOAA's SanctSound recordings from four Florida Keys reefs, which are public on Google Cloud.

The easiest way to run it is the Colab notebook. It's free and runs on Google's servers, next to the data:
[open 02_code/stream_summarize_colab.ipynb in Colab](https://colab.research.google.com/github/saanildhaker4-spec/REEFECHOAI-Solo/blob/main/02_code/stream_summarize_colab.ipynb).

The results land in your Google Drive (a few MB of tables). Put them in `08_external/`.

Two cautions:
- Levels are digital (dBFS).
- The health index ranks clips within one summary.

So compare sites within one archive, not against recordings from a different kind of recorder.

To run it on any computer with ffmpeg:

```bash
python 02_code/stream_summarize.py list    --prefix sanctsound/audio/
python 02_code/stream_summarize.py run     --prefix sanctsound/audio/fk02/ --out results --every-hours 3 --minutes 2
python 02_code/stream_summarize.py summary --out results
python 02_code/stream_summarize.py clips   --out results --top 40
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
- Fish calls are detector candidates and have not been verified by listening. A check by eye of 20 of them found 14 that look like calls, 3 unclear and 3 likely false.
- Recordings from the early sessions (before about 10:45) score higher than later ones: median health −0.03 against −0.56. Without a record of which recorder was where and when, time of day cannot be separated from place, so differences between recordings are not differences between reefs.
- This prototype does not test whether playback attracts larvae. That idea rests on published field experiments, for example Gordon et al. (2019), *Nature Communications*.
