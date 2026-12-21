"""Seven-segment decoder: all 16 digits against a list of which bars each one lights."""

import cocotb
from cocotb.triggers import Timer

PARAMS = {}  # HDL parameters/generics used by run.py

# Written as segment names, not as the bit patterns in the RTL, so a typo can't hide in both.
LIT = {
    0x0: "abcdef", 0x1: "bc", 0x2: "abdeg", 0x3: "abcdg",
    0x4: "bcfg", 0x5: "acdfg", 0x6: "acdefg", 0x7: "abc",
    0x8: "abcdefg", 0x9: "abcdfg", 0xA: "abcefg", 0xB: "cdefg",
    0xC: "adef", 0xD: "bcdeg", 0xE: "adefg", 0xF: "aefg",
}


@cocotb.test()
async def every_digit(dut):
    for digit, expected in LIT.items():
        dut.hex.value = digit
        await Timer(1, unit="ns")
        seg = int(dut.seg.value)
        got = "".join(name for i, name in enumerate("abcdefg") if seg >> i & 1)
        assert got == expected, f"digit {digit:X}: segments {got} lit, expected {expected}"
