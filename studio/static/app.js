"use strict";
// HDL Studio front end: plain JavaScript, no build step. Talks to studio/server.py.

const $ = (id) => document.getElementById(id);
const TOKEN = document.querySelector('meta[name="studio-token"]').content;
const LINE_H = 20;
const S = {
  modules: [], module: null, tab: "sv", files: {}, problems: [], status: {}, cov: {},
  ai: null, busy: null, outRaw: "", lastRunLog: "", chat: [], chatJob: null, filter: "",
};
const TAB_LANG = { sv: "sv", vhdl: "vhdl", test: "py", uvmsv: "sv", uvmpy: "py" };
const FILE_TABS = Object.keys(TAB_LANG);
const LANG_NAME = { sv: "SystemVerilog", vhdl: "VHDL" };

// ---------------------------------------------------------------- helpers
async function api(path, body) {
  const opts = { headers: { "X-Studio-Token": TOKEN } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let r;
  try { r = await fetch(path, opts); }
  catch { throw new Error("HDL Studio server is not running. Start it again with studio.cmd."); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function toast(msg, bad = false, ms = 3500) {
  const t = $("toast");
  t.textContent = msg; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => (t.hidden = true), ms);
}
function pathFor(module, tab) {
  return { sv: `sv/${module}.sv`, vhdl: `vhdl/${module}.vhd`, test: `cocotb/test_${module}.py`,
    uvmsv: `uvm/${module}_uvm.sv`, uvmpy: `uvm/${module}_uvm.py` }[tab];
}
function tabOfPath(path) { return path.startsWith("uvm/") ? (path.endsWith(".sv") ? "uvmsv" : "uvmpy") : path.startsWith("sv/") ? "sv" : path.startsWith("vhdl/") ? "vhdl" : "test"; }
const curLang = () => (S.tab === "vhdl" ? "vhdl" : S.tab === "sv" || S.tab === "uvmsv" ? "sv" : (S.lastLang || "sv"));

// ---------------------------------------------------------------- syntax highlighting
const WORDS = {
  sv: {
    k: "module endmodule input output inout parameter localparam always always_ff always_comb always_latch assign begin end if else case casez casex endcase default for while repeat forever posedge negedge or and not typedef enum struct packed union function endfunction task endtask return generate endgenerate genvar initial final interface endinterface modport package endpackage import automatic static assert property endproperty disable iff unique priority",
    t: "logic wire reg bit byte int integer shortint longint signed unsigned void string real time",
  },
  vhdl: {
    k: "library use entity is port generic end architecture of begin signal variable constant type subtype process if then elsif else case when others for loop while generate in out inout buffer downto to array record function procedure return component map all and or not xor nand nor xnor null wait until after report severity assert package body range select with on exit next",
    t: "std_logic std_logic_vector std_ulogic unsigned signed natural integer positive boolean bit bit_vector string real time rising_edge falling_edge resize to_unsigned to_signed to_integer",
  },
  py: {
    k: "def class return if elif else for while in not and or is import from as with try except finally raise assert async await yield lambda pass break continue global nonlocal",
    t: "None True False int str list dict range len print",
  },
};
for (const l in WORDS) for (const g in WORDS[l]) WORDS[l][g] = new Set(WORDS[l][g].split(" "));
const TOKENS = {
  sv: /(\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|("(?:\\.|[^"\\\n])*")|(\d*'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+|'[01xXzZ]|\b\d[\d_]*(?:\.\d+)?\b)|(`\w+|\$\w+)|([A-Za-z_]\w*)/g,
  vhdl: /(--[^\n]*)|("[^"\n]*")|([xXbBoO]"[0-9a-fA-F_]*"|'[01xXzZuUwWlLhH-]'|\b\d[\d_]*(?:\.\d+)?\b)|(<=|=>|:=)|([A-Za-z_]\w*)/g,
  py: /(#[^\n]*)|("""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|[rbfRBF]{0,2}"(?:\\.|[^"\\\n])*"|[rbfRBF]{0,2}'(?:\\.|[^'\\\n])*')|(\b0x[0-9a-fA-F_]+\b|\b\d[\d_]*(?:\.\d+)?\b)|(@[\w.]+)|([A-Za-z_]\w*)/g,
};
function highlight(text, lang) {
  const re = TOKENS[lang], words = WORDS[lang];
  re.lastIndex = 0;
  let out = "", last = 0, m;
  while ((m = re.exec(text))) {
    out += esc(text.slice(last, m.index));
    const tok = esc(m[0]);
    if (m[1]) out += `<span class="c">${tok}</span>`;
    else if (m[2]) out += `<span class="s">${tok}</span>`;
    else if (m[3]) out += `<span class="n">${tok}</span>`;
    else if (m[4]) out += `<span class="${lang === "vhdl" ? "p" : "d"}">${tok}</span>`;
    else {
      const w = lang === "vhdl" ? m[0].toLowerCase() : m[0];
      out += words.k.has(w) ? `<span class="k">${tok}</span>` : words.t.has(w) ? `<span class="t">${tok}</span>` : tok;
    }
    last = re.lastIndex;
  }
  return out + esc(text.slice(last)) + "\n ";
}

// ---------------------------------------------------------------- editor
const code = $("code"), hl = $("hl"), gutter = $("gutter");
const VIEW_TABS = ["schem", "waves", "board"];   // tabs that show a drawing instead of a file
function currentFile() { return S.module && !VIEW_TABS.includes(S.tab) ? S.files[pathFor(S.module, S.tab)] : null; }

function renderEditor() {
  const f = currentFile();
  const empty = $("emptyFile");
  $("schem").hidden = !(S.module && S.tab === "schem");
  $("waves").hidden = !(S.module && S.tab === "waves");
  $("board").hidden = !(S.module && S.tab === "board");
  if (S.module && VIEW_TABS.includes(S.tab)) { empty.hidden = true; return; }
  if (!S.module) {
    empty.hidden = false;
    empty.innerHTML = `<div style="font-size:18px;color:var(--text)">Welcome to HDL Studio</div>
      <div>Pick a module on the left to open it, or create your own.</div>
      <button class="primary" onclick="newModuleDialog()">+ New module</button>`;
    return;
  }
  if (!f) { empty.hidden = false; empty.textContent = "Loading..."; return; }
  if (!f.exists && !f.content && !f.dirty) {
    empty.hidden = false;
    const other = S.tab === "sv" ? "vhdl" : "sv";
    empty.innerHTML = S.tab === "test"
      ? `<div><b>${esc(S.module)}</b> has no test yet.</div><div>A test drives the inputs and checks the outputs. You can ask the AI: "Write a cocotb test for this module".</div>
         <button onclick="startEmptyFile()">Start an empty test file</button>`
      : `<div><b>${esc(S.module)}</b> has no ${LANG_NAME[S.tab]} version yet.</div>
         <div>Let the AI translate it from the ${LANG_NAME[other]} file (it's kept only if it passes the same test), or write it yourself.</div>
         <div style="display:flex;gap:8px"><button class="primary" onclick="portTo('${S.tab}')">Translate with AI</button>
         <button onclick="startEmptyFile()">Write it myself</button></div>`;
    return;
  }
  empty.hidden = true;
  if (code.value !== f.content) code.value = f.content;
  paint();
}
function startEmptyFile() {
  const f = currentFile();
  f.dirty = true; f.content = f.content || "";
  renderEditor(); code.focus(); updateSaveState();
}
function paint() {
  const f = currentFile();
  if (!f) return;
  hl.innerHTML = highlight(code.value, TAB_LANG[S.tab]);
  const n = code.value.split("\n").length;
  const path = pathFor(S.module, S.tab);
  const errs = {};
  for (const p of S.problems) if (p.path === path) (errs[p.line] ||= []).push(p.msg);
  // Coverage colours, only while the file is as it was measured (edits move the lines).
  const cov = S.cov[path], lc = cov && cov.lines && !f.dirty && !cov.stale && !cov.hidden ? cov : null;
  let g = "";
  for (let i = 1; i <= n; i++) {
    if (errs[i]) { g += `<div class="err" title="${esc(errs[i].join("\n"))}">${i}</div>`; continue; }
    const c = lc && lc.lines[i], br = lc && lc.branches[i];
    if (c === undefined || c === null) { g += `<div>${i}</div>`; continue; }
    const part = c && br && br.some((x) => !x) && br.some((x) => x);
    const tip = !c ? "Never ran in the test" : part ? `Ran ${c} times, but a branch or condition here only went one way`
      : `Ran ${c} time${c === 1 ? "" : "s"}`;
    g += `<div class="${!c ? "cov-miss" : part ? "cov-part" : "cov-hit"}" title="${tip}">${i}</div>`;
  }
  gutter.innerHTML = g + "<div></div>";
  syncScroll();
}
function syncScroll() {
  hl.scrollTop = code.scrollTop; hl.scrollLeft = code.scrollLeft; gutter.scrollTop = code.scrollTop;
}
code.addEventListener("scroll", syncScroll);
code.addEventListener("input", () => {
  const f = currentFile();
  if (!f) return;
  f.content = code.value; f.dirty = f.content !== f.saved;
  paint(); updateSaveState();
});
code.addEventListener("keydown", (e) => {
  if (e.key === "Tab" && !e.ctrlKey && !e.altKey) {
    e.preventDefault();
    document.execCommand("insertText", false, TAB_LANG[S.tab] === "py" ? "    " : "  ");
  } else if (e.key === "Enter" && !e.ctrlKey && !e.shiftKey) {
    const before = code.value.slice(0, code.selectionStart);
    const indent = before.slice(before.lastIndexOf("\n") + 1).match(/^[ \t]*/)[0];
    if (indent) { e.preventDefault(); document.execCommand("insertText", false, "\n" + indent); }
  }
});
function jumpTo(path, line) {
  const tab = tabOfPath(path);
  const m = path.match(/uvm\/(\w+)_uvm\.|\b(?:sv|vhdl)\/(\w+)\.|cocotb\/test_(\w+)\./);
  const mod = m && (m[1] || m[2] || m[3]);
  const go = () => {
    const lines = code.value.split("\n");
    const start = lines.slice(0, line - 1).reduce((a, l) => a + l.length + 1, 0);
    code.focus();
    code.setSelectionRange(start, start + (lines[line - 1] || "").length);
    code.scrollTop = Math.max(0, (line - 1) * LINE_H - code.clientHeight / 3);
    syncScroll();
  };
  if (mod && mod !== S.module) openModule(mod, tab).then(go);
  else { switchTab(tab).then(go); }
}

async function loadFile(path) {
  if (S.files[path]) return S.files[path];
  const d = await api(`/api/file?path=${encodeURIComponent(path)}`);
  return (S.files[path] = { content: d.content, saved: d.content, exists: d.exists, dirty: false });
}
async function reloadFromDisk(module) {
  for (const t of FILE_TABS) {
    const p = pathFor(module, t);
    if (S.files[p] && S.files[p].dirty) continue;
    delete S.files[p];
  }
  if (module === S.module) await switchTab(S.tab);
}
async function saveFile(path) {
  const f = S.files[path];
  if (!f || !f.dirty) return;
  await api("/api/file", { path, content: f.content });
  f.saved = f.content; f.dirty = false; f.exists = true;
}
async function saveModule() {
  if (!S.module) return;
  const paths = FILE_TABS.map((t) => pathFor(S.module, t));
  for (const p of paths) await saveFile(p);
  updateSaveState(); updateTabs(); refreshModules();
}
function updateSaveState() {
  const f = currentFile(), el = $("saveState");
  // The dots on the tabs, also when a drawing tab (Schematic, Waves, Board) is open.
  document.querySelectorAll(".tab").forEach((b) => {
    const p = S.module && S.files[pathFor(S.module, b.dataset.tab)];
    b.textContent = b.textContent.replace(/ ●$/, "") + (p && p.dirty ? " ●" : "");
  });
  if (!f) { el.textContent = ""; return; }
  el.textContent = f.dirty ? "Unsaved changes" : f.exists ? "Saved" : "";
  el.className = "save-state" + (f.dirty ? " dirty" : "");
}
function updateTabs() {
  const m = S.modules.find((x) => x.name === S.module);
  document.querySelectorAll(".tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === S.tab);
    b.setAttribute("aria-selected", b.dataset.tab === S.tab);
    if (b.dataset.tab.startsWith("uvm")) b.hidden = !(m && m[b.dataset.tab]);
    if (VIEW_TABS.includes(b.dataset.tab)) { b.hidden = !m; return; }
    const f = S.module && S.files[pathFor(S.module, b.dataset.tab)];
    const has = m && m[b.dataset.tab];
    b.style.opacity = has || (f && f.dirty) ? 1 : 0.55;
  });
  $("btnUvm").hidden = !(m && (m.uvmsv || m.uvmpy));
  $("moduleTitle").innerHTML = S.module ? `<b>${esc(S.module)}</b>${m && m.about ? `<span class="about">${esc(m.about)}</span>` : ""}` : "No module open";
  $("qPort").textContent = curLang() === "vhdl" ? "Translate to SV" : "Translate to VHDL";
}
async function switchTab(tab) {
  S.tab = tab;
  if (tab === "sv" || tab === "vhdl") S.lastLang = tab;
  updateTabs();
  if (tab === "schem") { renderEditor(); updateSaveState(); if (S.module) await drawSchematic(); return; }
  if (tab === "waves") { renderEditor(); updateSaveState(); if (S.module) await drawWaves(); return; }
  if (tab === "board") { renderEditor(); updateSaveState(); if (S.module) await drawBoard(); return; }
  if (S.module) await loadFile(pathFor(S.module, tab));
  if (S.module && (tab === "sv" || tab === "vhdl") && !(pathFor(S.module, tab) in S.cov)) loadCoverage(S.module, tab);
  renderEditor(); updateSaveState();
  code.scrollTop = 0; syncScroll();
}
async function openModule(name, tab) {
  S.module = name;
  localStorage.setItem("hdlstudio.module", name);
  const m = S.modules.find((x) => x.name === name);
  if (!tab && (S.tab === "test" || VIEW_TABS.includes(S.tab) || (m && m[S.tab]))) tab = S.tab;
  if (!tab && S.tab.startsWith("uvm")) tab = "sv";
  if (!tab) tab = m && !m[S.tab] && m[S.tab === "sv" ? "vhdl" : "sv"] ? (S.tab === "sv" ? "vhdl" : "sv") : S.tab;
  renderModules();
  await switchTab(tab);
}
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

// ---------------------------------------------------------------- modules
async function refreshState() {
  const st = await api("/api/state");
  S.modules = st.modules; S.ai = st.ai;
  const n = st.errors_open;
  $("errCount").textContent = n; $("errCount").className = "badge" + (n ? " hot" : "");
  $("aiBadge").textContent = `${st.ai.providers[st.ai.provider].label} · ${st.ai.model}`;
  renderModules(); updateTabs();
  return st;
}
const refreshModules = () => refreshState().catch(() => {});
function renderModules() {
  const ul = $("moduleList");
  const items = S.modules.filter((m) => `${m.name} ${m.about} ${m.uvmsv || m.uvmpy ? "uvm" : ""}`.toLowerCase().includes(S.filter.toLowerCase()));
  let level = null;
  ul.innerHTML = items.map((m) => {
    const st = S.status[m.name] || "";
    const head = m.level !== level ? `<li class="level">${esc(m.level)}</li>` : "";
    level = m.level;
    return `${head}<li data-name="${esc(m.name)}" class="${m.name === S.module ? "active" : ""}" tabindex="0" title="${esc(m.about)}">
      <span class="dot ${st}" title="${st === "ok" ? "last run passed" : st === "fail" ? "last run failed" : ""}"></span>${esc(m.name)}
      <span class="tags"><span class="tag ${m.sv ? "on" : ""}" title="SystemVerilog">SV</span><span class="tag ${m.vhdl ? "on" : ""}" title="VHDL">VHD</span><span class="tag ${m.test ? "on" : ""}" title="Test">T</span>${m.uvmsv || m.uvmpy ? `<span class="tag on" title="Has a UVM testbench">UVM</span>` : ""}</span></li>`;
  }).join("") || `<li style="color:var(--dim);cursor:default">No modules match.</li>`;
}
$("moduleList").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-name]");
  if (li) openModule(li.dataset.name);
});
$("moduleList").addEventListener("keydown", (e) => {
  const li = e.target.closest("li[data-name]");
  if (li && e.key === "Enter") openModule(li.dataset.name);
});
$("filter").addEventListener("input", (e) => { S.filter = e.target.value.trim(); renderModules(); });

