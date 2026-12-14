-- lfsr.vhd - VHDL-2008 twin of sv/lfsr.sv.
-- Fibonacci LFSR, shifts left, feedback = XOR of tapped bits. Default taps x"B8" are
-- maximal length for WIDTH = 8 (255 states). Never load all-zeros (lock-up state).
library ieee;
use ieee.std_logic_1164.all;

entity lfsr is
  generic (
    WIDTH       : positive := 8;
    TAPS        : std_logic_vector := x"B8";
    RESET_VALUE : std_logic_vector := x"01"
  );
  port (
    clk     : in  std_logic;
    rst_n   : in  std_logic;
    en      : in  std_logic;
    load    : in  std_logic;
    seed_in : in  std_logic_vector(WIDTH - 1 downto 0);
    q       : out std_logic_vector(WIDTH - 1 downto 0)
  );
end entity lfsr;

architecture rtl of lfsr is
  signal q_q : std_logic_vector(WIDTH - 1 downto 0);
begin

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      q_q <= RESET_VALUE;
    elsif rising_edge(clk) then
      if load = '1' then
        q_q <= seed_in;
      elsif en = '1' then
        q_q <= q_q(WIDTH - 2 downto 0) & (xor (q_q and TAPS));
      end if;
    end if;
  end process;

  q <= q_q;

end architecture rtl;
