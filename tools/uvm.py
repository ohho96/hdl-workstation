"""Run the UVM testbenches in uvm/.

    python tools/uvm.py run                      # every module, all three flavors
    python tools/uvm.py run alu --flavor sv      # official SystemVerilog UVM, with Verilator
    python tools/uvm.py run alu --flavor py-vhdl # pyuvm on the VHDL design (py-sv: SystemVerilog)
    python tools/uvm.py run alu --seed 1234      # replay one random run
    python tools/uvm.py fetch                    # download the UVM library (needed once)

uvm/<module>_uvm.sv   official UVM 2020.3.1 (Accellera, Apache-2.0). In this file the runner starts
                      every class named *_test. Randomized constraints need the Z3 solver.
uvm/<module>_uvm.py   pyuvm on cocotb. Runs against sv/<module>.sv and vhdl/<module>.vhd.
UVM reports problems in its log, not in the exit code, so this script reads the report summary.
"""

import argparse
import ast
import hashlib
import io
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "third_party" / "uvm-core"
VERSION = "2020.3.1"
URL = f"https://github.com/accellera-official/uvm-core/archive/refs/tags/{VERSION}.tar.gz"
SRC_SHA256 = "721e030dc20d45d55fdf3a8c1ef856a1d295d0a5ce16bec36d51258945fe29c2"  # of every file in src/, see src_hash()
FLAVORS = {"sv": "SystemVerilog UVM", "py-sv": "pyuvm on SystemVerilog", "py-vhdl": "pyuvm on VHDL"}
WINDOWS = os.name == "nt"
VERILATOR = "verilator_bin" if WINDOWS else "verilator"
MAX_ERRORS_SHOWN = 10


# ---------------------------------------------------------------- UVM library

def src_hash(files: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())
    return h.hexdigest()


def fetch(quiet: bool = False) -> None:
    """Download the library source (0.7 MB), check it, and unpack src/ and the license."""
    if (LIB / "src" / "uvm_pkg.sv").exists():
        if not quiet:
            print(f"UVM {VERSION} library: already in {LIB.relative_to(ROOT).as_posix()}")
        return
    print(f"Downloading UVM {VERSION} from {URL}", flush=True)
    with urllib.request.urlopen(URL, timeout=60) as r:
        data = r.read()
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar.getmembers():
            rel = m.name.partition("/")[2]
            if m.isfile() and ".." not in rel and (rel.startswith("src/") or rel in ("LICENSE.txt", "NOTICE.txt", "README.md")):
                files[rel] = tar.extractfile(m).read()
    if src_hash({k: v for k, v in files.items() if k.startswith("src/")}) != SRC_SHA256:
        raise RuntimeError("the downloaded UVM library is not the expected version (checksum differs); nothing was installed")
    # uvm_pkg.sv last: its presence means the library is complete
    for rel in sorted(files, key=lambda f: f == "src/uvm_pkg.sv"):
        (LIB / rel).parent.mkdir(parents=True, exist_ok=True)
        (LIB / rel).write_bytes(files[rel])
    print(f"UVM {VERSION} library: installed in {LIB.relative_to(ROOT).as_posix()}")


# ---------------------------------------------------------------- SystemVerilog UVM

