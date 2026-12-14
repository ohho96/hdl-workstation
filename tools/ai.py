"""Local-AI helpers for the HDL workstation (Ollama on this PC; nothing leaves the machine).

    python tools/ai.py status                       # is Ollama up, which model, GPU use
    python tools/ai.py fix uart_rx [--lang sv]      # diagnose + fix a failing module
    python tools/ai.py port uart_tx --to vhdl [--force]

Only features that the real tools can verify are offered, because in testing the local model
gave confident but wrong free-form explanations and reviews:
  fix   reruns lint, synthesis and the cocotb test; gives the model the actual failure output and
        the source with line numbers; applies its corrected file; keeps the change only if all
        checks then pass, otherwise reverts it and retries with the new failure (3 attempts).
  port  translates a module to the other language, then verifies it with lint, the shared
        cocotb test and a flip-flop count comparison, feeding failures back (3 attempts).
The diagnosis text printed by 'fix' is only trustworthy when the fix verified.

Settings (environment): HDL_AI_MODEL (default qwen3.6:latest), OLLAMA_HOST
(default http://127.0.0.1:11434), HDL_AI_CTX (context tokens, default 32768).
"""

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AI_DIR = ROOT / "build" / "ai"
MODEL = os.environ.get("HDL_AI_MODEL", "qwen3.6:latest")
HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
CTX = int(os.environ.get("HDL_AI_CTX", "32768"))
THINK_CAP = 8000  # reasoning can otherwise run until the context is full
LANG = {
    "sv": {"dir": "sv", "ext": ".sv", "sim": "icarus", "name": "SystemVerilog", "fence": "systemverilog"},
    "vhdl": {"dir": "vhdl", "ext": ".vhd", "sim": "ghdl", "name": "VHDL-2008", "fence": "vhdl"},
}
CONVENTIONS = """Repository conventions (follow them):
- Every module exists twice, sv/<m>.sv and vhdl/<m>.vhd, with IDENTICAL port names, widths,
  parameters/generics and cycle-exact behaviour; one cocotb test (cocotb/test_<m>.py) drives either.
- Single clock 'clk', asynchronous active-low reset 'rst_n'. Reset only what needs it.
- SystemVerilog: logic (no reg/wire), always_ff with <= only, always_comb with = only and defaults at
  the top, typedef enum for FSM states, two-process FSMs, localparam for constants, `timescale 1ns/1ps,
  no initial blocks or delays in RTL. Icarus cannot do '?:' between enum values - use if/else.
- VHDL-2008: ieee.std_logic_1164 + numeric_std, process(all) for combinational logic, enumerated
  state types, rising_edge(clk), no latches (assign every signal in every branch of a comb process).
  One design unit per file: no helper packages. library/use clauses apply ONLY to the next design
  unit, so a package before the entity leaves the entity without std_logic. For $clog2(N) use
  integer(ceil(log2(real(N)))) from ieee.math_real, inline in the port list or a constant.
- Header comment: purpose, interface, FSM/datapath, any clock-domain crossings.
Tool facts: Icarus 'sorry: constant selects in always_* processes' notices are harmless and never
cause a failure. Verilator lint and Yosys synthesis are strict: if they passed, widths and latches
are fine."""


# ---------------------------------------------------------------- Ollama

def ollama(path: str, body: dict | None = None, timeout: float = 10):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(HOST + path, data=data, headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout)


def require_model() -> None:
    try:
        with ollama("/api/tags") as r:
            names = [m["name"] for m in json.load(r)["models"]]
    except (urllib.error.URLError, OSError):
        sys.exit(f"Ollama is not reachable at {HOST}. Start the Ollama app (Start menu) or run: ollama serve")
    if MODEL not in names:
        sys.exit(f"Model {MODEL} is not installed (have: {', '.join(names) or 'none'}).\n"
                 f"Install it with: ollama pull {MODEL}   or choose one with HDL_AI_MODEL=<name>")