// ---------------------------------------------------------------- output
// Icarus prints this for correct code; it never causes a failure.
const HARMLESS = /sorry: constant selects in always_\* processes/;
const LOC = /\b(sv|vhdl|cocotb|uvm)[\\/]([A-Za-z]\w*\.(?:sv|vhd|py))(?:", line |:|\()(\d+)/g;
function lineClass(l) {
  if (/^=== .* ===$/.test(l)) return "l-head";
  if (/^\(.*\)$/.test(l) || /^\[Saved|^\[\d+ saved/.test(l) || HARMLESS.test(l)) return "l-note";
  if (/^UVM_(ERROR|FATAL|WARNING|INFO) :/.test(l)) return /^UVM_(ERROR|FATAL) :\s+[1-9]/.test(l) ? "l-bad" : "";
  if (/^  PASS  /.test(l) || /functional coverage/.test(l)) return "l-ok";
  if (/FAIL=[1-9]|\bFAIL\b(?!=)|error|AssertionError|NOT FIXED|NOT PORTED|still fails|Traceback|FAILED|latch(es)?: [1-9]/i.test(l) && !/FAIL=0\b.*$/.test(l)) return "l-bad";
  if (/\bPASS\b|PASS=|FIXED:|PORTED:|\.\.\. ok$|all passed|passes/.test(l)) return "l-ok";
  if (/warning|NOTE/i.test(l)) return "l-warn";
  return "";
}
function parseProblems(text) {
  const out = [];
  const lines = text.split("\n");
  lines.forEach((line, i) => {
    if (HARMLESS.test(line)) return;
    LOC.lastIndex = 0;
    let m;
    while ((m = LOC.exec(line))) {
      // A traceback frame says where; the explanation is on the following lines (the assertion).
      const msg = m[0].includes("line") ? lines.slice(i, i + 4).find((l) => /Error|assert/i.test(l)) || line : line;
      out.push({ path: `${m[1]}/${m[2]}`, line: +m[3], msg: msg.trim().slice(0, 400), bad: lineClass(line) === "l-bad" || m[0].includes("line") });
    }
  });
  return out.sort((a, b) => b.bad - a.bad);
}
function renderOutput(extraHtml = "") {
  const out = $("output");
  const atBottom = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
  // A carriage return rewrites the line (progress counters): keep only the last version.
  const lines = S.outRaw.split("\n").slice(-4000).map((l) => l.slice(l.lastIndexOf("\r") + 1));
  out.innerHTML = lines.map((l) => {
    let html = "", last = 0, m;
    LOC.lastIndex = 0;
    while ((m = LOC.exec(l))) {
      html += esc(l.slice(last, m.index)) +
        `<a class="loc" data-path="${m[1]}/${m[2]}" data-line="${m[3]}" title="Open at line ${m[3]}">${esc(m[0])}</a>`;
      last = LOC.lastIndex;
    }
    html += esc(l.slice(last));
    const c = lineClass(l);
    return c ? `<span class="${c}">${html}</span>` : html;
  }).join("\n") + extraHtml;
  if (atBottom || extraHtml) out.scrollTop = out.scrollHeight;
}
$("output").addEventListener("click", (e) => {
  const a = e.target.closest("a.loc");
  if (a) jumpTo(a.dataset.path, +a.dataset.line);
});
$("btnClear").addEventListener("click", () => {
  S.outRaw = ""; $("output").innerHTML = ""; $("stages").innerHTML = ""; S.problems = []; paint();
});
function renderStages(stages) {
  $("stages").innerHTML = (stages || []).map((s) => {
    const icon = { ok: "✓ ", fail: "✕ ", running: "◌ ", cancelled: "■ " }[s.state] || "";
    return `<span class="stage ${s.state}">${icon}${esc(s.name)}</span>`;
  }).join("");
}

// ---------------------------------------------------------------- running
const RUN_BUTTONS = ["btnRun", "btnCheck", "btnSynth", "btnTest", "btnUvm", "btnWave", "btnCov", "btnProve", "boardBuild", "qFix", "qPort", "btnNew"];
function setBusy(job) {
  S.busy = job;
  RUN_BUTTONS.forEach((id) => ($(id).disabled = !!job));
  $("btnStop").hidden = !job;
}
async function runAction(action, extra = {}) {
  if (S.busy) return toast("Wait for the current run to finish, or press Stop.");
  if (action !== "new" && !S.module) return toast("Open a module first.");
  const lang = extra.lang || curLang();
  try {
    if (action !== "new") await saveModule();
    const { job } = await api("/api/run", { action, module: S.module, lang, ...extra });
    setBusy(job);
    S.outRaw = ""; S.problems = []; paint();
    const title = { run: "Run", check: "Check", synth: "Synthesis", test: "Test", uvm: "UVM test", wave: "Waveform", coverage: "Coverage", formal: "Prove", board: "Build board", fix: "AI fix", port: "AI translate", new: "New module" }[action];
    S.outRaw = `${title}: ${extra.name || S.module}${action === "new" ? "" : ` (${LANG_NAME[lang]})`}\n`;
    renderOutput();
    let since = 0, j;
    for (;;) {
      j = await api(`/api/job?id=${job}&since=${since}`);
      since = j.next; S.outRaw += j.text;
      renderStages(j.stages); renderOutput();
      if (j.done) break;
      await sleep(300);
    }
    finishRun(action, lang, j, extra);
  } catch (err) {
    toast(err.message, true, 6000);
  } finally {
    setBusy(null);
    refreshModules();
  }
}
function finishRun(action, lang, j, extra) {
  S.lastRunLog = S.outRaw;
  S.lastRunLang = action === "port" ? extra.to : lang;
  S.problems = parseProblems(S.outRaw);
  const failed = j.stages.find((s) => s.state === "fail");
  let banner = "";
  // Every test and UVM run records a waveform; a failure can be shown at the moment it happened.
  const ranSim = j.stages.some((s) => (s.name === "Test" || s.name === "UVM test") && (s.state === "ok" || s.state === "fail"));
  const waveSrc = ranSim ? waveSourceFor(action, lang, extra.flavor) : null;
  const failAt = waveSrc && !j.ok ? failureTime(S.outRaw) : null;
  if (waveSrc && S.tab === "waves") showWaves(waveSrc, failAt);
  else if (action === "wave" && waveSrc) showWaves(waveSrc, failAt);
  if (action === "board") {
    const first = S.problems[0];
    renderOutput(j.ok ? `<div class="banner ok">✓ Board built. ${S.tab === "board" ? "" : `<button class="small" onclick="switchTab('board')">Open the Board tab</button>`}</div>`
      : `<div class="banner bad">✕ The board could not be built.
        ${first ? `<button class="small" onclick="jumpTo('${first.path}', ${first.line})">Go to ${esc(first.path)}:${first.line}</button>` : ""}
        <button class="small" onclick="quickExplain()">Explain with AI</button></div>`);
    boardBuilt(j); return;
  }
  if (action === "formal" && !j.stages.some((s) => s.state === "cancelled")) {
    S.status[S.module] = j.ok ? "ok" : "fail";
    showFormal(S.module, j).then((shown) => { if (!shown) renderOutput(`<div class="banner bad">✕ Prove failed.</div>`); });
    renderModules(); paint(); return;
  }
  if (action === "coverage" && j.ok) { renderOutput(""); showCoverage(S.module, lang, true); renderModules(); return; }
  if (["run", "check", "synth", "test", "uvm", "wave", "coverage"].includes(action)) {
    S.status[S.module] = j.ok ? "ok" : "fail";
    if (j.ok) {
      banner = `<div class="banner ok">✓ ${action === "run" ? "All steps passed." : "Passed."}${j.resolved ? ` ${j.resolved} saved error(s) marked fixed.` : ""}</div>`;
    } else if (failed) {
      const first = S.problems[0];
      banner = `<div class="banner bad">✕ ${esc(failed.name)} failed.
        ${first ? `<button class="small" onclick="jumpTo('${first.path}', ${first.line})">Go to ${esc(first.path)}:${first.line}</button>` : ""}
        ${waveSrc ? `<button class="small" onclick="showWaves('${waveSrc}', ${failAt})">${failAt != null ? `Show in waves at ${fmtTime(failAt)}` : "Show waves"}</button>` : ""}
        <button class="small" onclick="quickExplain()">Explain with AI</button>
        ${action === "uvm" ? "" : `<button class="small" onclick="quickFix()">Fix it (verified)</button>`}
        ${j.error_id ? `<button class="small ghost" onclick="openErrors()">Saved in Errors</button>` : ""}</div>`;
    }
  } else if (action === "fix" || action === "port" || action === "new") {
    banner = j.ok ? `<div class="banner ok">✓ Done. ${action === "new" ? "Your new module is open." : "The file in the editor was updated from disk."}</div>`
      : `<div class="banner bad">✕ ${action === "new" ? "Could not create the module." : "The AI's change did not pass, so your files were left as they were."}</div>`;
    const mod = action === "new" ? extra.name : S.module;
    refreshState().then(async () => {
      if (action === "new" && j.ok) { await openModule(mod, "sv"); return; }
      await reloadFromDisk(mod);
      if (action === "port" && j.ok) switchTab(extra.to);
    });
  }
  renderOutput(banner);
  renderModules(); paint();
}
// UVM: on a UVM tab, run that testbench. Elsewhere follow the design language: the SystemVerilog UVM
// testbench for SV, the Python one for VHDL.
function runUvm() {
  const m = S.modules.find((x) => x.name === S.module);
  if (!m) return toast("Open a module first.");
  const lang = curLang();
  const flavor = S.tab === "uvmsv" ? "sv" : S.tab === "uvmpy" || (lang === "vhdl" && m.uvmpy) || !m.uvmsv ? "py" : "sv";
  runAction("uvm", { flavor, lang: flavor === "sv" ? "sv" : lang });
}
const runMain = () => (S.tab.startsWith("uvm") ? runUvm() : runAction("run"));
$("btnRun").addEventListener("click", runMain);
$("btnUvm").addEventListener("click", runUvm);
$("btnCheck").addEventListener("click", () => runAction("check"));
$("btnSynth").addEventListener("click", () => runAction("synth"));
$("btnTest").addEventListener("click", () => runAction("test"));
$("btnWave").addEventListener("click", () => runAction("wave"));
$("btnCov").addEventListener("click", () => runAction("coverage"));
$("btnProve").addEventListener("click", () => runAction("formal", { lang: "sv" }));
$("btnStop").addEventListener("click", () => S.busy && api("/api/cancel", { job: S.busy }));
$("btnSave").addEventListener("click", () => saveModule().then(() => toast("Saved")).catch((e) => toast(e.message, true)));
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.key.toLowerCase() === "s") { e.preventDefault(); $("btnSave").click(); }
  if (e.ctrlKey && e.key === "Enter") { e.preventDefault(); runMain(); }
  if (e.key === "Escape" && !$("modal").hidden) closeModal();
});
window.addEventListener("beforeunload", (e) => {
  if (Object.values(S.files).some((f) => f.dirty)) { e.preventDefault(); e.returnValue = ""; }
});

