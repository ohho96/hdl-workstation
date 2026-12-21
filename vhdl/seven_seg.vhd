-- seven_seg.vhd - VHDL-2008 twin of sv/seven_seg.sv. Purely combinational.
-- hex digit to segments, seg = g f e d c b a, '1' = lit (a is the top bar, g the middle).
library ieee;
use ieee.std_logic_1164.all;

entity seven_seg is
  port (
    hex : in  std_logic_vector(3 downto 0);
    seg : out std_logic_vector(6 downto 0)
  );
end entity seven_seg;

architecture rtl of seven_seg is
begin

  process (all)
  begin
    case hex is                    -- gfedcba
      when x"0"   => seg <= "0111111";
      when x"1"   => seg <= "0000110";
      when x"2"   => seg <= "1011011";
      when x"3"   => seg <= "1001111";
      when x"4"   => seg <= "1100110";
      when x"5"   => seg <= "1101101";
      when x"6"   => seg <= "1111101";
      when x"7"   => seg <= "0000111";
      when x"8"   => seg <= "1111111";
      when x"9"   => seg <= "1101111";
      when x"A"   => seg <= "1110111";
      when x"B"   => seg <= "1111100";  -- lowercase b
      when x"C"   => seg <= "0111001";
      when x"D"   => seg <= "1011110";  -- lowercase d
      when x"E"   => seg <= "1111001";
      when x"F"   => seg <= "1110001";
      when others => seg <= "0000000";
    end case;
  end process;

end architecture rtl;