def chat(messages: list[dict], fmt: dict | None = None, think: bool = False, show: bool = True) -> str:
    """Stream a chat reply. Plain text is echoed live; JSON replies show a progress counter."""
    body = {"model": MODEL, "messages": messages, "stream": True, "think": think, "keep_alive": "30m",
            "options": {"num_ctx": CTX, "temperature": 0.2}}
    if think:
        body["options"]["num_predict"] = THINK_CAP + 6000  # reasoning + answer
    if fmt:
        body["format"] = fmt
    parts, tokens, t0 = [], 0, time.time()
    print(f"[{MODEL}] thinking..." if think else f"[{MODEL}] working...", flush=True)
    with ollama("/api/chat", body, timeout=1800) as r:
        for raw in r:
            msg = json.loads(raw)
            if "error" in msg:
                raise RuntimeError(f"Ollama: {msg['error']}")
            if msg.get("message", {}).get("thinking"):
                tokens += 1
                if tokens % 500 == 0:
                    print(f"\r  reasoning... {tokens} tokens", end="", flush=True)
            piece = msg.get("message", {}).get("content", "")
            if piece:
                if tokens and not parts and show and not fmt:
                    print()  # end the reasoning progress line
                parts.append(piece)
                tokens += 1
                if show and not fmt:
                    print(piece, end="", flush=True)
                elif tokens % 50 == 0:
                    print(f"\r  {tokens} tokens...", end="", flush=True)
            if msg.get("done"):
                if msg.get("done_reason") == "length" and not parts:
                    raise RuntimeError("the model used its whole token budget reasoning without answering; "
                                       "run again without --think/THINK=1")
                gen = msg.get("eval_count", 0) / max(msg.get("eval_duration", 1) / 1e9, 1e-9)
                print(f"\n[{msg.get('prompt_eval_count', 0)} prompt + {msg.get('eval_count', 0)} reply tokens, "
                      f"{gen:.0f} tok/s, {time.time() - t0:.0f}s]", flush=True)
    return "".join(parts)


# ---------------------------------------------------------------- running the real tools

def run(cmd: list[str], timeout: int = 900) -> tuple[bool, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=timeout,
                       encoding="utf-8", errors="replace")
    return p.returncode == 0, p.stdout + p.stderr


def rtl_path(module: str, lang: str) -> Path:
    return ROOT / LANG[lang]["dir"] / f"{module}{LANG[lang]['ext']}"


def lint(module: str, lang: str) -> tuple[bool, str]:
    path = str(rtl_path(module, lang).relative_to(ROOT))
    if lang == "sv":
        return run(["verilator_bin", "--lint-only", "-Wall", "--quiet", path])
    return run(["ghdl", "-s", "--std=08", path])


def test(module: str, lang: str) -> tuple[bool, str]:
    return run([sys.executable, "cocotb/run.py", LANG[lang]["sim"], module])


def synth(module: str, langs: list[str]) -> tuple[bool, str]:
    lang_arg = langs[0] if len(langs) == 1 else "both"
    ok, out = run([sys.executable, "tools/synth.py", module, "--lang", lang_arg])
    if ok and "NOTE" in out:  # SV and VHDL flip-flop counts differ
        ok = False
    return ok, out


def checks(module: str, lang: str, compare_ffs: bool = False) -> tuple[bool, str, str]:
    """Run lint, synthesis and the test. Returns (all_ok, failing_stage, its trimmed output)."""
    stages = [("lint", lambda: lint(module, lang))]
    other = "vhdl" if lang == "sv" else "sv"
    both = compare_ffs and rtl_path(module, other).exists()
    stages.append(("synthesis", lambda: synth(module, [lang, other] if both else [lang])))
    if (ROOT / "cocotb" / f"test_{module}.py").exists():
        stages.append(("cocotb test", lambda: test(module, lang)))
    for name, fn in stages:
        print(f"  {name} ({LANG[lang]['name']})...", end=" ", flush=True)
        ok, out = fn()
        print("ok" if ok else "FAILED", flush=True)
        if not ok:
            return False, name, trim(out)
    return True, "", ""


# Output that is always present and never the cause of a failure; hiding it keeps the model
# from blaming it.
NOISE = re.compile(
    r"sorry: constant selects in always_\* processes|FST info:|VCD info:|dumping is suppressed|"
    r"^\s*\*{10,}\s*$|\*\* TEST\s+STATUS|cocotb\.regression\s+running |Running tests|"
    r"Running on (Icarus|GHDL)|random seed =|^\s*$")


def trim(log: str, limit: int = 9000) -> str:
    """Keep the lines that explain a failure (errors, assertions, tracebacks) with context."""
    lines = [l.rstrip() for l in log.splitlines() if not NOISE.search(l)]
    root = ROOT.as_posix() + "/"
    keep = set()
    pat = re.compile(r"error|ERROR|Error|AssertionError|Traceback|File \"|FAIL|mismatch|Warning|NOTE|latch", re.I)
    for i, l in enumerate(lines):
        if pat.search(l):
            keep.update(range(max(0, i - 2), min(len(lines), i + 4)))
    picked = [lines[i] for i in sorted(keep)] or lines[-80:]
    text = "\n".join(re.sub(r"\s{20,}", "  ", l).replace(root, "") for l in picked)
    return text[-limit:]


