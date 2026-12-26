"use strict";
// Waveform viewer for HDL Studio. Loaded after app.js and uses its helpers ($, S, api, esc, toast).
// The server (tools/waves.py) sends every signal as a list of [time in fs, value] changes.

const ROW_H = 26, WAVE_H = 16, NAME_W = 230;
const WV = {
  data: null, key: "", src: null, sel: [], t0: 0, t1: 1, cursor: null, mark: null, row: 0,
  fmt: localStorage.getItem("hdlstudio.wavefmt") || "hex", seq: 0, pendingMark: null,
};
const COL = { line: "#5fd38a", bus: "#7ba4ea", busFill: "rgba(123,164,234,.10)", x: "#f05d5e", z: "#d9a43a",
  grid: "#272b35", text: "#d7dae0", dim: "#8b93a3", cursor: "#f2cc60", mark: "#f05d5e", sel: "rgba(79,143,247,.12)" };

// ---------------------------------------------------------------- formatting
const UNIT = [["s", 1e15], ["ms", 1e12], ["us", 1e9], ["ns", 1e6], ["ps", 1e3], ["fs", 1]];
function fmtTime(fs, step) {
  const ref = step || Math.abs(fs) || 1;
  const [u, d] = UNIT.find(([, d]) => ref >= d) || UNIT[UNIT.length - 1];
  const v = fs / d;
  return `${+v.toFixed(Math.max(0, 3 - Math.floor(Math.log10(Math.abs(v) || 1))))} ${u}`;
}
function fmtValue(sig, v) {
  if (v === undefined) return "";
  if (sig.kind !== "bits" || sig.width === 1) return v;
  if (WV.fmt === "bin") return v;
  if (/[xz]/.test(v)) {
    if (WV.fmt === "dec") return v.includes("z") && !v.includes("x") ? "z" : "x";
    let out = "";
    for (let i = v.length; i > 0; i -= 4) {
      const n = v.slice(Math.max(0, i - 4), i);
      out = (/x/.test(n) ? "x" : /z/.test(n) ? "z" : parseInt(n, 2).toString(16)) + out;
    }
    return out;
  }
  if (WV.fmt === "sdec" && v[0] === "1") return (BigInt("0b" + v) - (1n << BigInt(v.length))).toString();
  if (WV.fmt === "dec" || WV.fmt === "sdec") return BigInt("0b" + v).toString();
  return BigInt("0b" + v).toString(16).padStart(Math.ceil(v.length / 4), "0");
}
// Index of the last change at or before t.
function indexAt(ch, t) {
  let lo = 0, hi = ch.length - 1, r = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (ch[m][0] <= t) { r = m; lo = m + 1; } else hi = m - 1; }
  return r;
}
const valueAt = (sig, t) => { const i = indexAt(sig.changes, t); return i < 0 ? undefined : sig.changes[i][1]; };
const fullName = (s) => (s.scope ? s.scope + "." : "") + s.name;

