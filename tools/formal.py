#!/usr/bin/env python3
"""Formal verification: prove a design's rules for every possible input.

  python tools/formal.py [module ...]        (no modules: every design with rules)

The rules live in the SystemVerilog design, in an `ifdef FORMAL block that simulators and
synthesis never see:

  `ifdef FORMAL
    // FORMAL_PARAMS: DEPTH=4 WIDTH=2      small parameters keep the proof quick
    // FORMAL_DEPTH: 20                    how many clock cycles to search (default 20)
    always @(posedge clk) if (rst_n) begin
      a_no_overflow: assert (count <= DEPTH);   // a rule: must hold in every cycle
    end
    always @(posedge clk) c_full: cover (full); // a goal: show me inputs that get here
  `endif

Each rule ends up:
  proven     it can never break, from any state the design can reach
  broken     here is the shortest input sequence that breaks it (a waveform)
  unproven   no break within FORMAL_DEPTH cycles, but the proof did not close: usually
             the rules need a helper rule about the design's state (see README)

How: Yosys reads the design with its rules and writes it as logic equations (SMT-LIB);
yosys-smtbmc asks the Z3 solver (1) to find a break within N cycles (bounded model
check), (2) whether N good cycles in a row always lead to a good one (induction), and
(3) to reach each cover goal. Results: build/formal/<module>/result.json and .vcd traces.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = 300


class FormalError(Exception):
    pass


def smtbmc_cmd() -> list[str]:
    """yosys-smtbmc is a Python script. Its Windows .exe launcher fails here, so run the script."""
    for script in (Path("C:/msys64/ucrt64/bin/yosys-smtbmc-script.py"),):
        if script.exists():
            py = shutil.which("python") or "python"
            if Path("C:/msys64/ucrt64/bin/python.exe").exists():
                py = "C:/msys64/ucrt64/bin/python.exe"
            return [py, str(script)]
    exe = shutil.which("yosys-smtbmc")
    if not exe:
        raise FormalError("yosys-smtbmc was not found. It comes with Yosys; run setup again.")
    return [exe]


def modules_with_rules() -> list[str]:
    return sorted(p.stem for p in (ROOT / "sv").glob("*.sv")
                  if not p.stem.startswith("tb_") and "`ifdef FORMAL" in p.read_text(encoding="utf-8"))


def read_rules(module: str) -> dict:
    path = ROOT / "sv" / f"{module}.sv"
    if not path.exists():
        raise FormalError(f"there is no sv/{module}.sv (formal verification is for SystemVerilog)")
    src = path.read_text(encoding="utf-8")
    if "`ifdef FORMAL" not in src:
        raise FormalError(f"sv/{module}.sv has no rules yet. Add an `ifdef FORMAL block (see README, "
                          "'Formal verification'), or create a new module, which comes with an example.")
    params, depth, labels = {}, 20, {}
    nest = 0                # `ifdef depth inside the FORMAL block (0: outside it)
    for n, line in enumerate(src.splitlines(), 1):
        d = line.strip()
        if nest == 0 and re.match(r"`ifdef\s+FORMAL\b", d):
            nest = 1
            continue
        if nest:
            if re.match(r"`if(n?def)\b", d):
                nest += 1
            elif d.startswith("`endif"):
                nest -= 1
        if not nest:
            continue
        m = re.search(r"//\s*FORMAL_PARAMS:\s*(.*)", line)
        if m:
            params = dict(re.findall(r"(\w+)\s*=\s*(\d+)", m.group(1)))
        m = re.search(r"//\s*FORMAL_DEPTH:\s*(\d+)", line)
        if m:
            depth = int(m.group(1))
        for name, kind in re.findall(r"\b(\w+)\s*:\s*(assert|assume|cover)\b", re.sub(r"//.*", "", line)):
            labels[name] = {"line": n, "kind": kind, "text": line.strip()}
    return {"params": params, "depth": depth, "labels": labels, "file": f"sv/{module}.sv"}


def run(cmd: list[str], cwd: Path) -> str:
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise FormalError(f"the solver took longer than {TIMEOUT} s. Try smaller FORMAL_PARAMS "
                          "or a smaller FORMAL_DEPTH.") from None
    return p.stdout + p.stderr


def check(module: str, log=print) -> dict:
    info = read_rules(module)
    out = ROOT / "build" / "formal" / module
    out.mkdir(parents=True, exist_ok=True)
    for f in [*out.glob("*.vcd"), out / "result.json"]:
        f.unlink(missing_ok=True)
    start = time.time()
    chparam = " ".join(f"-chparam {k} {v}" for k, v in info["params"].items())
    script = (f"read_verilog -sv -formal {info['file']}; hierarchy -top {module} {chparam}; "
              f"prep -top {module}; async2sync; dffunmap; write_smt2 -wires {out.relative_to(ROOT).as_posix()}/design.smt2")
    log(f"Yosys: reading {info['file']} with its rules"
        + (f" ({', '.join(f'{k}={v}' for k, v in info['params'].items())})" if info["params"] else ""))
    p = subprocess.run(["yosys", "-q", "-p", script], cwd=ROOT, capture_output=True, text=True, errors="replace")
    if p.returncode != 0:
        msg = (p.stdout + p.stderr).strip()
        hint = ""
        if re.search(r"unexpected '@'|\|->|\|=>", msg):
            hint = ("\nThe free Yosys doesn't accept 'assert property (@(posedge clk) ...)'. Write the rule "
                    "inside 'always @(posedge clk)' instead, e.g.  always @(posedge clk) a_x: assert (...);")
        raise FormalError(f"Yosys could not read the design:\n{msg[-1500:]}{hint}")
    smt = smtbmc_cmd()
    names = {k: v for k, v in info["labels"].items()}
    rules = {k: {"name": k, "line": v["line"], "text": v["text"], "status": "proven"}
             for k, v in names.items() if v["kind"] == "assert"}
    covers = {k: {"name": k, "line": v["line"], "text": v["text"], "reached": False}
              for k, v in names.items() if v["kind"] == "cover"}
    depth = info["depth"]

    # 1. Bounded model check: any break within `depth` cycles? Keep going to find every broken rule.
    log(f"Search: trying every input sequence up to {depth} clock cycles...")
    bmc = run(smt + ["-s", "z3", "--keep-going", "-t", str(depth), "--dump-vcd", "fail%.vcd", "design.smt2"], out)
    # The output lists the rules broken by one input sequence, then the file it wrote for them:
    #   Assert failed in m: a_x / Assert failed in m: a_y [failed before] / Writing trace to VCD file: fail0.vcd
    broken, pending = [], []
    for line in bmc.splitlines():
        m = re.search(r"Assert failed in \S+: (\S+)(.*)$", line)
        if m and "failed before" not in m.group(2):
            pending.append(m.group(1))
        m = re.search(r"Writing trace to VCD file: (\S+)", line)
        if m:
            trace = out / m.group(1)
            step = trace.read_text(errors="replace").count("\n1!\n") - 1 if trace.exists() else None
            for name in pending:   # the step is the last clock cycle of the trace
                r = rules.setdefault(name, {"name": name, "line": None, "text": "", "status": "proven"})
                r.update(status="broken", step=step, trace=trace.name if trace.exists() else None)
                broken.append(name)
            pending = []
    if "Status: PASSED" not in bmc and not broken:
        raise FormalError("the search stopped with an error:\n" + bmc[-1500:])

    # 2. Induction: do `depth` good cycles in a row always lead to a good one? Then no break, ever.
    induction = None
    if not broken and rules:
        log("Proof: checking that the rules hold in every reachable state (induction)...")
        ind = run(smt + ["-s", "z3", "-i", "-t", str(depth), "--dump-vcd", "induction.vcd", "design.smt2"], out)
        if "Temporal induction successful" in ind:
            induction = True
        else:
            # The rules are proven together, so none of them is proven. Note where it got stuck.
            induction = False
            stuck = re.findall(r"Assert failed in \S+: (\S+?)(?: \(step \d+\))?$", ind, re.M)
            for r in rules.values():
                r["status"] = "unproven"
                r["stuck"] = r["name"] in stuck
    # 3. Cover goals: show inputs that reach each one.
    if covers:
        log("Goals: looking for inputs that reach each cover goal...")
        cov = run(smt + ["-s", "z3", "-c", "-t", str(depth), "--dump-vcd", "cover%.vcd", "design.smt2"], out)
        ctraces = sorted(out.glob("cover*.vcd"), key=lambda f: int(re.sub(r"\D", "", f.stem) or 0))
        reached = re.findall(r"Reached cover statement (?:in step (\d+) )?at \S+: (\S+)", cov)
        # One trace is written each time new goals are reached; goals reached together share it.
        steps = sorted({int(s) for s, _ in reached if s})
        for s, name in reached:
            if name in covers:
                k = steps.index(int(s)) if s and int(s) in steps else 0
                covers[name].update(reached=True, step=int(s) if s else None,
                                    trace=ctraces[k].name if k < len(ctraces) else None)
    result = {
        "module": module, "file": info["file"], "params": info["params"], "depth": depth,
        "rules": sorted(rules.values(), key=lambda r: r["line"] or 0),
        "covers": sorted(covers.values(), key=lambda c: c["line"] or 0),
        "induction": induction, "seconds": round(time.time() - start, 1),
    }
    (out / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


def report(r: dict) -> str:
    lines = []
    mark = {"proven": "PROVEN  ", "broken": "BROKEN  ", "unproven": "UNPROVEN"}
    for x in r["rules"]:
        where = f"{r['file']}:{x['line']}" if x["line"] else r["file"]
        extra = ""
        if x["status"] == "broken":
            extra = f"  breaks after {x.get('step')} clock cycles; waveform build/formal/{r['module']}/{x.get('trace')}"
        lines.append(f"  {mark[x['status']]} {x['name']:24} {where}{extra}")
    for c in r["covers"]:
        where = f"{r['file']}:{c['line']}"
        lines.append(f"  {'REACHED ' if c['reached'] else 'NOT REACHED'} {c['name']:24} {where}"
                     + (f"  in {c.get('step')} cycles" if c["reached"] else f"  (not within {r['depth']} cycles)"))
    if any(x["status"] == "unproven" for x in r["rules"]):
        lines.append(f"  Not proven means: no break within {r['depth']} cycles, but the proof did not close. "
                     "Usually a helper rule about the design's state is missing (README, 'Formal verification').")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("modules", nargs="*")
    a = ap.parse_args()
    mods = [m for m in a.modules if m != "all"] or modules_with_rules()   # MODS=all from the Makefile
    rows, bad = [], False
    for m in mods:
        print(f"\n---- {m} ----", flush=True)
        try:
            r = check(m, log=lambda s: print(s, flush=True))
        except FormalError as e:
            print(f"error: {e}")
            rows.append((m, "ERROR", "", ""))
            bad = True
            continue
        print(report(r))
        n = {s: sum(1 for x in r["rules"] if x["status"] == s) for s in ("proven", "broken", "unproven")}
        goals = f"{sum(c['reached'] for c in r['covers'])}/{len(r['covers'])} goals reached"
        status = "FAIL" if n["broken"] else ("WARN" if n["unproven"] or not all(c["reached"] for c in r["covers"]) else "PASS")
        bad |= status == "FAIL"
        rows.append((m, status, f"{n['proven']} proven, {n['broken']} broken, {n['unproven']} not proven", goals))
    print("\n==== formal summary ====")
    for m, status, rules, goals in rows:
        print(f"  {status:5} {m:14} {rules:40} {goals}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
