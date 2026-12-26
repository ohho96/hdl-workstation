#!/usr/bin/env python3
"""Code coverage: which parts of a design did the last test actually exercise?

  python tools/coverage.py <module> [--lang sv|vhdl] [--src test-sv|uvm-sv|uvm-py-sv|...]

Three measures, from the waveform of the last run (run the test first):

  Toggle   every bit of every signal went 0->1 and 1->0             SV and VHDL
  States   every state of each state machine was visited            SV and VHDL
  Lines    every line and branch (if/else, case item) ran           SV only

Line coverage: none of the simulators that run the cocotb tests here can count lines
(Icarus can't; GHDL can only with its GCC back end, not this one). So the inputs the
test drove, which the waveform recorded, are played back into a Verilator build of the
same design with coverage turned on. Verilator counts every line and branch. The design's
outputs in the replay are compared with the original run, so a replay that went
differently is reported instead of trusted.

Writes build/coverage/<module>.<lang>.json (read by HDL Studio) and prints a report.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import waves  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"
VERILATOR = "verilator_bin" if WINDOWS else "verilator"
VCOV = "verilator_coverage_bin" if WINDOWS else "verilator_coverage"
CLOCKS = re.compile(r"^(clk|clock|.*_clk|clk_.*)$")


class CoverageError(Exception):
    pass


# ---------------------------------------------------------------- toggle and state coverage

def toggles(sig: dict) -> tuple[int, int, list[int]]:
    """(bits that toggled both ways, bits, bit numbers that didn't). Bit 0 is the LSB."""
    w = sig["width"]
    rose, fell = [False] * w, [False] * w
    prev = None
    for _, v in sig["changes"]:
        if prev is not None and len(v) == w:
            for k in range(w):
                a, b = prev[w - 1 - k], v[w - 1 - k]
                if a == "0" and b == "1":
                    rose[k] = True
                elif a == "1" and b == "0":
                    fell[k] = True
        prev = v if len(v) == w else prev
    missed = [k for k in range(w) if not (rose[k] and fell[k])]
    return w - len(missed), w, missed


def states(sig: dict) -> dict:
    seen, trans, prev = [], set(), None
    for _, v in sig["changes"]:
        if v in ("x", "U") or set(v) <= set("xz"):
            continue
        if v not in seen:
            seen.append(v)
        if prev is not None and prev != v:
            trans.add((prev, v))
        prev = v
    allv = sig.get("states") or seen
    return {"name": sig["name"], "states": allv, "visited": [s for s in allv if s in seen],
            "missed": [s for s in allv if s not in seen], "transitions": sorted(trans)}


# ---------------------------------------------------------------- line coverage by replay

def sv_ports(module: str) -> list[tuple[str, str]]:
    """(direction, name) of each port, from the module header."""
    src = re.sub(r"//.*", "", (ROOT / "sv" / f"{module}.sv").read_text(encoding="utf-8"))
    m = re.search(rf"\bmodule\s+{module}\b(.*?)\)\s*;", src, re.S)
    if not m:
        raise CoverageError(f"could not find the ports of module {module}")
    header = m.group(1)
    header = header[header.rfind("(") if "#(" not in header else header.find("(", header.find(")") + 1):]
    ports, direction = [], None
    for part in header.strip("( \n").split(","):
        d = re.search(r"\b(input|output|inout)\b", part)
        direction = d.group(1) if d else direction
        name = re.findall(r"(\w+)\s*(?:\[[^\]]*\]\s*)*$", part.strip())
        if direction and name:
            ports.append((direction, name[-1]))
    return ports


def sv_parameters(module: str) -> list[str]:
    src = re.sub(r"//.*", "", (ROOT / "sv" / f"{module}.sv").read_text(encoding="utf-8"))
    m = re.search(rf"\bmodule\s+{module}\s*#\s*\((.*?)\)\s*\(", src, re.S)
    return re.findall(r"(\w+)\s*=", m.group(1)) if m else []


def replay(module: str, data: dict) -> dict:
    out = ROOT / "build" / "coverage" / module
    out.mkdir(parents=True, exist_ok=True)
    sigs = {s["name"]: s for s in data["signals"] if s["scope"] == data["main"]}
    ports = sv_ports(module)
    missing = [n for _, n in ports if n not in sigs]
    if missing:
        raise CoverageError(f"the waveform has no {', '.join(missing)}: is it from this module?")
    ins = [(n, sigs[n]) for d, n in ports if d == "input"]
    outs = [(n, sigs[n]) for d, n in ports if d != "input"]
    if any(s["width"] > 64 for _, s in ins):
        raise CoverageError("inputs wider than 64 bits are not supported")

    # Stimulus: every input change, in time order, clocks first within one time step.
    events = []
    for idx, (name, s) in enumerate(ins):
        for t, v in s["changes"]:
            v = v.replace("x", "0").replace("z", "0")
            events.append((t // 1000, 0 if CLOCKS.match(name) else 1, idx, int(v, 2) if v else 0))
    events.sort()
    (out / "stim.txt").write_text("".join(f"{t} {i} {v:x}\n" for t, _, i, v in events), encoding="ascii")

    params = [p for p in sv_parameters(module) if p in data["params"]]
    def rng(s: dict) -> str:
        return f"[{s['width'] - 1}:0] " if s["width"] > 1 else ""
    decl = "\n".join(f"  logic {rng(s)}{n} = '0;" for n, s in ins)
    decl += "\n" + "\n".join(f"  wire {rng(s)}{n};" for n, s in outs)
    apply = "\n".join(
        f"        {i}: {n} {'=' if CLOCKS.match(n) else '<='} val[{s['width'] - 1}:0];" for i, (n, s) in enumerate(ins))
    inst_params = ("#(" + ", ".join(f".{p}({data['params'][p]})" for p in params) + ") ") if params else ""
    conns = ",\n".join(f"    .{n}({n})" for _, n in ports)
    outs_args = "".join(f", {n}" for n, _ in outs)
    fmt = " ".join("%b" for _ in outs)
    tb = f"""`timescale 1ps/1ps
// Generated by tools/coverage.py: plays back the inputs recorded in the waveform.
module cov_tb;
{decl}
  {module} {inst_params}dut (
{conns}
  );
  integer fi, fo, n, idx;
  longint t;
  logic [63:0] val;
  initial begin
    fi = $fopen("stim.txt", "r");
    fo = $fopen("check.txt", "w");
    while (!$feof(fi)) begin
      n = $fscanf(fi, "%d %d %h\\n", t, idx, val);
      if (n != 3) break;
      if (t > $time) begin
        #(t - $time);
        $fwrite(fo, "%0d {fmt}\\n", $time{outs_args});
      end
      case (idx)
{apply}
        default: ;
      endcase
    end
    #1000;
    $fclose(fi); $fclose(fo);
    $finish;
  end
endmodule
"""
    (out / "cov_tb.sv").write_text(tb, encoding="utf-8", newline="\n")
    rel = out.relative_to(ROOT).as_posix()
    cmd = [VERILATOR, "--binary", "--timing", "--coverage-line", "--coverage-expr", "-j", "0",
           "-Wno-fatal", "-Wno-lint", "-Wno-style", "-Wno-TIMESCALEMOD",
           "-MAKEFLAGS", "OPT_FAST=-O1 OPT_SLOW=-O0 OPT_GLOBAL=-O2",
           f"sv/{module}.sv", f"{rel}/cov_tb.sv", "--top-module", "cov_tb", "--Mdir", f"{rel}/obj"]
    env = dict(os.environ)
    if WINDOWS:  # see Makefile
        env.update(VERILATOR_ROOT="C:/msys64/ucrt64/share/verilator", MAKE="mingw32-make")
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, errors="replace")
    if p.returncode != 0:
        err = [l for l in (p.stdout + p.stderr).splitlines() if "%Error" in l or "error:" in l]
        raise CoverageError("Verilator could not build the replay:\n" + "\n".join(err[:10]))
    exe = out / "obj" / ("Vcov_tb.exe" if WINDOWS else "Vcov_tb")
    for f in ("coverage.dat", "check.txt"):
        (out / f).unlink(missing_ok=True)
    (out / "logs").mkdir(exist_ok=True)
    p = subprocess.run([str(exe), "+verilator+coverage+file+coverage.dat"], cwd=out, env=env,
                       capture_output=True, text=True, errors="replace")
    if not (out / "coverage.dat").exists():
        raise CoverageError("the replay wrote no coverage:\n" + (p.stdout + p.stderr)[-800:])

    # Did the replay behave like the original run?
    checked = bad = 0
    first_bad = None
    for line in (out / "check.txt").read_text().splitlines():
        f = line.split()
        t = int(f[0]) * 1000
        for (name, s), got in zip(outs, f[1:]):
            want = waves_value(s, t - 1)
            if want is None or set(want) - {"0", "1"} or set(got) - {"0", "1"}:
                continue
            checked += 1
            if want != got:
                bad += 1
                first_bad = first_bad or f"{name} at {t / 1e6:g} ns: test had {want}, replay had {got}"
    # Line and branch counts, as an lcov report
    info = out / "coverage.info"
    p = subprocess.run([VCOV, "--write-info", str(info), str(out / "coverage.dat")], capture_output=True,
                       text=True, env=env, errors="replace")
    if not info.exists():
        raise CoverageError("verilator_coverage failed:\n" + (p.stdout + p.stderr)[-500:])
    lines: dict[int, int] = {}
    branches: dict[int, list[int]] = {}
    cur = None
    for l in info.read_text(errors="replace").splitlines():
        if l.startswith("SF:"):
            cur = Path(l[3:]).name == f"{module}.sv"
        elif cur and l.startswith("DA:"):
            n, c = l[3:].split(",")[:2]
            lines[int(n)] = max(lines.get(int(n), 0), int(c))
        elif cur and l.startswith("BRDA:"):
            n, _, _, c = l[5:].split(",")
            branches.setdefault(int(n), []).append(0 if c == "-" else int(c))
    return {"lines": lines, "branches": branches, "checked": checked, "mismatches": bad, "first_mismatch": first_bad}


def waves_value(sig: dict, t: int) -> str | None:
    ch, lo, hi, r = sig["changes"], 0, len(sig["changes"]) - 1, None
    while lo <= hi:
        m = (lo + hi) // 2
        if ch[m][0] <= t:
            r, lo = ch[m][1], m + 1
        else:
            hi = m - 1
    return r


# ---------------------------------------------------------------- main

def measure(module: str, lang: str, src: str | None = None) -> dict:
    src = src or f"test-{lang}"
    try:
        data = waves.load(module, src)
    except waves.WaveError as e:
        if str(e) == "no_waves":
            raise CoverageError(f"there is no waveform from {src} for {module}: run the test first") from None
        raise CoverageError(str(e)) from None
    main = [s for s in data["signals"] if s["scope"] == data["main"]]
    tog = []
    for s in main:
        if s["kind"] == "bits":
            hit, n, missed = toggles(s)
            tog.append({"name": s["name"], "hit": hit, "bits": n, "missed": missed})
    fsm = [states(s) for s in main if s["kind"] == "enum" and not s["name"].endswith("_d")]
    result = {"module": module, "lang": lang, "source": data["label"], "wave": data["file"],
              "file": f"sv/{module}.sv" if lang == "sv" else f"vhdl/{module}.vhd",
              "toggle": tog, "fsm": fsm, "lines": None, "branches": None}
    if lang == "sv":
        r = replay(module, data)
        result.update(lines={str(k): v for k, v in sorted(r["lines"].items())},
                      branches={str(k): v for k, v in sorted(r["branches"].items())},
                      replay={"checked": r["checked"], "mismatches": r["mismatches"], "first": r["first_mismatch"]})
    s = summary(result)
    result["summary"] = s
    out = ROOT / "build" / "coverage" / f"{module}.{lang}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result), encoding="utf-8")
    return result


def pct(a: int, b: int) -> float | None:
    return round(100 * a / b, 1) if b else None


def summary(r: dict) -> dict:
    s = {"toggle": pct(sum(t["hit"] for t in r["toggle"]), sum(t["bits"] for t in r["toggle"])),
         "states": pct(sum(len(f["visited"]) for f in r["fsm"]), sum(len(f["states"]) for f in r["fsm"]))}
    if r["lines"] is not None:
        s["lines"] = pct(sum(1 for c in r["lines"].values() if c), len(r["lines"]))
        br = [c for v in r["branches"].values() for c in v]
        s["branches"] = pct(sum(1 for c in br if c), len(br))
    return s


def report(r: dict) -> str:
    s = r["summary"]
    lines = [f"Coverage of {r['file']} from the waveform of: {r['source']}", ""]
    name = {"lines": "Lines run", "branches": "Branches and conditions", "toggle": "Bits toggled", "states": "States visited"}
    for k in ("lines", "branches", "toggle", "states"):
        if k in s and s[k] is not None:
            lines.append(f"  {name[k]:24} {s[k]:5.1f}%")
    if r.get("replay"):
        rp = r["replay"]
        lines.append(f"  Replay check             {rp['checked']} output values compared, {rp['mismatches']} different")
        if rp["mismatches"]:
            lines.append(f"  WARNING: the replay did not behave like the test ({rp['first']}).")
            lines.append("  Line counts may be off: the test may drive inputs in a way the replay can't copy.")
    if r["lines"] is not None:
        miss = [int(k) for k, v in r["lines"].items() if not v]
        part = [int(k) for k, v in r["branches"].items() if 0 in v and any(v)]
        src = (ROOT / r["file"]).read_text(encoding="utf-8").splitlines()
        for title, nums in (("Lines that never ran", miss), ("Branches taken only one way", part)):
            if nums:
                lines += ["", f"{title}:"] + [f"  {r['file']}:{n}: {src[n - 1].strip()}" for n in nums if n <= len(src)]
    flat = [f"{t['name']}[{b}]" if t["bits"] > 1 else t["name"] for t in r["toggle"] for b in t["missed"]]
    if flat:
        lines += ["", "Bits that never toggled both ways: " + ", ".join(flat[:40]) + (" ..." if len(flat) > 40 else "")]
    for f in r["fsm"]:
        if f["missed"]:
            lines += ["", f"States of {f['name']} never visited: " + ", ".join(f["missed"])]
    if r["lang"] == "vhdl":
        lines += ["", "(Line coverage is for SystemVerilog only: GHDL here can't count lines. "
                  "Run coverage on the SystemVerilog version to see lines and branches.)"]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("module")
    ap.add_argument("--lang", choices=("sv", "vhdl"), default="sv")
    ap.add_argument("--src", help="which waveform (default: the test in this language)")
    a = ap.parse_args()
    try:
        r = measure(a.module, a.lang, a.src)
    except CoverageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(report(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
