"""SPI master: a Python SPI device (mode 0) exchanges bytes with it and checks the bus timing."""

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from tb_util import assert_bytes_equal, make_rng, param, start_and_reset

PARAMS = {"CLKS_PER_HALF": 3}  # HDL parameters/generics used by run.py


async def spi_device(dut, replies: list[int], received: list[int]) -> None:
    """Drive miso while sclk is low, read mosi when sclk rises, MSB first."""
    for reply in replies:
        await FallingEdge(dut.cs_n)
        value = 0
        for i in range(7, -1, -1):
            dut.miso.value = reply >> i & 1
            await RisingEdge(dut.sclk)
            value = value << 1 | int(dut.mosi.value)
            await FallingEdge(dut.clk)
            dut.miso.value = ~reply >> i & 1  # wrong on purpose: reading later than the rise must fail
            await FallingEdge(dut.sclk)
        received.append(value)


async def transfer(dut, byte: int) -> tuple[int, list[tuple[int, int]]]:
    """Send one byte. Returns the received byte and (cs_n, sclk) for every busy cycle."""
    dut.tx_data.value, dut.start.value = byte, 1
    await FallingEdge(dut.clk)
    dut.start.value = 0
    dut.tx_data.value = byte ^ 0xFF  # must have been latched
    bus = []
    while int(dut.busy.value):
        assert int(dut.done.value) == 0, "done before the end of the transfer"
        bus.append((int(dut.cs_n.value), int(dut.sclk.value)))
        assert len(bus) < 1000, "transfer never ends"
        await FallingEdge(dut.clk)
    assert int(dut.done.value) == 1, "no done pulse"
    assert (int(dut.cs_n.value), int(dut.sclk.value)) == (1, 0), "bus not idle after the transfer"
    return int(dut.rx_data.value), bus


@cocotb.test()
async def exchange_bytes(dut):
    dut.start.value = dut.tx_data.value = dut.miso.value = 0
    await start_and_reset(dut)
    rng = make_rng(dut, 71)
    # 0x35 and 0x4D are not palindromes, so a reversed bit order can't pass
    sent = [0x35, 0x4D, 0x00, 0xFF] + [rng.getrandbits(8) for _ in range(20)]
    replies = [0x4D, 0x35, 0xFF, 0x00] + [rng.getrandbits(8) for _ in range(20)]
    device_got: list[int] = []
    cocotb.start_soon(spi_device(dut, replies, device_got))

    half = param("CLKS_PER_HALF", 4)
    one_bit = [(0, 0)] * half + [(0, 1)] * half
    master_got = []
    for i, byte in enumerate(sent):
        rx, bus = await transfer(dut, byte)
        master_got.append(rx)
        assert bus == one_bit * 8 + [(0, 0)] * half, f"byte {i}: wrong cs_n/sclk timing: {bus}"
        for _ in range(rng.randint(0, 3)):  # 0 = back to back
            await FallingEdge(dut.clk)
            assert int(dut.done.value) == 0, "done longer than one cycle"
    assert_bytes_equal(device_got, sent, "byte sent to the device")
    assert_bytes_equal(master_got, replies, "byte received from the device")


@cocotb.test()
async def start_ignored_while_busy(dut):
    dut.start.value = dut.miso.value = 0
    dut.tx_data.value = 0
    await start_and_reset(dut)
    received: list[int] = []
    cocotb.start_soon(spi_device(dut, [0xA7], received))
    dut.tx_data.value, dut.start.value = 0x2B, 1
    await FallingEdge(dut.clk)
    dut.tx_data.value = 0xFF  # start stays high with other data for a while
    for _ in range(20):
        await FallingEdge(dut.clk)
    dut.start.value = 0
    await RisingEdge(dut.done)
    await ReadOnly()
    assert received == [0x2B], f"device received {[hex(b) for b in received]}, expected ['0x2b']"
    assert int(dut.rx_data.value) == 0xA7
