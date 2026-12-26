"use strict";
// Virtual board for HDL Studio: drive a design with switches and buttons and watch its outputs live.
// Loaded after app.js and uses its helpers ($, S, api, esc, toast, runAction, curLang, showWaves).
// The server runs the design compiled by tools/board.py and passes our commands to it.

const SPEEDS = [1, 2, 4, 10, 100, 1000, 10000, 100000, 1000000];
const BD = {
  spec: null, key: "", lang: null, running: false, speed: 4, acc: 0, timer: null, inflight: false,
  queue: [], vals: {}, out: [], prevCycle: 0, cycle: 0, rises: {}, term: {}, cap: {}, txq: [], rec: false,
  recorded: false, params: {}, err: "",
};

function boardKey() { return `${S.module}.${BD.lang}`; }
function inIdx(name) { return BD.spec.inputs.indexOf(name); }
function outIdx(name) { return BD.spec.outputs.indexOf(name); }
function portOf(name) { return BD.spec.ports.find((p) => p.name === name); }
function hex(n) { return BigInt(n).toString(16); }
function fmtSpeed(n) { return n >= 1e6 ? `${n / 1e6}M` : n >= 1e3 ? `${n / 1e3}k` : `${n}`; }

// ---------------------------------------------------------------- opening the tab
async function drawBoard() {
  const m = S.modules.find((x) => x.name === S.module);
  if (!m) return;
  if (!BD.lang || !m[BD.lang]) BD.lang = m[curLang()] ? curLang() : m.sv ? "sv" : "vhdl";
  $("boardLang").querySelectorAll("button").forEach((b) => {
    b.disabled = !m[b.dataset.v]; b.classList.toggle("on", b.dataset.v === BD.lang);
  });
  if (BD.spec && BD.key === boardKey() && !BD.err) { renderBoard(); startLoop(); return; }
  await startBoard();
}

async function startBoard() {
  stopLoop();
  BD.spec = null; BD.err = "";
  renderBar();
  $("boardBody").innerHTML = `<div class="board-empty dim">Starting the board…</div>`;
  let spec;
  try {
    ({ spec } = await api("/api/board/start", { module: S.module, lang: BD.lang }));
  } catch (err) {
    BD.err = err.message;
    renderBuildPrompt(err.message);
    return;
  }
  BD.spec = spec; BD.key = boardKey();
  BD.params = { ...spec.params };
  BD.vals = {}; BD.rises = {}; BD.term = {}; BD.cap = {}; BD.txq = []; BD.queue = [];
  BD.cycle = BD.prevCycle = 0; BD.rec = false; BD.recorded = false; BD.acc = 0;
  BD.speed = SPEEDS.includes(spec.speed) ? spec.speed : 4;
  spec.inputs.forEach((n) => (BD.vals[n] = 0n));
  // Set-up: serial lines, captures and loop-backs, then a short reset.
  const p = BD.params;
  for (const port of spec.ports) {
    if (port.uart && port.dir === "out") BD.queue.push(`u ${hex(outIdx(port.name))} ${hex(p[port.uart] || 16)}`);
    if (port.uart && port.dir === "in") BD.queue.push(`U ${hex(inIdx(port.name))} ${hex(p[port.uart] || 16)}`);
    if (port.capture && outIdx(port.capture) >= 0) BD.queue.push(`k ${hex(outIdx(port.capture))} ${hex(outIdx(port.name))}`);
    if (port.widget === "loop" && outIdx(port.from) >= 0) BD.queue.push(`l ${hex(inIdx(port.name))} ${hex(outIdx(port.from))}`);
  }
  pressReset();
  BD.running = !!spec.clock;
  renderBoard();
  await send([]);
  startLoop();
}

function renderBuildPrompt(msg) {
  const fresh = /Build the board first/.test(msg), changed = /changed since/.test(msg);
  $("boardBody").innerHTML = `<div class="board-empty">
    <div style="font-size:16px;color:var(--text)">${changed ? "The board needs building again" : fresh ? "Try the design on a virtual board" : /build failed/.test(msg) ? "The board could not be built" : "The board isn't running"}</div>
    <div class="dim">${fresh ? `The board turns the design's ports into switches, buttons, LEDs and displays, and runs it live.
      Building it compiles ${esc(S.module)} with Verilator, which takes a few seconds the first time.` : esc(msg)}</div>
    <button class="primary" onclick="buildBoard()">Build board</button></div>`;
  renderBar();
}

