-- edge_detect.vhd - VHDL-2008 twin of sv/edge_detect.sv.
-- 2-flop synchronizer for a single async bit, then rise/fall one-cycle pulses.
library ieee;
use ieee.std_logic_1164.all;

entity edge_detect is
  port (
    clk      : in  std_logic;
    rst_n    : in  std_logic;
    async_in : in  std_logic;
    sync_out : out std_logic;
    rise     : out std_logic;
    fall     : out std_logic
  );
end entity edge_detect;

architecture rtl of edge_detect is
  -- (0) metastability flop, (1) synchronized value, (2) previous synchronized value
  signal sync_q : std_logic_vector(2 downto 0);
begin

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      sync_q <= (others => '0');
    elsif rising_edge(clk) then
      sync_q <= sync_q(1 downto 0) & async_in;
    end if;
  end process;

  sync_out <= sync_q(1);
  rise     <= sync_q(1) and not sync_q(2);
  fall     <= not sync_q(1) and sync_q(2);

end architecture rtl;
