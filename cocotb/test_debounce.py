"""Debouncer: bursts of bounces must give exactly one output change, at the right time."""

import cocotb
from cocotb.triggers import FallingEdge

from tb_util import make_rng, param, start_and_reset

PARAMS = {"STABLE_CYCLES": 10}  # HDL parameters/generics used by run.py
SYNC_FLOPS = 2


async def hold(dut, level: int, cycles: int) -> list[int]:
    """Drive noisy for some cycles; return clean after each one."""
    dut.noisy.value = level
    seen = []
    for _ in range(cycles):
        await FallingEdge(dut.clk)
        seen.append(int(dut.clean.value))
    return seen


@cocotb.test()
async def bouncing_button(dut):
    stable = param("STABLE_CYCLES", 16)
    dut.noisy.value = 0
    await start_and_reset(dut)
    rng = make_rng(dut, 51)

    level = 0
    for press in range(30):
        # Bounce: short visits to the new level, each one shorter than STABLE_CYCLES
        for _ in range(rng.randint(0, 6)):
            seen = await hold(dut, level ^ 1, rng.randint(1, stable - 1))
            seen += await hold(dut, level, rng.randint(1, stable - 1))
            assert set(seen) == {level}, f"press {press}: output followed a bounce"
        # Let the last bounce leave the synchronizer, then settle at the new level
        await hold(dut, level, 3)
        level ^= 1
        seen = await hold(dut, level, stable + SYNC_FLOPS + 5)
        delay = seen.index(level) + 1 if level in seen else None
        assert delay == stable + SYNC_FLOPS, (
            f"press {press}: output changed after {delay} cycles, expected {stable + SYNC_FLOPS}")
        assert seen[delay - 1:] == [level] * (len(seen) - delay + 1), "output did not stay put"


@cocotb.test()
async def pulse_length_limit(dut):
    """A pulse one cycle too short is ignored; one that is just long enough gets through."""
    stable = param("STABLE_CYCLES", 16)
    dut.noisy.value = 0
    await start_and_reset(dut)
    seen = await hold(dut, 1, stable - 1) + await hold(dut, 0, 2 * stable)
    assert 1 not in seen, f"a {stable - 1}-cycle pulse got through"
    seen = await hold(dut, 1, stable) + await hold(dut, 0, 2 * stable)
    assert 1 in seen, f"a {stable}-cycle pulse was ignored"