// ---------------------------------------------------------------- modal dialogs
function openModal(title, html) {
  $("modalTitle").textContent = title; $("modalBody").innerHTML = html; $("modal").hidden = false;
  const first = $("modalBody").querySelector("input, textarea, button");
  if (first) first.focus();
}
function closeModal() { $("modal").hidden = true; }
$("modalClose").addEventListener("click", closeModal);
$("modal").addEventListener("mousedown", (e) => { if (e.target === $("modal")) closeModal(); });

function newModuleDialog() {
  openModal("New module", `
    <p class="note">Creates <b>sv/&lt;name&gt;.sv</b>, <b>vhdl/&lt;name&gt;.vhd</b> and a test. They start as a small register
      (stores <code>d</code> into <code>q</code> when <code>en</code> is 1) that already passes, so you can change it step by step.</p>
    <label for="newName">Name (letters, digits and _; start with a letter)</label>
    <input type="text" id="newName" placeholder="e.g. pwm, debounce, traffic_light" autocomplete="off">
    <div id="newErr" class="note" style="color:var(--bad)"></div>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px">
      <button onclick="closeModal()">Cancel</button><button class="primary" id="newGo">Create</button></div>`);
  const go = () => {
    const name = $("newName").value.trim();
    if (!/^[A-Za-z][A-Za-z0-9_]{0,40}$/.test(name)) { $("newErr").textContent = "Use letters, digits and _, starting with a letter."; return; }
    if (S.modules.some((m) => m.name === name)) { $("newErr").textContent = "A module with that name exists."; return; }
    closeModal(); runAction("new", { name });
  };
  $("newGo").onclick = go;
  $("newName").addEventListener("keydown", (e) => e.key === "Enter" && go());
}
$("btnNew").addEventListener("click", newModuleDialog);

