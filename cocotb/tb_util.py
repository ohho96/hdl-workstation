"""Shared helpers for the cocotb tests."""

import os
import random

from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

CLK_NS = 10


def param(name: str, default: int) -> int:
    """HDL parameter value; run.py exports each one as PARAM_<name>."""
    return int(os.environ.get(f"PARAM_{name}", default))


def make_rng(dut, default_seed: int) -> random.Random:
    """Random generator for a test. Uses SEED from run.py (--seed/--seeds) when given,
    otherwise the test's fixed default, and logs the seed so any failure can be replayed."""
    seed = int(os.environ.get("SEED", default_seed))
    dut._log.info("random seed = %d  (replay: run.py <sim> <module> --seed %d)", seed, seed)
    return random.Random(seed)


def bit_pattern(pairs: list[tuple[int, int]], same_length: bool) -> str:
    """Name a systematic relation between wrong and expected bytes, if every mismatch shares it."""
    if not pairs:
        return ""
    checks = [
        (lambda g, e: (g >> 1) & 0x7F == e & 0x7F,
         "PATTERN: in every wrong byte, received bit i equals sent bit i-1: each data bit arrives one bit "
         "slot LATE (bit 0 is repeated or an extra slot comes before the data). Look for an off-by-one in "
         "which shift-register bit drives the line, or in when the shift happens. "),
        (lambda g, e: g & 0x7F == (e >> 1) & 0x7F,
         "PATTERN: in every wrong byte, received bit i equals sent bit i+1: each data bit arrives one bit "
         "slot EARLY (the first data bit is skipped). "),
        (lambda g, e: g == int(f"{e:08b}"[::-1], 2),
         "PATTERN: every wrong byte is the expected byte bit-reversed: the bit order is MSB-first instead "
         "of LSB-first (or vice versa). "),
        (lambda g, e: g == e ^ 0xFF,
         "PATTERN: every wrong byte is the expected byte inverted: line polarity or data inversion. "),
    ]
    for test, text in checks:
        if all(test(g, e) for g, e in pairs):
            return text
    return "" if same_length else "PATTERN: byte count differs: frames lost or extra frames detected. "


def assert_bytes_equal(got: list[int], expected: list[int], what: str = "byte") -> None:
    """Compare byte streams; on failure, explain the first mismatch bit by bit."""
    if got == expected:
        return
    pairs = [(g, e) for g, e in zip(got, expected) if g != e]
    for i, (g, e) in enumerate(zip(got, expected)):
        if g != e:
            bad = [b for b in range(8) if (g ^ e) >> b & 1]
            raise AssertionError(
                f"{what} {i} of {len(expected)} wrong: got {g:#04x} = {g:08b}b, expected {e:#04x} = {e:08b}b "
                f"(MSB..LSB); differing bit positions {bad} (0 = LSB, sent first on a UART line). "
                f"{bit_pattern(pairs, len(got) == len(expected))}"
                f"First {i} {what}s matched. got[:8]={[hex(x) for x in got[:8]]} "
                f"expected[:8]={[hex(x) for x in expected[:8]]}")
    raise AssertionError(f"got {len(got)} {what}s, expected {len(expected)}; "
                         f"the first {min(len(got), len(expected))} match")


async def start_and_reset(dut, cycles: int = 2) -> None:
    """Start a 100 MHz clock on dut.clk and pulse rst_n low. Returns on a falling edge."""
    Clock(dut.clk, CLK_NS, unit="ns").start()
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, cycles)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
