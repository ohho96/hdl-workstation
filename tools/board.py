#!/usr/bin/env python3
"""Virtual board: run a design live, driven by switches and buttons in HDL Studio.

  python tools/board.py build <module> [--lang sv|vhdl] [--param NAME=VALUE ...]
  python tools/board.py try   <module> [--lang sv|vhdl] [--param ...]   # build, then type commands

The design is compiled with Verilator into a small program (the "board") that HDL Studio
talks to over stdin/stdout, one command per line. VHDL is first turned into Verilog by
GHDL's synthesis (as for schematics), so the board runs what an FPGA would run.

Board commands (numbers in hex; i = input number, o = output number, both from spec.json):
  s i v        set input i to v                    c n      run n clock cycles
  e            settle the logic (no clock edge)     r        report (one line of JSON)
  b i n        input i bounces at random for n cycles, then settles on its value
  U i cpb      input i is a UART line (cpb clocks per bit); w xx queues byte xx on it
  u o cpb      decode output o as a UART line; decoded bytes come back in the report
  k so do      capture output do on each cycle where output so is 1
  l i o        loop output o back into input i every cycle
  t path       record waves to path (VCD)           t -      stop recording
  q            quit

The report: {"cycle": n, "out": [values], "hi": [...], "rise": [...], "uart": {...}, "cap": {...}}
"hi" counts, for each 1-bit output, the cycles it was 1 since the last report, so an LED
driven by PWM can glow at the right brightness; "rise" counts its 0->1 changes, so short
pulses aren't missed when the board runs fast.

Writes build/board/<module>.<lang>/ (spec.json, the program, and board.vcd when recording).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"
VERILATOR = "verilator_bin" if WINDOWS else "verilator"
LANGS = {"sv": ("sv", ".sv"), "vhdl": ("vhdl", ".vhd")}
CLOCKS = re.compile(r"^(clk|clock|.*_clk|clk_.*)$", re.I)
RESETS_LOW = re.compile(r"^(rst_n|reset_n|rstn|resetn|arst_n|nrst)$", re.I)
RESETS_HIGH = re.compile(r"^(rst|reset|arst)$", re.I)
MAX_RECORD = 200_000   # cycles; recording stops by itself after this, to keep the file viewable


class BoardError(Exception):
    pass


def src_of(module: str, lang: str) -> Path:
    folder, ext = LANGS[lang]
    return ROOT / folder / f"{module}{ext}"


def parameters(module: str, lang: str) -> dict[str, int]:
    """The integer parameters (SV) or generics (VHDL) of a module, with their defaults."""
    text = src_of(module, lang).read_text(encoding="utf-8")
    text = re.sub(r"//.*|--.*", "", text)
    if lang == "sv":
        m = re.search(r"\bmodule\s+" + module + r"\s*#\s*\((.*?)\)\s*\(", text, re.S)
        found = re.findall(r"parameter\s+(?:int\s+|integer\s+|int\s+unsigned\s+)?(\w+)\s*=\s*(\d+)\b\s*(?=[,)\n])",
                           m.group(1) + "\n") if m else []
    else:
        m = re.search(r"\bgeneric\s*\((.*?)\)\s*;\s*port\b", text, re.S | re.I)
        found = re.findall(r"(\w+)\s*:\s*(?:integer|natural|positive)\b[^:;]*:=\s*(\d+)", m.group(1), re.I) if m else []
    return {k: int(v) for k, v in found}


def source_sha(f: Path) -> str:
    """What the board was built from, so HDL Studio can tell when the file has changed."""
    return hashlib.sha1(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def layout(module: str) -> dict:
    f = ROOT / "board" / f"{module}.json"
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise BoardError(f"board/{module}.json is not valid JSON: {e}") from e


def env() -> dict:
    e = dict(os.environ)
    if WINDOWS:  # see Makefile
        e.update(VERILATOR_ROOT="C:/msys64/ucrt64/share/verilator", MAKE="mingw32-make")
    return e


def verilog_for(module: str, lang: str, params: dict[str, int], out: Path) -> Path:
    """The Verilog that Verilator will compile: the SV file itself, or GHDL's version of the VHDL."""
    src = src_of(module, lang)
    if lang == "sv":
        return src
    g = subprocess.run(["ghdl", "--synth", "--std=08", "--out=verilog", *[f"-g{k}={v}" for k, v in params.items()],
                        str(src), "-e", module], capture_output=True, text=True, cwd=out, errors="replace")
    if g.returncode != 0:
        raise BoardError("GHDL could not read the VHDL file:\n" + g.stderr.strip())
    v = out / f"{module}.ghdl.v"
    v.write_text(g.stdout, encoding="utf-8", newline="\n")
    return v


