"""HDL Studio: write, run and debug SystemVerilog / VHDL modules in one window.

Start it with studio.cmd (double-click), which runs this server inside the MSYS2 toolchain
environment and opens the app window. The server listens on 127.0.0.1 only, and every API call
needs the random token embedded in the page, so other web pages cannot use it.

What it does
  - edits sv/<m>.sv, vhdl/<m>.vhd and cocotb/test_<m>.py
  - runs Check (lint), Synthesis, Test, UVM, Waveform, and the verified AI fix / translate
  - draws schematics (tools/schematic.py)
  - saves every failure to errors/<id>.md (open errors are marked fixed when the checks pass)
  - AI assistant chat with local Ollama or Claude / OpenAI / Gemini (tools/llm.py)
"""

import http.server
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ai  # noqa: E402  (conventions, log trimming)
import llm  # noqa: E402
import schematic  # noqa: E402
import waves  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
ERRORS = ROOT / "errors"
PY = sys.executable
LANGS = {
    "sv": {"dir": "sv", "ext": ".sv", "sim": "icarus", "name": "SystemVerilog", "fence": "systemverilog"},
    "vhdl": {"dir": "vhdl", "ext": ".vhd", "sim": "ghdl", "name": "VHDL", "fence": "vhdl"},
}
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
EDITABLE = re.compile(r"^(sv/[A-Za-z]\w{0,40}\.sv|vhdl/[A-Za-z]\w{0,40}\.vhd|cocotb/test_[A-Za-z]\w{0,40}\.py"
                      r"|uvm/[A-Za-z]\w{0,40}_uvm\.(sv|py))$")
TOKEN = secrets.token_urlsafe(24)
WINDOWS = os.name == "nt"
ENV = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
if WINDOWS:  # MSYS2 toolchain quirks (see Makefile)
    ENV.update(VERILATOR_ROOT="C:/msys64/ucrt64/share/verilator", MAKE="mingw32-make")
VERILATOR = "verilator_bin" if WINDOWS else "verilator"
CHAT_SYSTEM = """You are the assistant inside HDL Studio, an app where the user writes and tests SystemVerilog
and VHDL. The user is learning digital design: explain in plain words, briefly, and describe the
hardware the code builds (flip-flops, multiplexers, counters) when it helps.
Rules:
- Base explanations of failures on the tool output given. If it is not enough, say what to check.
- When you give code for a file, give the COMPLETE file in ONE fenced block tagged systemverilog,
  vhdl or python, so the app can put it into the editor. Keep port names identical in both languages.
- A module is tested by cocotb/test_<module>.py (Python, cocotb 2.x), shared by both languages.
- Keep answers short unless asked for detail.
"""


# ---------------------------------------------------------------- modules and files

