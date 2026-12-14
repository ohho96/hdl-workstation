"""Sync FIFO: random traffic in phases (fill, drain, mixed) against a deque model.

Covers overflow attempts while full, underflow attempts while empty, simultaneous
read+write, pointer wraparound, and reset in the middle of traffic.
"""

from collections import deque

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge

from tb_util import param, start_and_reset, make_rng

PARAMS = {"WIDTH": 8, "DEPTH": 8}  # HDL parameters/generics used by run.py


def check(dut, fifo: deque, depth: int, cycle: int) -> None:
    exp = {"empty": int(not fifo), "full": int(len(fifo) == depth), "count": len(fifo)}
    got = {"empty": int(dut.empty.value), "full": int(dut.full.value), "count": int(dut.count.value)}
    assert got == exp, f"cycle {cycle}: flags {got}, expected {exp}"
    if fifo:
        assert int(dut.rd_data.value) == fifo[0], (
            f"cycle {cycle}: rd_data={int(dut.rd_data.value):#x}, expected {fifo[0]:#x}"
        )


async def run_phase(dut, fifo, depth, width, rng, cycles, p_wr, p_rd, stats):
    for _ in range(cycles):
        stats["cycle"] += 1
        check(dut, fifo, depth, stats["cycle"])
        wr, rd = rng.random() < p_wr, rng.random() < p_rd
        data = rng.getrandbits(width)
        dut.wr_en.value, dut.rd_en.value, dut.wr_data.value = int(wr), int(rd), data
        full, empty = len(fifo) == depth, not fifo
        stats["hit_full"] |= full
        stats["hit_empty"] |= empty
        stats["overflow_try"] |= wr and full
        stats["underflow_try"] |= rd and empty
        await RisingEdge(dut.clk)
        if rd and not empty:
            fifo.popleft()
        if wr and not full:
            fifo.append(data)
        await FallingEdge(dut.clk)


@cocotb.test()
async def fifo_random_traffic(dut):
    width = len(dut.wr_data)
    depth = param("DEPTH", 16)
    assert len(dut.count) == depth.bit_length(), "DEPTH parameter not applied to the DUT"

    dut.wr_en.value = 0
    dut.rd_en.value = 0
    dut.wr_data.value = 0
    await start_and_reset(dut)

    rng = make_rng(dut, 3)
    fifo: deque[int] = deque()
    stats = dict(cycle=0, hit_full=False, hit_empty=False, overflow_try=False, underflow_try=False)
    for _ in range(3):
        await run_phase(dut, fifo, depth, width, rng, 4 * depth, 0.9, 0.2, stats)  # fill
        await run_phase(dut, fifo, depth, width, rng, 4 * depth, 0.2, 0.9, stats)  # drain
        await run_phase(dut, fifo, depth, width, rng, 8 * depth, 0.5, 0.5, stats)  # mixed

    # Reset with data inside: FIFO must come back empty
    await run_phase(dut, fifo, depth, width, rng, depth, 1.0, 0.0, stats)
    dut.wr_en.value = 0
    dut.rd_en.value = 0
    dut.rst_n.value = 0
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    fifo.clear()
    check(dut, fifo, depth, stats["cycle"])

    missed = [k for k in ("hit_full", "hit_empty", "overflow_try", "underflow_try") if not stats[k]]
    assert not missed, f"coverage holes: {missed}"
