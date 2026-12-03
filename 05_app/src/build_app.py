"""
Builds 05_app/leviathan_console.html, the single-file web app.

1. Trains the site classifier (MLP) on 03_results/tables/windows.csv and writes
   model.json (scaler, weights, health-index reference stats). myora_05 is left
   out because it is a trimmed copy of goat_02.
2. Inlines engine.js, model.json and the three sample clips into index.src.html.

Usage (from the repo root, after running 02_code/demo.py):
    python 05_app/src/build_app.py
"""
import base64, json, os
import numpy as np, pandas as pd
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

df = pd.read_csv(os.path.join(ROOT, "03_results", "tables", "windows.csv"))
train = df[df.file != "myora_05"]
bcols = [c for c in df.columns if c.startswith("b") and c[1:].isdigit()]

def feats(d):
    B = d[bcols].values
    Bn = B - B.mean(1, keepdims=True)
    return np.hstack([Bn, d[["snap_rate", "snap_snr_db", "fish_calls", "ACI", "Hf", "Ht", "ADI", "fish_minus_snap"]].values])

X, y = feats(train), (train.site == "goat").astype(int).values
sc = StandardScaler().fit(X)
m = MLPClassifier((64, 32), alpha=1e-2, max_iter=2000, random_state=0).fit(sc.transform(X), y)

def ref(v):
    med = float(np.median(v))
    return dict(med=med, mad=float(1.4826 * np.median(np.abs(v - med))))

model = dict(
    scaler=dict(mean=sc.mean_.round(6).tolist(), scale=sc.scale_.round(6).tolist()),
    W=[w.round(6).tolist() for w in m.coefs_], b=[x.round(6).tolist() for x in m.intercepts_],
    positive="goat", negative="myora",
    rahi_ref=dict(snap=ref(np.log1p(df.snap_rate)), fish=ref(np.log1p(df.fish_calls)), aci=ref(df.ACI)),
    bench=dict(typical=round(float(df.RAHI.median()), 2),
               zombie=round(float(df.nsmallest(len(df) // 10, "RAHI").RAHI.median()), 2),
               site={s: dict(rahi=round(float(g.RAHI.median()), 2), snap=round(float(g.snap_rate.median()), 1),
                             fish=round(float(g.fish_calls.mean() * 6), 1)) for s, g in train.groupby("site")}),
    trained_on=f"{train.file.nunique()} recordings, {len(train)} clips (myora_05 excluded: copy of goat_02)")
with open(os.path.join(HERE, "model.json"), "w") as fh:
    json.dump(model, fh, separators=(",", ":"))

src = open(os.path.join(HERE, "index.src.html")).read()
eng = open(os.path.join(HERE, "engine.js")).read()
samples = [dict(name=n, b64=base64.b64encode(open(os.path.join(HERE, "samples", f), "rb").read()).decode())
           for n, f in [("sample_myora_healthy.wav", "sample_healthy_myora.wav"),
                        ("sample_goat_healthy.wav", "sample_healthy_goat.wav"),
                        ("sample_goat_zombie.wav", "sample_zombie_goat.wav")]]
html = src.replace("/*ENGINE*/", eng).replace("/*MODEL*/", json.dumps(model, separators=(",", ":"))).replace("/*SAMPLES*/", json.dumps(samples))
out = os.path.join(ROOT, "05_app", "leviathan_console.html")
open(out, "w").write(html)
print("wrote", out, f"({len(html) / 1e6:.1f} MB)")