function buildBoard() {
  const params = {};
  document.querySelectorAll("#boardParams input").forEach((i) => {
    const v = parseInt(i.value, 10);
    if (!Number.isNaN(v)) params[i.dataset.p] = v;
  });
  stopLoop();
  runAction("board", { lang: BD.lang, params });
}
function boardBuilt(j) {   // called by finishRun
  if (j.ok && S.tab === "board") startBoard();
  else if (j.ok) BD.spec = null;
  else if (S.tab === "board" && !j.stages.some((s) => s.state === "cancelled")) {
    BD.spec = null; BD.err = "build failed";
    renderBuildPrompt("The build failed: the error is in Output below. Fix it, then build again.");
  }
}

// ---------------------------------------------------------------- the top bar
function renderBar() {
  const s = BD.spec;
  const clocked = !!(s && s.clock);
  $("boardParams").innerHTML = s && Object.keys(s.defaults).length ? Object.keys(s.defaults).map((k) =>
    `<label title="Parameter ${esc(k)} (default ${s.defaults[k]}). Change it, then press Build board.">${esc(k)}
      <input type="number" data-p="${esc(k)}" value="${BD.params[k] ?? s.defaults[k]}" min="0"></label>`).join("") : "";
  ["bRun", "bStep", "bStepN", "bSpeed", "bCycle", "bRec"].forEach((id) => ($(id).hidden = !clocked));
  $("bRun").textContent = BD.running ? "❚❚ Pause" : "▶ Run";
  $("bRun").classList.toggle("primary", !BD.running);
  $("bSpeed").innerHTML = SPEEDS.map((v) => `<option value="${v}" ${v === BD.speed ? "selected" : ""}>${fmtSpeed(v)} cycles/s</option>`).join("");
  $("bRec").classList.toggle("rec-on", BD.rec);
  $("bShowWaves").hidden = !BD.recorded || BD.rec;
  $("bCycle").textContent = `cycle ${BD.cycle.toLocaleString()}`;
}
$("boardLang").addEventListener("click", (e) => {
  if (!e.target.dataset.v || e.target.dataset.v === BD.lang) return;
  BD.lang = e.target.dataset.v; drawBoard();
});
$("boardBuild").addEventListener("click", buildBoard);
$("bRun").addEventListener("click", () => { BD.running = !BD.running; BD.acc = 0; renderBar(); });
$("bStep").addEventListener("click", () => {
  const n = Math.max(1, Math.min(1e6, parseInt($("bStepN").value, 10) || 1));
  BD.running = false; renderBar();
  queueStep(n);
});
$("bSpeed").addEventListener("change", (e) => { BD.speed = +e.target.value; BD.acc = 0; });
$("bRec").addEventListener("click", async () => {
  BD.rec = !BD.rec;
  if (BD.rec) BD.recorded = true;
  renderBar();
  $("bShowWaves").hidden = true;   // until the board has closed the file
  while (BD.inflight) await sleep(20);
  await send([BD.rec ? "t on" : "t off"]);
});
$("bShowWaves").addEventListener("click", () => showWaves(`board-${BD.lang}`));

// ---------------------------------------------------------------- widgets
function bitsOf(v, w) { return Array.from({ length: w }, (_, k) => (v >> BigInt(w - 1 - k)) & 1n); }

