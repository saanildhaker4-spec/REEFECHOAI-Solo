"""
Stream and summarise: analyse a large public soundscape archive without downloading it.

For each sampled file, the script:
1. reads a short excerpt straight from the archive (ffmpeg fetches only the bytes it needs);
2. converts it to 32 kHz mono, as Intake does;
3. measures every 10-s clip with the detectors from leviathan_pipeline.py;
4. appends the clip table and discards the audio.

Only tables are kept. A clip's address (file URL and offset) is enough to fetch it again later.

Default source: NOAA-Navy SanctSound raw audio, public on Google Cloud (bucket
noaa-passive-bioacoustic, folder sanctsound/audio). The Florida Keys reef sites are:
- fk01: Western Dry Rocks
- fk02: Eastern Sambo
- fk03: 9 Ft Stake / Eyeglass Bar
- fk04: Sombrero Reef

Commands (needs Python 3, numpy, scipy, pandas and ffmpeg; Google Colab has all of them):
    python 02_code/stream_summarize.py list    --prefix sanctsound/audio/fk02/
        folders, or with --files a count of the audio files
    python 02_code/stream_summarize.py run     --prefix sanctsound/audio/fk02/ --out OUT --every-hours 3 --minutes 2
    python 02_code/stream_summarize.py summary --out OUT
        health index, site tables, best and quietest clips
    python 02_code/stream_summarize.py clips   --out OUT --top 40
        fetches only the best 10-s clips, as WAV

`run` can be resumed: start it again with the same --out and it skips files already done.
Levels are digital (dBFS). The health index ranks clips within one summary. Don't compare
absolute levels with recordings made on another kind of recorder.

Cite the data: NOAA Office of National Marine Sanctuaries and U.S. Navy. 2020.
SanctSound Raw Passive Acoustic Data. NOAA National Centers for Environmental Information.
"""
import argparse, csv, datetime, json, math, os, re, subprocess, sys, time, urllib.parse, urllib.request
import numpy as np, pandas as pd
from scipy import signal as sg
from scipy.io import wavfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import leviathan_pipeline as lp

BUCKET = "noaa-passive-bioacoustic"
ENDPOINT = "https://storage.googleapis.com"
SR = 32000
AUDIO = (".flac", ".wav", ".aif", ".aiff", ".mp3")
TIME_PATTERNS = [r"(?<!\d)(20\d{2})(\d{2})(\d{2})[T_-]?(\d{2})(\d{2})(\d{2})(?!\d)",       # YYYYmmdd_HHMMSS
                 r"(?<!\d)(\d{2})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})(?!\d)"]          # yymmdd_HHMMSS


