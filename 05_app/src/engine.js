/* Leviathan engine: JavaScript port of leviathan_pipeline.py + blueprint.py.
   Works in the browser (window.Leviathan) and in Node (module.exports). */
(function (root) {
  "use strict";
  const WIN_S = 10, SR = 32000;
  const LOG_BANDS = Array.from({ length: 25 }, (_, i) => 50 * Math.pow(15000 / 50, i / 24));

  /* ---------------- WAV reading / writing ---------------- */
  function parseWav(buf) {
    const dv = new DataView(buf);
    const tag = (o) => String.fromCharCode(dv.getUint8(o), dv.getUint8(o + 1), dv.getUint8(o + 2), dv.getUint8(o + 3));
    if (tag(0) !== "RIFF" || tag(8) !== "WAVE") throw new Error("Not a WAV file");
    let o = 12, fmt = null, dataOff = -1, dataLen = 0, stamp = null;
    while (o + 8 <= buf.byteLength) {
      const id = tag(o); let size = dv.getUint32(o + 4, true);
      if (id === "fmt ") {
        let format = dv.getUint16(o + 8, true);
        const ch = dv.getUint16(o + 10, true), sr = dv.getUint32(o + 12, true), bits = dv.getUint16(o + 22, true);
        if (format === 0xfffe && size >= 26) format = dv.getUint16(o + 32, true);
        fmt = { format, ch, sr, bits };
      } else if (id === "bext" && size >= 338) {
        let s = ""; for (let k = 320; k < 338; k++) s += String.fromCharCode(dv.getUint8(o + 8 + k));
        if (/^\d{4}-\d{2}-\d{2}/.test(s)) stamp = s.slice(0, 10) + " " + s.slice(10, 18);
      } else if (id === "data") {
        dataOff = o + 8;
        if (size === 0 || size === 0xffffffff || dataOff + size > buf.byteLength) size = buf.byteLength - dataOff;
        dataLen = size; break;
      }
      o += 8 + size + (size & 1);
    }
    if (!fmt || dataOff < 0) throw new Error("WAV is missing fmt or data");
    const { format, ch, sr, bits } = fmt, bps = bits / 8, n = Math.floor(dataLen / (bps * ch));
    const x = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      let acc = 0;
      for (let c = 0; c < ch; c++) {
        const p = dataOff + (i * ch + c) * bps; let v;
        if (format === 3 && bits === 32) v = dv.getFloat32(p, true);
        else if (format === 3 && bits === 64) v = dv.getFloat64(p, true);
        else if (bits === 16) v = dv.getInt16(p, true) / 32768;
        else if (bits === 24) { let t = dv.getUint8(p) | (dv.getUint8(p + 1) << 8) | (dv.getInt8(p + 2) << 16); v = t / 8388608; }
        else if (bits === 32) v = dv.getInt32(p, true) / 2147483648;
        else if (bits === 8) v = (dv.getUint8(p) - 128) / 128;
        else throw new Error("Unsupported WAV format (" + bits + "-bit)");
        acc += v;
      }
      x[i] = acc / ch;
    }
    return { sr, x, stamp, bits, format };
  }

  function encodeWav16(x, sr) {
    const n = x.length, buf = new ArrayBuffer(44 + n * 2), dv = new DataView(buf);
    const w = (o, s) => { for (let i = 0; i < 4; i++) dv.setUint8(o + i, s.charCodeAt(i)); };
    w(0, "RIFF"); dv.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt ");
    dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
    dv.setUint32(24, sr, true); dv.setUint32(28, sr * 2, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
    w(36, "data"); dv.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) dv.setInt16(44 + i * 2, Math.max(-32768, Math.min(32767, Math.round(x[i] * 32767))), true);
    return buf;
  }

  /* ---------------- DSP primitives ---------------- */
  const fftCache = {};
  function fftPlan(N) {
    if (fftCache[N]) return fftCache[N];
    const rev = new Uint32Array(N), bits = Math.log2(N);
    for (let i = 0; i < N; i++) { let r = 0, v = i; for (let b = 0; b < bits; b++) { r = (r << 1) | (v & 1); v >>= 1; } rev[i] = r; }
    const cos = new Float64Array(N / 2), sin = new Float64Array(N / 2);
    for (let i = 0; i < N / 2; i++) { cos[i] = Math.cos(-2 * Math.PI * i / N); sin[i] = Math.sin(-2 * Math.PI * i / N); }
    return (fftCache[N] = { rev, cos, sin, re: new Float64Array(N), im: new Float64Array(N) });
  }
  /* power spectrum |rfft(x)|^2 of a real frame (length N, power of two) into out (N/2+1) */
  function powerSpectrum(frame, N, out) {
    const P = fftPlan(N), re = P.re, im = P.im;
    for (let i = 0; i < N; i++) { re[P.rev[i]] = frame[i]; im[P.rev[i]] = 0; }
    for (let size = 2; size <= N; size <<= 1) {
      const half = size >> 1, step = N / size;
      for (let s = 0; s < N; s += size) for (let j = 0; j < half; j++) {
        const k = j * step, a = s + j, b = a + half;
        const tr = P.cos[k] * re[b] - P.sin[k] * im[b], ti = P.sin[k] * re[b] + P.cos[k] * im[b];
        re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti;
      }
    }
    for (let k = 0; k <= N / 2; k++) out[k] = re[k] * re[k] + im[k] * im[k];
    return out;
  }
  const hannCache = {};
  function hann(N) { return hannCache[N] || (hannCache[N] = Float64Array.from({ length: N }, (_, n) => 0.5 - 0.5 * Math.cos(2 * Math.PI * n / N))); }

  /* STFT power (scipy.signal.stft, boundary=None, padded=True): returns P[frame][bin] */
  function stftPower(x, nper, hop) {
    const w = hann(nper); let ws = 0; for (const v of w) ws += v;
    const nfr = Math.max(1, Math.ceil((x.length - nper) / hop) + 1), frame = new Float64Array(nper), out = [];
    for (let i = 0; i < nfr; i++) {
      const s = i * hop;
      for (let n = 0; n < nper; n++) { const v = s + n < x.length ? x[s + n] : 0; frame[n] = v * w[n]; }
      const p = powerSpectrum(frame, nper, new Float64Array(nper / 2 + 1));
      const sc = 1 / (ws * ws); for (let k = 0; k < p.length; k++) p[k] *= sc;
      out.push(p);
    }
    return out;
  }

  /* RBJ biquads; cascades with Butterworth Qs equal scipy.signal.butter(4, ...) */
  const BW4 = [0.5411961001461969, 1.3065629648763766];
  function biquad(type, f0, sr, Q) {
    const w0 = 2 * Math.PI * f0 / sr, c = Math.cos(w0), al = Math.sin(w0) / (2 * Q);
    let b0, b1, b2; const a0 = 1 + al, a1 = -2 * c, a2 = 1 - al;
    if (type === "hp") { b0 = (1 + c) / 2; b1 = -(1 + c); b2 = (1 + c) / 2; }
    else if (type === "lp") { b0 = (1 - c) / 2; b1 = 1 - c; b2 = (1 - c) / 2; }
    else { b0 = 1; b1 = -2 * c; b2 = 1; }       /* notch */
    return [b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0];
  }
  function butter4(type, f0, sr) { return BW4.map((q) => biquad(type, f0, sr, q)); }
  function sosfilt(sos, x) {
    let y = Float64Array.from(x);
    for (const [b0, b1, b2, a1, a2] of sos) {
      let z1 = 0, z2 = 0;
      for (let i = 0; i < y.length; i++) { const v = y[i], o = b0 * v + z1; z1 = b1 * v - a1 * o + z2; z2 = b2 * v - a2 * o; y[i] = o; }
    }
    return y;
  }
  function filtfilt(sos, x) {
    const pad = Math.min(x.length - 1, 3000), n = x.length, ext = new Float64Array(n + 2 * pad);
    for (let i = 0; i < pad; i++) { ext[i] = 2 * x[0] - x[pad - i]; ext[n + pad + i] = 2 * x[n - 1] - x[n - 2 - i]; }
    ext.set(x, pad);
    let y = sosfilt(sos, ext).reverse(); y = sosfilt(sos, y).reverse();
    return y.slice(pad, pad + n);
  }

  function median(a) {
    const s = Float64Array.from(a).sort(), n = s.length;
    return n ? (n % 2 ? s[(n - 1) / 2] : 0.5 * (s[n / 2 - 1] + s[n / 2])) : NaN;
  }
  /* scipy.signal.find_peaks(x, height, distance) */
  function findPeaks(x, height, distance) {
    const pk = []; let i = 1; const n = x.length - 1;
    while (i < n) {
      if (x[i - 1] < x[i]) {
        let ahead = i + 1; while (ahead < n && x[ahead] === x[i]) ahead++;
        if (x[ahead] < x[i]) { const p = (i + ahead - 1) >> 1; if (x[p] >= height) pk.push(p); i = ahead; }
      }
      i++;
    }
    if (distance > 1 && pk.length > 1) {
      const keep = new Uint8Array(pk.length).fill(1), order = pk.map((_, k) => k).sort((a, b) => x[pk[a]] - x[pk[b]]);
      for (let oi = order.length - 1; oi >= 0; oi--) {
        const j = order[oi]; if (!keep[j]) continue;
        for (let k = j - 1; k >= 0 && pk[j] - pk[k] < distance; k--) keep[k] = 0;
        for (let k = j + 1; k < pk.length && pk[k] - pk[j] < distance; k++) keep[k] = 0;
      }
      return pk.filter((_, k) => keep[k]);
    }
    return pk;
  }

  /* ---------------- detectors ---------------- */
  function detectSnaps(seg, sr) {
    const hp = sosfilt(butter4("hp", 2000, sr), seg), env = hp.map(Math.abs);
    const med = median(env), mad = median(env.map((v) => Math.abs(v - med))) + 1e-12;
    const thr = med + 10 * 1.4826 * mad, pk = findPeaks(env, thr, Math.floor(0.004 * sr));
    const amps = pk.map((p) => 20 * Math.log10(env[p] / (med + 1e-12)));
    return { peaks: pk, amps };
  }
  function bandSum(p, f, a, b) { let s = 0; for (let k = 0; k < f.length; k++) if (f[k] >= a && f[k] < b) s += p[k]; return s; }

  function detectFish(f, P, hopS, nperS) {
    const db = (a, b) => P.map((p) => 10 * Math.log10(bandSum(p, f, a, b) + 1e-20));
    const El = db(80, 1000), Em = db(1500, 4000), Eh = db(4000, 10000);
    const ml = median(El), mm = median(Em), mh = median(Eh);
    const zl = El.map((v) => v - ml), zm = Em.map((v) => v - mm), zh = Eh.map((v) => v - mh);
    const act = zl.map((v, i) => v > 8 && v - zm[i] > 8 && v - zh[i] > 8);
    const ev = []; let st = -1;
    for (let i = 0; i <= act.length; i++) {
      const a = i < act.length && act[i];
      if (a && st < 0) st = i;
      else if (!a && st >= 0) {
        const dur = (i - st) * hopS;
        if (dur >= 0.08 && dur <= 2.0) {
          let best = -1, bf = 0;
          for (let k = 0; k < f.length; k++) if (f[k] >= 80 && f[k] < 1000) { let s = 0; for (let j = st; j < i; j++) s += P[j][k]; if (s > best) { best = s; bf = f[k]; } }
          ev.push({ t: nperS / 2 + st * hopS, dur, peakHz: bf, snr: Math.max(...zl.slice(st, i)) });
        }
        st = -1;
      }
    }
    return ev;
  }

  function medianFilter(L, size) {
    const h = size >> 1, n = L.length, out = new Float64Array(n), buf = new Float64Array(size);
    for (let i = 0; i < n; i++) {
      for (let j = -h; j <= h; j++) buf[j + h] = L[Math.min(n - 1, Math.max(0, i + j))];
      buf.sort(); out[i] = buf[h];
    }
    return out;
  }
  function detectTonal(seg, sr) {
    const nper = 4096, hop = 2048, w = hann(nper); let w2 = 0; for (const v of w) w2 += v * v;
    const nb = nper / 2 + 1, f = Float64Array.from({ length: nb }, (_, k) => k * sr / nper);
    const hits = [], frame = new Float64Array(nper), ps = new Float64Array(nb);
    for (let s0 = 0; s0 + sr <= seg.length; s0 += sr) {
      const acc = new Float64Array(nb); let ns = 0;
      for (let s = s0; s + nper <= s0 + sr; s += hop) {
        let mean = 0; for (let n = 0; n < nper; n++) mean += seg[s + n]; mean /= nper;
        for (let n = 0; n < nper; n++) frame[n] = (seg[s + n] - mean) * w[n];
        powerSpectrum(frame, nper, ps); for (let k = 0; k < nb; k++) acc[k] += ps[k]; ns++;
      }
      const L = new Float64Array(nb), sc = 1 / (sr * w2);
      for (let k = 0; k < nb; k++) { const dbl = k === 0 || k === nb - 1 ? 1 : 2; L[k] = 10 * Math.log10(acc[k] / ns * sc * dbl + 1e-20); }
      const base = medianFilter(L, 41); hits.push(L.map((v, k) => (v - base[k] > 8 ? 1 : 0)));
    }
    if (!hits.length) return [];
    const lines = [];
    for (let k = 0; k < nb; k++) { if (f[k] < 60) continue; let c = 0; for (const h of hits) c += h[k]; if (c / hits.length >= 0.7) lines.push(f[k]); }
    const merged = [];
    for (const v of lines) { if (!merged.length || v - merged[merged.length - 1].at(-1) > 20) merged.push([v]); else merged[merged.length - 1].push(v); }
    return merged.map((m) => m.reduce((a, b) => a + b, 0) / m.length);
  }

  function indices(f, P) {
    const idx = []; for (let k = 0; k < f.length; k++) if (f[k] >= 100 && f[k] < 15000) idx.push(k);
    const T = P.length, S = idx.map((k) => Float64Array.from({ length: T }, (_, t) => Math.sqrt(P[t][k])));
    let aci = 0; for (const row of S) { let d = 0, s = 0; for (let t = 0; t < T; t++) { s += row[t]; if (t) d += Math.abs(row[t] - row[t - 1]); } aci += d / (s + 1e-20); }
    const spec = S.map((row) => row.reduce((a, b) => a + b, 0) / T), ss = spec.reduce((a, b) => a + b, 0);
    let Hf = 0; for (const v of spec) { const p = v / ss; Hf -= p * Math.log2(p + 1e-20); } Hf /= Math.log2(spec.length);
    const env = new Float64Array(T); for (const row of S) for (let t = 0; t < T; t++) env[t] += row[t];
    const es = env.reduce((a, b) => a + b, 0); let Ht = 0; for (const v of env) { const q = v / es; Ht -= q * Math.log2(q + 1e-20); } Ht /= Math.log2(T);
    let mx = -Infinity; const DB = idx.map((k) => Float64Array.from({ length: T }, (_, t) => { const v = 10 * Math.log10(P[t][k] + 1e-20); if (v > mx) mx = v; return v; }));
    const thr = mx - 50, occ = [];
    for (let a = 0; a < 15000; a += 1000) { let c = 0, n = 0; idx.forEach((k, r) => { if (f[k] >= a && f[k] < a + 1000) for (let t = 0; t < T; t++) { n++; if (DB[r][t] > thr) c++; } }); occ.push(n ? c / n : NaN); }
    const os = occ.reduce((a, b) => a + (isNaN(b) ? 0 : b), 0); let adi = 0;
    for (const v of occ) { const o = v / (os + 1e-20); if (o > 0) adi -= o * Math.log(o); }
    return { ACI: aci, Hf, Ht, ADI: adi };
  }

  /* ---------------- per-window analysis ---------------- */
  function analyzeWindow(seg, sr, model) {
    const nper = 2048, hop = 512, P = stftPower(seg, nper, hop);
    const f = Float64Array.from({ length: nper / 2 + 1 }, (_, k) => k * sr / nper);
    const { peaks, amps } = detectSnaps(seg, sr);
    const fish = detectFish(f, P, hop / sr, nper / sr);
    const tones = detectTonal(seg, sr);
    const ind = indices(f, P);
    const psd = new Float64Array(f.length); for (const p of P) for (let k = 0; k < p.length; k++) psd[k] += p[k] / P.length;
    const lvl = (a, b) => 10 * Math.log10(bandSum(psd, f, a, b) + 1e-20);
    const bands = []; for (let i = 0; i < 24; i++) bands.push(lvl(LOG_BANDS[i], LOG_BANDS[i + 1]));
    let clip = 0; for (const v of seg) if (Math.abs(v) >= 0.999) clip++;
    const r = {
      snap_rate: peaks.length / (seg.length / sr), snap_snr_db: amps.length ? median(amps) : 0, fish_calls: fish.length,
      L_flow: lvl(10, 80), L_fish: lvl(80, 1000), L_snap: lvl(2000, 8000), ...ind,
      n_tonal: tones.length, tones, clipped: clip / seg.length, bands, fish,
    };
    r.fish_minus_snap = r.L_fish - r.L_snap; r.flow_minus_fish = r.L_flow - r.L_fish;
    r.flag_tonal = r.n_tonal >= 1; r.flag_flow = r.flow_minus_fish > 25; r.flag_clip = r.clipped > 1e-4;
    r.clean = !(r.flag_tonal || r.flag_flow || r.flag_clip);
    if (model) {
      const z = (v, ref) => (v - ref.med) / (ref.mad + 1e-9), R = model.rahi_ref;
      r.bio = (z(Math.log1p(r.snap_rate), R.snap) + z(Math.log1p(r.fish_calls), R.fish) + z(r.ACI, R.aci)) / 3;
      r.RAHI = r.bio - 0.5 * r.flag_tonal - 0.5 * r.flag_flow;
      r.type = soundscapeType(r, model);
    }
    return r;
  }

  /* soundscape type: nearest k-means centre in standardised feature space */
  function soundscapeType(r, model) {
    const T = model.types, v = [Math.log1p(r.snap_rate), r.snap_snr_db, Math.log1p(r.fish_calls), r.ACI, r.Hf, r.Ht, r.fish_minus_snap, r.flow_minus_fish]
      .map((x, i) => (x - T.mean[i]) / T.scale[i]);
    let best = 0, bd = Infinity;
    T.centers.forEach((c, k) => { let d = 0; for (let i = 0; i < c.length; i++) d += (v[i] - c[i]) ** 2; if (d < bd) { bd = d; best = k; } });
    return T.names[best];
  }

  /* analyse a whole recording window by window; onProgress(fraction) may return a promise to yield */
  async function analyzeRecording(x, sr, model, onProgress) {
    const n = Math.round(WIN_S * sr), wins = [];
    const total = Math.max(1, Math.floor(x.length / n));
    for (let w = 0, i0 = 0; i0 + n <= x.length; w++, i0 += n) {
      const r = analyzeWindow(x.subarray(i0, i0 + n), sr, model); r.win = w; r.t0 = i0 / sr; wins.push(r);
      if (onProgress) await onProgress((w + 1) / total);
    }
    return wins;
  }

  function typeShares(wins) {
    const c = {}; for (const w of wins) if (w.type) c[w.type] = (c[w.type] || 0) + 1;
    return Object.entries(c).map(([type, n]) => ({ type, share: n / wins.length })).sort((a, b) => b.share - a.share);
  }
  function summarize(wins) {
    const med = (k) => median(wins.map((w) => w[k]));
    const mean = (k) => wins.reduce((a, w) => a + Number(w[k]), 0) / Math.max(1, wins.length);
    return {
      windows: wins.length, RAHI: med("RAHI"), snap_rate: med("snap_rate"), fish_per_min: mean("fish_calls") * 6,
      ACI: med("ACI"), snap_band_dB: med("L_snap"), noise_pct: 100 * (1 - mean("clean")),
      tonal_pct: 100 * mean("flag_tonal"), flow_pct: 100 * mean("flag_flow"), types: typeShares(wins),
    };
  }

  /* ---------------- blueprint ---------------- */
  function snapRms(y, sr) { const v = sosfilt(butter4("lp", 8000, sr), sosfilt(butter4("hp", 2000, sr), y)); let s = 0; for (const a of v) s += a * a; return Math.sqrt(s / v.length); }

  /* picks: [{seg: Float32Array(10 s)}] already ranked; returns {x, sr} */
  function buildBlueprint(segs, sr, xfS) {
    const L = Math.round((xfS || 1) * sr), out = []; let target = null;
    for (const s of segs) {
      let y = filtfilt(butter4("hp", 80, sr), s);
      for (const f0 of detectTonal(y, sr)) y = filtfilt([biquad("notch", f0, sr, 30)], y);
      const g = snapRms(y, sr); target = target || g; out.push(y.map((v) => v * (target / g)));
    }
    const fin = Float64Array.from({ length: L }, (_, i) => Math.sin((i / (L - 1)) * Math.PI / 2));
    const fout = Float64Array.from({ length: L }, (_, i) => Math.cos((i / (L - 1)) * Math.PI / 2));
    let acc = Array.from(out[0]);
    for (const s of out.slice(1)) {
      const head = acc.slice(0, acc.length - L), tail = acc.slice(acc.length - L);
      const mix = tail.map((v, i) => v * fout[i] + s[i] * fin[i]);
      acc = head.concat(mix, Array.from(s.slice(L)));
    }
    if (out.length > 1 || acc.length > 3 * L) {
      const tail = acc.slice(acc.length - L), head = acc.slice(0, L);
      acc = tail.map((v, i) => v * fout[i] + head[i] * fin[i]).concat(acc.slice(L, acc.length - L));
    }
    let pk = 0; for (const v of acc) pk = Math.max(pk, Math.abs(v));
    return { x: Float32Array.from(acc, (v) => (v / (pk + 1e-12)) * 0.89), sr };
  }

  const api = { WIN_S, SR, LOG_BANDS, parseWav, encodeWav16, stftPower, powerSpectrum, analyzeWindow, analyzeRecording, summarize, soundscapeType, buildBlueprint, median, sosfilt, butter4 };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Leviathan = api;
})(typeof window !== "undefined" ? window : globalThis);
