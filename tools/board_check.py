#!/usr/bin/env python3
"""Check the virtual board: build each example for the board and drive it like a user would.

  python tools/board_check.py [module ...] [--lang sv|vhdl|both]

Each check presses the board's switches and buttons through the same commands HDL Studio
sends, and compares the outputs with known answers (a hex digit lights the right segments,
the counter counts, a UART byte comes out as sent, and so on).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board  # noqa: E402

ROOT = board.ROOT


class Board:
    def __init__(self, module: str, lang: str):
        self.spec = board.build(module, lang, {}, log=lambda *_: None)
        self.p = subprocess.Popen([str(ROOT / self.spec["exe"])], cwd=ROOT, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, bufsize=1)
        self.ins, self.outs = self.spec["inputs"], self.spec["outputs"]
        r = self.spec["reset"]
        if r:
            self.cmd(f"s {self.i(r['name'])} {r['active']}", "c 2" if self.spec["clock"] else "e",
                     f"s {self.i(r['name'])} {1 - r['active']}")

    def i(self, name):
        return format(self.ins.index(name), "x")

    def o(self, name):
        return format(self.outs.index(name), "x")

    def cmd(self, *cmds) -> dict:
        self.p.stdin.write("\n".join([*cmds, "r"]) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def set(self, name, v):
        return self.cmd(f"s {self.i(name)} {v:x}", "e")

    def run(self, n):
        return self.cmd(f"c {n:x}")

    def pulse(self, name):
        return self.cmd(f"s {self.i(name)} 1", "c 1", f"s {self.i(name)} 0")

    def get(self, r, name):
        return int(r["out"][self.outs.index(name)], 16)

    def close(self):
        self.p.stdin.write("q\n")
        self.p.stdin.flush()
        self.p.wait(timeout=5)


def expect(what, got, want):
    if got != want:
        raise AssertionError(f"{what}: got {got!r}, expected {want!r}")


def check_seven_seg(b):
    for hexd, seg in [(0, 0x3F), (1, 0x06), (8, 0x7F), (0xA, 0x77), (0xF, 0x71)]:
        expect(f"seg for {hexd:X}", b.get(b.set("hex", hexd), "seg"), seg)


def check_alu(b):
    b.set("a", 5), b.set("b", 3)
    for op, y in [(0, 8), (1, 2), (2, 1), (3, 7), (4, 6)]:
        expect(f"op {op}", b.get(b.set("op", op), "y"), y)
    b.set("b", 5)
    expect("zero after 5-5", b.get(b.set("op", 1), "zero"), 1)


def check_ripple_adder(b):
    b.set("a", 200), b.set("b", 100)
    r = b.set("cin", 1)
    expect("sum", b.get(r, "sum"), (301) & 0xFF)
    expect("cout", b.get(r, "cout"), 1)


def check_counter(b):
    b.set("en", 1)
    expect("count after 10 cycles", b.get(b.run(10), "count"), 10)
    b.set("en", 0)
    expect("count holds", b.get(b.run(5), "count"), 10)
    b.set("en", 1)
    r = b.run(246)
    expect("wrap pulses after 256", r["rise"][b.outs.index("wrap")], 1)


def check_gray_counter(b):
    b.set("en", 1)
    r = b.run(5)
    expect("bin", b.get(r, "bin"), 5)
    expect("gray", b.get(r, "gray"), 5 ^ (5 >> 1))


def check_debounce(b):
    b.cmd(f"s {b.i('noisy')} 1", f"b {b.i('noisy')} 1e")   # bounce for 30 cycles
    expect("clean while bouncing", b.get(b.run(20), "clean"), 0)
    expect("clean once steady", b.get(b.run(100), "clean"), 1)


def check_edge_detect(b):
    b.set("async_in", 1)
    r = b.run(10)
    expect("sync_out", b.get(r, "sync_out"), 1)
    expect("rise pulses", r["rise"][b.outs.index("rise")], 1)
    b.set("async_in", 0)
    expect("fall pulses", b.run(10)["rise"][b.outs.index("fall")], 1)


def check_lfsr(b):
    start = b.get(b.run(0), "q")
    b.set("en", 1)
    seen = {start}
    for _ in range(254):
        seen.add(b.get(b.run(1), "q"))
    expect("distinct values in 255 steps (maximal length)", len(seen), 255)
    expect("back to the start after 255", b.get(b.run(1), "q"), start)


def check_pwm(b):
    b.set("duty", 64)
    b.run(512)
    r = b.run(256 * 8)
    share = r["hi"][b.outs.index("pwm_out")] / (256 * 8)
    if abs(share - 0.25) > 0.01:
        raise AssertionError(f"pwm_out high {share:.3f} of the time, expected 0.25")


def check_rr_arbiter(b):
    b.set("req", 0b1111)
    grants = [b.get(b.run(1), "gnt") for _ in range(8)]
    for g in grants:
        expect("one grant", bin(g).count("1"), 1)
    expect("everyone served in 4 cycles", len(set(grants[:4])), 4)


def check_shift_reg(b):
    b.set("d", 0xA5)
    expect("loaded", b.get(b.pulse("load"), "q"), 0xA5)


def check_sync_fifo(b):
    for v in (0x11, 0x22, 0x33):
        b.set("wr_data", v)
        b.pulse("wr_en")
    r = b.run(1)
    expect("count", b.get(r, "count"), 3)
    expect("head", b.get(r, "rd_data"), 0x11)
    expect("next head", b.get(b.pulse("rd_en"), "rd_data"), 0x22)


def check_spi_master(b):
    b.cmd(f"l {b.i('miso')} {b.o('mosi')}", f"k {b.o('done')} {b.o('rx_data')}")
    b.set("tx_data", 0x5A)
    b.pulse("start")
    r = b.run(300)
    expect("byte back through the loop", r["cap"][str(b.outs.index("rx_data"))].split(), ["5a"])


def check_traffic_light(b):
    seen = set()
    for _ in range(200):
        r = b.run(1)
        ns, ew = b.get(r, "ns_light"), b.get(r, "ew_light")
        if not (ns == 4 or ew == 4):
            raise AssertionError(f"no road red: ns={ns:03b} ew={ew:03b}")
        seen.add((ns, ew))
    expect("phases seen", len(seen), 5)   # all red at start, then 4 green/yellow phases with the other red


def check_uart_tx(b):
    cpb = b.spec["params"]["CLKS_PER_BIT"]
    b.cmd(f"u {b.o('tx')} {cpb:x}")
    got = ""
    for ch in b"Hi":
        b.set("tx_data", ch)
        b.pulse("tx_start")
        r = b.run(12 * cpb)
        got += r["uart"][str(b.outs.index("tx"))]
    expect("decoded line", got.split(), ["48", "69"])


def check_uart_rx(b):
    cpb = b.spec["params"]["CLKS_PER_BIT"]
    b.cmd(f"U {b.i('rx')} {cpb:x}", f"k {b.o('rx_valid')} {b.o('rx_data')}", "w 48", "w 69")
    r = b.run(30 * cpb)
    expect("bytes received", r["cap"][str(b.outs.index("rx_data"))].split(), ["48", "69"])
    expect("no framing error", b.get(r, "rx_err"), 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("modules", nargs="*")
    ap.add_argument("--lang", choices=["sv", "vhdl", "both"], default="both")
    a = ap.parse_args()
    checks = {n[6:]: f for n, f in globals().items() if n.startswith("check_")}
    mods = [m for m in a.modules if m != "all"] or sorted(checks)
    langs = ["sv", "vhdl"] if a.lang == "both" else [a.lang]
    failed = 0
    for m in mods:
        for lang in langs:
            if not board.src_of(m, lang).exists():
                continue
            t0 = time.time()
            try:
                b = Board(m, lang)
                try:
                    checks[m](b)
                finally:
                    b.close()
                print(f"  PASS  {m:14} {lang:5} {time.time() - t0:5.1f} s")
            except (AssertionError, board.BoardError, KeyError) as e:
                failed += 1
                print(f"  FAIL  {m:14} {lang:5} {e}")
    print(f"\n{'all passed' if not failed else f'{failed} failed'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