# ------------------------------------------------------------------ archive
def _get_json(url, tries=4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(2 ** k)


def list_objects(prefix, bucket=BUCKET, endpoint=ENDPOINT, delimiter=None):
    """Objects under a prefix (name, size) and, with delimiter='/', the sub-folders."""
    items, prefixes, token = [], [], None
    while True:
        q = {"prefix": prefix, "fields": "items(name,size),prefixes,nextPageToken", "maxResults": 1000}
        if delimiter:
            q["delimiter"] = delimiter
        if token:
            q["pageToken"] = token
        d = _get_json(f"{endpoint}/storage/v1/b/{bucket}/o?" + urllib.parse.urlencode(q))
        items += [(i["name"], int(i.get("size", 0))) for i in d.get("items", [])]
        prefixes += d.get("prefixes", [])
        token = d.get("nextPageToken")
        if not token:
            return items, prefixes


def media_url(name, bucket=BUCKET, endpoint=ENDPOINT):
    return f"{endpoint}/{bucket}/" + urllib.parse.quote(name, safe="/")


def file_time(name):
    """Recording start from a file name (archives put it there), or None."""
    base = os.path.basename(name)
    for pat in TIME_PATTERNS:
        for m in reversed(list(re.finditer(pat, base))):
            y, mo, d, h, mi, s = (int(v) for v in m.groups())
            y += 2000 if y < 100 else 0
            try:
                return datetime.datetime(y, mo, d, h, mi, s)
            except ValueError:
                continue
    return None


def site_of(name, root):
    """Site and deployment folders under the root prefix (e.g. fk02, sanctsound_fk02_04)."""
    parts = name[len(root):].split("/") if name.startswith(root) else name.split("/")
    folders = [p for p in parts[:-1] if p]
    site = folders[0] if folders else os.path.basename(os.path.dirname(name))
    dep = next((p for p in folders[1:] if re.search(r"\d", p)), folders[1] if len(folders) > 1 else site)
    return site, dep


def pick(files, every_hours, start=None, end=None, max_files=None):
    """One file per `every_hours` hours (by the time in its name), within start..end."""
    timed = sorted((file_time(n), n, s) for n, s in files if file_time(n))
    if len(timed) < 0.5 * len(files):                      # names without times: every Nth file instead
        step = max(1, int(round(every_hours)))
        out = sorted(files)[::step]
    else:
        out, last = [], None
        for t, n, s in timed:
            if (start and t < start) or (end and t > end):
                continue
            if last is None or (t - last).total_seconds() >= every_hours * 3600 - 60:
                out.append((n, s)); last = t
    if max_files and len(out) > max_files:                 # spread a capped sample across the whole period
        idx = sorted(set(np.linspace(0, len(out) - 1, max_files).round().astype(int)))
        out = [out[i] for i in idx]
    return out


# ------------------------------------------------------------------ audio
def probe(url):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate,channels:format=duration",
                        "-of", "json", url], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError("ffprobe: " + r.stderr.strip()[-300:])
    d = json.loads(r.stdout)
    st = d["streams"][0]
    dur = d.get("format", {}).get("duration")
    return int(st["sample_rate"]), int(st["channels"]), (float(dur) if dur not in (None, "N/A") else None)