// ---------- settings
async function openSettings() {
  const st = await refreshState();
  const ai = st.ai;
  const blocks = Object.entries(ai.providers).map(([id, p]) => `
    <div class="prov ${id === ai.provider ? "sel" : ""}" data-p="${id}">
      <label class="prov-head" style="margin:0;color:var(--text)"><input type="radio" name="prov" value="${id}" ${id === ai.provider ? "checked" : ""}>
        ${esc(p.label)} <span class="state">${id === "ollama" ? "free, runs on your GPU, private" : p.has_key ? "key saved ✓" : "needs an API key"}</span></label>
      ${p.needs_key ? `<label for="key_${id}">API key ${p.key_env ? `(or set ${p.key_env})` : ""}</label>
        <div class="row"><input type="password" id="key_${id}" placeholder="${p.has_key ? "saved - type to replace" : "paste your key"}" autocomplete="off">
        ${p.has_key ? `<button class="small" data-clear="${id}">Remove</button>` : ""}</div>` : ""}
      <label for="model_${id}">Model</label>
      <div class="row"><input type="text" id="model_${id}" value="${esc(p.model)}" list="list_${id}" autocomplete="off">
        <datalist id="list_${id}"></datalist><button class="small" data-load="${id}">List models</button></div>
      <div class="note" id="msg_${id}"></div>
    </div>`).join("");
  openModal("AI settings", `
    <p class="note">Pick which AI helps you. <b>Local AI</b> keeps your code on this PC. <b>Claude, OpenAI and Gemini</b> send the open
      module and its output to that company and need a paid API key from their website.</p>
    ${blocks}
    <p class="note">Keys are saved on this PC in <code>${esc(ai.settings_file)}</code> (outside the project, so they are never uploaded to GitHub).</p>
    <div style="display:flex;justify-content:flex-end;gap:8px"><button onclick="closeModal()">Cancel</button><button class="primary" id="setSave">Save</button></div>`);
  const body = $("modalBody");
  body.addEventListener("change", (e) => {
    if (e.target.name === "prov") body.querySelectorAll(".prov").forEach((d) => d.classList.toggle("sel", d.dataset.p === e.target.value));
  });
  body.querySelectorAll("[data-load]").forEach((b) => (b.onclick = async () => {
    const id = b.dataset.load, msg = $(`msg_${id}`);
    const typed = $(`key_${id}`) && $(`key_${id}`).value.trim();
    if (typed) await api("/api/settings", { keys: { [id]: typed } }).catch(() => {});
    msg.textContent = "Loading..."; msg.style.color = "";
    const d = await api(`/api/models?provider=${id}`).catch((e) => ({ models: [], error: e.message }));
    $(`list_${id}`).innerHTML = d.models.map((m) => `<option value="${esc(m)}">`).join("");
    msg.textContent = d.error ? d.error : `${d.models.length} models available. Click the Model box to choose one.`;
    msg.style.color = d.error ? "var(--bad)" : "var(--ok)";
  }));
  body.querySelectorAll("[data-clear]").forEach((b) => (b.onclick = async () => {
    await api("/api/settings", { keys: { [b.dataset.clear]: "__clear__" } });
    toast("Key removed"); openSettings();
  }));
  $("setSave").onclick = async () => {
    const provider = body.querySelector('input[name="prov"]:checked').value;
    const models = {}, keys = {};
    for (const id of Object.keys(ai.providers)) {
      models[id] = $(`model_${id}`).value.trim();
      if ($(`key_${id}`)) keys[id] = $(`key_${id}`).value.trim();
    }
    if (ai.providers[provider].needs_key && !ai.providers[provider].has_key && !keys[provider]) {
      $(`msg_${provider}`).textContent = "Enter an API key for this provider first."; $(`msg_${provider}`).style.color = "var(--bad)"; return;
    }
    try { await api("/api/settings", { provider, models, keys }); closeModal(); refreshState(); toast("AI settings saved"); }
    catch (e) { toast(e.message, true); }
  };
}
$("btnSettings").addEventListener("click", openSettings);
$("aiBadge").addEventListener("click", openSettings);

