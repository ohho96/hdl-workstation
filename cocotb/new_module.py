"""Create a new module skeleton that already builds and passes:

    python cocotb/new_module.py my_block          # sv + vhdl + test
    python cocotb/new_module.py my_block --sv     # SystemVerilog only
    python cocotb/new_module.py my_block --vhdl   # VHDL only

The skeleton is a WIDTH-bit register with enable (d -> q), written in the repo's
conventions (async active-low reset, always_ff/always_comb, VHDL-2008).
Replace its logic, keep the port names in sync between languages, and extend the test.
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SV = """\
// {name}.sv - TODO: one-line purpose.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset
//   en         : load d into q this cycle
//   d, q       : WIDTH-bit data in / registered data out
// TODO: describe the FSM/datapath and any clock-domain crossings.
`timescale 1ns/1ps
module {name} #(
  parameter int WIDTH = 8
) (
  input  logic             clk,
  input  logic             rst_n,
  input  logic             en,
  input  logic [WIDTH-1:0] d,
  output logic [WIDTH-1:0] q
);

  logic [WIDTH-1:0] q_q, q_d;

  always_comb begin
    q_d = q_q;
    if (en) q_d = d;
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) q_q <= '0;
    else        q_q <= q_d;
  end

  assign q = q_q;

`ifdef FORMAL
  // Rules for formal verification: press Prove, or run hdl formal MOD={name}. Update them when
  // you change the design. Simulators and synthesis never see this block.
  // FORMAL_PARAMS: WIDTH=4
  logic f_past_valid = 1'b0;          // 0 in the first cycle, so $past() is only used once it has a value
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);            // start in reset; after that, reset may come at any time

  always @(posedge clk) begin
    if (f_past_valid && rst_n && $past(rst_n)) begin
      a_load: assert (!$past(en) || q == $past(d));   // with en high, q takes d
      a_hold: assert ($past(en) || q == $past(q));    // with en low, q keeps its value
    end
    c_all_ones: cover (rst_n && q == '1);            // goal: show inputs that make q all ones
  end
`endif

endmodule
"""

VHDL = """\
-- {name}.vhd - VHDL-2008 twin of sv/{name}.sv. TODO: one-line purpose.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity {name} is
  generic (
    WIDTH : positive := 8
  );
  port (
    clk   : in  std_logic;
    rst_n : in  std_logic;
    en    : in  std_logic;
    d     : in  std_logic_vector(WIDTH - 1 downto 0);
    q     : out std_logic_vector(WIDTH - 1 downto 0)
  );
end entity {name};

architecture rtl of {name} is
  signal q_q : std_logic_vector(WIDTH - 1 downto 0);
begin

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      q_q <= (others => '0');
    elsif rising_edge(clk) then
      if en = '1' then
        q_q <= d;
      end if;
    end if;
  end process;

  q <= q_q;

end architecture rtl;
"""

TEST = '''\
"""{name}: TODO describe what this test proves."""

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge

from tb_util import make_rng, start_and_reset

PARAMS = {{"WIDTH": 8}}  # HDL parameters/generics used by run.py


@cocotb.test()
async def {name}_matches_model(dut):
    width = len(dut.q)
    dut.en.value = 0
    dut.d.value = 0
    await start_and_reset(dut)
    assert int(dut.q.value) == 0, "q must be 0 after reset"

    rng = make_rng(dut, 1)
    model = 0
    for cycle in range(200):
        en, d = rng.random() < 0.5, rng.getrandbits(width)
        dut.en.value, dut.d.value = int(en), d
        await RisingEdge(dut.clk)
        if en:
            model = d
        await FallingEdge(dut.clk)
        assert int(dut.q.value) == model, f"cycle {{cycle}}: q={{int(dut.q.value):#x}}, expected {{model:#x}}"
'''


def sync_vscode_tasks() -> None:
    """Refresh the module pick lists in .vscode/tasks.json from the test files."""
    path = ROOT / ".vscode" / "tasks.json"
    if not path.exists():
        return
    src = path.read_text(encoding="utf-8")
    modules = sorted(p.stem.removeprefix("test_") for p in (ROOT / "cocotb").glob("test_*.py"))
    for input_id, with_all in (("module", True), ("moduleOne", False)):
        opts = (["all"] if with_all else []) + modules
        new = json.dumps(opts, indent=2).replace("\n", "\n      ")
        src = re.sub(
            r'("id": "' + input_id + r'",\s*"type": "pickString",\s*"description": "[^"]*",\s*"options": )\[[^\]]*\]',
            lambda m: m.group(1) + new, src, count=1)
    path.write_text(src, encoding="utf-8", newline="\n")
    print("updated .vscode/tasks.json module lists")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    lang = ap.add_mutually_exclusive_group()
    lang.add_argument("--sv", action="store_true", help="SystemVerilog only")
    lang.add_argument("--vhdl", action="store_true", help="VHDL only")
    args = ap.parse_args()

    name = args.name
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or name.endswith("_") or "__" in name:
        print("name must be lowercase letters, digits and single underscores, starting with a letter")
        return 2
    files = {ROOT / "cocotb" / f"test_{name}.py": TEST}
    if not args.vhdl:
        files[ROOT / "sv" / f"{name}.sv"] = SV
    if not args.sv:
        files[ROOT / "vhdl" / f"{name}.vhd"] = VHDL
    existing = [str(p.relative_to(ROOT)) for p in files if p.exists()]
    if existing:
        print(f"refusing to overwrite: {existing}")
        return 1
    for path, template in files.items():
        path.write_text(template.format(name=name), encoding="utf-8", newline="\n")
        print(f"created {path.relative_to(ROOT)}")
    sync_vscode_tasks()
    print(f"\nnext: .\\hdl.ps1 cocotb MODS={name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