def excerpt(url, start_s, dur_s, sr, channels, tries=2):
    """dur_s seconds from start_s, as 32 kHz mono float32 (channel mean; resampled like Intake)."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error"] + (["-ss", f"{start_s:.3f}"] if start_s else []) + \
          ["-t", f"{dur_s:.3f}", "-i", url, "-f", "f32le", "-acodec", "pcm_f32le", "-"]
    for k in range(tries):
        r = subprocess.run(cmd, capture_output=True, timeout=600)
        if r.returncode == 0 and r.stdout:
            break
        if k == tries - 1:
            raise RuntimeError("ffmpeg: " + r.stderr.decode(errors="ignore").strip()[-300:])
        time.sleep(3)
    x = np.frombuffer(r.stdout, dtype="<f4")
    x = x[: len(x) // channels * channels].reshape(-1, channels).mean(1)
    if sr != SR:
        g = math.gcd(SR, sr); x = sg.resample_poly(x, SR // g, sr // g)
    return x.astype(np.float32)


# ------------------------------------------------------------------ commands
def cmd_list(a):
    if a.files:
        items, _ = list_objects(a.prefix, a.bucket, a.endpoint)
        aud = [(n, s) for n, s in items if n.lower().endswith(AUDIO)]
        times = sorted(t for t in (file_time(n) for n, _ in aud) if t)
        print(f"{len(aud)} audio files, {sum(s for _, s in aud) / 1e9:.1f} GB" +
              (f", {times[0]:%Y-%m-%d} to {times[-1]:%Y-%m-%d}" if times else ", no times in the file names"))
        for n, s in aud[:5]:
            print(f"  {n}  ({s / 1e6:.0f} MB)")
    else:
        items, prefixes = list_objects(a.prefix, a.bucket, a.endpoint, delimiter="/")
        for p in prefixes:
            print(p)
        for n, s in items:
            print(f"{n}  ({s / 1e6:.1f} MB)")


def append_csv(path, rows, fields=None):
    if not rows:
        return
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields or list(rows[0]), extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerows(rows)


def cmd_run(a):
    os.makedirs(a.out, exist_ok=True)
    root = a.root or a.prefix.split("/")[0] + "/" + (a.prefix.split("/")[1] + "/" if a.prefix.count("/") > 1 else "")
    items, _ = list_objects(a.prefix, a.bucket, a.endpoint)
    files = [(n, s) for n, s in items if n.lower().endswith(AUDIO)]
    when = lambda v: datetime.datetime.fromisoformat(v) if v else None
    chosen = pick(files, a.every_hours, when(a.start), when(a.end), a.max_files)
    done_p = os.path.join(a.out, "done.txt")
    done = set(open(done_p, encoding="utf-8").read().split()) if os.path.exists(done_p) else set()
    todo = [(n, s) for n, s in chosen if n not in done]
    offsets = [float(v) * 60 for v in a.offsets.split(",")]
    print(f"{len(files)} audio files under {a.prefix}; {len(chosen)} chosen (one per {a.every_hours} h); "
          f"{len(chosen) - len(todo)} already done; {len(todo)} to go, {a.minutes} min each at {', '.join(a.offsets.split(','))} min", flush=True)
    win_fields = None
    errors, t_start = 0, time.time()
    for k, (name, size) in enumerate(todo, 1):
        url = media_url(name, a.bucket, a.endpoint)
        site, dep = site_of(name, root)
        stem = os.path.splitext(os.path.basename(name))[0]
        t = file_time(name)
        try:
            sr, ch, dur = probe(url)
            rows, events, tonal = [], [], []
            for off in offsets:
                if dur is not None and off + 10 > dur:
                    continue
                x = excerpt(url, off, a.minutes * 60, sr, ch)
                r, e, tl = lp.recording_features(stem, x, SR, t_offset=off)
                rows += r; events += e; tonal += tl
            if not rows:
                raise RuntimeError("no complete 10-s clip in the excerpt")
            for r in rows:
                r.update(win=int(round(r["t0"] / lp.WIN_S)), site=site, deployment=dep,
                         time=(t + datetime.timedelta(seconds=r["t0"])).isoformat() if t else "", url=url)
            win_fields = win_fields or list(rows[0])
            append_csv(os.path.join(a.out, "windows_raw.csv"), rows, win_fields)
            append_csv(os.path.join(a.out, "fish_events.csv"), [dict(e, site=site) for e in events],
                       ["file", "t", "dur", "peak_hz", "snr_db", "site"])
            if tonal:
                with open(os.path.join(a.out, "tonal_noise.jsonl"), "a", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(dict(v, site=site)) + "\n" for v in tonal)
            append_csv(os.path.join(a.out, "files.csv"), [dict(file=stem, site=site, deployment=dep, start=t.isoformat() if t else "",
                       sample_rate=sr, channels=ch, duration_s=dur or "", bytes=size, url=url, offsets_min=a.offsets, minutes=a.minutes)])
            with open(done_p, "a", encoding="utf-8") as fh:
                fh.write(name + "\n")
            el = time.time() - t_start
            print(f"[{k}/{len(todo)}] {site} {stem}: {len(rows)} clips, {np.mean([r['snap_rate'] for r in rows]):.0f} snaps/s, "
                  f"{sum(r['fish_calls'] for r in rows)} fish calls; about {el / k * (len(todo) - k) / 60:.0f} min left", flush=True)
        except Exception as ex:
            errors += 1
            append_csv(os.path.join(a.out, "errors.csv"), [dict(file=name, error=str(ex)[:300], at=datetime.datetime.now().isoformat(timespec="seconds"))])
            print(f"[{k}/{len(todo)}] {name}: skipped ({str(ex)[:120]})", flush=True)
            if k >= 10 and errors / k > 0.3:
                sys.exit(f"Stopped: {errors} of {k} files failed. See errors.csv in {a.out}; check the network and the prefix, then run again.")
    print(f"Done: {len(todo) - errors} files summarised, {errors} skipped. Next: summary --out {a.out}")


def cmd_summary(a):
    w = pd.read_csv(os.path.join(a.out, "windows_raw.csv")).drop_duplicates(["file", "t0"])
    w = lp.score(w)
    w.to_csv(os.path.join(a.out, "windows_scored.csv"), index=False)
    w["hour"] = pd.to_datetime(w.time, errors="coerce").dt.hour
    site = w.groupby("site").agg(files=("file", "nunique"), clips=("win", "size"), clean_pct=("clean", lambda v: round(100 * v.mean(), 1)),
                                 health=("RAHI", "median"), snaps_per_s=("snap_rate", "median"),
                                 fish_per_min=("fish_calls", lambda v: round(v.mean() * 6, 2)), rumble_pct=("flag_flow", lambda v: round(100 * v.mean(), 1))).round(2)
    site.to_csv(os.path.join(a.out, "by_site.csv"))
    hours = w.dropna(subset=["hour"]).pivot_table(index="hour", columns="site", values="RAHI", aggfunc="median").round(2)
    hours.to_csv(os.path.join(a.out, "health_by_site_and_hour.csv"))
    clean = w[w.clean].sort_values("RAHI", ascending=False)
    cols = ["site", "deployment", "file", "t0", "time", "RAHI", "snap_rate", "fish_calls", "ACI", "url"]
    clean.head(200)[cols].to_csv(os.path.join(a.out, "top_clips.csv"), index=False)
    w.sort_values("RAHI").head(max(1, len(w) // 10))[cols].to_csv(os.path.join(a.out, "quietest_clips.csv"), index=False)
    md = [f"# Stream summary: {os.path.basename(os.path.abspath(a.out))}", "",
          f"- {w.file.nunique()} files, {len(w)} clips ({len(w) * 10 / 3600:.1f} h of audio measured) from {w.site.nunique()} site(s).",
          f"- Typical clip health {w.RAHI.median():+.2f} (health is ranked within this summary); {100 * w.clean.mean():.1f}% of clips clean.",
          "", "## By site", "", site.to_string(), "", "## Median health by hour of the day (time as in the file names, usually UTC)", "",
          hours.to_string() if len(hours) else "(no times in the file names)", "",
          "Best clean clips: top_clips.csv. Quietest 10%: quietest_clips.csv. Each row's url and t0 locate the clip in the archive."]
    open(os.path.join(a.out, "summary.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


def cmd_clips(a):
    top = pd.read_csv(os.path.join(a.out, "top_clips.csv")).head(a.top)
    dest = os.path.join(a.out, "clips"); os.makedirs(dest, exist_ok=True)
    for i, r in enumerate(top.itertuples(), 1):
        sr, ch, _ = probe(r.url)
        x = excerpt(r.url, float(r.t0), lp.WIN_S, sr, ch)
        p = os.path.join(dest, f"{i:03d}_{r.site}_{r.file}_{int(r.t0)}s.wav"); wavfile.write(p, SR, x)
        print(f"{i}/{len(top)} {os.path.basename(p)} (health {r.RAHI:+.2f})", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Analyse a public soundscape archive without downloading it.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("list", "run", "summary", "clips"):
        p = sub.add_parser(c)
        p.add_argument("--bucket", default=BUCKET); p.add_argument("--endpoint", default=ENDPOINT, help=argparse.SUPPRESS)
        if c in ("list", "run"):
            p.add_argument("--prefix", required=True, help="folder in the bucket, e.g. sanctsound/audio/fk02/")
        if c == "list":
            p.add_argument("--files", action="store_true", help="count the audio files under the prefix")
        if c in ("run", "summary", "clips"):
            p.add_argument("--out", required=True, help="folder for the tables (e.g. on Google Drive)")
        if c == "run":
            p.add_argument("--every-hours", type=float, default=3.0, help="one file per this many hours")
            p.add_argument("--minutes", type=float, default=2.0, help="minutes measured per excerpt")
            p.add_argument("--offsets", default="0", help="excerpt start(s) within each file, in minutes, e.g. 0,30")
            p.add_argument("--start"); p.add_argument("--end"); p.add_argument("--max-files", type=int)
            p.add_argument("--root", help=argparse.SUPPRESS)
        if c == "clips":
            p.add_argument("--top", type=int, default=40)
    a = ap.parse_args(argv)
    {"list": cmd_list, "run": cmd_run, "summary": cmd_summary, "clips": cmd_clips}[a.cmd](a)


if __name__ == "__main__":
    main()