// ---------- saved errors
async function openErrors(showFixed = false) {
  const items = await api("/api/errors");
  const list = items.filter((e) => showFixed || e.status === "open");
  const rows = list.map((e) => `<tr>
      <td class="st-${e.status}">${e.status}</td>
      <td><b>${esc(e.module)}</b><br><span class="note">${LANG_NAME[e.lang]} · ${esc(e.stage)}</span></td>
      <td class="sum">${esc(e.summary)}</td>
      <td class="note">${esc(e.last_seen)}${e.count > 1 ? `<br>x${e.count}` : ""}</td>
      <td><div class="btns">
        <button class="small" data-a="open" data-id="${esc(e.id)}">Open</button>
        <button class="small" data-a="ask" data-id="${esc(e.id)}">Ask AI</button>
        <button class="small" data-a="copy" data-id="${esc(e.id)}" title="Copy a request you can paste into Claude Code">Copy for Claude Code</button>
        <button class="small ghost" data-a="${e.status === "open" ? "fixed" : "open-again"}" data-id="${esc(e.id)}">${e.status === "open" ? "Mark fixed" : "Reopen"}</button>
        <button class="small ghost" data-a="delete" data-id="${esc(e.id)}">Delete</button></div></td></tr>`).join("");
  openModal("Saved errors", `
    <p class="note">Every failed Check, Synthesis or Test is saved here (and as a file in the <code>errors</code> folder), so you can come back
      to it later. Errors are marked fixed automatically when the same step passes again.</p>
    <label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="showFixed" ${showFixed ? "checked" : ""}> Show fixed errors too</label>
    ${list.length ? `<table class="err-table"><tr><th>Status</th><th>Module</th><th>What went wrong</th><th>When</th><th></th></tr>${rows}</table>`
      : `<p>No ${showFixed ? "" : "open "}errors. ✓</p>`}`);
  $("showFixed").onchange = (e) => openErrors(e.target.checked);
  $("modalBody").querySelectorAll("button[data-a]").forEach((b) => (b.onclick = async () => {
    const id = b.dataset.id, e = items.find((x) => x.id === id);
    if (b.dataset.a === "open" || b.dataset.a === "ask") {
      const d = await api(`/api/error?id=${encodeURIComponent(id)}`);
      closeModal();
      await openModule(e.module, e.lang);
      const log = d.markdown.split("## Tool output (trimmed)")[1]?.split("## Source when it failed")[0] || d.markdown;
      S.outRaw = `Saved error ${id}\n${log.replace(/```text\n?|```/g, "").trim()}\n`;
      S.lastRunLog = S.outRaw; S.lastRunLang = e.lang; S.problems = parseProblems(S.outRaw);
      renderStages([{ name: e.stage, state: e.status === "open" ? "fail" : "ok" }]);
      renderOutput(); paint();
      if (b.dataset.a === "ask") quickExplain();
    } else if (b.dataset.a === "copy") {
      const d = await api(`/api/error?id=${encodeURIComponent(id)}`);
      await navigator.clipboard.writeText(`Fix the saved HDL Studio error in ${d.path}`);
      toast("Copied. Paste it into Claude Code.");
    } else {
      const status = { fixed: "fixed", "open-again": "open", delete: "delete" }[b.dataset.a];
      await api("/api/error", { id, status });
      refreshState(); openErrors($("showFixed").checked);
    }
  }));
}
$("btnErrors").addEventListener("click", () => openErrors());

