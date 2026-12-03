/* Checks the JavaScript engine against the Python pipeline.
   Usage (from the repo root, after running 02_code/demo.py):
     node 05_app/src/validate.js rec_15 rec_02
   Prints the largest difference per feature between engine.js and 03_results/tables/windows.csv. */
const fs = require("fs"), path = require("path");
const L = require("./engine.js");
const ROOT = path.resolve(__dirname, "..", "..");
const model = JSON.parse(fs.readFileSync(path.join(__dirname, "model.json")));
const audio = path.join(ROOT, "01_raw_audio");
const find = (id) => {
  const walk = (dir) => {
    for (const n of fs.readdirSync(dir)) {
      const p = path.join(dir, n), st = fs.statSync(p);
      if (st.isDirectory()) { if (!n.startsWith("_")) { const r = walk(p); if (r) return r; } }
      else if (n.toLowerCase().endsWith(".wav") && n.startsWith(id + "_")) return p;
    }
  };
  const f = walk(audio); if (!f) throw new Error("recording not found: " + id); return f;
};
const rows = fs.readFileSync(path.join(ROOT, "03_results", "tables", "windows.csv"), "utf8").trim().split("\n");
const head = rows[0].split(","), py = rows.slice(1).map((r) => Object.fromEntries(r.split(",").map((v, i) => [head[i], v])));
const keys = ["snap_rate", "snap_snr_db", "fish_calls", "L_flow", "L_fish", "L_snap", "ACI", "Hf", "Ht", "ADI", "n_tonal", "RAHI"];
(async () => {
  const maxd = Object.fromEntries(keys.map((k) => [k, 0])); let n = 0, sameType = 0;
  for (const id of process.argv.slice(2)) {
    const b = fs.readFileSync(find(id));
    const { sr, x } = L.parseWav(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
    for (const w of await L.analyzeRecording(x, sr, model)) {
      const p = py.find((r) => r.file === id && +r.win === w.win); if (!p) continue; n++;
      for (const k of keys) maxd[k] = Math.max(maxd[k], Math.abs(w[k] - +p[k]));
      if (w.type === p.type) sameType++;
    }
  }
  console.log(`${n} clips compared; soundscape type identical for ${sameType}`);
  for (const k of keys) console.log(k.padEnd(12), "max |difference|", maxd[k].toExponential(2));
})();