// ---------------------------------------------------------------- loading
function selKey() { return `hdlstudio.waves.${S.module}.${WV.data.source}`; }
async function drawWaves(src) {
  const box = $("waveBody"), seq = ++WV.seq;
  if (src) WV.src = src;
  if (WV.key !== S.module) { WV.key = S.module; WV.src = src || null; WV.data = null; WV.mark = null; }
  $("waveNote").textContent = "";
  box.innerHTML = `<div class="wait">Reading the waveform...</div>`;
  let d;
  try {
    d = await api(`/api/waves?${new URLSearchParams({ module: S.module, ...(WV.src ? { src: WV.src } : {}) })}`);
  } catch (err) { d = { problem: err.message }; }
  if (seq !== WV.seq) return;
  $("waveSrc").innerHTML = (d.sources || []).map((s) => `<option value="${s.id}">${esc(s.label)}</option>`).join("");
  $("waveSrc").disabled = !(d.sources || []).length;
  if (d.problem) {
    WV.data = null;
    const testable = S.modules.find((x) => x.name === S.module);
    box.innerHTML = `<div class="problem">${esc(d.problem)}</div>` +
      (d.code === "no_waves" ? `<div class="wave-empty"><button class="primary" onclick="runAction('wave')">Run the test and show its waves</button></div>` : "");
    return;
  }
  const fresh = !WV.data || WV.data.source !== d.source || WV.data.file !== d.file;
  WV.data = d; WV.src = d.source;
  $("waveSrc").value = d.source;
  d.signals.forEach((s, i) => (s.i = i));
  if (fresh) {
    const saved = JSON.parse(localStorage.getItem(selKey()) || "null");
    const byName = new Map(d.signals.map((s) => [fullName(s), s.i]));
    WV.sel = saved ? saved.map((n) => byName.get(n)).filter((i) => i !== undefined) : [];
    if (!WV.sel.length) WV.sel = d.default.length ? d.default.slice() : d.signals.slice(0, 12).map((s) => s.i);
    WV.t0 = 0; WV.t1 = Math.max(d.end, 1); WV.cursor = null; WV.row = 0;
  }
  buildWaveDom();
  if (WV.pendingMark != null) { showMoment(WV.pendingMark); WV.pendingMark = null; }
  else paintWaves();
  $("waveNote").innerHTML = `${esc(d.file)} · ${fmtTime(d.end)} simulated. Click to place the cursor, drag to move, ` +
    `Ctrl+wheel to zoom, <kbd>←</kbd> <kbd>→</kbd> jump to the next change of the selected signal.`;
}
function buildWaveDom() {
  $("waveBody").innerHTML = `
    <div class="wave-head"><div class="wave-corner">Signal <span>value at cursor</span></div><canvas id="waveRuler" height="26"></canvas></div>
    <div class="wave-scroll" id="waveScroll">
      <div class="wave-names" id="waveNames"></div>
      <canvas id="waveCanvas"></canvas>
    </div>`;
  renderNames();
  const c = $("waveCanvas");
  c.addEventListener("mousedown", waveMouseDown);
  c.addEventListener("wheel", waveWheel, { passive: false });
  $("waveRuler").addEventListener("wheel", waveWheel, { passive: false });
  $("waveRuler").addEventListener("mousedown", waveMouseDown);
}
function renderNames() {
  const d = WV.data;
  $("waveNames").innerHTML = WV.sel.map((i, r) => {
    const s = d.signals[i];
    const scope = s.scope !== d.main ? `<span class="scope">${esc(s.scope.split(".").pop())}.</span>` : "";
    return `<div class="wname${r === WV.row ? " sel" : ""}" data-r="${r}" title="${esc(fullName(s))}${s.width > 1 ? ` [${s.width - 1}:0]` : ""}">
      <span class="wn">${scope}${esc(s.name)}${s.width > 1 && s.kind === "bits" ? `<span class="ww">[${s.width - 1}:0]</span>` : ""}</span>
      <span class="wv" data-v="${r}"></span><button class="wx" data-del="${r}" title="Hide this signal" aria-label="Hide">×</button></div>`;
  }).join("") + `<div class="wname add"><button class="small ghost" onclick="openSignalPicker()">+ Add signals</button></div>`;
}
$("waveBody").addEventListener("click", (e) => {
  const del = e.target.closest("[data-del]");
  if (del) { WV.sel.splice(+del.dataset.del, 1); saveSel(); renderNames(); paintWaves(); return; }
  const row = e.target.closest(".wname[data-r]");
  if (row) { WV.row = +row.dataset.r; renderNames(); paintWaves(); $("waveBody").focus(); }
});
function saveSel() { localStorage.setItem(selKey(), JSON.stringify(WV.sel.map((i) => fullName(WV.data.signals[i])))); }