def numbered(path: Path) -> str:
    rel = path.relative_to(ROOT).as_posix()
    body = "\n".join(f"{i:4}| {l}" for i, l in enumerate(path.read_text(encoding="utf-8").splitlines(), 1))
    return f"=== {rel} (line numbers added for reference; they are not part of the file) ===\n{body}"


def backup(path: Path) -> Path:
    dest = AI_DIR / "backup" / f"{path.name}.{time.strftime('%Y%m%d-%H%M%S')}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    return dest


def show_diff(old: str, new: str, name: str) -> None:
    diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{name}", f"b/{name}", lineterm=""))
    print("\n".join(diff) if diff else "(no change)")


def langs_for(module: str, lang: str | None) -> list[str]:
    found = [l for l in LANG if rtl_path(module, l).exists()]
    if not found:
        sys.exit(f"no module named {module} (looked for sv/{module}.sv and vhdl/{module}.vhd)")
    if lang:
        if lang not in found:
            sys.exit(f"{module} has no {LANG[lang]['name']} version")
        return [lang]
    return found


# ---------------------------------------------------------------- fix

FIX_SCHEMA = {
    "type": "object",
    "properties": {
        "diagnosis": {"type": "string"},
        "file_to_change": {"type": "string"},
        "fixed_file": {"type": "string"},
    },
    "required": ["diagnosis", "file_to_change", "fixed_file"],
}


def cmd_fix(args) -> int:
    require_model()
    for lang in langs_for(args.module, args.lang):
        print(f"\n==== {args.module} ({LANG[lang]['name']}) ====")
        ok, stage, log = checks(args.module, lang)
        if ok:
            print("  everything passes - nothing to fix")
            continue
        rtl = rtl_path(args.module, lang)
        tst = ROOT / "cocotb" / f"test_{args.module}.py"
        files = [rtl] + ([tst] if tst.exists() else [])
        context = "\n\n".join(numbered(f) for f in files)
        system = ("You are a senior digital-design verification engineer. Diagnose the failure using ONLY the "
                  "tool output and source given. Cite file names and line numbers. The bug may be in the RTL or "
                  "in the test's expectation; say which. Do not invent problems that the output does not show.\n\n"
                  + CONVENTIONS)
        user = (f"The {stage} step failed for module '{args.module}' ({LANG[lang]['name']}).\n\n"
                f"=== {stage} output (trimmed) ===\n{log}\n\n{context}\n\n")
        if fix_loop(args, lang, files, system, user) != 0:
            return 1
    return 0


def fix_loop(args, lang: str, files: list[Path], system: str, user: str) -> int:
    allowed = {f.relative_to(ROOT).as_posix(): f for f in files}
    user += (f"Return JSON: diagnosis (root cause with file:line, 2-4 sentences), file_to_change (exactly one "
             f"of: {', '.join(allowed)}), fixed_file (the COMPLETE corrected content of that file, without "
             f"the added line numbers, changing only what the fix needs).")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in range(1, args.attempts + 1):
        print(f"\n-- fix attempt {attempt}/{args.attempts}")
        reply = chat(messages, fmt=FIX_SCHEMA, think=args.think)
        try:
            ans = json.loads(reply)
            target = allowed[ans["file_to_change"].strip().lstrip("./")]
        except (json.JSONDecodeError, KeyError) as exc:
            print(f"  unusable reply ({exc}); retrying")
            messages += [{"role": "assistant", "content": reply},
                         {"role": "user", "content": f"Invalid reply. file_to_change must be one of {list(allowed)}."}]
            continue
        print(f"\nDiagnosis: {ans['diagnosis']}\n")
        old = target.read_text(encoding="utf-8")
        new = ans["fixed_file"].rstrip() + "\n"
        saved = backup(target)
        target.write_text(new, encoding="utf-8", newline="\n")
        show_diff(old, new, target.relative_to(ROOT).as_posix())
        print("\n  verifying the fix:")
        ok, stage, log = checks(args.module, lang)
        if ok:
            print(f"\nFIXED: lint, synthesis and test pass. Change kept in {target.relative_to(ROOT).as_posix()}"
                  f" (original saved as {saved.relative_to(ROOT).as_posix()}).")
            return 0
        target.write_text(old, encoding="utf-8", newline="\n")
        print(f"  {stage} still fails; change reverted")
        messages += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": f"That change did not work; the {stage} step now fails with:\n"
                                                 f"{log}\nThe file was restored to the original. Try again."}]
    print(f"\nNOT FIXED after {args.attempts} attempt(s); files are unchanged.")
    return 1


# ---------------------------------------------------------------- port