function inputWidget(p) {
  const i = inIdx(p.name), v = BD.vals[p.name] ?? 0n, max = (1n << BigInt(p.width)) - 1n;
  const label = `<div class="bw-name">${esc(p.label || p.name)}${p.width > 1 ? `<span class="dim">[${p.width - 1}:0]</span>` : ""}</div>`;
  switch (p.widget) {
    case "reset":
      return `<div class="bw">${label}<button class="b-reset" data-reset="1" title="Hold to keep the design in reset">Reset</button></div>`;
    case "button": case "pulse":
      return `<div class="bw">${label}<button class="b-push" data-${p.widget}="${i}" title="${p.widget === "pulse" ? "One clock cycle per press" : "High while you hold it"}">${p.widget === "pulse" ? "Pulse" : "Press"}</button></div>`;
    case "loop":
      return `<div class="bw">${label}<span class="dim">← wired to ${esc(p.from)}</span></div>`;
    case "choice":
      return `<div class="bw">${label}<select data-choice="${i}">${(p.choices || []).map((c, k) =>
        `<option value="${k}" ${BigInt(k) === v ? "selected" : ""}>${k}: ${esc(c)}</option>`).join("")}</select></div>`;
    case "slider":
      return `<div class="bw">${label}<div class="b-row"><input type="range" min="0" max="${max}" value="${v}" data-slider="${i}">
        <input type="number" class="b-num" min="0" max="${max}" value="${v}" data-num="${i}"></div></div>`;
    case "uart_in":
      return `<div class="bw bw-wide">${label}<div class="b-row"><input class="b-text" data-uart-text="${i}" placeholder="Type text to send on ${esc(p.name)}">
        <button class="small" data-uart-send="${i}">Send</button></div><div class="dim b-sending" data-sending="1"></div></div>`;
    case "switch":
      return `<div class="bw">${label}<button class="b-switch ${v ? "on" : ""}" data-bit="${i}:0" role="switch" aria-checked="${!!v}"><span></span></button></div>`;
    default: {   // switches: one per bit (MSB first) and the number
      const sw = p.width <= 16 ? `<div class="b-bits">${bitsOf(v, p.width).map((b, k) =>
        `<button class="b-switch small-sw ${b ? "on" : ""}" data-bit="${i}:${p.width - 1 - k}" title="bit ${p.width - 1 - k}"><span></span></button>`).join("")}</div>` : "";
      return `<div class="bw bw-wide">${label}${sw}<div class="b-row"><input type="number" class="b-num" min="0" max="${max}" value="${v}" data-num="${i}">
        <span class="dim" data-hexof="${i}">0x${v.toString(16)}</span></div></div>`;
    }
  }
}

function outputWidget(p) {
  const o = outIdx(p.name);
  const label = `<div class="bw-name">${esc(p.label || p.name)}${p.width > 1 ? `<span class="dim">[${p.width - 1}:0]</span>` : ""}</div>`;
  let body;
  if (p.widget === "seven_seg") body = sevenSeg(o);
  else if (p.widget === "traffic") body = `<div class="b-traffic" data-traffic="${o}"><i class="r"></i><i class="y"></i><i class="g"></i></div>`;
  else if (p.width === 1) body = `<div class="b-row"><i class="b-led" data-led="${o}"></i><span class="dim b-count" data-count="${o}" title="Times it went from 0 to 1"></span></div>`;
  else body = `<div class="b-leds" data-leds="${o}">${"<i class='b-led sm'></i>".repeat(Math.min(p.width, 32))}</div>
    <div class="b-val" data-val="${o}"></div>`;
  let extra = "";
  if (p.uart) extra = `<div class="b-term-h dim">read as serial data (UART):</div><pre class="b-term" data-term="${o}"></pre>`;
  if (p.capture) extra = `<div class="b-term-h dim">each value when ${esc(p.capture)} was 1:</div><pre class="b-term" data-cap="${o}"></pre>`;
  const wide = extra || (p.width > 1 && !["seven_seg", "traffic"].includes(p.widget));
  return `<div class="bw ${wide ? "bw-wide" : ""}">${label}${body}${extra}</div>`;
}

function sevenSeg(o) {   // seg = {g,f,e,d,c,b,a}
  const seg = { a: "M14 6h32l-5 6H19z", b: "M48 8v30l-6-4V14z", c: "M48 42v30l-6-6V46z", d: "M14 74h32l-5-6H19z",
    e: "M12 42v30l6-6V46z", f: "M12 8v30l6-4V14z", g: "M14 40l5-4h22l5 4-5 4H19z" };
  return `<svg class="b-7seg" viewBox="0 0 60 80" data-seg="${o}">${"abcdefg".split("").map((k) =>
    `<path d="${seg[k]}" data-s="${k}"/>`).join("")}</svg>`;
}