// ---------------------------------------------------------------- drawing
const xOf = (t, w) => ((t - WV.t0) / (WV.t1 - WV.t0)) * w;
const tOf = (x, w) => WV.t0 + (x / w) * (WV.t1 - WV.t0);
function sizeCanvas(c, w, h) {
  const dpr = window.devicePixelRatio || 1;
  c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
  c.style.width = w + "px"; c.style.height = h + "px";
  const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
  return g;
}
function tickStep(w) {
  const span = WV.t1 - WV.t0, raw = span / Math.max(1, w / 90);
  const p = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((k) => k * p).find((s) => s >= raw);
}
function paintWaves() {
  const d = WV.data, c = $("waveCanvas"), ruler = $("waveRuler");
  if (!d || !c) return;
  const w = Math.max(100, $("waveScroll").clientWidth - NAME_W - 2);
  const h = Math.max(WV.sel.length * ROW_H + ROW_H, $("waveScroll").clientHeight - 2);
  const g = sizeCanvas(c, w, h), gr = sizeCanvas(ruler, w, 26);
  const step = tickStep(w);
  // ruler and grid
  gr.font = "11px Segoe UI, sans-serif"; gr.fillStyle = COL.dim; gr.strokeStyle = COL.dim;
  g.strokeStyle = COL.grid; g.lineWidth = 1;
  for (let t = Math.ceil(WV.t0 / step) * step; t <= WV.t1; t += step) {
    const x = Math.round(xOf(t, w)) + 0.5;
    gr.beginPath(); gr.moveTo(x, 18); gr.lineTo(x, 26); gr.stroke();
    gr.fillText(fmtTime(t, step), x + 3, 14);
    g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke();
  }
  g.font = "12px Cascadia Mono, Consolas, monospace"; g.textBaseline = "middle";
  WV.sel.forEach((i, r) => {
    const s = d.signals[i], y0 = r * ROW_H;
    if (r === WV.row) { g.fillStyle = COL.sel; g.fillRect(0, y0, w, ROW_H); }
    if (s.width === 1 && s.kind === "bits") drawBit(g, s, y0 + (ROW_H - WAVE_H) / 2, w);
    else drawBus(g, s, y0 + (ROW_H - WAVE_H) / 2, w);
  });
  const end = xOf(d.end, w);
  if (end < w) { g.fillStyle = "rgba(0,0,0,.25)"; g.fillRect(end, 0, w - end, h); }
  for (const [t, color] of [[WV.mark, COL.mark], [WV.cursor, COL.cursor]]) {
    if (t == null) continue;
    const x = Math.round(xOf(t, w)) + 0.5;
    if (x < 0 || x > w) continue;
    g.strokeStyle = color; g.setLineDash(color === COL.mark ? [5, 3] : []);
    g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke(); g.setLineDash([]);
    gr.fillStyle = color; gr.fillRect(x - 1, 0, 2, 26);
  }
  // values at the cursor, next to the names
  document.querySelectorAll("#waveNames .wv").forEach((el) => {
    const s = d.signals[WV.sel[+el.dataset.v]];
    el.textContent = WV.cursor == null ? "" : fmtValue(s, valueAt(s, WV.cursor));
  });
  $("waveTime").textContent = WV.cursor == null ? "" : `Cursor ${fmtTime(WV.cursor)}`;
}
// One-bit signal: a line, high or low. x is drawn as a red band, z as a yellow middle line.
function drawBit(g, s, y, w) {
  const ch = s.changes, hi = y + 1, lo = y + WAVE_H - 1, mid = y + WAVE_H / 2;
  let i = Math.max(0, indexAt(ch, WV.t0));
  let lastX = -1, lastY = null;
  g.lineWidth = 1.5;
  for (; i < ch.length; i++) {
    const [t, v] = ch[i];
    const x0 = Math.max(0, xOf(t, w)), x1 = Math.min(w, i + 1 < ch.length ? xOf(ch[i + 1][0], w) : xOf(WV.data.end, w));
    if (x0 > w) break;
    if (x1 < 0) continue;
    if (x1 - x0 < 0.6 && i + 1 < ch.length) {   // many edges in one pixel: draw a solid block
      g.fillStyle = COL.line; g.fillRect(Math.floor(x0), hi, 1, lo - hi); lastY = null; continue;
    }
    if (v === "x" || v === "z") {
      g.fillStyle = v === "x" ? "rgba(240,93,94,.25)" : "transparent"; g.fillRect(x0, hi, x1 - x0, lo - hi);
      g.strokeStyle = v === "x" ? COL.x : COL.z; g.beginPath(); g.moveTo(x0, mid); g.lineTo(x1, mid); g.stroke();
      lastY = null; continue;
    }
    const yy = v === "1" ? hi : lo;
    g.strokeStyle = COL.line; g.beginPath();
    if (lastY !== null && lastY !== yy) { g.moveTo(x0, lastY); g.lineTo(x0, yy); } else g.moveTo(x0, yy);
    g.lineTo(x1, yy); g.stroke();
    lastY = yy; lastX = x1;
  }
}
// Bus: a band with the value written inside, pinched at every change.
function drawBus(g, s, y, w) {
  const ch = s.changes, top = y + 1, bot = y + WAVE_H - 1, mid = y + WAVE_H / 2;
  let i = Math.max(0, indexAt(ch, WV.t0));
  g.lineWidth = 1.2;
  for (; i < ch.length; i++) {
    const [t, v] = ch[i];
    const rx0 = xOf(t, w), rx1 = i + 1 < ch.length ? xOf(ch[i + 1][0], w) : xOf(WV.data.end, w);
    if (rx0 > w) break;
    if (rx1 < 0) continue;
    const x0 = Math.max(-2, rx0), x1 = Math.min(w + 2, rx1);
    const bad = /x/.test(v) && s.kind === "bits", hz = /^z+$/.test(v);
    g.strokeStyle = bad ? COL.x : hz ? COL.z : COL.bus;
    if (rx1 - rx0 < 4) {       // too narrow for a shape: a solid bar
      g.fillStyle = g.strokeStyle; g.fillRect(x0, top, Math.max(1, x1 - x0), bot - top); continue;
    }
    if (hz) { g.beginPath(); g.moveTo(x0, mid); g.lineTo(x1, mid); g.stroke(); continue; }
    const k = Math.min(3, (x1 - x0) / 3);
    g.beginPath();
    g.moveTo(x0, mid); g.lineTo(x0 + k, top); g.lineTo(x1 - k, top); g.lineTo(x1, mid);
    g.lineTo(x1 - k, bot); g.lineTo(x0 + k, bot); g.closePath();
    g.fillStyle = bad ? "rgba(240,93,94,.18)" : COL.busFill; g.fill(); g.stroke();
    const label = fmtValue(s, v), vx0 = Math.max(x0, 0) + k + 3, room = Math.min(x1, w) - k - 3 - vx0;
    if (room > 7) {
      g.fillStyle = bad ? "#ffb0b0" : COL.text;
      let txt = label;
      if (g.measureText(txt).width > room) {
        while (txt.length > 1 && g.measureText(txt + "…").width > room) txt = txt.slice(0, -1);
        txt += "…";
      }
      if (g.measureText(txt).width <= room) g.fillText(txt, vx0, mid + 0.5);
    }
  }
}