def example_pair(module: str, src: str, dst: str) -> str:
    for ex in ("uart_tx", "sync_fifo", "edge_detect"):
        if ex != module and rtl_path(ex, src).exists() and rtl_path(ex, dst).exists():
            a, b = rtl_path(ex, src), rtl_path(ex, dst)
            return (f"Example of the house style - the same module in both languages:\n"
                    f"```{LANG[src]['fence']}\n{a.read_text(encoding='utf-8')}```\n"
                    f"```{LANG[dst]['fence']}\n{b.read_text(encoding='utf-8')}```\n")
    return ""


def extract_code(reply: str) -> str | None:
    blocks = re.findall(r"```[a-zA-Z0-9_-]*\n(.*?)```", reply, re.S)
    return max(blocks, key=len).rstrip() + "\n" if blocks else None


def cmd_port(args) -> int:
    require_model()
    dst = args.to
    src = "sv" if dst == "vhdl" else "vhdl"
    source, target = rtl_path(args.module, src), rtl_path(args.module, dst)
    if not source.exists():
        sys.exit(f"nothing to port: {source.relative_to(ROOT).as_posix()} does not exist")
    original = target.read_text(encoding="utf-8") if target.exists() else None
    if original is not None and not args.force:
        sys.exit(f"{target.relative_to(ROOT).as_posix()} already exists; add --force (FORCE=1) to replace it "
                 f"(the current file is backed up and restored if the port fails)")
    if original is not None:
        print(f"backed up current file to {backup(target).relative_to(ROOT).as_posix()}")

    system = (f"You translate RTL from {LANG[src]['name']} to {LANG[dst]['name']}. The translation must be "
              f"cycle-exact: same entity/module name, port names, widths, parameter/generic names and defaults, "
              f"reset values and timing. Output ONLY the complete {LANG[dst]['name']} file in one fenced "
              f"```{LANG[dst]['fence']} block.\n\n{CONVENTIONS}")
    user = (example_pair(args.module, src, dst) +
            f"\nNow translate this module:\n```{LANG[src]['fence']}\n{source.read_text(encoding='utf-8')}```")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    attempt_file = AI_DIR / f"{args.module}.attempt{LANG[dst]['ext']}"
    AI_DIR.mkdir(parents=True, exist_ok=True)

    for attempt in range(1, args.attempts + 1):
        print(f"\n-- port attempt {attempt}/{args.attempts}: {source.name} -> {target.name}")
        reply = chat(messages, think=args.think, show=False)
        code = extract_code(reply)
        if not code:
            messages += [{"role": "assistant", "content": reply},
                         {"role": "user", "content": "Return the whole file in one fenced code block."}]
            continue
        target.write_text(code, encoding="utf-8", newline="\n")
        print("  verifying the translation:")
        ok, stage, log = checks(args.module, dst, compare_ffs=True)
        if ok:
            print(f"\nPORTED: {target.relative_to(ROOT).as_posix()} passes lint, synthesis (same flip-flop "
                  f"count as {source.name}) and the shared cocotb test.")
            return 0
        messages += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": f"The {stage} step failed:\n{log}\n\nFix the translation and "
                                                 f"return the complete corrected file."}]
    attempt_file.write_text(code or reply, encoding="utf-8", newline="\n")
    if original is not None:
        target.write_text(original, encoding="utf-8", newline="\n")
        print(f"\nNOT PORTED. {target.name} restored to the original.")
    else:
        target.unlink()
        print(f"\nNOT PORTED.")
    print(f"Last attempt saved to {attempt_file.relative_to(ROOT).as_posix()} for manual finishing.")
    return 1


# ---------------------------------------------------------------- status

def cmd_status(args) -> int:
    require_model()
    with ollama("/api/show", {"model": MODEL}) as r:
        d = json.load(r)["details"]
    print(f"Ollama {HOST}  model {MODEL} ({d.get('parameter_size')}, {d.get('quantization_level')})  context {CTX}")
    with ollama("/api/ps") as r:
        loaded = json.load(r).get("models", [])
    for m in loaded:
        print(f"  loaded: {m['name']}  {m['size'] / 1e9:.1f} GB total, {m['size_vram'] / 1e9:.1f} GB on GPU")
    if not loaded:
        print("  not loaded yet (first request takes ~1 minute to load the model)")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    for name in ("fix", "port"):
        p = sub.add_parser(name)
        p.add_argument("module")
        p.add_argument("--think", action="store_true",
                       help=f"let the model reason first (slower; capped at {THINK_CAP} tokens)")
        p.add_argument("--attempts", type=int, default=3)
        if name == "port":
            p.add_argument("--to", choices=list(LANG), required=True)
            p.add_argument("--force", action="store_true")
        else:
            p.add_argument("--lang", choices=list(LANG))
    args = ap.parse_args(argv)
    return {"status": cmd_status, "fix": cmd_fix, "port": cmd_port}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