def ports_of(module: str, vfile: Path, sv: bool, params: dict[str, int], out: Path) -> list[dict]:
    steps = [f"read_verilog {'-sv ' if sv else ''}{vfile.as_posix()}"]
    if sv:
        steps += [f"chparam -set {k} {v} {module}" for k, v in params.items()]
    j = out / "ports.json"
    steps += [f"hierarchy -top {module}", "proc", f"write_json {j.as_posix()}"]
    p = subprocess.run(["yosys", "-q", "-p", "; ".join(steps)], capture_output=True, text=True, cwd=ROOT,
                       errors="replace")
    if p.returncode != 0:
        err = [line for line in (p.stderr + p.stdout).splitlines() if "ERROR" in line]
        raise BoardError("Yosys could not read the design:\n" + "\n".join(err or [(p.stderr + p.stdout)[-600:]]))
    mod = json.loads(j.read_text(encoding="utf-8"))["modules"][module]
    return [{"name": n, "dir": "in" if p["direction"] == "input" else "out", "width": len(p["bits"])}
            for n, p in mod["ports"].items()]


def auto_widget(p: dict) -> str:
    if p["dir"] == "in":
        return "switch" if p["width"] == 1 else "switches"
    return "led" if p["width"] == 1 else "leds"


def harness(inputs: list[dict], outputs: list[dict], clock: str | None) -> str:
    sets = "\n".join(f"    case {i}: t->{p['name']} = v; break;" for i, p in enumerate(inputs))
    gets = "\n".join(f"    case {i}: return (uint64_t)t->{p['name']};" for i, p in enumerate(outputs))
    clk_hi = f"t->{clock} = 1;" if clock else ""
    clk_lo = f"t->{clock} = 0;" if clock else ""
    return HARNESS % {"sets": sets, "gets": gets, "nin": len(inputs), "nout": len(outputs),
                      "clk_hi": clk_hi, "clk_lo": clk_lo, "has_clock": 1 if clock else 0, "max_record": MAX_RECORD}


