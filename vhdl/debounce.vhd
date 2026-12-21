-- debounce.vhd - VHDL-2008 twin of sv/debounce.sv.
-- clean follows noisy once it has been stable for STABLE_CYCLES cycles (at least 2).
-- noisy is asynchronous and goes through a 2-flop synchronizer first.
library ieee;
use ieee.std_logic_1164.all;

entity debounce is
  generic (
    STABLE_CYCLES : positive := 16
  );
  port (
    clk   : in  std_logic;
    rst_n : in  std_logic;
    noisy : in  std_logic;
    clean : out std_logic
  );
end entity debounce;

architecture rtl of debounce is
  signal sync_q  : std_logic_vector(1 downto 0);
  signal cnt_q   : natural range 0 to STABLE_CYCLES - 1;
  signal clean_q : std_logic;
begin

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      sync_q  <= "00";
      cnt_q   <= 0;
      clean_q <= '0';
    elsif rising_edge(clk) then
      sync_q <= sync_q(0) & noisy;
      if sync_q(1) = clean_q then
        cnt_q <= 0;                 -- agrees (or bounced back): start over
      elsif cnt_q = STABLE_CYCLES - 1 then
        cnt_q   <= 0;
        clean_q <= sync_q(1);       -- stable long enough: accept it
      else
        cnt_q <= cnt_q + 1;
      end if;
    end if;
  end process;

  clean <= clean_q;

end architecture rtl;
