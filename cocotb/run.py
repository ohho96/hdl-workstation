"""Run cocotb tests.

    python cocotb/run.py icarus                    # every module, SystemVerilog version
    python cocotb/run.py ghdl uart_rx alu          # just these modules, VHDL version
    python cocotb/run.py icarus --seed 1234        # reproduce one random run
    python cocotb/run.py ghdl sync_fifo --seeds 20 # regression: 20 random seeds

Modules are discovered: every cocotb/test_<m>.py is a module, built from sv/<m>.sv
(icarus) or vhdl/<m>.vhd (ghdl). A test file may set PARAMS = {...} for the HDL
parameters/generics to test with. Create a new module with: python cocotb/new_module.py <m>
"""

import argparse
import ast
import os
import random
import shutil
import sys
from pathlib import Path

import cocotb_tools.config as cocotb_cfg
from cocotb_tools.runner import get_results, get_runner

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
SIMS = {"icarus": ("sv", ".sv"), "ghdl": ("vhdl", ".vhd")}


def discover() -> dict[str, dict[str, int]]:
    """Module name -> PARAMS literal from its test file (read without importing it)."""
    modules = {}
    for test in sorted(HERE.glob("test_*.py")):
        params: dict[str, int] = {}
        for node in ast.parse(test.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "PARAMS" for t in node.targets
            ):
                params = ast.literal_eval(node.value)
        modules[test.stem.removeprefix("test_")] = params
    return modules


def setup_env(sim: str) -> None:
    # Test modules and tb_util import from cocotb/, while the simulator runs in build/.
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [str(HERE), os.environ.get("PYTHONPATH")]))
    # Windows: the simulator must find cocotb's DLLs (libgpi etc.) on PATH to load the VPI module.
    dll_dirs = [str(cocotb_cfg.libs_dir)]
    if sim == "ghdl":  # MSYS2 puts libghdlvpi.dll in ucrt64/lib, not bin
        dll_dirs.append(str(Path(shutil.which("ghdl")).resolve().parent.parent / "lib"))
    os.environ["PATH"] = os.pathsep.join([*dll_dirs, os.environ["PATH"]])


def run_module(sim: str, module: str, params: dict[str, int], test_module: str | None = None,
               build_root: str = "cocotb") -> tuple[int, int]:
    """Build and test one module. tools/uvm.py passes its own test module and build folder."""
    folder, ext = SIMS[sim]
    source = ROOT / folder / f"{module}{ext}"
    for name, value in params.items():
        os.environ[f"PARAM_{name}"] = str(value)

    runner = get_runner(sim)
    build_dir = ROOT / "build" / f"{build_root}_{sim}" / module
    if sim == "ghdl":
        runner.build(sources=[source], hdl_toplevel=module, build_args=["--std=08"],
                     build_dir=build_dir, always=True)
        test_kwargs = {
            "test_args": ["--std=08"],
            "plusargs": [f"-g{k}={v}" for k, v in params.items()] + [f"--wave={module}.ghw"],
        }
    else:
        runner.build(sources=[source], hdl_toplevel=module, parameters=params,
                     build_dir=build_dir, always=True, waves=True)
        test_kwargs = {"waves": True}

    # Run from build_dir: GHDL (LLVM backend) looks for the elaborated exe in the cwd.
    results = runner.test(hdl_toplevel=module, test_module=test_module or f"test_{module}",
                          test_dir=build_dir, build_dir=build_dir, **test_kwargs)
    for name in params:
        os.environ.pop(f"PARAM_{name}", None)
    return get_results(results)


def run_all(sim: str, modules: dict[str, dict[str, int]]) -> list[tuple[str, int, int, str]]:
    folder, ext = SIMS[sim]
    summary = []
    for module, params in modules.items():
        if not (ROOT / folder / f"{module}{ext}").exists():
            summary.append((module, 0, 0, f"SKIP  no {folder}/{module}{ext}"))
            continue
        try:
            n_tests, n_failed = run_module(sim, module, params)
        except Exception as exc:  # build error, simulator crash
            print(f"!! {module}: {exc}")
            summary.append((module, 0, 1, "build or simulator error (see log above)"))
            continue
        summary.append((module, n_tests, n_failed, f"{n_tests - n_failed}/{n_tests} tests"))
    return summary


def failed(row) -> bool:
    _, n_tests, n_failed, note = row
    return n_failed > 0 or (n_tests == 0 and not note.startswith("SKIP"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sim", choices=list(SIMS))
    ap.add_argument("modules", nargs="*", help="module names (default: all)")
    ap.add_argument("--seed", type=int, help="random seed for every test (default: each test's fixed seed)")
    ap.add_argument("--seeds", type=int, default=0, help="run N times with fresh random seeds")
    args = ap.parse_args(argv)

    known = discover()
    names = [m for m in args.modules if m != "all"] or list(known)
    unknown = [m for m in names if m not in known]
    if unknown:
        print(f"unknown module(s): {unknown}; known: {list(known)}")
        return 2
    modules = {m: known[m] for m in names}
    setup_env(args.sim)

    if args.seeds:
        bad: list[tuple[int, str]] = []
        for i in range(args.seeds):
            seed = random.SystemRandom().randrange(1 << 31)
            os.environ["SEED"] = str(seed)
            print(f"\n######## seed {i + 1}/{args.seeds}: {seed} ########")
            bad += [(seed, row[0]) for row in run_all(args.sim, modules) if failed(row)]
        print(f"\n==== regression ({args.sim}): {args.seeds} seeds x {len(modules)} modules ====")
        for seed, module in bad:
            print(f"  FAIL  {module:<16} reproduce: python cocotb/run.py {args.sim} {module} --seed {seed}")
        print("  all seeds passed" if not bad else f"  {len(bad)} failing run(s)")
        return 1 if bad else 0

    if args.seed is not None:
        os.environ["SEED"] = str(args.seed)
    summary = run_all(args.sim, modules)
    print(f"\n==== cocotb summary ({args.sim}) ====")
    for row in summary:
        module, _, _, note = row
        status = "FAIL" if failed(row) else ("SKIP" if note.startswith("SKIP") else "PASS")
        print(f"  {status}  {module:<16} {note.removeprefix('SKIP  ')}")
    return 1 if any(failed(r) for r in summary) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