HARNESS = r"""// Generated by tools/board.py: the virtual board's link between HDL Studio and the design.
#include "Vboard.h"
#include "verilated.h"
#include "verilated_vcd_c.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <string>
#include <vector>
#include <deque>
#include <algorithm>

static const int NIN = %(nin)d, NOUT = %(nout)d, HAS_CLOCK = %(has_clock)d;
static VerilatedContext* ctx;
double sc_time_stamp() { return 0; }   // the linker asks for it; time comes from the context
static Vboard* t;
static VerilatedVcdC* vcd = nullptr;
static uint64_t cycle = 0, rec_cycles = 0, half = 5;   // half: half a clock period (5 ns) in time units
static bool rec_stopped = false;

static void set_in(int i, uint64_t v) {
  switch (i) {
%(sets)s
    default: break;
  }
}
static uint64_t get_out(int i) {
  switch (i) {
%(gets)s
    default: return 0;
  }
}

static uint64_t in_val[64 + NIN], prev_out[64 + NOUT];
static long hi[64 + NOUT], rise[64 + NOUT];
static uint32_t rnd = 12345;
static uint32_t next_rnd() { rnd = rnd * 1103515245u + 12345u; return rnd >> 16; }

struct Bounce { int in; long left; };
static std::vector<Bounce> bounces;
struct UartIn { int in; long cpb; std::deque<int> q; long pos = -1, tick = 0; int byte = 0; };
static std::vector<UartIn> uart_in;
struct UartOut { int out; long cpb; long tick = -1; int bit = 0, byte = 0; std::string got; };
static std::vector<UartOut> uart_out;
struct Capture { int strobe, data; std::string got; };
static std::vector<Capture> caps;
struct Loop { int in, out; };
static std::vector<Loop> loops;

static void dump() {
  if (vcd) vcd->dump(ctx->time());
}
static void settle() { t->eval(); dump(); }

static void drive_inputs() {
  for (auto& b : bounces) {
    if (b.left > 0) { set_in(b.in, (next_rnd() & 1) ? in_val[b.in] : !in_val[b.in]); b.left--; }
    else set_in(b.in, in_val[b.in]);
  }
  for (auto& u : uart_in) {
    int level = 1;
    if (u.pos < 0 && !u.q.empty()) { u.byte = u.q.front(); u.q.pop_front(); u.pos = 0; u.tick = 0; }
    if (u.pos >= 0) {
      long bitno = u.tick / u.cpb;   // 0 start, 1..8 data, 9 stop
      level = bitno == 0 ? 0 : bitno <= 8 ? (u.byte >> (bitno - 1)) & 1 : 1;
      if (++u.tick >= 10 * u.cpb) u.pos = -1;
    }
    set_in(u.in, level);
  }
  for (auto& l : loops) set_in(l.in, get_out(l.out) & 1);
}

static void sample_outputs() {
  for (int o = 0; o < NOUT; o++) {
    uint64_t v = get_out(o);
    if (v & 1) hi[o]++;
    if ((v & 1) && !(prev_out[o] & 1)) rise[o]++;
    prev_out[o] = v;
  }
  for (auto& u : uart_out) {
    int level = get_out(u.out) & 1;
    if (u.tick < 0) {                      // idle: wait for a start bit
      if (!level) { u.tick = 0; u.byte = 0; }
      continue;
    }
    u.tick++;
    long mid = u.cpb / 2;
    if (u.tick >= u.cpb && (u.tick - mid) %% u.cpb == 0) {   // the middle of each data and stop bit
      long bitno = (u.tick - mid) / u.cpb;
      if (bitno >= 1 && bitno <= 8) u.byte |= level << (bitno - 1);
      if (bitno == 9) {
        char hex[8];
        std::snprintf(hex, sizeof hex, "%%02x%%s", u.byte, level ? "" : "!");   // ! marks a bad stop bit
        u.got += hex; u.got += ' ';
        u.tick = -1;
      }
    }
  }
  for (auto& c : caps)
    if (get_out(c.strobe) & 1) {
      char hex[24];
      std::snprintf(hex, sizeof hex, "%%llx ", (unsigned long long)get_out(c.data));
      c.got += hex;
    }
}

static void run_cycles(uint64_t n) {
  if (!HAS_CLOCK) { drive_inputs(); settle(); sample_outputs(); return; }
  for (uint64_t k = 0; k < n; k++) {
    drive_inputs();
    t->eval();
    %(clk_hi)s
    ctx->timeInc(half); t->eval(); dump();
    sample_outputs();
    %(clk_lo)s
    ctx->timeInc(half); t->eval(); dump();
    cycle++;
    if (vcd && ++rec_cycles >= %(max_record)d) { vcd->close(); delete vcd; vcd = nullptr; rec_stopped = true; }
  }
}

static void report() {
  std::string s = "{\"cycle\":" + std::to_string(cycle) + ",\"out\":[";
  char buf[40];
  for (int o = 0; o < NOUT; o++) {
    std::snprintf(buf, sizeof buf, "%%s\"%%llx\"", o ? "," : "", (unsigned long long)get_out(o));
    s += buf;
  }
  s += "],\"hi\":[";
  for (int o = 0; o < NOUT; o++) { s += (o ? "," : "") + std::to_string(hi[o]); hi[o] = 0; }
  s += "],\"rise\":[";
  for (int o = 0; o < NOUT; o++) { s += (o ? "," : "") + std::to_string(rise[o]); rise[o] = 0; }
  s += "],\"uart\":{";
  for (size_t k = 0; k < uart_out.size(); k++) {
    s += (k ? "," : "") + ("\"" + std::to_string(uart_out[k].out) + "\":\"" + uart_out[k].got + "\"");
    uart_out[k].got.clear();
  }
  s += "},\"cap\":{";
  for (size_t k = 0; k < caps.size(); k++) {
    s += (k ? "," : "") + ("\"" + std::to_string(caps[k].data) + "\":\"" + caps[k].got + "\"");
    caps[k].got.clear();
  }
  size_t pending = 0;
  for (auto& u : uart_in) pending += u.q.size() + (u.pos >= 0);
  s += "},\"sending\":" + std::to_string(pending);
  s += ",\"recording\":" + std::string(vcd ? "true" : "false");
  s += ",\"rec_stopped\":" + std::string(rec_stopped ? "true" : "false") + "}";
  std::printf("%%s\n", s.c_str());
  std::fflush(stdout);
}

int main(int argc, char** argv) {
  ctx = new VerilatedContext;
  ctx->commandArgs(argc, argv);
  ctx->traceEverOn(true);
  t = new Vboard{ctx};
  for (int k = ctx->timeprecision(); k < -9; k++) half *= 10;   // one clock cycle = 10 ns in the waves
  std::memset(in_val, 0, sizeof in_val);
  for (int i = 0; i < NIN; i++) set_in(i, 0);
  %(clk_lo)s
  t->eval();
  for (int o = 0; o < NOUT; o++) prev_out[o] = get_out(o);
  char line[4096];
  while (std::fgets(line, sizeof line, stdin)) {
    char cmd = line[0];
    char* p = line + 1;
    auto num = [&]() -> uint64_t { return std::strtoull(p, &p, 16); };
    if (cmd == 's') { int i = (int)num(); uint64_t v = num(); if (i < NIN) { in_val[i] = v; set_in(i, v); } }
    else if (cmd == 'c') run_cycles(num());
    else if (cmd == 'e') { for (auto& l : loops) set_in(l.in, get_out(l.out) & 1); settle(); }   // no clock edge, nothing advances
    else if (cmd == 'r') report();
    else if (cmd == 'b') { int i = (int)num(); long n = (long)num(); bounces.erase(std::remove_if(bounces.begin(), bounces.end(), [&](const Bounce& b) { return b.in == i; }), bounces.end()); bounces.push_back({i, n}); }
    else if (cmd == 'U') { int i = (int)num(); long cpb = (long)num(); UartIn u; u.in = i; u.cpb = cpb > 0 ? cpb : 1; uart_in.push_back(u); set_in(i, 1); }
    else if (cmd == 'w') { int b = (int)num(); if (!uart_in.empty()) uart_in[0].q.push_back(b & 0xff); }
    else if (cmd == 'u') { int o = (int)num(); long cpb = (long)num(); UartOut u; u.out = o; u.cpb = cpb > 0 ? cpb : 1; uart_out.push_back(u); }
    else if (cmd == 'k') { int so = (int)num(); int d = (int)num(); caps.push_back({so, d, ""}); }
    else if (cmd == 'l') { int i = (int)num(); int o = (int)num(); loops.push_back({i, o}); }
    else if (cmd == 't') {
      while (*p == ' ') p++;
      p[std::strcspn(p, "\r\n")] = 0;
      if (vcd) { vcd->close(); delete vcd; vcd = nullptr; }
      if (std::strcmp(p, "-") != 0 && *p) { ctx->time(0); vcd = new VerilatedVcdC; t->trace(vcd, 99); vcd->open(p); rec_cycles = 0; rec_stopped = false; dump(); }
    }
    else if (cmd == 'q') break;
  }
  if (vcd) vcd->close();
  t->final();
  delete t;
  delete ctx;
  return 0;
}
"""


