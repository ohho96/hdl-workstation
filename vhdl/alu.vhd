-- alu.vhd - VHDL-2008 twin of sv/alu.sv. Purely combinational.
-- op: 000 ADD, 001 SUB (carry = borrow), 010 AND, 011 OR, 100 XOR,
--     101 SLT (signed), 110 SHL (carry = a msb), 111 SHR (carry = a lsb). zero = (y = 0).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity alu is
  generic (
    WIDTH : positive := 8
  );
  port (
    a     : in  std_logic_vector(WIDTH - 1 downto 0);
    b     : in  std_logic_vector(WIDTH - 1 downto 0);
    op    : in  std_logic_vector(2 downto 0);
    y     : out std_logic_vector(WIDTH - 1 downto 0);
    zero  : out std_logic;
    carry : out std_logic
  );
end entity alu;

architecture rtl of alu is
  signal y_i : std_logic_vector(WIDTH - 1 downto 0);
begin

  process (all)
    variable wide : unsigned(WIDTH downto 0);
  begin
    wide  := (others => '0');
    y_i   <= (others => '0');
    carry <= '0';
    case op is
      when "000" =>
        wide  := ('0' & unsigned(a)) + ('0' & unsigned(b));
        y_i   <= std_logic_vector(wide(WIDTH - 1 downto 0));
        carry <= wide(WIDTH);
      when "001" =>
        wide  := ('0' & unsigned(a)) - ('0' & unsigned(b));
        y_i   <= std_logic_vector(wide(WIDTH - 1 downto 0));
        carry <= wide(WIDTH);
      when "010" => y_i <= a and b;
      when "011" => y_i <= a or b;
      when "100" => y_i <= a xor b;
      when "101" =>
        if signed(a) < signed(b) then
          y_i(0) <= '1';
        end if;
      when "110" =>
        y_i   <= a(WIDTH - 2 downto 0) & '0';
        carry <= a(WIDTH - 1);
      when "111" =>
        y_i   <= '0' & a(WIDTH - 1 downto 1);
        carry <= a(0);
      when others => null;
    end case;
  end process;

  y    <= y_i;
  zero <= '1' when unsigned(y_i) = 0 else '0';

end architecture rtl;
