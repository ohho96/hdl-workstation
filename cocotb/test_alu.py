"""ALU: every op on corner-case operands, then random vectors, against a Python model."""

import itertools

import cocotb
from cocotb.triggers import Timer

from tb_util import make_rng

PARAMS = {"WIDTH": 8}  # HDL parameters/generics used by run.py

OPS = ["ADD", "SUB", "AND", "OR", "XOR", "SLT", "SHL", "SHR"]


def model(op: int, a: int, b: int, width: int) -> tuple[int, int, int]:
    mask = (1 << width) - 1

    def signed(v: int) -> int:
        return v - (1 << width) if v >> (width - 1) else v

    carry = 0
    if op == 0:
        r = a + b
        y, carry = r & mask, r >> width
    elif op == 1:
        y, carry = (a - b) & mask, int(a < b)
    elif op == 2:
        y = a & b
    elif op == 3:
        y = a | b
    elif op == 4:
        y = a ^ b
    elif op == 5:
        y = int(signed(a) < signed(b))
    elif op == 6:
        y, carry = (a << 1) & mask, a >> (width - 1)
    else:
        y, carry = a >> 1, a & 1
    return y, int(y == 0), carry


async def check(dut, op: int, a: int, b: int, width: int) -> None:
    dut.op.value, dut.a.value, dut.b.value = op, a, b
    await Timer(1, unit="ns")  # combinational settle
    exp_y, exp_zero, exp_carry = model(op, a, b, width)
    got = (int(dut.y.value), int(dut.zero.value), int(dut.carry.value))
    assert got == (exp_y, exp_zero, exp_carry), (
        f"{OPS[op]} a={a:#x} b={b:#x}: got y/zero/carry={got}, "
        f"expected {(exp_y, exp_zero, exp_carry)}"
    )


@cocotb.test()
async def alu_corner_cases(dut):
    width = len(dut.y)
    mask = (1 << width) - 1
    corners = [0, 1, 2, mask, mask - 1, mask >> 1, 1 << (width - 1)]
    for op, a, b in itertools.product(range(8), corners, corners):
        await check(dut, op, a, b, width)


@cocotb.test()
async def alu_random(dut):
    width = len(dut.y)
    rng = make_rng(dut, 7)
    for _ in range(2000):
        await check(dut, rng.randrange(8), rng.getrandbits(width), rng.getrandbits(width), width)