// ---------------------------------------------------------------- moving around
function zoomWaves(f, at) {
  const d = WV.data; if (!d) return;
  const span = WV.t1 - WV.t0, mid = at ?? (WV.cursor != null && WV.cursor >= WV.t0 && WV.cursor <= WV.t1 ? WV.cursor : WV.t0 + span / 2);
  const ns = Math.min(Math.max(span * f, 10), Math.max(d.end, 1) * 1.05);
  const r = (mid - WV.t0) / span;
  WV.t0 = mid - r * ns; WV.t1 = WV.t0 + ns;
  clampView(); paintWaves();
}
function clampView() {
  const span = WV.t1 - WV.t0, end = Math.max(WV.data.end, 1);
  if (WV.t0 < 0) { WV.t0 = 0; WV.t1 = span; }
  if (WV.t1 > end * 1.05) { WV.t1 = end * 1.05; WV.t0 = Math.max(0, WV.t1 - span); }
}
function fitWaves() { if (!WV.data) return; WV.t0 = 0; WV.t1 = Math.max(WV.data.end, 1); paintWaves(); }
function waveWheel(e) {
  if (!WV.data) return;
  const w = $("waveCanvas").clientWidth, x = e.offsetX;
  if (e.ctrlKey || e.currentTarget.id === "waveRuler") {
    e.preventDefault(); zoomWaves(e.deltaY < 0 ? 1 / 1.25 : 1.25, tOf(x, w));
  } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
    e.preventDefault();
    const span = WV.t1 - WV.t0, dt = ((e.deltaX || e.deltaY) / w) * span;
    WV.t0 += dt; WV.t1 += dt; clampView(); paintWaves();
  }
}
function waveMouseDown(e) {
  if (e.button !== 0 || !WV.data) return;
  const c = $("waveCanvas"), w = c.clientWidth, sx = e.clientX, t0 = WV.t0, t1 = WV.t1;
  let moved = false;
  const move = (ev) => {
    const dx = ev.clientX - sx;
    if (Math.abs(dx) > 3) moved = true;
    if (!moved) return;
    c.classList.add("drag");
    const dt = (-dx / w) * (t1 - t0);
    WV.t0 = t0 + dt; WV.t1 = t1 + dt; clampView(); paintWaves();
  };
  const up = (ev) => {
    window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up);
    c.classList.remove("drag");
    if (moved) return;
    const r = c.getBoundingClientRect();
    WV.cursor = Math.max(0, Math.min(WV.data.end, tOf(ev.clientX - r.left, w)));
    if (e.currentTarget !== $("waveRuler")) {
      const row = Math.floor((ev.clientY - r.top) / ROW_H);
      if (row >= 0 && row < WV.sel.length) { WV.row = row; renderNames(); }
    }
    paintWaves(); $("waveBody").focus();
  };
  window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
}
function jumpEdge(dir) {
  const d = WV.data; if (!d || !WV.sel.length) return;
  const s = d.signals[WV.sel[Math.min(WV.row, WV.sel.length - 1)]], ch = s.changes;
  const now = WV.cursor ?? (dir > 0 ? -1 : d.end + 1);
  let i = indexAt(ch, now);
  if (dir > 0) i = i + 1; else if (i >= 0 && ch[i][0] >= now) i = i - 1;
  if (i < 0 || i >= ch.length) return toast(dir > 0 ? `${s.name} does not change after this.` : `${s.name} does not change before this.`);
  WV.cursor = ch[i][0];
  const span = WV.t1 - WV.t0;
  if (WV.cursor < WV.t0 || WV.cursor > WV.t1) { WV.t0 = WV.cursor - span / 2; WV.t1 = WV.t0 + span; clampView(); }
  paintWaves();
}
$("waveBody").addEventListener("keydown", (e) => {
  if (!WV.data) return;
  const k = e.key;
  if (k === "ArrowRight" || k === "ArrowLeft") { e.preventDefault(); jumpEdge(k === "ArrowRight" ? 1 : -1); }
  else if (k === "ArrowUp" || k === "ArrowDown") {
    e.preventDefault(); WV.row = Math.max(0, Math.min(WV.sel.length - 1, WV.row + (k === "ArrowDown" ? 1 : -1)));
    renderNames(); paintWaves();
  } else if (k === "+" || k === "=") zoomWaves(1 / 1.5);
  else if (k === "-") zoomWaves(1.5);
  else if (k === "Delete" && WV.sel.length) { WV.sel.splice(WV.row, 1); WV.row = Math.min(WV.row, WV.sel.length - 1); saveSel(); renderNames(); paintWaves(); }
});
// Put a moment (a failure) in the middle of the view, about 40 clock cycles wide.
function showMoment(t) {
  const d = WV.data; if (!d) return;
  const clk = d.signals.find((s) => /^(clk|clock)$/i.test(s.name) && s.changes.length > 4);
  const period = clk ? clk.changes[3][0] - clk.changes[1][0] : d.end / 20;
  const span = Math.min(Math.max(period * 40, 10), Math.max(d.end, 1));
  WV.mark = t; WV.cursor = Math.min(t, d.end);
  WV.t0 = t - span * 0.7; WV.t1 = WV.t0 + span; clampView(); paintWaves();
}
window.addEventListener("resize", () => { if (S.tab === "waves") paintWaves(); });