function renderBoard() {
  renderBar();
  const s = BD.spec;
  if (!s) return;
  const ins = s.ports.filter((p) => p.dir === "in" && p.widget !== "clock");
  const outs = s.ports.filter((p) => p.dir === "out");
  const extras = (s.extras || []).map((x) => x.widget === "uart_send" ? `<div class="bw bw-wide">
      <div class="bw-name">Send text through ${esc(x.data)} / ${esc(x.start)}</div>
      <div class="b-row"><input class="b-text" id="bTxText" placeholder="Type text, then Send"><button class="small" id="bTxSend">Send</button></div>
      <div class="dim" id="bTxLeft"></div></div>` : "").join("");
  const lang = s.lang === "vhdl" ? `<div class="dim b-foot">VHDL runs as GHDL synthesizes it, which is what an FPGA would run: simulation-only code such as <code>report</code> is left out.</div>` : "";
  $("boardBody").innerHTML = `
    ${s.note ? `<div class="b-note">${esc(s.note)}</div>` : ""}
    <div class="b-panels">
      <section class="b-panel"><h4>Inputs</h4><div class="b-grid">${ins.map(inputWidget).join("") || `<span class="dim">none besides the clock</span>`}${extras}</div></section>
      <section class="b-panel"><h4>Outputs</h4><div class="b-grid">${outs.map(outputWidget).join("")}</div></section>
    </div>
    <div class="dim b-foot">${s.clock ? `Clock: <b>${esc(s.clock)}</b>, driven by Run and Step above.` : "No clock: the outputs follow the inputs straight away."}
      ${s.reset ? ` Reset: <b>${esc(s.reset.name)}</b> (active ${s.reset.active ? "high" : "low"}), held at the start.` : ""}
      Parameters: ${Object.entries(s.params).map(([k, v]) => `${esc(k)}=${v}`).join(", ") || "none"}.</div>${lang}`;
  paintOutputs(null);
}

// Input events (one listener for the whole board).
const bBody = $("boardBody");
bBody.addEventListener("click", (e) => {
  const t = e.target.closest("button");
  if (!t || !BD.spec) return;
  if (t.dataset.bit) {
    const [i, bit] = t.dataset.bit.split(":").map(Number);
    const name = BD.spec.inputs[i];
    setInput(name, BD.vals[name] ^ (1n << BigInt(bit)));
  } else if (t.dataset.pulse) {
    const name = BD.spec.inputs[+t.dataset.pulse];
    BD.queue.push(`s ${hex(+t.dataset.pulse)} 1`, "c 1", `s ${hex(+t.dataset.pulse)} 0`);
    BD.vals[name] = 0n;
  } else if (t.dataset.uartSend) {
    const box = bBody.querySelector(`[data-uart-text="${t.dataset.uartSend}"]`);
    for (const b of new TextEncoder().encode(box.value + "\n")) BD.queue.push(`w ${hex(b)}`);
    box.value = "";
  } else if (t.id === "bTxSend") {
    BD.txq.push(...new TextEncoder().encode($("bTxText").value + "\n"));
    $("bTxText").value = "";
  }
});
bBody.addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  if (e.target.dataset.uartText) bBody.querySelector(`[data-uart-send="${e.target.dataset.uartText}"]`).click();
  if (e.target.id === "bTxText") $("bTxSend").click();
});
bBody.addEventListener("input", (e) => {
  const t = e.target, i = t.dataset.slider ?? t.dataset.num ?? t.dataset.choice;
  if (i === undefined || !BD.spec) return;
  const name = BD.spec.inputs[+i], p = portOf(name);
  let v;
  try { v = BigInt(t.value || 0); } catch { return; }
  const max = (1n << BigInt(p.width)) - 1n;
  if (v < 0n) v = 0n;
  if (v > max) v = max;
  setInput(name, v, t);
});
function press(t, down) {   // reset and push buttons: active while held
  if (!BD.spec || (t.dataset.reset === undefined && t.dataset.button === undefined)) return;
  if (t.classList.contains("down") === down) return;
  t.classList.toggle("down", down);
  if (t.dataset.reset) { if (down) pressReset(true); else releaseReset(); return; }
  const i = +t.dataset.button, name = BD.spec.inputs[i], p = portOf(name);
  BD.vals[name] = down ? 1n : 0n;
  BD.queue.push(`s ${hex(i)} ${down ? 1 : 0}`);
  if (p.bounce) BD.queue.push(`b ${hex(i)} ${hex(p.bounce)}`);
}
bBody.addEventListener("pointerdown", (e) => { const t = e.target.closest("button"); if (t) press(t, true); });
["pointerup", "pointerleave", "pointercancel"].forEach((ev) =>
  bBody.addEventListener(ev, (e) => { const t = e.target.closest && e.target.closest("button"); if (t) press(t, false); }, true));

