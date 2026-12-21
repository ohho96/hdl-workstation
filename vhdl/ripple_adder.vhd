-- ripple_adder.vhd - VHDL-2008 twin of sv/ripple_adder.sv. Purely combinational.
-- WIDTH full adders in a chain; the carry ripples from bit 0 to the top.
-- The loop makes WIDTH copies of the hardware; the variable is the wire between them.
library ieee;
use ieee.std_logic_1164.all;

entity ripple_adder is
  generic (
    WIDTH : positive := 8
  );
  port (
    a    : in  std_logic_vector(WIDTH - 1 downto 0);
    b    : in  std_logic_vector(WIDTH - 1 downto 0);
    cin  : in  std_logic;
    sum  : out std_logic_vector(WIDTH - 1 downto 0);
    cout : out std_logic
  );
end entity ripple_adder;

architecture rtl of ripple_adder is
begin

  process (all)
    variable carry : std_logic;
  begin
    carry := cin;
    for i in 0 to WIDTH - 1 loop
      sum(i) <= a(i) xor b(i) xor carry;
      carry  := (a(i) and b(i)) or (carry and (a(i) xor b(i)));
    end loop;
    cout <= carry;
  end process;

end architecture rtl;