// ---------------------------------------------------------------- AI assistant
function md(src) {
  const parts = src.split("```");
  let html = "";
  parts.forEach((part, i) => {
    if (i % 2) {
      const nl = part.indexOf("\n");
      const lang = (nl < 0 ? part : part.slice(0, nl)).trim().toLowerCase();
      const body = nl < 0 ? "" : part.slice(nl + 1).replace(/\n$/, "");
      let target = /^(systemverilog|sv|verilog)$/.test(lang) ? "sv" : /^vhdl$/.test(lang) ? "vhdl" : /^(python|py)$/.test(lang) ? "test" : "";
      // Replacing a whole file only makes sense for a whole file, not a one-line snippet.
      const whole = { sv: /\bmodule\b[\s\S]*\bendmodule\b/, vhdl: /\bentity\b[\s\S]*\barchitecture\b/i, test: /cocotb/ };
      if (target && !whole[target].test(body)) target = "";
      if (target === "sv" && /\buvm_pkg\b/.test(body)) target = "uvmsv";  // a UVM testbench, not the design
      if (/^(python|py)$/.test(lang) && /\bpyuvm\b/.test(body)) target = "uvmpy";
      const id = `cb${md.n = (md.n || 0) + 1}`;
      md.blocks[id] = body;
      const closed = i < parts.length - 1;
      html += `<pre><code>${esc(body)}</code></pre>` + (closed ? `<div class="code-actions">
        ${target ? `<button class="small" data-apply="${id}" data-target="${target}">Put in ${{ test: "Test", uvmsv: "UVM (SV)", uvmpy: "UVM (Python)" }[target] || LANG_NAME[target]} tab</button>` : ""}
        <button class="small ghost" data-copy="${id}">Copy</button></div>` : "");
    } else {
      const blocks = esc(part).split(/\n{2,}/);
      html += blocks.map((b) => {
        let t = b.trim();
        if (!t) return "";
        t = t.replace(/`([^`\n]+)`/g, "<code>$1</code>").replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");
        if (/^#{1,4} /.test(t)) return `<p><b>${t.replace(/^#+ /, "")}</b></p>`;
        if (/^(\s*([-*]|\d+\.) .*(\n|$))+$/.test(t)) {
          const ordered = /^\s*\d+\./.test(t);
          const lis = t.split("\n").map((l) => `<li>${l.replace(/^\s*([-*]|\d+\.) /, "")}</li>`).join("");
          return ordered ? `<ol>${lis}</ol>` : `<ul>${lis}</ul>`;
        }
        return `<p>${t.replace(/\n/g, "<br>")}</p>`;
      }).join("");
    }
  });
  return html;
}
md.blocks = {};

function renderChat() {
  const box = $("chat");
  if (!S.chat.length) {
    const ai = S.ai ? `${S.ai.providers[S.ai.provider].label} (${S.ai.model})` : "the AI";
    box.innerHTML = `<div class="msg note">Ask a question about your design, or use the buttons above. You're using <b>${esc(ai)}</b>.
      <br><br>Tip: <b>Fix it (verified)</b> is the safest way to let the AI change your code: the change is kept only if your tests pass.
      Chat answers are not checked, so test any code you take from them.</div>`;
    return;
  }
  box.innerHTML = S.chat.map((m, i) => m.role === "user"
    ? `<div class="msg user">${esc(m.content)}</div>`
    : `<div class="msg assistant ${m.pending && i === S.chat.length - 1 ? "typing" : ""}">${m.content ? md(m.content) : m.pending ? "<span class='note'>Thinking...</span>" : ""}</div>`).join("");
  box.scrollTop = box.scrollHeight;
}
$("chat").addEventListener("click", async (e) => {
  const a = e.target.closest("[data-apply]"), c = e.target.closest("[data-copy]");
  if (c) { await navigator.clipboard.writeText(md.blocks[c.dataset.copy]); toast("Copied"); }
  if (a) {
    if (!S.module) return toast("Open or create a module first (+ New on the left).", true);
    const target = a.dataset.target, path = pathFor(S.module, target);
    const f = await loadFile(path);
    f.content = md.blocks[a.dataset.apply].replace(/\s*$/, "\n"); f.dirty = f.content !== f.saved;
    await switchTab(target);
    code.value = f.content; paint(); updateSaveState();
    toast("Put in the editor (not saved yet). Press ▶ Run to save and test it.", false, 5000);
  }
});
async function sendChat(text) {
  text = text.trim();
  if (!text || S.chatJob) return;
  S.chat.push({ role: "user", content: text });
  const reply = { role: "assistant", content: "", pending: true };
  S.chat.push(reply);
  renderChat();
  const context = {};
  if ($("ctxToggle").checked && S.module) {
    context.module = S.module; context.lang = curLang(); context.files = {};
    const focus = S.lastRunLog ? (S.lastRunLang || curLang()) : null;
    const mentionsOther = /translat|port|vhdl|systemverilog|\bsv\b|both/i.test(text);
    for (const t of ["sv", "vhdl", "test"]) {
      if (focus && t !== "test" && t !== focus && !mentionsOther) continue;
      const f = await loadFile(pathFor(S.module, t)).catch(() => null);
      if (f && (f.exists || f.dirty)) context.files[pathFor(S.module, t)] = f.content;
    }
    if (S.tab.startsWith("uvm")) {
      const f = await loadFile(pathFor(S.module, S.tab)).catch(() => null);
      if (f) context.files[pathFor(S.module, S.tab)] = f.content;
    }
    if (S.lastRunLog) { context.log = S.lastRunLog.slice(-20000); context.run_lang = S.lastRunLang; }
  }
  $("btnSend").textContent = "Stop";
  try {
    const history = S.chat.filter((m) => !m.pending).map(({ role, content }) => ({ role, content }));
    const { job } = await api("/api/chat", { messages: history, context });
    S.chatJob = job;
    let since = 0;
    for (;;) {
      const j = await api(`/api/job?id=${job}&since=${since}`);
      since = j.next; reply.content += j.text; renderChat();
      if (j.done) break;
      await sleep(150);
    }
  } catch (err) {
    reply.content += `\n\n**Error:** ${err.message}`;
  } finally {
    reply.pending = false; S.chatJob = null; $("btnSend").textContent = "Send"; renderChat();
  }
}
$("chatForm").addEventListener("submit", (e) => {
  e.preventDefault();
  if (S.chatJob) { api("/api/cancel", { job: S.chatJob }); return; }
  const t = $("chatInput").value; $("chatInput").value = ""; sendChat(t);
});
$("chatInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("chatForm").requestSubmit(); }
});
$("btnChatClear").addEventListener("click", () => { if (!S.chatJob) { S.chat = []; renderChat(); } });

function quickExplain() {
  if (!S.module) return toast("Open a module first.");
  if (!S.lastRunLog) return toast("Press ▶ Run first, so there is output to explain.");
  $("ctxToggle").checked = true;
  sendChat("Explain the last failure in plain words: what went wrong, where (file and line), and the smallest fix.");
}
function quickFix() {
  if (!S.module) return toast("Open a module first.");
  const lang = curLang(), file = pathFor(S.module, lang);
  const ai = S.ai ? `${S.ai.providers[S.ai.provider].label} (${S.ai.model})` : "the AI";
  openModal("Fix it (verified)", `
    <p>${esc(ai)} will look at the failure and edit <b>${esc(file)}</b> or its test.</p>
    <p class="note">The change is kept <b>only if Check, Synthesis and Test all pass</b> afterwards. Otherwise your file is put back
      exactly as it was. It tries up to 3 times; this can take a few minutes. A backup is kept in <code>build/ai/backup</code>.</p>
    <div style="display:flex;justify-content:flex-end;gap:8px"><button onclick="closeModal()">Cancel</button><button class="primary" id="fixGo">Start</button></div>`);
  $("fixGo").onclick = () => { closeModal(); runAction("fix", { lang }); };
}
function portTo(to) {
  if (!S.module) return toast("Open a module first.");
  const m = S.modules.find((x) => x.name === S.module);
  const from = to === "sv" ? "vhdl" : "sv";
  if (!m[from]) return toast(`There is no ${LANG_NAME[from]} file to translate from.`, true);
  const exists = m[to];
  openModal(`Translate to ${LANG_NAME[to]}`, `
    <p>The AI will write <b>${esc(pathFor(S.module, to))}</b> from the ${LANG_NAME[from]} file.</p>
    <p class="note">It's kept only if it passes Check, has the same number of flip-flops, and passes the same test.
      ${exists ? "<b>The existing file will be replaced</b> if the translation passes; it's backed up in <code>build/ai/backup</code> and restored if it fails." : ""}</p>
    <div style="display:flex;justify-content:flex-end;gap:8px"><button onclick="closeModal()">Cancel</button><button class="primary" id="portGo">Translate</button></div>`);
  $("portGo").onclick = () => { closeModal(); runAction("port", { lang: from, to }); };
}
$("qExplain").addEventListener("click", quickExplain);
$("qFix").addEventListener("click", quickFix);
$("qPort").addEventListener("click", () => portTo(curLang() === "vhdl" ? "sv" : "vhdl"));
$("qWrite").addEventListener("click", () => {
  const name = S.module || "my_module";
  $("chatInput").value = `Write a SystemVerilog module named ${name} that ... (describe what it should do, its inputs and outputs).\n` +
    `Also give the matching VHDL version and a cocotb test, each as a complete file.`;
  $("chatInput").focus();
  $("chatInput").setSelectionRange($("chatInput").value.indexOf("..."), $("chatInput").value.indexOf("...") + 3);
});