// ---------------------------------------------------------------- signal picker
function openSignalPicker() {
  const d = WV.data; if (!d) return;
  const groups = {};
  d.signals.forEach((s) => (groups[s.scope] ||= []).push(s));
  const on = new Set(WV.sel);
  openModal("Signals to show", `
    <input id="sigFilter" class="filter" placeholder="Filter, e.g. count" style="width:100%;margin-bottom:8px">
    <div class="sig-list">${Object.entries(groups).map(([sc, list]) => `
      <div class="sig-group"><div class="sig-scope">${esc(sc || "(top)")}
        <button class="small ghost" data-all="${esc(sc)}">all</button><button class="small ghost" data-none="${esc(sc)}">none</button></div>
      ${list.map((s) => `<label class="sig" data-n="${esc(fullName(s).toLowerCase())}"><input type="checkbox" value="${s.i}" ${on.has(s.i) ? "checked" : ""}>
        ${esc(s.name)}<span class="ww">${s.width > 1 ? `[${s.width - 1}:0]` : ""} ${s.kind !== "bits" ? s.kind : ""}</span></label>`).join("")}</div>`).join("")}
    </div>
    <div class="modal-actions"><button id="sigReset" class="ghost">Reset to the design's signals</button><button id="sigOk" class="primary">Show</button></div>`);
  const body = $("modalBody");
  $("sigFilter").addEventListener("input", (e) => {
    const f = e.target.value.toLowerCase();
    body.querySelectorAll(".sig").forEach((l) => (l.hidden = !l.dataset.n.includes(f)));
  });
  body.addEventListener("click", (e) => {
    const sc = e.target.dataset.all ?? e.target.dataset.none;
    if (sc === undefined) return;
    const v = e.target.dataset.all !== undefined;
    body.querySelectorAll(".sig-group").forEach((g) => {
      if (g.querySelector(".sig-scope").firstChild.textContent.trim() === (sc || "(top)"))
        g.querySelectorAll("input").forEach((i) => (i.checked = v));
    });
  });
  $("sigReset").addEventListener("click", () => { WV.sel = d.default.slice(); saveSel(); closeModal(); renderNames(); paintWaves(); });
  $("sigOk").addEventListener("click", () => {
    const picked = [...body.querySelectorAll(".sig input:checked")].map((i) => +i.value);
    const keep = WV.sel.filter((i) => picked.includes(i));     // keep the user's order, add new ones at the end
    WV.sel = keep.concat(picked.filter((i) => !keep.includes(i)));
    WV.row = Math.min(WV.row, Math.max(0, WV.sel.length - 1));
    saveSel(); closeModal(); renderNames(); paintWaves();
  });
  setTimeout(() => $("sigFilter").focus(), 0);
}

