"""Edge detector: async input changes at random times (not clock-aligned).

Checks: exactly one rise pulse per 0->1 change and one fall pulse per 1->0 change,
pulses last one cycle, rise and fall never overlap, sync_out latency is 2-3 cycles.
"""


import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, Timer

from tb_util import CLK_NS, start_and_reset, make_rng

PARAMS = {}  # HDL parameters/generics used by run.py


@cocotb.test()
async def edges_counted_once(dut):
    dut.async_in.value = 0
    await start_and_reset(dut)

    counts = {"rise": 0, "fall": 0}
    history: list[int] = []

    async def monitor():
        while True:
            await FallingEdge(dut.clk)
            rise, fall = int(dut.rise.value), int(dut.fall.value)
            assert not (rise and fall), "rise and fall high together"
            counts["rise"] += rise
            counts["fall"] += fall
            history.append(rise)
            assert history[-2:] != [1, 1], "rise pulse longer than one cycle"

    cocotb.start_soon(monitor())

    rng = make_rng(dut, 11)
    level, expected = 0, {"rise": 0, "fall": 0}
    for _ in range(100):
        # whole picoseconds, so changes land at arbitrary points inside the clock period
        await Timer(rng.randint(3 * CLK_NS * 1000, 12 * CLK_NS * 1000), unit="ps")
        level ^= 1
        dut.async_in.value = level
        expected["rise" if level else "fall"] += 1

    await ClockCycles(dut.clk, 5)
    assert counts == expected, f"pulse counts {counts}, expected {expected}"
    assert int(dut.sync_out.value) == level


@cocotb.test()
async def sync_latency(dut):
    dut.async_in.value = 0
    await start_and_reset(dut)
    await FallingEdge(dut.clk)
    dut.async_in.value = 1
    for cycle in range(1, 5):
        await FallingEdge(dut.clk)
        if int(dut.sync_out.value):
            break
    assert cycle == 2, f"sync_out rose after {cycle} cycles, expected 2 (2-flop synchronizer)"
