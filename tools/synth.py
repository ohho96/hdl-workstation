"""Synthesis sanity check with Yosys, for SystemVerilog and VHDL.

    python tools/synth.py                    # every module, both languages
    python tools/synth.py uart_rx alu        # just these
    python tools/synth.py --lang vhdl        # one language
    python tools/synth.py --lut 6            # map to 6-input LUTs (default 4)

For each module it runs a generic FPGA-style synthesis (flatten, map to N-input LUTs
and flip-flops, FSM encodings kept as written) and reports:
  FFs, LUTs   resource estimate (generic: real FPGA tools will differ somewhat)
  latches     any latch is a FAIL - usually an always_comb/process missing a default
  check       Yosys 'check': combinational loops, multiple drivers, undriven signals
SV goes straight into Yosys; VHDL is converted by GHDL's built-in synthesizer first
(ghdl --synth --out=verilog). Modules are synthesized with their HDL default parameters.
Logs and netlists land in build/synth/<lang>/<module>.*
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "synth"
LANGS = {"sv": ("sv", ".sv"), "vhdl": ("vhdl", ".vhd")}


def modules_for(lang: str) -> list[str]:
    folder, ext = LANGS[lang]
    return sorted(p.stem for p in (ROOT / folder).glob(f"*{ext}") if not p.stem.startswith("tb_"))


def synth_one(module: str, lang: str, lut: int) -> dict:
    folder, ext = LANGS[lang]
    out = OUT / lang
    out.mkdir(parents=True, exist_ok=True)
    log = out / f"{module}.log"
    stat_json = out / f"{module}.stat.json"
    result = {"module": module, "lang": lang, "ffs": "-", "luts": "-", "latches": "-",
              "check": "-", "warnings": [], "error": None}

    src = ROOT / folder / f"{module}{ext}"
    if lang == "vhdl":
        # GHDL elaborates the VHDL and writes an equivalent Verilog netlist for Yosys
        converted = out / f"{module}.ghdl.v"
        ghdl = subprocess.run(
            ["ghdl", "--synth", "--std=08", "--out=verilog", str(src), "-e", module],
            capture_output=True, text=True, cwd=out)
        if ghdl.returncode != 0:
            result["error"] = "GHDL synthesis failed: " + (ghdl.stderr.strip().splitlines() or ["?"])[0]
            log.write_text(ghdl.stdout + ghdl.stderr, encoding="utf-8")
            return result
        converted.write_text(ghdl.stdout, encoding="utf-8")
        result["warnings"] += [l for l in ghdl.stderr.splitlines() if "warning" in l.lower()]
        read = f"read_verilog {converted.as_posix()}"
    else:
        read = f"read_verilog -sv {src.as_posix()}"

    script = "; ".join([
        read,
        f"hierarchy -check -top {module}",
        # -nofsm: keep state encodings as written, so counts reflect the RTL and the
        # SV/VHDL comparison is fair (FPGA tools may re-encode FSMs, e.g. to one-hot).
        f"synth -flatten -nofsm -top {module} -lut {lut}",
        "tee -o " + (out / f"{module}.check.txt").as_posix() + " check",
        "tee -q -o " + stat_json.as_posix() + " stat -json",
        "write_verilog -noattr " + (out / f"{module}.netlist.v").as_posix(),
    ])
    proc = subprocess.run(["yosys", "-q", "-l", str(log), "-p", script],
                          capture_output=True, text=True, cwd=out)
    if proc.returncode != 0:
        err = [l for l in (proc.stderr + proc.stdout).splitlines() if "ERROR" in l]
        result["error"] = err[0].strip() if err else f"yosys exited {proc.returncode}"
        return result

    log_text = log.read_text(encoding="utf-8", errors="replace")
    result["warnings"] += sorted({l.strip() for l in log_text.splitlines() if l.startswith("Warning:")})

    stats = json.loads(stat_json.read_text(encoding="utf-8"))
    mod = stats.get("design") or next(iter(stats["modules"].values()))
    cells = mod.get("num_cells_by_type", {})
    result["ffs"] = sum(n for t, n in cells.items() if "DFF" in t.upper())
    result["luts"] = sum(n for t, n in cells.items() if t == "$lut")
    result["latches"] = sum(n for t, n in cells.items() if "DLATCH" in t.upper())

    check_text = (out / f"{module}.check.txt").read_text(encoding="utf-8", errors="replace")
    problems = re.findall(r"Found and reported (\d+) problems", check_text)
    result["check"] = "ok" if not problems or problems[-1] == "0" else f"{problems[-1]} problem(s)"
    return result


def failed(r: dict) -> bool:
    return bool(r["error"]) or r["latches"] not in (0, "-") or r["check"] not in ("ok", "-")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("modules", nargs="*", help="module names (default: all)")
    ap.add_argument("--lang", choices=["sv", "vhdl", "both"], default="both")
    ap.add_argument("--lut", type=int, default=4, help="LUT size to map to (default 4)")
    args = ap.parse_args(argv)

    langs = ["sv", "vhdl"] if args.lang == "both" else [args.lang]
    names = [m for m in args.modules if m != "all"]
    results = []
    for lang in langs:
        available = modules_for(lang)
        for module in names or available:
            if module not in available:
                continue
            print(f"synth {lang:<4} {module}", flush=True)
            results.append(synth_one(module, lang, args.lut))
    if names and not results:
        print(f"no such module(s): {names}")
        return 2

    root = ROOT.as_posix() + "/"
    for r in results:  # show repo-relative paths in messages
        if r["error"]:
            r["error"] = r["error"].replace(root, "")
        r["warnings"] = [w.replace(root, "") for w in r["warnings"]]

    print(f"\n==== synthesis (generic, {args.lut}-input LUTs, default parameters) ====")
    print(f"  {'':4}  {'module':<14} {'lang':<5} {'FFs':>5} {'LUTs':>5} {'latches':>8}  check")
    for r in results:
        status = "FAIL" if failed(r) else ("WARN" if r["warnings"] else "PASS")
        print(f"  {status:<4}  {r['module']:<14} {r['lang']:<5} {r['ffs']!s:>5} {r['luts']!s:>5} "
              f"{r['latches']!s:>8}  {r['error'] or r['check']}")

    # SV and VHDL versions of a module should need the same number of flip-flops
    by_mod: dict[str, dict[str, dict]] = {}
    for r in results:
        by_mod.setdefault(r["module"], {})[r["lang"]] = r
    mismatched = [m for m, d in by_mod.items()
                  if len(d) == 2 and not any(x["error"] for x in d.values()) and d["sv"]["ffs"] != d["vhdl"]["ffs"]]
    for m in mismatched:
        print(f"  NOTE  {m}: SV has {by_mod[m]['sv']['ffs']} FFs, VHDL has {by_mod[m]['vhdl']['ffs']} - "
              "check the two versions describe the same registers")

    warned = [r for r in results if r["warnings"]]
    if warned:
        print("\nWarnings:")
        for r in warned:
            for w in r["warnings"][:5]:
                print(f"  {r['module']} ({r['lang']}): {w}")
    print(f"\nLogs and netlists: {OUT.relative_to(ROOT).as_posix()}/<lang>/<module>.*")
    return 1 if any(failed(r) for r in results) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