def key_for(module: str, lang: str, params: dict[str, int]) -> str:
    """Changes whenever the board must be built again: the design, its parameters, its layout or this tool."""
    text = src_of(module, lang).read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha1((text + json.dumps(params, sort_keys=True) + HARNESS
                         + json.dumps(layout(module), sort_keys=True)).encode()).hexdigest()


def build(module: str, lang: str, overrides: dict[str, int], log=print) -> dict:
    src = src_of(module, lang)
    if not src.exists():
        raise BoardError(f"{src.relative_to(ROOT).as_posix()} does not exist")
    lay = layout(module)
    defaults = parameters(module, lang)
    params = {**defaults, **{k: v for k, v in lay.get("params", {}).items() if k in defaults}, **overrides}
    unknown = [k for k in overrides if k not in defaults]
    if unknown:
        raise BoardError(f"{module} has no parameter {', '.join(unknown)} (it has: {', '.join(defaults) or 'none'})")
    changed = {k: v for k, v in params.items() if defaults.get(k) != v}
    out = ROOT / "build" / "board" / f"{module}.{lang}"
    out.mkdir(parents=True, exist_ok=True)
    key = key_for(module, lang, params)
    exe = out / "obj" / ("Vboard.exe" if WINDOWS else "Vboard")
    spec_file = out / "spec.json"
    if spec_file.exists() and exe.exists():
        spec = json.loads(spec_file.read_text(encoding="utf-8"))
        if spec.get("key") == key and "src_sha" in spec:
            log(f"Board for {module} ({lang}) is up to date.")
            return spec

    log(f"Reading the ports of {src.relative_to(ROOT).as_posix()}"
        + (f" ({', '.join(f'{k}={v}' for k, v in changed.items())})" if changed else "") + "...")
    vfile = verilog_for(module, lang, changed, out)
    ports = ports_of(module, vfile, lang == "sv", changed, out)
    clock = next((p["name"] for p in ports if p["dir"] == "in" and p["width"] == 1 and CLOCKS.match(p["name"])), None)
    too_wide = [p["name"] for p in ports if p["width"] > 64]
    if too_wide:
        raise BoardError(f"ports wider than 64 bits can't go on the board: {', '.join(too_wide)}")
    inputs = [p for p in ports if p["dir"] == "in" and p["name"] != clock]
    outputs = [p for p in ports if p["dir"] == "out"]
    reset = next(({"name": p["name"], "active": 0} for p in inputs if p["width"] == 1 and RESETS_LOW.match(p["name"])),
                 next(({"name": p["name"], "active": 1} for p in inputs if p["width"] == 1 and RESETS_HIGH.match(p["name"])),
                      None))

    (out / "board_main.cpp").write_text(harness(inputs, outputs, clock), encoding="utf-8", newline="\n")
    log("Compiling the board with Verilator (the first time takes a little while)...")
    rel = out.relative_to(ROOT).as_posix()
    cmd = [VERILATOR, "--cc", "--exe", "--build", "--trace", "-j", "0", "-Wno-fatal", "-Wno-lint", "-Wno-style",
           "-Wno-TIMESCALEMOD", "-Wno-MULTITOP", "--prefix", "Vboard", "--top-module", module,
           "-MAKEFLAGS", "OPT_FAST=-O1 OPT_SLOW=-O0 OPT_GLOBAL=-O1",
           *([f"-G{k}={v}" for k, v in changed.items()] if lang == "sv" else []),
           vfile.relative_to(ROOT).as_posix(), f"{rel}/board_main.cpp", "--Mdir", f"{rel}/obj"]
    p = subprocess.run(cmd, cwd=ROOT, env=env(), capture_output=True, text=True, errors="replace")
    if p.returncode != 0 or not exe.exists():
        text = p.stdout + p.stderr
        err = [line for line in text.splitlines() if "%Error" in line or "error:" in line or "undefined reference" in line]
        raise BoardError("Verilator could not build the board:\n" + "\n".join(err[:12] or [text[-1500:]]))

    widgets = lay.get("ports", {})
    for p in ports:
        w = dict(widgets.get(p["name"], {}))
        w.setdefault("widget", "clock" if p["name"] == clock else "reset" if reset and p["name"] == reset["name"]
                     else auto_widget(p))
        p.update(w)
    spec = {"module": module, "lang": lang, "key": key, "params": params, "defaults": defaults,
            "ports": ports, "inputs": [p["name"] for p in inputs], "outputs": [p["name"] for p in outputs],
            "clock": clock, "reset": reset, "extras": lay.get("extras", []), "speed": lay.get("speed", 4),
            "note": lay.get("note", ""), "exe": exe.relative_to(ROOT).as_posix(),
            "vcd": f"{rel}/board.vcd", "src_sha": source_sha(src)}
    spec_file.write_text(json.dumps(spec, indent=1), encoding="utf-8")
    log(f"Board ready: {len(inputs)} inputs, {len(outputs)} outputs"
        + (f", clock {clock}" if clock else ", no clock (combinational)") + ".")
    return spec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["build", "try"])
    ap.add_argument("module")
    ap.add_argument("--lang", choices=list(LANGS), default="sv")
    ap.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    a = ap.parse_args()
    try:
        params = {}
        for kv in a.param:
            k, _, v = kv.partition("=")
            if not v.strip().lstrip("-").isdigit():
                raise BoardError(f"--param {kv}: the value must be a whole number")
            params[k.strip()] = int(v)
        spec = build(a.module, a.lang, params)
    except BoardError as e:
        print(f"error: {e}")
        return 1
    if a.what == "try":
        print("inputs:", spec["inputs"], " outputs:", spec["outputs"], " (commands: see the top of tools/board.py)")
        subprocess.run([str(ROOT / spec["exe"])], cwd=ROOT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
