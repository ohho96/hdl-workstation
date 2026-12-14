"""UART TX: a Python receiver decodes the serial line and checks every frame.

Checks start bit, 8 data bits LSB first, stop bit, exact bit time, back-to-back frames,
and that tx_busy covers the whole frame.
"""


import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb_util import assert_bytes_equal, make_rng, param, start_and_reset

PARAMS = {"CLKS_PER_BIT": 16}  # HDL parameters/generics used by run.py


async def receive_frames(dut, n_bits: int, out: list[int]) -> None:
    """Software UART receiver: sample mid-bit, count clock cycles for timing."""
    while True:
        await FallingEdge(dut.tx)
        await ClockCycles(dut.clk, n_bits // 2)
        assert int(dut.tx.value) == 0, "start bit not low at mid-bit (glitch?)"
        byte = 0
        for i in range(8):
            await ClockCycles(dut.clk, n_bits)
            byte |= int(dut.tx.value) << i
        await ClockCycles(dut.clk, n_bits)
        assert int(dut.tx.value) == 1, f"stop bit low (framing error) in byte {byte:#04x}"
        out.append(byte)


async def send(dut, byte: int) -> None:
    while int(dut.tx_busy.value):
        await FallingEdge(dut.clk)
    dut.tx_data.value = byte
    dut.tx_start.value = 1
    await FallingEdge(dut.clk)
    dut.tx_start.value = 0
    assert int(dut.tx_busy.value) == 1, "tx_busy did not rise after tx_start"


@cocotb.test()
async def uart_tx_frames(dut):
    n_bits = param("CLKS_PER_BIT", 16)
    dut.tx_start.value = 0
    dut.tx_data.value = 0
    await start_and_reset(dut)
    assert int(dut.tx.value) == 1, "line must idle high"

    got: list[int] = []
    cocotb.start_soon(receive_frames(dut, n_bits, got))

    rng = make_rng(dut, 5)
    data = [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80] + [rng.getrandbits(8) for _ in range(20)]
    for byte in data:
        await send(dut, byte)

    while int(dut.tx_busy.value):
        await RisingEdge(dut.clk)
    await ClockCycles(dut.clk, 2 * n_bits)
    assert_bytes_equal(got, data)


@cocotb.test()
async def uart_tx_frame_length(dut):
    """One frame must take exactly 10 bit times: start + 8 data + stop."""
    n_bits = param("CLKS_PER_BIT", 16)
    dut.tx_start.value = 0
    await start_and_reset(dut)
    await send(dut, 0xA5)
    busy_cycles = 1
    while int(dut.tx_busy.value):
        await FallingEdge(dut.clk)
        busy_cycles += 1
    assert busy_cycles - 1 == 10 * n_bits, f"frame took {busy_cycles - 1} cycles, expected {10 * n_bits}"
