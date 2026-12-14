"""Counter: random enable against a Python model; the same test drives SV and VHDL."""

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge

from tb_util import make_rng, start_and_reset

PARAMS = {"WIDTH": 4}  # HDL parameters/generics used by run.py


@cocotb.test()
async def counter_matches_model(dut):
    width = len(dut.count)
    top = (1 << width) - 1
    dut.en.value = 0
    await start_and_reset(dut)

    rng = make_rng(dut, 1)
    model = 0
    for cycle in range(300):
        en = rng.random() < 0.75
        dut.en.value = int(en)
        await RisingEdge(dut.clk)
        wrap = int(en and model == top)
        if en:
            model = (model + 1) & top
        await FallingEdge(dut.clk)
        assert int(dut.count.value) == model, f"cycle {cycle}: count={int(dut.count.value)} expected={model}"
        assert int(dut.wrap.value) == wrap, f"cycle {cycle}: wrap={dut.wrap.value} expected={wrap}"
