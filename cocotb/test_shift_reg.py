"""Shift register: directed serialize/deserialize, then random control against a model."""

import cocotb
from cocotb.triggers import FallingEdge

from tb_util import make_rng, start_and_reset

PARAMS = {"WIDTH": 8}  # HDL parameters/generics used by run.py


async def reset_idle(dut):
    dut.load.value = dut.en.value = dut.d.value = dut.ser_in.value = 0
    await start_and_reset(dut)


@cocotb.test()
async def parallel_to_serial_and_back(dut):
    await reset_idle(dut)
    width = len(dut.q)
    dut.d.value, dut.load.value = 0x35, 1
    await FallingEdge(dut.clk)
    dut.load.value, dut.en.value = 0, 1

    sent = []
    for i in range(width):  # 0x35 leaves LSB first while 0x4D arrives LSB first
        sent.append(int(dut.ser_out.value))
        dut.ser_in.value = 0x4D >> i & 1
        await FallingEdge(dut.clk)
    assert sent == [0x35 >> i & 1 for i in range(width)], f"serial bits out: {sent}"
    assert int(dut.q.value) == 0x4D, f"received {int(dut.q.value):#x}, expected 0x4d"


@cocotb.test()
async def random_control(dut):
    await reset_idle(dut)
    width = len(dut.q)
    rng = make_rng(dut, 21)
    model = 0
    for cycle in range(1000):
        load, en, d, ser_in = rng.random() < 0.2, rng.random() < 0.6, rng.getrandbits(width), rng.getrandbits(1)
        dut.load.value, dut.en.value, dut.d.value, dut.ser_in.value = int(load), int(en), d, ser_in
        await FallingEdge(dut.clk)
        if load:  # load wins when both are high
            model = d
        elif en:
            model = ser_in << (width - 1) | model >> 1
        got = (int(dut.q.value), int(dut.ser_out.value))
        assert got == (model, model & 1), f"cycle {cycle}: q/ser_out={got}, expected {(model, model & 1)}"