// ---------------------------------------------------------------- coverage
async function loadCoverage(module, lang) {
  const path = pathFor(module, lang);
  S.cov[path] = null;
  const d = await api(`/api/coverage?module=${module}&lang=${lang}`).catch(() => null);
  if (!d || d.none) return null;
  S.cov[path] = d;
  if (S.module === module && pathFor(S.module, S.tab) === path) paint();
  return d;
}
const pctTxt = (v) => (v == null ? "–" : `${v}%`);
function covLevel(v) { return v == null ? "" : v >= 95 ? "good" : v >= 75 ? "fair" : "poor"; }
// After a coverage run: colour the editor and summarise what the test never exercised.
async function showCoverage(module, lang, fromRun) {
  const d = await loadCoverage(module, lang);
  if (!d) return;
  if (fromRun && S.tab !== lang && S.module === module) await switchTab(lang);
  const s = d.summary, file = d.file;
  const tiles = [["lines", "Lines run"], ["branches", "Branches and conditions"], ["toggle", "Bits toggled"], ["states", "States visited"]]
    .filter(([k]) => k in s && s[k] != null)
    .map(([k, label]) => `<div class="cov-tile ${covLevel(s[k])}"><b>${pctTxt(s[k])}</b><span>${label}</span></div>`).join("");
  const src = (S.files[file] && S.files[file].content || "").split("\n");
  const miss = d.lines ? Object.entries(d.lines).filter(([, c]) => !c).map(([n]) => +n) : [];
  const part = d.branches ? Object.entries(d.branches).filter(([, v]) => v.some((x) => !x) && v.some((x) => x)).map(([n]) => +n) : [];
  const item = (n, why) => `<li><a class="loc" data-path="${file}" data-line="${n}">${esc(file)}:${n}</a> <code>${esc((src[n - 1] || "").trim().slice(0, 90))}</code>${why ? ` <span class="dim">${why}</span>` : ""}</li>`;
  const isDefault = (n) => /^\s*default\b/.test(src[n - 1] || "");
  let html = `<div class="cov-report"><div class="cov-head">Coverage of <b>${esc(file)}</b> <span class="dim">from ${esc(d.source)}</span></div><div class="cov-tiles">${tiles}</div>`;
  if (miss.length) html += `<div class="cov-sec">Lines that never ran (red in the editor):</div><ul>${miss.map((n) => item(n, isDefault(n) ? "a default case: often unreachable on purpose" : "")).join("")}</ul>`;
  if (part.length) html += `<div class="cov-sec">Branches or conditions that only went one way (yellow):</div><ul>${part.map((n) => item(n)).join("")}</ul>`;
  const bits = d.toggle.flatMap((t) => (t.missed.length ? [`${t.name}${t.bits > 1 ? `[${t.missed.length === t.bits ? `${t.bits - 1}:0` : t.missed.join(",")}]` : ""}`] : []));
  if (bits.length) {
    const reset = d.toggle.some((t) => /^(rst|rst_n|reset|reset_n)$/.test(t.name) && t.missed.length);
    html += `<div class="cov-sec">Bits that never went both 0→1 and 1→0:</div><div class="cov-bits">${bits.map(esc).join(", ")}</div>` +
      (reset ? `<div class="dim">Reset only happened at the start: the test never resets the design while it is running.</div>` : "");
  }
  for (const f of d.fsm.filter((f) => f.missed.length))
    html += `<div class="cov-sec">States of <code>${esc(f.name)}</code> never visited: ${f.missed.map(esc).join(", ")}</div>`;
  if (d.replay && d.replay.mismatches)
    html += `<div class="cov-warn">The replay did not behave like the test (${esc(d.replay.first || "")}), so the line counts may be off.</div>`;
  if (!d.lines) html += `<div class="dim">Line coverage is for SystemVerilog only (GHDL here can't count lines). Open the SystemVerilog tab and press Coverage to see lines and branches.</div>`;
  if (!miss.length && !part.length && !bits.length && !d.fsm.some((f) => f.missed.length))
    html += `<div class="cov-sec ok">The test exercised everything that was measured.</div>`;
  html += `<div class="cov-actions">${d.lines ? `<button class="small" onclick="toggleCoverage('${file}')">Hide colours</button>` : ""}
    <span class="dim">Coverage shows what the test reached, not whether the results were right: that's the test's job.</span></div></div>`;
  renderOutput(html);
  paint();
}
function toggleCoverage(path) {
  const c = S.cov[path]; if (!c) return;
  c.hidden = !c.hidden; paint();
  toast(c.hidden ? "Coverage colours hidden." : "Coverage colours shown.");
}

// ---------------------------------------------------------------- formal verification
// After Prove: list each rule (proven, broken, not proven) and each goal, with links to the
// line and to the waveform of the counterexample or of the goal. Returns false if there is no result.
async function showFormal(module, job) {
  const d = await api(`/api/formal?module=${module}`).catch(() => null);
  if (!d || d.none || d.stale) {
    const first = S.problems[0];
    if (!first) return false;
    renderOutput(`<div class="banner bad">✕ Prove failed. <button class="small" onclick="jumpTo('${first.path}', ${first.line})">Go to ${esc(first.path)}:${first.line}</button>
      <button class="small" onclick="quickExplain()">Explain with AI</button></div>`);
    return true;
  }
  const file = d.file, n = (s) => d.rules.filter((r) => r.status === s).length;
  const reached = d.covers.filter((c) => c.reached).length;
  const tiles = [[n("proven"), "proven", "good"], [n("broken"), "broken", n("broken") ? "poor" : ""],
    [n("unproven"), "not proven", n("unproven") ? "fair" : ""], [`${reached}/${d.covers.length}`, "goals reached", reached === d.covers.length ? "good" : "fair"]]
    .map(([v, l, c]) => `<div class="cov-tile ${c}"><b>${v}</b><span>${l}</span></div>`).join("");
  const params = Object.entries(d.params).map(([k, v]) => `${k}=${v}`).join(", ");
  const link = (x) => x.line ? `<a class="loc" data-path="${file}" data-line="${x.line}">${esc(x.name)}</a>` : esc(x.name);
  const icon = { proven: `<span class="f-ok">✓</span>`, broken: `<span class="f-bad">✕</span>`, unproven: `<span class="f-warn">?</span>` };
  const t = (step) => (step || 0) * 1e7;   // the solver's trace: one clock cycle per 10 ns
  const rules = d.rules.map((r) => `<li>${icon[r.status]} ${link(r)}
      ${r.status === "broken" ? `<span class="f-bad">breaks after ${r.step} clock cycle${r.step === 1 ? "" : "s"}</span>
        ${r.trace ? `<button class="small" onclick="showWaves('formal-${r.name}', ${t(r.step)})">Show in waves</button>` : ""}` : ""}
      ${r.stuck ? `<span class="dim">the proof got stuck here</span>` : ""}</li>`).join("");
  const goals = d.covers.map((c) => `<li>${c.reached ? `<span class="f-ok">◎</span>` : `<span class="f-warn">○</span>`} ${link(c)}
      ${c.reached ? `<span class="dim">reached in ${c.step} cycles</span> ${c.trace ? `<button class="small" onclick="showWaves('formal-${c.name}', ${t(c.step)})">Show in waves</button>` : ""}`
        : `<span class="f-warn">not reached within ${d.depth} cycles</span>`}</li>`).join("");
  let html = `<div class="cov-report"><div class="cov-head">Formal verification of <b>${esc(file)}</b>
    <span class="dim">${params ? `with ${esc(params)}, ` : ""}searching up to ${d.depth} clock cycles, ${d.seconds} s</span></div>
    <div class="cov-tiles">${tiles}</div>`;
  if (rules) html += `<div class="cov-sec">Rules (assert)</div><ul class="f-list">${rules}</ul>`;
  if (goals) html += `<div class="cov-sec">Goals (cover): inputs that reach each one</div><ul class="f-list">${goals}</ul>`;
  if (n("broken")) html += `<div class="dim">A broken rule comes with the shortest inputs that break it. Open the waves, find what goes wrong in the
    last cycles, then fix the design (or the rule, if the rule is what's wrong).</div>`;
  if (n("unproven")) html += `<div class="cov-warn">Not proven: nothing broke within ${d.depth} cycles, but the proof didn't close. Usually a
    helper rule is missing: one that says which states the design can really be in (see the README).</div>`;
  if (!n("broken") && !n("unproven") && d.rules.length) html += `<div class="cov-sec ok">Every rule holds for every possible input sequence, not only the ones a test tries${params ? ` (with ${esc(params)})` : ""}.</div>`;
  if (curLang() === "vhdl") html += `<div class="dim">Formal verification runs on the SystemVerilog version: the rules are at the end of ${esc(file)}.</div>`;
  html += `</div>`;
  if (!job.ok && job.error_id) html += `<div class="banner bad">✕ A rule is broken. <button class="small" onclick="quickExplain()">Explain with AI</button>
    <button class="small ghost" onclick="openErrors()">Saved in Errors</button></div>`;
  renderOutput(html);
  return true;
}

