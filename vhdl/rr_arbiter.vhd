-- rr_arbiter.vhd - VHDL-2008 twin of sv/rr_arbiter.sv.
-- One-hot grant in the same cycle as req. mask_q marks the users after the last winner; they
-- go first, and when none of them asks the search wraps to all requests.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity rr_arbiter is
  generic (
    N : positive := 4
  );
  port (
    clk   : in  std_logic;
    rst_n : in  std_logic;
    req   : in  std_logic_vector(N - 1 downto 0);
    gnt   : out std_logic_vector(N - 1 downto 0)
  );
end entity rr_arbiter;

architecture rtl of rr_arbiter is
  signal mask_q, masked, pick, winner : unsigned(N - 1 downto 0);
begin

  masked <= unsigned(req) and mask_q;
  pick   <= masked when masked /= 0 else unsigned(req);
  winner <= pick and (not pick + 1);  -- keeps only the lowest set bit

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      mask_q <= (others => '1');
    elsif rising_edge(clk) then
      if unsigned(req) /= 0 then
        mask_q <= not (winner or (winner - 1));  -- everyone above the winner
      end if;
    end if;
  end process;

  gnt <= std_logic_vector(winner);

end architecture rtl;
