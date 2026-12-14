"""UART RX: a Python transmitter drives the line; check bytes, framing errors, glitches."""


import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from tb_util import assert_bytes_equal, make_rng, param, start_and_reset

PARAMS = {"CLKS_PER_BIT": 16}  # HDL parameters/generics used by run.py


async def drive_frame(dut, byte: int, n_bits: int, stop: int = 1) -> None:
    bits = [0] + [(byte >> i) & 1 for i in range(8)] + [stop]
    for bit in bits:
        dut.rx.value = bit
        await ClockCycles(dut.clk, n_bits)


async def collect(dut, rx_bytes: list[int], errors: list[int]) -> None:
    while True:
        await FallingEdge(dut.clk)
        if int(dut.rx_valid.value):
            rx_bytes.append(int(dut.rx_data.value))
        if int(dut.rx_err.value):
            errors.append(1)


async def setup(dut):
    n_bits = param("CLKS_PER_BIT", 16)
    dut.rx.value = 1
    await start_and_reset(dut)
    got, errs = [], []
    cocotb.start_soon(collect(dut, got, errs))
    return n_bits, got, errs


@cocotb.test()
async def uart_rx_bytes(dut):
    n_bits, got, errs = await setup(dut)
    rng = make_rng(dut, 9)
    data = [0x00, 0xFF, 0x55, 0xAA] + [rng.getrandbits(8) for _ in range(30)]
    for byte in data:
        await drive_frame(dut, byte, n_bits)  # back-to-back, no idle gap
    await ClockCycles(dut.clk, 2 * n_bits)
    assert_bytes_equal(got, data)
    assert not errs, "unexpected framing error"


@cocotb.test()
async def uart_rx_framing_error_then_recover(dut):
    n_bits, got, errs = await setup(dut)
    await drive_frame(dut, 0x3C, n_bits, stop=0)  # bad stop bit
    dut.rx.value = 1
    await ClockCycles(dut.clk, 2 * n_bits)
    await drive_frame(dut, 0x35, n_bits)
    await ClockCycles(dut.clk, 2 * n_bits)
    assert len(errs) == 1, f"expected 1 framing error, saw {len(errs)}"
    assert got == [0x35], f"after the error, expected only 0x35, got {[hex(b) for b in got]}"


@cocotb.test()
async def uart_rx_rejects_glitch(dut):
    """A low pulse shorter than half a bit must not start a frame."""
    n_bits, got, errs = await setup(dut)
    dut.rx.value = 0
    await ClockCycles(dut.clk, n_bits // 4)
    dut.rx.value = 1
    await ClockCycles(dut.clk, 12 * n_bits)
    assert not got and not errs, f"glitch produced output: bytes={got} errors={len(errs)}"
    await drive_frame(dut, 0x4D, n_bits)
    await ClockCycles(dut.clk, 2 * n_bits)
    assert got == [0x4D]