function setInput(name, v, from) {
  BD.vals[name] = v;
  const i = inIdx(name);
  BD.queue.push(`s ${hex(i)} ${hex(v)}`);
  // Keep the other controls for this input in step.
  bBody.querySelectorAll(`[data-bit^="${i}:"]`).forEach((b) => {
    const on = (v >> BigInt(b.dataset.bit.split(":")[1])) & 1n;
    b.classList.toggle("on", !!on); b.setAttribute("aria-checked", !!on);
  });
  bBody.querySelectorAll(`[data-num="${i}"], [data-slider="${i}"]`).forEach((x) => { if (x !== from) x.value = v.toString(); });
  const h = bBody.querySelector(`[data-hexof="${i}"]`);
  if (h) h.textContent = `0x${v.toString(16)}`;
}

function pressReset(hold) {
  const r = BD.spec && BD.spec.reset;
  if (!r) return;
  const i = hex(inIdx(r.name));
  BD.queue.push(`s ${i} ${r.active}`);
  BD.rises = {}; BD.term = {}; BD.cap = {};
  if (!hold) BD.queue.push(BD.spec.clock ? "c 2" : "e", `s ${i} ${r.active ? 0 : 1}`);
  BD.vals[r.name] = BigInt(hold ? r.active : 1 - r.active);
}
function releaseReset() {
  const r = BD.spec && BD.spec.reset;
  if (!r) return;
  BD.queue.push(`s ${hex(inIdx(r.name))} ${r.active ? 0 : 1}`);
  BD.vals[r.name] = BigInt(1 - r.active);
}

// ---------------------------------------------------------------- the run loop
function queueStep(n) { BD.queue.push(`c ${hex(n)}`); }
function startLoop() {
  stopLoop();
  BD.timer = setInterval(tick, 33);
}
function stopLoop() { if (BD.timer) clearInterval(BD.timer); BD.timer = null; }

async function tick() {
  if (S.tab !== "board" || !BD.spec || BD.key !== boardKey()) { stopLoop(); return; }
  if (BD.inflight || S.busy) return;
  const cmds = BD.queue.splice(0);
  let n = 0;
  if (BD.running && BD.spec.clock) {
    BD.acc += BD.speed * 0.033;
    n = Math.floor(BD.acc); BD.acc -= n;
  }
  // Text to send through uart_tx: one character whenever it isn't busy.
  const tx = (BD.spec.extras || []).find((x) => x.widget === "uart_send");
  if (tx && BD.txq.length && n > 0 && BD.out.length && BD.out[outIdx(tx.busy)] === 0n && !cmds.some((c) => c.startsWith("c "))) {
    const b = BD.txq.shift();
    cmds.push(`s ${hex(inIdx(tx.data))} ${hex(b)}`, `s ${hex(inIdx(tx.start))} 1`, "c 1", `s ${hex(inIdx(tx.start))} 0`);
    n -= 1;
  }
  if (n > 0) cmds.push(`c ${hex(n)}`);
  if (cmds.length && !cmds[cmds.length - 1].startsWith("c ")) cmds.push("e");   // settle the logic after a change
  if (!cmds.length) return;
  await send(cmds);
}

async function send(cmds) {
  BD.inflight = true;
  try {
    for (let k = 0; k < cmds.length || k === 0; k += 300) {
      const r = await api("/api/board/cmd", { cmds: cmds.slice(k, k + 300) });
      paintOutputs(r);
    }
  } catch (err) {
    stopLoop(); BD.running = false; BD.err = err.message;
    renderBuildPrompt(err.message);
  } finally {
    BD.inflight = false;
  }
}