def build_sv(module: str) -> Path:
    tb, rtl = ROOT / "uvm" / f"{module}_uvm.sv", ROOT / "sv" / f"{module}.sv"
    out = ROOT / "build" / "uvm" / module
    exe = out / ("Vtop.exe" if WINDOWS else "Vtop")
    lib = "third_party/uvm-core/src"
    cmd = [VERILATOR, "--binary", "--timing", "--assert", "-j", "0", "--trace-vcd",
           "-Wno-fatal", "-Wno-lint", "-Wno-style", "-Wno-TIMESCALEMOD",  # library code; the RTL has its own lint
           "-MAKEFLAGS", "OPT_FAST=-O1 OPT_SLOW=-O0 OPT_GLOBAL=-O2",
           "+define+UVM_NO_DPI", f"+incdir+{lib}", f"{lib}/uvm_pkg.sv",
           f"sv/{module}.sv", f"uvm/{module}_uvm.sv", "--top-module", "top", "--Mdir", f"build/uvm/{module}"]
    stamp = hashlib.sha256(b"\0".join([" ".join(cmd).encode(), rtl.read_bytes(), tb.read_bytes()])).hexdigest()
    if exe.exists() and (out / "stamp").exists() and (out / "stamp").read_text() == stamp:
        print("Build: up to date")
        return exe
    print("Build: compiling the UVM library, the design and the testbench (about half a minute)...", flush=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "stamp").unlink(missing_ok=True)
    env = dict(os.environ)
    if WINDOWS:  # see Makefile
        env.update(VERILATOR_ROOT="C:/msys64/ucrt64/share/verilator", MAKE="mingw32-make")
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, errors="replace")
    if p.returncode != 0:
        lines = (p.stdout + p.stderr).splitlines()
        lines = [l for l in lines if not re.match(r"(g\+\+|c\+\+|clang|ccache|ar |echo |rm |python)", l)]
        first = next((i for i, l in enumerate(lines) if re.search(r"%Error|error:", l)), max(0, len(lines) - 40))
        print("\n".join(lines[first:first + 40]))
        v = subprocess.run([VERILATOR, "--version"], capture_output=True, text=True).stdout.strip()
        raise RuntimeError(f"build failed. If the errors are not in your files, Verilator may be too old for UVM: "
                           f"these examples were tested with 5.054, this is {v}")
    (out / "stamp").write_text(stamp)
    return exe


# Start-up chatter of the library and of Verilator that says nothing about the design
NOISE = re.compile(r"NO_DPI|NO_VISIT_CHECK|UVM/COMP/NAMECHECK|UVM/REPORT/SERVER|^- |^\[|^\*\* Report counts by id")


def run_sv(module: str, seed: int) -> list[tuple[str, bool, str]]:
    tb = (ROOT / "uvm" / f"{module}_uvm.sv").read_text(encoding="utf-8")
    tests = re.findall(r"^class\s+(\w+_test)\s+extends", tb, re.M)
    if not tests:
        raise RuntimeError(f"no class named *_test in uvm/{module}_uvm.sv")
    if "randomize()" in tb and not any(map(shutil.which, ("z3", "cvc5", "cvc4"))):
        raise RuntimeError("randomize() needs the Z3 solver, which is not installed. Run the setup script again.")
    exe = build_sv(module)
    results = []
    for test in tests:
        print(f"\n---- {test} (seed {seed}) ----", flush=True)
        try:
            p = subprocess.run([str(exe), f"+UVM_TESTNAME={test}", f"+verilator+seed+{seed}", "+waves"],
                               cwd=exe.parent, capture_output=True, text=True, errors="replace", timeout=600)
        except subprocess.TimeoutExpired:
            results.append((test, False, "no end after 10 minutes"))
            continue
        shown, banner = 0, False
        for line in (p.stdout + p.stderr).splitlines():
            line = line.replace("\\", "/")
            if line.startswith("UVM_"):
                banner = "UVM/RELNOTES" in line  # the release notes run until the next message
            if banner or NOISE.search(line) or not line.strip():
                continue
            if re.match(r"UVM_ERROR (?!:)", line):
                shown += 1
                if shown > MAX_ERRORS_SHOWN:
                    continue
            print(line)
        if shown > MAX_ERRORS_SHOWN:
            print(f"... and {shown - MAX_ERRORS_SHOWN} more errors like these")
        count = {k: int(v) for k, v in re.findall(r"^(UVM_ERROR|UVM_FATAL) :\s+(\d+)", p.stdout, re.M)}
        ok = p.returncode == 0 and count == {"UVM_ERROR": 0, "UVM_FATAL": 0}
        note = (f"{count['UVM_ERROR']} errors, {count['UVM_FATAL']} fatal" if len(count) == 2
                else f"stopped before the report (exit code {p.returncode})")
        cover = re.search(r"functional coverage ([\d.]+%)", p.stdout)
        results.append((test, ok, note + (f", coverage {cover.group(1)}" if cover else "")))
    print(f"\nWaveform of the last test: build/uvm/{module}/waves.vcd")
    return results


