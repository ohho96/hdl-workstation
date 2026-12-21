-- gray_counter.vhd - VHDL-2008 twin of sv/gray_counter.sv.
-- Binary counter plus a registered Gray-code copy (bin xor bin/2): one bit changes per step.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity gray_counter is
  generic (
    WIDTH : positive := 4
  );
  port (
    clk   : in  std_logic;
    rst_n : in  std_logic;
    en    : in  std_logic;
    bin   : out std_logic_vector(WIDTH - 1 downto 0);
    gray  : out std_logic_vector(WIDTH - 1 downto 0)
  );
end entity gray_counter;

architecture rtl of gray_counter is
  signal bin_q, bin_d   : unsigned(WIDTH - 1 downto 0);
  signal gray_q, gray_d : unsigned(WIDTH - 1 downto 0);
begin

  bin_d  <= bin_q + 1 when en = '1' else bin_q;
  gray_d <= bin_d xor shift_right(bin_d, 1);

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      bin_q  <= (others => '0');
      gray_q <= (others => '0');
    elsif rising_edge(clk) then
      bin_q  <= bin_d;
      gray_q <= gray_d;
    end if;
  end process;

  bin  <= std_logic_vector(bin_q);
  gray <= std_logic_vector(gray_q);

end architecture rtl;
