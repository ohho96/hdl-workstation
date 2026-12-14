-- sync_fifo.vhd - VHDL-2008 twin of sv/sync_fifo.sv.
-- Single clock, first-word fall-through, DEPTH must be a power of two.
-- Writes ignored while full, reads ignored while empty.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;

entity sync_fifo is
  generic (
    WIDTH : positive := 8;
    DEPTH : positive := 16
  );
  port (
    clk     : in  std_logic;
    rst_n   : in  std_logic;
    wr_en   : in  std_logic;
    wr_data : in  std_logic_vector(WIDTH - 1 downto 0);
    full    : out std_logic;
    rd_en   : in  std_logic;
    rd_data : out std_logic_vector(WIDTH - 1 downto 0);
    empty   : out std_logic;
    count   : out std_logic_vector(integer(ceil(log2(real(DEPTH)))) downto 0)
  );
end entity sync_fifo;

architecture rtl of sync_fifo is
  constant AW : natural := integer(ceil(log2(real(DEPTH))));

  type mem_t is array (0 to DEPTH - 1) of std_logic_vector(WIDTH - 1 downto 0);
  signal mem : mem_t;

  signal wr_ptr  : unsigned(AW downto 0) := (others => '0');
  signal rd_ptr  : unsigned(AW downto 0) := (others => '0');
  signal full_i  : std_logic;
  signal empty_i : std_logic;
  signal wr_ok   : std_logic;
  signal rd_ok   : std_logic;
begin

  full_i  <= '1' when wr_ptr(AW) /= rd_ptr(AW) and
                      wr_ptr(AW - 1 downto 0) = rd_ptr(AW - 1 downto 0) else '0';
  empty_i <= '1' when wr_ptr = rd_ptr else '0';
  wr_ok   <= wr_en and not full_i;
  rd_ok   <= rd_en and not empty_i;

  full    <= full_i;
  empty   <= empty_i;
  count   <= std_logic_vector(wr_ptr - rd_ptr);
  rd_data <= mem(to_integer(rd_ptr(AW - 1 downto 0)));

  storage : process (clk)
  begin
    if rising_edge(clk) then
      if wr_ok = '1' then
        mem(to_integer(wr_ptr(AW - 1 downto 0))) <= wr_data;
      end if;
    end if;
  end process;

  pointers : process (clk, rst_n)
  begin
    if rst_n = '0' then
      wr_ptr <= (others => '0');
      rd_ptr <= (others => '0');
    elsif rising_edge(clk) then
      if wr_ok = '1' then
        wr_ptr <= wr_ptr + 1;
      end if;
      if rd_ok = '1' then
        rd_ptr <= rd_ptr + 1;
      end if;
    end if;
  end process;

end architecture rtl;