# ---------------------------------------------------------------- pyuvm

def run_py(module: str, lang: str, seed: int | None) -> list[tuple[str, bool, str]]:
    sys.path.insert(0, str(ROOT / "cocotb"))
    import run  # cocotb/run.py
    sim = {"sv": "icarus", "vhdl": "ghdl"}[lang]
    run.setup_env(sim)
    sys.path.insert(0, str(ROOT / "uvm"))  # cocotb hands sys.path to the simulator
    if seed is not None:
        os.environ["SEED"] = str(seed)
    params = {}
    for node in ast.parse((ROOT / "uvm" / f"{module}_uvm.py").read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PARAMS" for t in node.targets):
            params = ast.literal_eval(node.value)
    n, bad = run.run_module(sim, module, params, test_module=f"{module}_uvm", build_root="pyuvm")
    return [(f"{n} test{'s' if n != 1 else ''}", n > 0 and bad == 0, f"{n - bad}/{n} passed")]


# ---------------------------------------------------------------- command line

def main(argv: list[str]) -> int:
    known = sorted({p.stem.removesuffix("_uvm") for p in (ROOT / "uvm").glob("*_uvm.*")})
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["run", "fetch"])
    ap.add_argument("modules", nargs="*", help=f"module names (default: all of {', '.join(known)})")
    ap.add_argument("--flavor", choices=list(FLAVORS), help="default: every flavor that has a testbench")
    ap.add_argument("--seed", type=int, help="random seed (default: 1 for SystemVerilog, fixed per test for pyuvm)")
    ap.add_argument("--random", action="store_true", help="pick a random seed")
    args = ap.parse_args(argv)
    if args.action == "fetch":
        fetch()
        return 0
    names = [m for m in args.modules if m != "all"] or known
    for m in names:
        if m not in known:
            print(f"{m} has no UVM testbench (uvm/{m}_uvm.sv or .py). Available: {', '.join(known)}")
            return 2
    seed = random.SystemRandom().randrange(1, 1 << 31) if args.random else args.seed
    summary = []
    for m in names:
        for flavor in [args.flavor] if args.flavor else FLAVORS:
            lang = "vhdl" if flavor == "py-vhdl" else "sv"
            tb = ROOT / "uvm" / f"{m}_uvm{'.sv' if flavor == 'sv' else '.py'}"
            rtl = ROOT / lang / f"{m}{'.vhd' if lang == 'vhdl' else '.sv'}"
            if not tb.exists() or not rtl.exists():
                if args.flavor:
                    print(f"missing {(rtl if tb.exists() else tb).relative_to(ROOT).as_posix()}")
                    return 2
                continue
            print(f"\n======== {m}: {FLAVORS[flavor]} ========", flush=True)
            try:
                if flavor == "sv":
                    fetch(quiet=True)
                    rows = run_sv(m, seed if seed is not None else 1)
                else:
                    rows = run_py(m, lang, seed)
            except Exception as exc:  # build error, missing tool
                print(f"!! {m}: {exc}")
                rows = [("build or start", False, "see above")]
            summary += [(m, flavor, *row) for row in rows]
    print("\n==== UVM summary ====")
    for m, flavor, test, ok, note in summary:
        print(f"  {'PASS' if ok else 'FAIL'}  {m:<12} {FLAVORS[flavor]:<23} {test:<18} {note}")
    return 0 if summary and all(row[3] for row in summary) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