// ---------------------------------------------------------------- toolbar
function markFmt() { $("waveFmt").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === WV.fmt)); }
markFmt();
$("waveFmt").addEventListener("click", (e) => {
  if (!e.target.dataset.v) return;
  WV.fmt = e.target.dataset.v; localStorage.setItem("hdlstudio.wavefmt", WV.fmt); markFmt(); paintWaves();
});
$("waveSrc").addEventListener("change", (e) => drawWaves(e.target.value));
$("waveIn").addEventListener("click", () => zoomWaves(1 / 1.5));
$("waveOut").addEventListener("click", () => zoomWaves(1.5));
$("waveFit").addEventListener("click", fitWaves);
$("waveSignals").addEventListener("click", openSignalPicker);
$("waveGtk").addEventListener("click", async () => {
  if (!WV.data) return toast("There is no waveform to open yet.");
  try { await api("/api/gtkwave", { module: S.module, src: WV.data.source }); toast("Opening GTKWave..."); }
  catch (err) { toast(err.message, true, 6000); }
});

// ---------------------------------------------------------------- failures
// The time of the first failure in a run's output, in fs. cocotb prints the simulation time at the
// start of each log line; UVM prints "@ <time>" in its time precision (ps here).
function failureTime(text) {
  for (const line of text.split("\n")) {
    let m = line.match(/^\s*([\d.]+)\s*(fs|ps|ns|us|ms|s)\s+(WARNING|ERROR|CRITICAL)\b/);
    if (m && !/Running|seed/i.test(line)) return Math.round(parseFloat(m[1]) * UNIT.find(([u]) => u === m[2])[1]);
    m = line.match(/UVM_(ERROR|FATAL)\b.*?@\s*(\d+)\s*:/);
    if (m && !/Report counts|:\s+\d+\s*$/.test(line)) return +m[2] * 1000;
  }
  return null;
}
function waveSourceFor(action, lang, flavor) {
  if (action === "uvm") return flavor === "sv" ? "uvm-sv" : `uvm-py-${lang}`;
  return `test-${lang}`;
}
async function showWaves(src, at) {
  WV.key = S.module; WV.src = src; WV.pendingMark = at ?? null;
  if (at == null) WV.mark = null;
  if (S.tab !== "waves") await switchTab("waves"); else await drawWaves(src);
}
