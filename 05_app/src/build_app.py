"""
Builds 05_app/leviathan_console.html, the single-file web app.

1. Collects the soundscape-type model (k-means centres) and the health-index
   reference stats from 03_results/tables into model.json.
2. Inlines engine.js, model.json and the three sample clips into index.src.html.

Usage (from the repo root, after running 02_code/demo.py):
    python 05_app/src/build_app.py
"""
import base64, json, os
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

T = os.path.join(ROOT, "03_results", "tables")
df = pd.read_csv(os.path.join(T, "windows.csv"))
types = json.load(open(os.path.join(T, "soundscape_model.json")))

def ref(v):
    med = float(np.median(v))
    return dict(med=med, mad=float(1.4826 * np.median(np.abs(v - med))))

model = dict(
    types=types,
    rahi_ref=dict(snap=ref(np.log1p(df.snap_rate)), fish=ref(np.log1p(df.fish_calls)), aci=ref(df.ACI)),
    bench=dict(typical=round(float(df.RAHI.median()), 2),
               zombie=round(float(df.nsmallest(len(df) // 10, "RAHI").RAHI.median()), 2)),
    trained_on=f"{df.file.nunique()} recordings, {len(df)} clips")
with open(os.path.join(HERE, "model.json"), "w") as fh:
    json.dump(model, fh, separators=(",", ":"))

src = open(os.path.join(HERE, "index.src.html")).read()
eng = open(os.path.join(HERE, "engine.js")).read()
samples = [dict(name=n, b64=base64.b64encode(open(os.path.join(HERE, "samples", f), "rb").read()).decode())
           for n, f in [("sample_lively_rec18.wav", "sample_lively_rec18.wav"),
                        ("sample_steady_rec15.wav", "sample_steady_rec15.wav"),
                        ("sample_zombie_rec05.wav", "sample_zombie_rec05.wav")]]
html = src.replace("/*ENGINE*/", eng).replace("/*MODEL*/", json.dumps(model, separators=(",", ":"))).replace("/*SAMPLES*/", json.dumps(samples))
out = os.path.join(ROOT, "05_app", "leviathan_console.html")
open(out, "w").write(html)
print("wrote", out, f"({len(html) / 1e6:.1f} MB)")
