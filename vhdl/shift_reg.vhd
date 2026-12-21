-- shift_reg.vhd - VHDL-2008 twin of sv/shift_reg.sv.
-- load copies d in (wins over en); en shifts right, ser_in enters at the top, LSB leaves first.
library ieee;
use ieee.std_logic_1164.all;

entity shift_reg is
  generic (
    WIDTH : positive := 8
  );
  port (
    clk     : in  std_logic;
    rst_n   : in  std_logic;
    load    : in  std_logic;
    en      : in  std_logic;
    d       : in  std_logic_vector(WIDTH - 1 downto 0);
    ser_in  : in  std_logic;
    q       : out std_logic_vector(WIDTH - 1 downto 0);
    ser_out : out std_logic
  );
end entity shift_reg;

architecture rtl of shift_reg is
  signal sh_q : std_logic_vector(WIDTH - 1 downto 0);
begin

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      sh_q <= (others => '0');
    elsif rising_edge(clk) then
      if load = '1' then
        sh_q <= d;
      elsif en = '1' then
        sh_q <= ser_in & sh_q(WIDTH - 1 downto 1);
      end if;
    end if;
  end process;

  q       <= sh_q;
  ser_out <= sh_q(0);

end architecture rtl;
