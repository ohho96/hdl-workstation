"""Ripple adder: every input combination at WIDTH=4, compared with Python's +."""

import itertools

import cocotb
from cocotb.triggers import Timer

PARAMS = {"WIDTH": 4}  # small enough to test every case: 16 * 16 * 2 = 512


@cocotb.test()
async def adds_every_combination(dut):
    width = len(dut.sum)
    for a, b, cin in itertools.product(range(1 << width), range(1 << width), (0, 1)):
        dut.a.value, dut.b.value, dut.cin.value = a, b, cin
        await Timer(1, unit="ns")  # combinational settle
        got = int(dut.cout.value) << width | int(dut.sum.value)
        assert got == a + b + cin, f"{a} + {b} + {cin}: got {got}, expected {a + b + cin}"
