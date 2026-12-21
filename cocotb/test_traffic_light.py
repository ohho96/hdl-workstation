"""Traffic light: exact lamp sequence and durations for three rounds, plus a safety check."""

import cocotb
from cocotb.triggers import FallingEdge

from tb_util import param, start_and_reset

PARAMS = {"GREEN_CYCLES": 7, "YELLOW_CYCLES": 3, "RED_CYCLES": 2}  # used by run.py

NAMES = {0b100: "red", 0b010: "yellow", 0b001: "green"}


def lamps(dut) -> tuple[str, str]:
    ns, ew = int(dut.ns_light.value), int(dut.ew_light.value)
    assert ns in NAMES and ew in NAMES, f"not exactly one lamp on: ns={ns:03b} ew={ew:03b}"
    assert "red" in (NAMES[ns], NAMES[ew]), f"UNSAFE: ns={NAMES[ns]}, ew={NAMES[ew]}"
    return NAMES[ns], NAMES[ew]


def one_round() -> list[tuple[str, str]]:
    green, yellow, red = param("GREEN_CYCLES", 8), param("YELLOW_CYCLES", 3), param("RED_CYCLES", 2)
    return ([("red", "red")] * red + [("green", "red")] * green + [("yellow", "red")] * yellow
            + [("red", "red")] * red + [("red", "green")] * green + [("red", "yellow")] * yellow)


@cocotb.test()
async def sequence_and_safety(dut):
    await start_and_reset(dut)
    for cycle, expected in enumerate(one_round() * 3):
        got = lamps(dut)
        assert got == expected, f"cycle {cycle}: (ns, ew) = {got}, expected {expected}"
        await FallingEdge(dut.clk)


@cocotb.test()
async def reset_goes_all_red(dut):
    await start_and_reset(dut)
    while lamps(dut) != ("red", "green"):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 0
    await FallingEdge(dut.clk)
    assert lamps(dut) == ("red", "red"), "reset must turn both roads red"