// ---------------------------------------------------------------- schematic
const SCH = { view: "blocks", params: {}, key: "", zoom: 1, w: 0, h: 0, data: null, seq: 0 };
async function drawSchematic() {
  const m = S.modules.find((x) => x.name === S.module), box = $("schemBox");
  if (!m) return;
  const lang = m[curLang()] ? curLang() : m.sv ? "sv" : "vhdl";
  S.lastLang = lang;
  if (SCH.key !== S.module + lang) { SCH.key = S.module + lang; SCH.params = {}; }
  const mark = (id, v) => document.querySelectorAll(`#${id} button`).forEach((b) => {
    b.classList.toggle("on", b.dataset.v === v); b.setAttribute("aria-pressed", b.dataset.v === v);
  });
  mark("schemLang", lang); mark("schemView", SCH.view);
  $("schemLang").querySelectorAll("button").forEach((b) => (b.disabled = !m[b.dataset.v]));
  const seq = ++SCH.seq;
  box.innerHTML = `<div class="wait">Drawing...</div>`; $("schemNote").textContent = "";
  let d;
  try {
    await saveModule();
    const q = new URLSearchParams({ module: S.module, lang, view: SCH.view, ...SCH.params });
    d = await api(`/api/schematic?${q}`);
  } catch (e) { d = { problem: e.message, params: {}, defaults: {} }; }
  if (seq !== SCH.seq) return;  // another drawing was asked for meanwhile
  SCH.data = d;
  $("schemParams").innerHTML = Object.entries(d.params).map(([k, v]) =>
    `<label title="Try a small value to get a smaller drawing. Your file is not changed. Default: ${d.defaults[k]}">${esc(k)}
      <input type="number" min="1" max="999999" value="${v}" data-p="${esc(k)}"></label>`).join("");
  if (d.problem) { box.innerHTML = `<div class="problem">${esc(d.problem)}</div>`; return; }
  box.innerHTML = d.svg;
  const svg = box.querySelector("svg");
  SCH.w = svg.viewBox.baseVal.width; SCH.h = svg.viewBox.baseVal.height;
  fitSchematic();
  $("schemNote").textContent = `${d.summary}.  Thick wires carry several bits. Point at a wire or part for its name` +
    (lang === "sv" && box.querySelector("[data-src]") ? "; click a part to see its line of code." : ".");
}
function zoomTo(z, cx, cy) {
  const box = $("schemBox"), svg = box.querySelector("svg");
  if (!svg) return;
  z = Math.min(4, Math.max(0.05, z));
  cx ??= box.clientWidth / 2; cy ??= box.clientHeight / 2;
  const x = (box.scrollLeft + cx) / SCH.zoom, y = (box.scrollTop + cy) / SCH.zoom;
  SCH.zoom = z;
  svg.setAttribute("width", SCH.w * z); svg.setAttribute("height", SCH.h * z);
  box.scrollLeft = x * z - cx; box.scrollTop = y * z - cy;
}
function fitSchematic() {
  const box = $("schemBox");
  // Never so small that nothing can be read: large drawings start at the left and scroll
  zoomTo(Math.max(0.7, Math.min(1.3, (box.clientWidth - 6) / SCH.w, (box.clientHeight - 6) / SCH.h)));
  box.scrollLeft = 0; box.scrollTop = 0;
}
$("zoomIn").addEventListener("click", () => zoomTo(SCH.zoom * 1.25));
$("zoomOut").addEventListener("click", () => zoomTo(SCH.zoom / 1.25));
$("zoomFit").addEventListener("click", fitSchematic);
$("schemBox").addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return;
  e.preventDefault();
  const r = $("schemBox").getBoundingClientRect();
  zoomTo(SCH.zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15), e.clientX - r.left, e.clientY - r.top);
}, { passive: false });
{
  let drag = null;
  $("schemBox").addEventListener("mousedown", (e) => {
    const b = $("schemBox");
    if (e.button === 0) drag = { x: e.clientX, y: e.clientY, l: b.scrollLeft, t: b.scrollTop, moved: false };
  });
  window.addEventListener("mousemove", (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y, b = $("schemBox");
    if (Math.abs(dx) + Math.abs(dy) > 4) drag.moved = true;
    if (drag.moved) { b.classList.add("drag"); b.scrollLeft = drag.l - dx; b.scrollTop = drag.t - dy; }
  });
  window.addEventListener("mouseup", (e) => {
    const part = drag && !drag.moved && e.target.closest && e.target.closest("#schemBox [data-src]");
    drag = null; $("schemBox").classList.remove("drag");
    if (part) { const [path, line] = part.dataset.src.split(":"); jumpTo(path, +line); }
  });
}
$("schemLang").addEventListener("click", (e) => { if (e.target.dataset.v) { S.lastLang = e.target.dataset.v; updateTabs(); drawSchematic(); } });
$("schemView").addEventListener("click", (e) => { if (e.target.dataset.v) { SCH.view = e.target.dataset.v; drawSchematic(); } });
$("schemParams").addEventListener("change", (e) => {
  if (!e.target.dataset.p) return;
  if (!/^[1-9]\d{0,5}$/.test(e.target.value)) return toast("Use a whole number, 1 or more.", true);
  SCH.params[e.target.dataset.p] = e.target.value; drawSchematic();
});
$("schemSave").addEventListener("click", () => {
  if (!SCH.data || !SCH.data.svg) return toast("There is no drawing to save.");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([SCH.data.svg], { type: "image/svg+xml" }));
  a.download = SCH.data.path.split("/").pop(); a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
});

// ---------------------------------------------------------------- start
(async function init() {
  try {
    const st = await refreshState();
    renderChat();
    if (st.busy) toast("A run started earlier is still going.");
    const last = localStorage.getItem("hdlstudio.module");
    const first = S.modules.find((m) => m.name === last) || null;
    if (first) await openModule(first.name, first.sv ? "sv" : "vhdl"); else renderEditor();
  } catch (err) {
    toast(err.message, true, 10000);
  }
})();