def modules() -> list[dict]:
    names = set()
    for lang, d in LANGS.items():
        names |= {p.stem for p in (ROOT / d["dir"]).glob(f"*{d['ext']}") if not p.stem.startswith("tb_")}
    try:  # level -> {module: one-line description}, in learning order
        catalog = json.loads((STATIC.parent / "catalog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        catalog = {}
    info = {n: (level, about) for level, group in catalog.items() for n, about in group.items()}
    order = {n: i for i, n in enumerate(info)}  # the user's own modules come first, by name
    return [{"name": n,
             "level": info.get(n, ("My modules", ""))[0], "about": info.get(n, ("", ""))[1],
             "sv": (ROOT / "sv" / f"{n}.sv").exists(),
             "vhdl": (ROOT / "vhdl" / f"{n}.vhd").exists(),
             "uvmsv": (ROOT / "uvm" / f"{n}_uvm.sv").exists(),
             "uvmpy": (ROOT / "uvm" / f"{n}_uvm.py").exists(),
             "test": (ROOT / "cocotb" / f"test_{n}.py").exists()} for n in sorted(names, key=lambda n: (order.get(n, -1), n))]


def rtl(module: str, lang: str) -> Path:
    return ROOT / LANGS[lang]["dir"] / f"{module}{LANGS[lang]['ext']}"


# ---------------------------------------------------------------- saved errors

FLAVOR_SV = ": SystemVerilog UVM ="  # in the heading tools/uvm.py prints
ERR_LINE = re.compile(r"%Error|error:|Error:|ERROR|AssertionError|FAIL\b|latch|Traceback", re.I)
INDEX_LOCK = threading.Lock()


def load_index() -> list[dict]:
    try:
        return json.loads((ERRORS / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save_index(items: list[dict]) -> None:
    ERRORS.mkdir(exist_ok=True)
    (ERRORS / "index.json").write_text(json.dumps(items, indent=2), encoding="utf-8")


SUMMARY_ORDER = [r"AssertionError: .+", r"UVM_(?:ERROR|FATAL) (?!:).+", r"%Error.+", r"\berror:.+", r"ERROR:.+", r"[Ll]atch.+",
                 r"\w+Error: .+", r"\bFAIL\b.+"]


def summarize(log: str) -> str:
    """The most telling line: an assertion message beats a compiler error beats a FAIL line."""
    lines = [l for l in log.splitlines() if not ai.NOISE.search(l)]
    for pat in SUMMARY_ORDER:
        for line in lines:
            m = re.search(pat, line)
            if m:
                return re.sub(r"\s+", " ", m.group(0).replace(ROOT.as_posix() + "/", "")).strip()[:240]
    return "failed (see output)"


def save_error(module: str, lang: str, stage: str, log: str) -> str:
    """Record a failure as errors/<id>.md; a repeat of an open error just updates it."""
    trimmed = ai.trim(log)
    summary = summarize(trimmed or log)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with INDEX_LOCK:
        items = load_index()
        entry = next((e for e in items if e["status"] == "open" and e["module"] == module
                      and e["lang"] == lang and e["stage"] == stage and e["summary"] == summary), None)
        if entry:
            entry["count"] += 1
            entry["last_seen"] = now
        else:
            slug = re.sub(r"\W+", "-", stage.lower()).strip("-")
            entry = {"id": f"{time.strftime('%Y%m%d-%H%M%S')}-{module}-{lang}-{slug}", "module": module,
                     "lang": lang, "stage": stage, "summary": summary, "status": "open",
                     "first_seen": now, "last_seen": now, "count": 1}
            items.insert(0, entry)
        save_index(items)
    if stage == "UVM test":  # the log names the testbench that ran
        tests = [ROOT / "uvm" / f"{module}_uvm.{'sv' if FLAVOR_SV in log else 'py'}"]
        redo = f"uvm MODS={module}"
    elif stage == "Prove":  # the rules are in the design file itself
        tests = []
        redo = f"formal MOD={module}"
    else:
        tests = [ROOT / "cocotb" / f"test_{module}.py"]
        redo = f"{'lint' if stage == 'Check' else 'cocotb-' + lang if stage == 'Test' else 'synth'} MODS={module}"
    files = [rtl(module, lang), *tests]
    src = ""
    for f in files:
        if f.exists():
            rel = f.relative_to(ROOT).as_posix()
            fence = {"sv": "systemverilog", "vhd": "vhdl", "py": "python"}[f.suffix[1:]]
            src += f"\n### {rel}\n\n```{fence}\n{f.read_text(encoding='utf-8').rstrip()}\n```\n"
    md = f"""# {module} ({LANGS[lang]['name']}): {stage} failed

| | |
|---|---|
| Status | {entry['status']} |
| First seen | {entry['first_seen']} |
| Last seen | {entry['last_seen']} (x{entry['count']}) |
| Summary | `{summary.replace('|', '/')}` |

To fix it later with Claude Code, ask: *Fix the saved error in errors/{entry['id']}.md*.
To reproduce: `hdl.cmd {redo}`

## Tool output (trimmed)

```text
{trimmed or log[-6000:]}
```

## Source when it failed
{src}"""
    ERRORS.mkdir(exist_ok=True)
    (ERRORS / f"{entry['id']}.md").write_text(md, encoding="utf-8", newline="\n")
    return entry["id"]


def resolve_errors(module: str, lang: str, stages: list[str]) -> int:
    """Mark open errors fixed after the same stage passes for the same module and language."""
    n = 0
    with INDEX_LOCK:
        items = load_index()
        for e in items:
            if e["status"] == "open" and e["module"] == module and e["lang"] == lang and e["stage"] in stages:
                e["status"] = "fixed"
                e["fixed"] = time.strftime("%Y-%m-%d %H:%M:%S")
                n += 1
                md = ERRORS / f"{e['id']}.md"
                if md.exists():
                    text = md.read_text(encoding="utf-8").replace("| Status | open |", f"| Status | fixed {e['fixed']} |", 1)
                    md.write_text(text, encoding="utf-8", newline="\n")
        if n:
            save_index(items)
    return n


# ---------------------------------------------------------------- jobs

class Job:
    def __init__(self, kind: str, module: str | None = None, lang: str | None = None):
        self.id = uuid.uuid4().hex[:12]
        self.kind, self.module, self.lang = kind, module, lang
        self.buf: list[str] = []
        self.size = 0
        self.lock = threading.Lock()
        self.done = False
        self.ok: bool | None = None
        self.stages: list[dict] = []
        self.error_id: str | None = None
        self.resolved = 0
        self.proc: subprocess.Popen | None = None
        self.cancelled = False

    def write(self, s: str) -> None:
        with self.lock:
            self.buf.append(s)
            self.size += len(s)

    def text(self) -> str:
        with self.lock:
            return "".join(self.buf)

    def view(self, since: int) -> dict:
        t = self.text()
        return {"id": self.id, "kind": self.kind, "text": t[since:], "next": len(t), "done": self.done,
                "ok": self.ok, "stages": self.stages, "error_id": self.error_id, "resolved": self.resolved}

    def cancel(self) -> None:
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            if WINDOWS:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
            else:  # the run is its own process group: stop it and the simulator it started
                import signal
                try:
                    os.killpg(self.proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass


JOBS: dict[str, Job] = {}
TOOL_LOCK = threading.Lock()
SCHEMATIC_LOCK = threading.Lock()
WAVES_LOCK = threading.Lock()
TOOL_JOB: list[Job | None] = [None]


# ---------------------------------------------------------------- virtual board
# One board runs at a time: the compiled design (tools/board.py), talked to over stdin/stdout.
BOARD_LOCK = threading.Lock()
BOARD: dict = {}
BOARD_CMD = re.compile(r"^(?:[sceubUwklr](?: [0-9a-f]{1,16}){0,2}|t (?:on|off))$")


def board_stop() -> None:
    with BOARD_LOCK:
        p = BOARD.pop("proc", None)
        BOARD.clear()
        if p and p.poll() is None:
            try:
                p.stdin.write("q\n")
                p.stdin.flush()
                p.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                p.kill()


def board_start(module: str, lang: str) -> dict:
    spec_file = ROOT / "build" / "board" / f"{module}.{lang}" / "spec.json"
    if not spec_file.exists():
        raise ValueError("Build the board first.")
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    import board   # tools/board.py
    if board.source_sha(rtl(module, lang)) != spec.get("src_sha"):
        raise ValueError("The file changed since the board was built: build it again.")
    try:
        current = board.key_for(module, lang, spec["params"])
    except board.BoardError as exc:
        raise ValueError(str(exc)) from exc
    if current != spec.get("key"):
        raise ValueError("The board's layout or HDL Studio changed since the board was built: build it again.")
    board_stop()
    p = subprocess.Popen([str(ROOT / spec["exe"])], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, bufsize=1)
    with BOARD_LOCK:
        BOARD.update(proc=p, module=module, lang=lang, spec=spec)
    return spec


def board_cmd(cmds: list[str]) -> dict:
    with BOARD_LOCK:
        p = BOARD.get("proc")
        if not p or p.poll() is not None:
            raise ValueError("The board isn't running. Press Build board.")
        lines = []
        for c in cmds:
            c = str(c).strip()   # case matters: U drives an input, u reads an output
            if not BOARD_CMD.match(c):
                raise ValueError(f"bad board command: {c[:40]}")
            if c.startswith("t "):   # the server picks where the waves go
                c = f"t {BOARD['spec']['vcd']}" if c == "t on" else "t -"
            lines.append(c)
        try:
            p.stdin.write("\n".join(lines + ["r"]) + "\n")
            p.stdin.flush()
            line = p.stdout.readline()
        except OSError:
            line = ""
        if not line:
            BOARD.clear()
            raise ValueError("The board stopped unexpectedly. Press Build board to start it again.")
        return json.loads(line)


def run_cmd(job: Job, cmd: list[str]) -> tuple[bool, str]:
    start = job.size
    job.proc = subprocess.Popen(cmd, cwd=ROOT, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                bufsize=1, start_new_session=not WINDOWS)
    for line in job.proc.stdout:
        job.write(line.replace(ROOT.as_posix() + "/", "").replace(str(ROOT) + "\\", ""))
    rc = job.proc.wait()
    return rc == 0 and not job.cancelled, job.text()[start:]


def steps_for(req: dict) -> tuple[str, str | None, list[tuple[str, list[str]]]]:
    action = req.get("action")
    if action == "new":
        name = req.get("name", "")
        if not NAME.match(name):
            raise ValueError("Module names start with a letter and use letters, digits and _ only.")
        return name, None, [("Create module", [PY, "cocotb/new_module.py", name])]
    module, lang = req.get("module", ""), req.get("lang", "sv")
    if not NAME.match(module) or lang not in LANGS:
        raise ValueError("bad module or language")
    has_test = (ROOT / "cocotb" / f"test_{module}.py").exists()
    if action == "port":
        to = req.get("to")
        if to not in LANGS or to == lang:
            raise ValueError("bad target language")
        cmd = [PY, "tools/ai.py", "port", module, "--to", to] + (["--force"] if rtl(module, to).exists() else [])
        return module, to, [("AI translate", cmd)]
    if not rtl(module, lang).exists():
        raise ValueError(f"{module} has no {LANGS[lang]['name']} file yet")
    path = rtl(module, lang).relative_to(ROOT).as_posix()
    lint = ([VERILATOR, "--lint-only", "-Wall", path] if lang == "sv"
            else ["ghdl", "-s", "--std=08", path])
    synth = [PY, "tools/synth.py", module, "--lang", lang]
    test = [PY, "cocotb/run.py", LANGS[lang]["sim"], module]
    if action == "board":
        params = req.get("params") or {}
        if not isinstance(params, dict) or not all(NAME.match(str(k)) and isinstance(v, int) for k, v in params.items()):
            raise ValueError("bad parameters")
        board_stop()   # Windows can't replace a program that is running
        return module, lang, [("Build board", [PY, "tools/board.py", "build", module, "--lang", lang,
                                               *[f"--param={k}={v}" for k, v in params.items()]])]
    if action == "formal":
        if not rtl(module, "sv").exists():
            raise ValueError(f"{module} has no SystemVerilog file: formal verification works on SystemVerilog")
        return module, "sv", [("Prove", [PY, "tools/formal.py", module])]
    if action == "uvm":
        flavor = req.get("flavor")
        if flavor not in ("sv", "py"):
            raise ValueError("bad UVM flavor")
        if not (ROOT / "uvm" / f"{module}_uvm.{flavor}").exists():
            raise ValueError(f"{module} has no UVM testbench of this kind")
        return module, lang, [("UVM test", [PY, "tools/uvm.py", "run", module, "--flavor",
                                            "sv" if flavor == "sv" else f"py-{lang}"])]
    if action in ("test", "wave", "coverage") and not has_test:
        raise ValueError(f"{module} has no test (cocotb/test_{module}.py)")
    table = {
        "check": [("Check", lint)],
        "synth": [("Synthesis", synth)],
        "test": [("Test", test)],
        "run": [("Check", lint), ("Synthesis", synth)] + ([("Test", test)] if has_test else []),
        "wave": [("Test", test)],
        "coverage": [("Test", test), ("Coverage", [PY, "tools/coverage.py", module, "--lang", lang])],
        "fix": [("AI fix", [PY, "tools/ai.py", "fix", module, "--lang", lang])],
    }
    if action not in table:
        raise ValueError("unknown action")
    return module, lang, table[action]


EXPLAIN = {
    "Check": "Check reads your code for mistakes (syntax, widths, unused or undriven signals) without running it.",
    "Synthesis": "Synthesis turns the code into real hardware (flip-flops and logic) and checks for latches.",
    "Test": "Test simulates the module and compares its outputs against the expected values.",
    "Build board": "Builds a live version of the design for the virtual board, with Verilator.",
    "Prove": "Formal verification checks the rules in the design for every possible input, not just a test's.",
    "Coverage": "Coverage shows which parts of the design the test exercised: lines, branches, bits and states.",
    "UVM test": "Runs the UVM testbench: random transactions, a scoreboard that checks them, and coverage.",
    "Create module": "Creates the SystemVerilog file, the VHDL file and a test that already pass.",
}


def tool_job(job: Job, steps: list[tuple[str, list[str]]], action: str) -> None:
    job.stages = [{"name": n, "state": "pending"} for n, _ in steps]
    passed = []
    try:
        for i, (name, cmd) in enumerate(steps):
            if job.cancelled:
                break
            job.stages[i]["state"] = "running"
            job.write(f"\n=== {name} ===\n")
            if name in EXPLAIN:
                job.write(f"({EXPLAIN[name]})\n")
            ok, out = run_cmd(job, cmd)
            job.stages[i]["state"] = "ok" if ok else ("cancelled" if job.cancelled else "fail")
            if not ok:
                job.ok = False
                if not job.cancelled and name in ("Check", "Synthesis", "Test", "UVM test", "Prove") and job.module:
                    job.error_id = save_error(job.module, job.lang, name, out)
                    job.write(f"\n[Saved to the Errors list as {job.error_id}]\n")
                break
            passed.append(name)
        else:
            job.ok = True
        if action in ("fix", "port") and job.ok:
            passed = ["Check", "Synthesis", "Test"]  # the AI's change was verified by all three
        if passed and job.module and job.lang and action != "new":
            job.resolved = resolve_errors(job.module, job.lang, passed)
            if job.resolved:
                job.write(f"\n[{job.resolved} saved error(s) for {job.module} marked fixed]\n")
    except Exception as exc:  # report, never kill the server
        job.ok = False
        job.write(f"\nInternal error: {exc}\n")
    finally:
        if job.cancelled:
            job.write("\nStopped.\n")
        job.done = True
        TOOL_JOB[0] = None


def open_gtkwave(wave: Path) -> None:
    viewer = ["gtkwave", "-S", "tools/gtkwave_top.tcl", str(wave)]
    if not WINDOWS and not shutil.which("gtkwave") and Path("/Applications/gtkwave.app").exists():
        viewer = ["open", "-a", "gtkwave", "--args", "-S", str(ROOT / "tools/gtkwave_top.tcl"), str(wave)]
    subprocess.Popen(viewer, cwd=ROOT, env=ENV,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def chat_job(job: Job, req: dict) -> None:
    try:
        provider, model = llm.current()
        ctx = req.get("context") or {}
        system = CHAT_SYSTEM + "\n" + ai.CONVENTIONS
        if ctx.get("module"):
            system += f"\n\nThe user has module '{ctx['module']}' open"
            if ctx.get("lang") in LANGS:
                system += f" in the {LANGS[ctx['lang']]['name']} tab"
            system += ". Its files (line numbers added for reference):\n"
            for path, content in (ctx.get("files") or {}).items():
                if EDITABLE.match(path) and content is not None:
                    body = "\n".join(f"{i:4}| {l}" for i, l in enumerate(content.splitlines(), 1))
                    system += f"\n=== {path} ===\n{body}\n"
        if ctx.get("log"):
            run_lang = ctx.get("run_lang") if ctx.get("run_lang") in LANGS else None
            which = (f" It tested the {LANGS[run_lang]['name']} file {rtl(ctx['module'], run_lang).relative_to(ROOT).as_posix()}"
                     f" (only that file and the test were run; the other language's file was NOT part of this run)."
                     if run_lang and ctx.get("module") else "")
            system += f"\n\nOutput of the user's last run (trimmed).{which}\n{ai.trim(ctx['log'])}\n"
        messages = [{"role": "system", "content": system}]
        for m in req.get("messages", [])[-20:]:
            if m.get("role") in ("user", "assistant") and m.get("content"):
                messages.append({"role": m["role"], "content": str(m["content"])})
        job.stages = [{"name": f"{llm.label(provider)} - {model}", "state": "running"}]
        llm.check(provider, model)
        llm.stream(provider, model, messages, on_text=job.write, stop=lambda: job.cancelled)
        job.ok = True
    except llm.LLMError as exc:
        job.ok = False
        if not job.cancelled:
            job.write(f"\n\n**AI error:** {exc}")
    except Exception as exc:
        job.ok = False
        job.write(f"\n\n**Internal error:** {exc}")
    finally:
        job.stages[-1:] and job.stages[-1].update(state="ok" if job.ok else "fail")
        job.done = True


# ---------------------------------------------------------------- settings

def public_settings() -> dict:
    s = llm.load_settings()
    provider, model = llm.current()
    return {"provider": provider, "model": model, "settings_file": str(llm.settings_path()),
            "providers": {p: {"label": d["label"], "model": s.get("models", {}).get(p) or d["model"],
                              "needs_key": bool(d["key_env"]), "has_key": bool(llm.api_key(p)),
                              "key_env": d["key_env"]}
                          for p, d in llm.PROVIDERS.items()}}


def update_settings(req: dict) -> None:
    s = llm.load_settings()
    if req.get("provider") in llm.PROVIDERS:
        s["provider"] = req["provider"]
    for p, m in (req.get("models") or {}).items():
        if p in llm.PROVIDERS and isinstance(m, str) and m.strip():
            s.setdefault("models", {})[p] = m.strip()
    for p, k in (req.get("keys") or {}).items():
        if p in llm.PROVIDERS and llm.PROVIDERS[p]["key_env"] and isinstance(k, str):
            if k == "":
                continue
            if k == "__clear__":
                s.setdefault("keys", {}).pop(p, None)
            else:
                s.setdefault("keys", {})[p] = k.strip()
    llm.save_settings(s)


# ---------------------------------------------------------------- HTTP

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "HDLStudio"

    def log_message(self, fmt, *args):  # quiet console
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200) -> None:
        self._send(code, json.dumps(data).encode(), "application/json")

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _auth(self) -> bool:
        if not self._host_ok() or not secrets.compare_digest(self.headers.get("X-Studio-Token", ""), TOKEN):
            self._json({"error": "forbidden"}, 403)
            return False
        return True

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if url.path.startswith("/static/"):
            f = (STATIC / url.path[len("/static/"):]).resolve()
            if f.parent != STATIC.resolve() or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}.get(f.suffix, "text/plain")
            return self._send(200, f.read_bytes(), ctype + "; charset=utf-8")
        if not url.path.startswith("/api/") or not self._auth():
            return None if url.path.startswith("/api/") else self._send(404, b"not found", "text/plain")
        try:
            if url.path == "/api/state":
                busy = TOOL_JOB[0]
                return self._json({"modules": modules(), "ai": public_settings(),
                                   "errors_open": sum(e["status"] == "open" for e in load_index()),
                                   "busy": busy.view(0) | {"text": ""} if busy else None})
            if url.path == "/api/file":
                path = q.get("path", "")
                if not EDITABLE.match(path):
                    return self._json({"error": "not an editable file"}, 400)
                f = ROOT / path
                return self._json({"path": path, "exists": f.exists(),
                                   "content": f.read_text(encoding="utf-8") if f.exists() else ""})
            if url.path == "/api/schematic":
                module, lang, view = q.get("module", ""), q.get("lang", "sv"), q.get("view", "blocks")
                if not NAME.match(module) or lang not in LANGS or view not in ("blocks", "gates"):
                    return self._json({"error": "bad schematic request"}, 400)
                known = schematic.parameters(module, lang)
                params = {k: int(q[k]) for k in known if re.fullmatch(r"\d{1,6}", q.get(k, "")) and int(q[k]) != known[k]}
                try:
                    with SCHEMATIC_LOCK:
                        path, text = schematic.make(module, lang, view, params)
                        svg = path.read_text(encoding="utf-8")
                    return self._json({"svg": svg, "summary": text, "params": known | params, "defaults": known,
                                       "path": path.relative_to(ROOT).as_posix()})
                except schematic.SchematicError as exc:
                    return self._json({"problem": str(exc), "params": known | params, "defaults": known})
            if url.path == "/api/waves":
                module, src = q.get("module", ""), q.get("src") or None
                if not NAME.match(module):
                    return self._json({"error": "bad module name"}, 400)
                try:
                    with WAVES_LOCK:
                        return self._json(waves.load(module, src))
                except waves.WaveError as exc:
                    msg = {"no_waves": f"There is no waveform for {module} yet. A waveform is recorded every time "
                                       "the test or the UVM testbench runs.",
                           "too_big": "This waveform is too big to show here. Open it in GTKWave instead."}.get(str(exc), str(exc))
                    return self._json({"problem": msg, "code": str(exc), "sources": waves.sources(module)})
            if url.path == "/api/formal":
                module = q.get("module", "")
                if not NAME.match(module):
                    return self._json({"error": "bad module name"}, 400)
                f = ROOT / "build" / "formal" / module / "result.json"
                if not f.exists():
                    return self._json({"none": True})
                data = json.loads(f.read_text(encoding="utf-8"))
                data["stale"] = rtl(module, "sv").stat().st_mtime > f.stat().st_mtime
                return self._json(data)
            if url.path == "/api/coverage":
                module, lang = q.get("module", ""), q.get("lang", "")
                if not NAME.match(module) or lang not in LANGS:
                    return self._json({"error": "bad coverage request"}, 400)
                f = ROOT / "build" / "coverage" / f"{module}.{lang}.json"
                if not f.exists():
                    return self._json({"none": True})
                data = json.loads(f.read_text(encoding="utf-8"))
                # Measured on an older version of the file: the line numbers may no longer match.
                data["stale"] = rtl(module, lang).exists() and rtl(module, lang).stat().st_mtime > f.stat().st_mtime
                return self._json(data)
            if url.path == "/api/job":
                job = JOBS.get(q.get("id", ""))
                return self._json(job.view(int(q.get("since", 0))) if job else {"error": "no such job"},
                                  200 if job else 404)
            if url.path == "/api/errors":
                return self._json(load_index())
            if url.path == "/api/error":
                eid = q.get("id", "")
                md = ERRORS / f"{eid}.md"
                if not re.match(r"^[\w.-]+$", eid) or not md.exists():
                    return self._json({"error": "no such error"}, 404)
                return self._json({"id": eid, "path": str(md), "markdown": md.read_text(encoding="utf-8")})
            if url.path == "/api/models":
                p = q.get("provider", "")
                if p not in llm.PROVIDERS:
                    return self._json({"error": "unknown provider"}, 400)
                try:
                    return self._json({"models": llm.list_models(p)})
                except llm.LLMError as exc:
                    return self._json({"models": [], "error": str(exc)})
            return self._json({"error": "unknown endpoint"}, 404)
        except Exception as exc:
            return self._json({"error": str(exc)}, 500)

    def do_POST(self):
        url = urlparse(self.path)
        if not self._auth():
            return None
        try:
            req = self._body()
            if url.path == "/api/file":
                path = req.get("path", "")
                if not EDITABLE.match(path):
                    return self._json({"error": "not an editable file"}, 400)
                f = ROOT / path
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(str(req.get("content", "")), encoding="utf-8", newline="\n")
                return self._json({"ok": True})
            if url.path == "/api/run":
                with TOOL_LOCK:
                    if TOOL_JOB[0] is not None:
                        return self._json({"error": "Another run is still going. Wait or press Stop."}, 409)
                    try:
                        module, lang, steps = steps_for(req)
                    except ValueError as exc:
                        return self._json({"error": str(exc)}, 400)
                    job = Job(req["action"], module, lang)
                    JOBS[job.id] = TOOL_JOB[0] = job
                threading.Thread(target=tool_job, args=(job, steps, req["action"]), daemon=True).start()
                return self._json({"job": job.id})
            if url.path == "/api/chat":
                job = Job("chat")
                JOBS[job.id] = job
                threading.Thread(target=chat_job, args=(job, req), daemon=True).start()
                return self._json({"job": job.id})
            if url.path == "/api/cancel":
                job = JOBS.get(req.get("job", ""))
                if job:
                    job.cancel()
                return self._json({"ok": bool(job)})
            if url.path == "/api/error":
                eid, status = req.get("id", ""), req.get("status")
                with INDEX_LOCK:
                    items = load_index()
                    entry = next((e for e in items if e["id"] == eid), None)
                    if not entry:
                        return self._json({"error": "no such error"}, 404)
                    if status == "delete":
                        items.remove(entry)
                        (ERRORS / f"{eid}.md").unlink(missing_ok=True)
                    elif status in ("open", "fixed"):
                        entry["status"] = status
                    save_index(items)
                return self._json({"ok": True})
            if url.path == "/api/board/start":
                module, lang = req.get("module", ""), req.get("lang", "sv")
                if not NAME.match(module) or lang not in LANGS:
                    return self._json({"error": "bad module or language"}, 400)
                try:
                    return self._json({"spec": board_start(module, lang)})
                except ValueError as exc:
                    return self._json({"error": str(exc)}, 400)
            if url.path == "/api/board/cmd":
                cmds = req.get("cmds") or []
                if not isinstance(cmds, list) or len(cmds) > 400:
                    return self._json({"error": "bad commands"}, 400)
                try:
                    return self._json(board_cmd(cmds))
                except ValueError as exc:
                    return self._json({"error": str(exc)}, 409)
            if url.path == "/api/board/stop":
                board_stop()
                return self._json({"ok": True})
            if url.path == "/api/gtkwave":
                module = req.get("module", "")
                pick = NAME.match(module) and next((s for s in waves.sources(module) if s["id"] == req.get("src")), None)
                if not pick:
                    return self._json({"error": "no such waveform"}, 404)
                open_gtkwave(ROOT / pick["path"])
                return self._json({"ok": True})
            if url.path == "/api/settings":
                update_settings(req)
                return self._json(public_settings())
            return self._json({"error": "unknown endpoint"}, 404)
        except Exception as exc:
            return self._json({"error": str(exc)}, 500)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True


def free_port(start: int) -> int:
    for port in range(start, start + 20):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise SystemExit("no free port between 8765 and 8784")


def open_window(url: str) -> None:
    """Open the app in its own browser window (no tabs or address bar); fall back to the default browser."""
    if WINDOWS:
        candidates = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                      r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
    elif sys.platform == "darwin":
        candidates = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                      "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                      "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]
    else:  # Linux: any Chromium-based browser on PATH (Firefox has no app-window mode)
        candidates = [shutil.which(b) or "" for b in ("google-chrome", "google-chrome-stable", "chromium",
                                                      "chromium-browser", "microsoft-edge", "brave-browser")]
    edge = [p for p in candidates if p and Path(p).exists()]
    if edge:
        subprocess.Popen([edge[0], f"--app={url}", "--window-size=1500,950"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        import webbrowser
        webbrowser.open(url)


def main() -> None:
    port = free_port(int(os.environ.get("HDL_STUDIO_PORT", "8765")))
    httpd = Server(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"HDL Studio is running at {url}\nKeep this window open while you use the app; close it to stop.")
    if "--no-window" not in sys.argv:
        open_window(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        board_stop()


if __name__ == "__main__":
    main()
