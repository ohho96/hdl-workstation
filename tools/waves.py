#!/usr/bin/env python3
"""Read the waveform files the simulators write, for the viewer in HDL Studio.

Each run leaves its waveform in build/:
  Test, SystemVerilog   Icarus    build/cocotb_icarus/<m>/<m>.fst
  Test, VHDL            GHDL      build/cocotb_ghdl/<m>/<m>.ghw
  UVM, SystemVerilog    Verilator build/uvm/<m>/waves.vcd
  UVM, Python           Icarus / GHDL, in build/pyuvm_icarus|ghdl/<m>/

FST is turned into VCD with fst2vcd and GHW into text with ghwdump (both come with
GTKWave and GHDL), then read here. Times are given in femtoseconds, so every format
uses the same unit.

  python tools/waves.py <module> [--src test-sv|test-vhdl|uvm-sv|uvm-py-sv|uvm-py-vhdl]
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_CHANGES = 1_500_000      # beyond this the page gets slow: use GTKWave instead
UNITS = {"fs": 1, "ps": 10**3, "ns": 10**6, "us": 10**9, "ms": 10**12, "s": 10**15}


class WaveError(Exception):
    pass


def sources(module: str) -> list[dict]:
    """The waveform files that exist for a module, newest first."""
    b = ROOT / "build"
    found = [
        ("test-sv", "Test, SystemVerilog", b / "cocotb_icarus" / module / f"{module}.fst"),
        ("test-vhdl", "Test, VHDL", b / "cocotb_ghdl" / module / f"{module}.ghw"),
        ("uvm-sv", "UVM, SystemVerilog", b / "uvm" / module / "waves.vcd"),
        ("uvm-py-sv", "UVM (Python), SystemVerilog", b / "pyuvm_icarus" / module / f"{module}.fst"),
        ("uvm-py-vhdl", "UVM (Python), VHDL", b / "pyuvm_ghdl" / module / f"{module}.ghw"),
        ("board-sv", "Board session, SystemVerilog", b / "board" / f"{module}.sv" / "board.vcd"),
        ("board-vhdl", "Board session, VHDL", b / "board" / f"{module}.vhdl" / "board.vcd"),
    ]
    # Formal verification: the trace of each broken rule and of each goal reached.
    res = b / "formal" / module / "result.json"
    if res.exists():
        r = json.loads(res.read_text(encoding="utf-8"))
        for x in r.get("rules", []):
            if x.get("trace"):
                found.append((f"formal-{x['name']}", f"Formal: {x['name']} broken", b / "formal" / module / x["trace"]))
        for c in r.get("covers", []):
            if c.get("trace"):
                found.append((f"formal-{c['name']}", f"Formal goal: {c['name']}", b / "formal" / module / c["trace"]))
    out = [{"id": i, "label": label, "path": p.relative_to(ROOT).as_posix(), "mtime": p.stat().st_mtime}
           for i, label, p in found if p.exists()]
    return sorted(out, key=lambda s: -s["mtime"])


def tool(name: str) -> str:
    exe = shutil.which(name) or shutil.which(name + ".exe")
    if not exe and Path(f"C:/msys64/ucrt64/bin/{name}.exe").exists():
        exe = f"C:/msys64/ucrt64/bin/{name}.exe"
    if not exe:
        raise WaveError(f"{name} was not found. It comes with "
                        f"{'GTKWave' if name.startswith('fst') else 'GHDL'}; run setup again.")
    return exe


def run_text(cmd: list[str]) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if p.returncode != 0:
        raise WaveError(f"{Path(cmd[0]).stem} could not read the file:\n{p.stderr.strip()[:500]}")
    return p.stdout


# ---------------------------------------------------------------- values

BIT = {"0": "0", "1": "1", "x": "x", "X": "x", "z": "z", "Z": "z", "U": "x", "W": "x", "-": "x",
       "L": "0", "H": "1", "u": "x", "w": "x", "l": "0", "h": "1"}


class Sig:
    __slots__ = ("scope", "name", "width", "kind", "changes", "enum", "etype")

    def __init__(self, scope: str, name: str, width: int, kind: str = "bits"):
        self.scope, self.name, self.width, self.kind = scope, name, width, kind
        self.changes: list[list] = []
        self.enum: dict[int, str] | None = None    # every state of an enum type, when known
        self.etype = ""

    def add(self, t: int, v: str) -> None:
        if self.changes and self.changes[-1][1] == v:
            return
        if self.changes and self.changes[-1][0] == t:   # several values at one time: keep the last
            self.changes[-1][1] = v
            if len(self.changes) > 1 and self.changes[-2][1] == v:
                self.changes.pop()
            return
        self.changes.append([t, v])


def widen(v: str, width: int) -> str:
    v = "".join(BIT.get(c, "x") for c in v)
    if len(v) < width:   # VCD drops leading zeros; x and z extend themselves
        v = (v[0] if v[0] in "xz" else "0") * (width - len(v)) + v
    return v[-width:]


# ---------------------------------------------------------------- VCD

def read_vcd(text: str) -> tuple[list[Sig], int]:
    sigs: list[Sig] = []
    by_id: dict[str, list[Sig]] = {}
    scope: list[str] = []
    scale = 1
    pos, n = 0, len(text)
    # Header: read keyword blocks up to $enddefinitions.
    head_end = text.find("$enddefinitions")
    if head_end < 0:
        raise WaveError("not a complete VCD file")
    head = text[:head_end]
    m = re.search(r"\$timescale\s+(\d+)\s*([a-z]+)\s+\$end", head)
    if m:
        scale = int(m.group(1)) * UNITS.get(m.group(2), 1)
    for kw, body in re.findall(r"\$(\w+)\s+(.*?)\s*\$end", head, re.S):
        if kw == "scope":
            scope.append(body.split()[-1])
        elif kw == "upscope":
            scope and scope.pop()
        elif kw == "var":
            f = body.split()
            vtype, width, ident, name = f[0], int(f[1]), f[2], f[3]
            kind = ("param" if vtype == "parameter" else "real" if vtype in ("real", "realtime")
                    else "int" if vtype == "integer" else "bits")
            s = Sig(".".join(scope), name, width, kind)
            sigs.append(s)
            by_id.setdefault(ident, []).append(s)
    pos = text.find("$end", head_end) + 4
    t, total = 0, 0
    vector = None          # "b0101" / "r1.5" waiting for its identifier
    for tok in text[pos:].split():
        if vector is not None:
            for s in by_id.get(tok, ()):
                s.add(t, vector[1:] if s.kind == "real" else widen(vector[1:], s.width))
                total += 1
            vector = None
        elif tok[0] == "#":
            t = int(tok[1:]) * scale
        elif tok[0] == "$":    # $dumpvars, $end, $dumpoff ...
            continue
        elif tok[0] in "bBrR":
            vector = tok
        else:                  # scalar: value then identifier, no space
            for s in by_id.get(tok[1:], ()):
                s.add(t, widen(tok[0], s.width))
                total += 1
        if total > MAX_CHANGES:
            raise WaveError("too_big")
    return sigs, t


# ---------------------------------------------------------------- GHW

GHW_SIG = re.compile(r"^(\s*)(port-in|port-out|port-inout|port-buffer|port-linkage|signal)\s+(\w+):\s*(.*?):\s*#(\d+)(?:-#(\d+))?\s*$")
GHW_SCOPE = re.compile(r"^(\s*)(instance|block|generate-for|generate-if|generate)\s+(.+?):\s*$")
RANGE = re.compile(r"\((-?\d+)\s+(downto|to)\s+(-?\d+)\)")


def read_ghw(path: Path) -> tuple[list[Sig], int]:
    exe = tool("ghwdump")
    hier = run_text([exe, "-h", str(path)])
    sigs: list[Sig] = []
    elems: dict[int, tuple[Sig, int]] = {}       # element number -> (signal, bit position)
    stack: list[tuple[int, str]] = []            # (indent, name)
    for line in hier.splitlines():
        if not line.strip() or line.strip() == "design":
            continue
        indent = len(line) - len(line.lstrip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        m = GHW_SCOPE.match(line)
        if m:
            stack.append((indent, m.group(3).split("(")[0].strip()))
            continue
        m = GHW_SIG.match(line)
        if m:
            name, typ, a = m.group(3), m.group(4), int(m.group(5))
            b = int(m.group(6) or a)
            count = b - a + 1
            scope = ".".join(n for _, n in stack)
            if count == 1:
                s = Sig(scope, name, 1, "auto")     # bit, enum or integer: decided by its values
                s.etype = typ.strip()
            else:
                r = RANGE.findall(typ)
                if len(r) != 1 or abs(int(r[0][0]) - int(r[0][2])) + 1 != count:
                    continue                         # arrays of vectors, records: not shown
                s = Sig(scope, name, count)
            sigs.append(s)
            for k in range(count):
                elems[a + k] = (s, k)
            continue
        if not line.lstrip().startswith(("process", "package")):
            stack.append((indent, line.strip().rstrip(":").split()[-1]))
    if not sigs:
        return [], 0
    state: dict[Sig, list[str]] = {s: ["x"] * s.width for s in sigs}
    t, total = 0, 0
    dirty: set[Sig] = set()

    def flush() -> None:
        nonlocal total
        for s in dirty:
            s.add(t, "".join(state[s]))
            total += 1
        dirty.clear()
        if total > MAX_CHANGES:
            raise WaveError("too_big")

    p = subprocess.Popen([exe, "-s", str(path)], stdout=subprocess.PIPE, text=True, errors="replace")
    for line in p.stdout:
        if line.startswith("Time is "):
            flush()
            num, unit = line[8:].split()
            t = int(num) * UNITS.get(unit, 1)
            continue
        if not line.startswith("#"):
            continue
        num, _, rest = line[1:].partition(": ")
        e = elems.get(int(num))
        if not e:
            continue
        s, k = e
        val = rest.rsplit(" (", 1)[0].strip()
        if s.kind == "auto":
            if len(val) == 3 and val[0] == "'" and val[2] == "'":
                v = BIT.get(val[1], "x")
            else:
                v = val
                s.kind = "int" if re.fullmatch(r"-?\d+", val) else "enum"
        elif s.kind in ("enum", "int"):
            v = val
        else:
            v = BIT.get(val[1], "x") if len(val) == 3 else "x"
        if state[s][k] != v:
            state[s][k] = v
            dirty.add(s)
        elif not s.changes and s not in dirty:
            dirty.add(s)
    flush()
    p.wait()
    types = {name: [v.strip() for v in body.split(",")]
             for name, body in re.findall(r"type\s+(\w+)\s+is\s+\(([^)]*)\);", run_text([exe, "-t", str(path)]))
             if "'" not in body}
    for s in sigs:
        if s.kind == "auto":
            s.kind = "bits"
        if s.kind == "enum" and s.etype in types:
            s.enum = dict(enumerate(types[s.etype]))
    return sigs, t


# ---------------------------------------------------------------- SV enums

def sv_enums(module: str) -> dict[str, dict[str, str]]:
    """Signal name -> {bit pattern: state name} for enum-typed signals in sv/<module>.sv,
    so Icarus and Verilator waves show state names as GHDL does."""
    f = ROOT / "sv" / f"{module}.sv"
    if not f.exists():
        return {}
    src = re.sub(r"//.*", "", f.read_text(encoding="utf-8", errors="replace"))
    out: dict[str, dict[str, str]] = {}
    for body, tname in re.findall(r"typedef\s+enum\b[^{]*\{([^}]*)\}\s*(\w+)\s*;", src):
        names, nxt = {}, 0
        for item in body.split(","):
            item = item.strip()
            if not item:
                continue
            name, _, val = item.partition("=")
            val = val.strip()
            if val:
                m = re.fullmatch(r"(?:\d+)?'([bdh])([0-9a-fA-F_]+)|(\d+)", val)
                if m and m.group(3):
                    nxt = int(m.group(3))
                elif m:
                    nxt = int(m.group(2).replace("_", ""), {"b": 2, "d": 10, "h": 16}[m.group(1)])
            names[nxt] = name.strip()
            nxt += 1
        for decl in re.findall(rf"\b{tname}\s+([\w\s,]+?)\s*[;=]", src):
            for sig in decl.split(","):
                out[sig.strip()] = {k: v for k, v in names.items()}
    return out


# ---------------------------------------------------------------- loading

CACHE: dict[str, tuple[float, dict]] = {}


def load(module: str, src: str | None = None) -> dict:
    found = sources(module)
    if not found:
        raise WaveError("no_waves")
    pick = next((s for s in found if s["id"] == src), None) if src else found[0]
    if not pick:
        raise WaveError("no_waves")
    path = ROOT / pick["path"]
    key = f"{module}:{pick['id']}"
    if key in CACHE and CACHE[key][0] == pick["mtime"]:
        return CACHE[key][1]
    if path.suffix == ".ghw":
        sigs, end = read_ghw(path)
    elif path.suffix == ".fst":
        sigs, end = read_vcd(run_text([tool("fst2vcd"), str(path)]))
    else:
        sigs, end = read_vcd(path.read_text(encoding="utf-8", errors="replace"))
    # Hide simulator and UVM internals. Parameters are kept apart (Verilator dumps them as signals).
    sigs = [s for s in sigs if not re.search(r"(^|\.)(\$unit|uvm_pkg[^.]*|cocotb_iverilog_dump)($|\.)", s.scope)
            and "__V" not in s.name and s.changes
            and not (pick["id"].startswith("formal-") and (s.name.endswith("_EN") or s.name.startswith("smt_")))]
    consts = [s for s in sigs if s.kind == "param" or (s.name.isupper() and len(s.changes) == 1)]
    sigs = [s for s in sigs if s not in consts]
    enums = sv_enums(module) if path.suffix != ".ghw" else {}
    for s in sigs:
        if s.name in enums and s.kind == "bits":
            s.kind = "enum"
            s.enum = enums[s.name]
            for c in s.changes:
                c[1] = s.enum.get(int(c[1], 2), c[1]) if set(c[1]) <= {"0", "1"} else c[1]
    params = {}
    for s in consts:
        v = str(s.changes[-1][1])
        if set(v) <= {"0", "1"} and v:
            params[(s.scope, s.name)] = int(v, 2)
    # Show the design's own signals first: the scope named after the module, or the DUT.
    scopes = list(dict.fromkeys(s.scope for s in sigs))
    main = next((sc for sc in scopes if sc.split(".")[-1] in (module, "dut")), scopes[0] if scopes else "")
    order = {"clk": 0, "clock": 0, "rst_n": 1, "rst": 1, "reset": 1}
    default = [i for i, s in sorted(enumerate(sigs), key=lambda e: (order.get(e[1].name, 2), e[0]))
               if s.scope == main]
    data = {
        "source": pick["id"], "label": pick["label"], "file": pick["path"], "sources": found,
        "end": end, "main": main,
        "params": {n: v for (sc, n), v in params.items() if sc == main},
        "signals": [{"scope": s.scope, "name": s.name, "width": s.width, "kind": s.kind,
                     "changes": s.changes, **({"states": list(s.enum.values())} if s.enum else {})} for s in sigs],
        "default": default,
    }
    CACHE[key] = (pick["mtime"], data)
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("module")
    ap.add_argument("--src")
    a = ap.parse_args()
    try:
        d = load(a.module, a.src)
    except WaveError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"{d['file']}  end {d['end'] / 1e6:g} ns  main scope {d['main']}")
    for i, s in enumerate(d["signals"]):
        mark = "*" if i in d["default"] else " "
        last = s["changes"][-1][1]
        print(f" {mark} {s['scope'] + '.' + s['name']:40} {s['kind']:5} w{s['width']:<3} "
              f"{len(s['changes']):6} changes  last={last}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
