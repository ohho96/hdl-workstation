"""PWM: measures whole periods; checks on-time, one pulse per period, and safe duty changes."""

import cocotb
from cocotb.triggers import FallingEdge

from tb_util import make_rng, start_and_reset

PARAMS = {"WIDTH": 4}  # 15-cycle period keeps the test short


async def wait_period_start(dut, limit: int) -> None:
    for _ in range(limit):
        if int(dut.period_start.value):
            return
        await FallingEdge(dut.clk)
    raise AssertionError(f"no period_start within {limit} cycles")


async def measure(dut, period: int, next_duty: int, change_at: int) -> list[int]:
    """Sample one period, starting at period_start; put next_duty on the input part-way through."""
    samples = []
    for i in range(period):
        assert int(dut.period_start.value) == int(i == 0), f"period_start wrong at cycle {i} of the period"
        if i == change_at:
            dut.duty.value = next_duty
        samples.append(int(dut.pwm_out.value))
        await FallingEdge(dut.clk)
    return samples


@cocotb.test()
async def duty_sweep_and_random_changes(dut):
    top = (1 << len(dut.duty)) - 1
    period = top
    dut.duty.value = 0
    await start_and_reset(dut)
    await wait_period_start(dut, 3)

    rng = make_rng(dut, 41)
    duties = list(range(top + 1)) + [rng.randint(0, top) for _ in range(40)]
    active = 0  # duty in effect for the period being measured
    for duty in duties + [0]:
        # Changing the input mid-period must not disturb the period in progress.
        # The last cycle seen on the outputs is one after the RTL samples duty.
        got = await measure(dut, period, duty, rng.randrange(period - 1))
        expected = [1] * active + [0] * (period - active)
        assert got == expected, f"duty {active}: on for {sum(got)} cycles, pattern {got}"
        active = duty
