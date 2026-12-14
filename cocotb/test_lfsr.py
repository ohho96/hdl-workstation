"""LFSR: matches a Python model step by step and has the maximal period 2^WIDTH - 1."""

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge

from tb_util import start_and_reset

PARAMS = {}  # HDL parameters/generics used by run.py

TAPS = 0xB8  # must match the HDL default


def step(q: int, width: int) -> int:
    fb = bin(q & TAPS).count("1") & 1
    return ((q << 1) | fb) & ((1 << width) - 1)


async def clock_once(dut) -> None:
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)


@cocotb.test()
async def lfsr_maximal_sequence(dut):
    width = len(dut.q)
    dut.en.value = 0
    dut.load.value = 0
    dut.seed_in.value = 0
    await start_and_reset(dut)
    assert int(dut.q.value) == 1, "reset value should be 1"

    dut.en.value = 1
    model, seen = 1, {1}
    period = (1 << width) - 1
    for i in range(1, period + 1):
        await clock_once(dut)
        model = step(model, width)
        assert int(dut.q.value) == model, f"step {i}: q={int(dut.q.value):#x}, expected {model:#x}"
        if i < period:
            assert model not in seen, f"state {model:#x} repeated after {i} steps: not maximal"
            seen.add(model)
    assert model == 1 and len(seen) == period, "sequence did not return to the seed after 2^N-1 steps"


@cocotb.test()
async def lfsr_load_and_hold(dut):
    width = len(dut.q)
    dut.en.value = 0
    dut.load.value = 0
    await start_and_reset(dut)

    dut.load.value, dut.seed_in.value = 1, 0x5A
    await clock_once(dut)
    dut.load.value = 0
    assert int(dut.q.value) == 0x5A, "load failed"

    for _ in range(5):  # en low: must hold
        await clock_once(dut)
        assert int(dut.q.value) == 0x5A, "q changed while en=0"

    dut.en.value = 1
    await clock_once(dut)
    assert int(dut.q.value) == step(0x5A, width)
