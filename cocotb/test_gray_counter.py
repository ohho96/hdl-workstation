"""Gray counter: one bit changes per step, every code is used once per lap, bin matches a model."""

import cocotb
from cocotb.triggers import FallingEdge

from tb_util import make_rng, start_and_reset

PARAMS = {"WIDTH": 4}  # HDL parameters/generics used by run.py


def gray_to_bin(gray: int) -> int:
    value = 0
    while gray:
        value ^= gray
        gray >>= 1
    return value


@cocotb.test()
async def one_bit_per_step(dut):
    dut.en.value = 0
    await start_and_reset(dut)
    size = 1 << len(dut.gray)
    rng = make_rng(dut, 31)
    count, previous, codes = 0, int(dut.gray.value), set()
    assert previous == 0, "gray is not 0 after reset"

    steps = 0
    while steps < 3 * size:  # three laps, with random pauses
        en = int(rng.random() < 0.7)
        dut.en.value = en
        await FallingEdge(dut.clk)
        count, steps = (count + en) % size, steps + en
        gray, binary = int(dut.gray.value), int(dut.bin.value)
        assert binary == count, f"bin={binary}, expected {count}"
        assert gray_to_bin(gray) == count, f"gray={gray:b} decodes to {gray_to_bin(gray)}, expected {count}"
        changed = (gray ^ previous).bit_count()
        assert changed == en, f"{changed} gray bits changed with en={en} ({previous:b} -> {gray:b})"
        previous = gray
        codes.add(gray)
    assert len(codes) == size, f"only {len(codes)} of {size} codes seen"
