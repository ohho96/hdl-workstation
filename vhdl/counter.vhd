-- counter.vhd - VHDL-2008 twin of sv/counter.sv (same ports, same behavior).
-- Asynchronous active-low reset; wrap is a registered one-cycle pulse after rollover.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity counter is
  generic (
    WIDTH : positive := 8
  );
  port (
    clk   : in  std_logic;
    rst_n : in  std_logic;
    en    : in  std_logic;
    count : out std_logic_vector(WIDTH - 1 downto 0);
    wrap  : out std_logic
  );
end entity counter;

architecture rtl of counter is
  signal count_q : unsigned(WIDTH - 1 downto 0);
  signal wrap_q  : std_logic;
begin

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      count_q <= (others => '0');
      wrap_q  <= '0';
    elsif rising_edge(clk) then
      if en = '1' and (and count_q) = '1' then
        wrap_q <= '1';
      else
        wrap_q <= '0';
      end if;
      if en = '1' then
        count_q <= count_q + 1;
      end if;
    end if;
  end process;

  count <= std_logic_vector(count_q);
  wrap  <= wrap_q;

end architecture rtl;