function paintOutputs(r) {
  const s = BD.spec;
  if (!s) return;
  const dc = r ? Math.max(0, r.cycle - BD.prevCycle) : 0;
  if (r) {
    BD.out = r.out.map((h) => BigInt("0x" + h));
    BD.prevCycle = BD.cycle = r.cycle;
    r.rise.forEach((n, o) => (BD.rises[o] = (BD.rises[o] || 0) + n));
    for (const [o, txt] of Object.entries(r.uart || {})) BD.term[o] = (BD.term[o] || "") + txt;
    for (const [o, txt] of Object.entries(r.cap || {})) BD.cap[o] = (BD.cap[o] || "") + txt;
    if (r.rec_stopped && BD.rec) { BD.rec = false; toast("Recording stopped after 200,000 cycles, to keep the waves easy to open."); }
    if (!r.recording && BD.rec && !r.rec_stopped) BD.rec = false;
    $("bCycle").textContent = `cycle ${BD.cycle.toLocaleString()}`;
    const sending = bBody.querySelector("[data-sending]");
    if (sending) sending.textContent = r.sending ? `sending… ${r.sending} byte${r.sending === 1 ? "" : "s"} to go` : "";
    const left = $("bTxLeft");
    if (left) left.textContent = BD.txq.length ? `${BD.txq.length} character${BD.txq.length === 1 ? "" : "s"} waiting` : "";
    $("bShowWaves").hidden = !BD.recorded || BD.rec;
    $("bRec").classList.toggle("rec-on", BD.rec);
  }
  s.outputs.forEach((name, o) => {
    const v = BD.out[o] ?? 0n, p = portOf(name);
    if (p.width === 1) {
      const led = bBody.querySelector(`[data-led="${o}"]`);
      if (led) {
        // Running: brightness = share of the cycles it was on (so PWM dims and fast pulses still show).
        const on = r && dc > 1 ? r.hi[o] / dc : Number(v);
        led.style.opacity = on > 0 ? Math.max(0.12, Math.min(1, on)) : "";
        led.classList.toggle("on", on > 0);
      }
      const cnt = bBody.querySelector(`[data-count="${o}"]`);
      if (cnt) cnt.textContent = BD.rises[o] ? `↑ ${BD.rises[o].toLocaleString()}` : "";
    }
    const leds = bBody.querySelector(`[data-leds="${o}"]`);
    if (leds) [...leds.children].forEach((d, k) => d.classList.toggle("on", !!((v >> BigInt(Math.min(p.width, 32) - 1 - k)) & 1n)));
    const val = bBody.querySelector(`[data-val="${o}"]`);
    if (val) {
      const signed = v >> BigInt(p.width - 1) ? v - (1n << BigInt(p.width)) : v;
      val.innerHTML = `<b>0x${v.toString(16)}</b> <span class="dim">= ${v}${signed !== v ? ` (signed ${signed})` : ""}</span>`;
    }
    const seg = bBody.querySelector(`[data-seg="${o}"]`);
    if (seg) seg.querySelectorAll("path").forEach((pa) => pa.classList.toggle("on", !!((v >> BigInt("abcdefg".indexOf(pa.dataset.s))) & 1n)));
    const tl = bBody.querySelector(`[data-traffic="${o}"]`);
    if (tl) { tl.querySelector(".r").classList.toggle("on", !!(v & 4n)); tl.querySelector(".y").classList.toggle("on", !!(v & 2n)); tl.querySelector(".g").classList.toggle("on", !!(v & 1n)); }
    const term = bBody.querySelector(`[data-term="${o}"]`);
    if (term) term.textContent = bytesText(BD.term[o] || "");
    const cap = bBody.querySelector(`[data-cap="${o}"]`);
    if (cap) cap.textContent = p.text ? bytesText(BD.cap[o] || "") : (BD.cap[o] || "").trim().split(/\s+/).filter(Boolean).map((h) => "0x" + h).join(" ");
    if (term || cap) { const el = term || cap; el.scrollTop = el.scrollHeight; }
  });
}

// "48 69 0a" -> "Hi\n"; bytes that aren't printable show as [0x..], a bad stop bit as [!].
function bytesText(hexes) {
  let out = "";
  for (const h of hexes.trim().split(/\s+/).filter(Boolean)) {
    const bad = h.endsWith("!"), c = parseInt(h, 16);
    out += (c >= 32 && c < 127) || c === 10 ? String.fromCharCode(c) : `[0x${c.toString(16).padStart(2, "0")}]`;
    if (bad) out += "[!]";
  }
  return out.slice(-2000);
}
