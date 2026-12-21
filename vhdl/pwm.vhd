-- pwm.vhd - VHDL-2008 twin of sv/pwm.sv.
-- pwm_out is high for duty cycles out of every 2**WIDTH - 1 (0 = off, all ones = always on).
-- duty is sampled at the end of a period; period_start marks the first cycle of each one.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity pwm is
  generic (
    WIDTH : positive := 8
  );
  port (
    clk          : in  std_logic;
    rst_n        : in  std_logic;
    duty         : in  std_logic_vector(WIDTH - 1 downto 0);
    pwm_out      : out std_logic;
    period_start : out std_logic
  );
end entity pwm;

architecture rtl of pwm is
  constant LAST : unsigned(WIDTH - 1 downto 0) := (0 => '0', others => '1');  -- 2**WIDTH - 2

  signal cnt_q  : unsigned(WIDTH - 1 downto 0);
  signal duty_q : unsigned(WIDTH - 1 downto 0);
begin

  process (clk, rst_n)
  begin
    if rst_n = '0' then
      cnt_q        <= (others => '0');
      duty_q       <= (others => '0');
      pwm_out      <= '0';
      period_start <= '0';
    elsif rising_edge(clk) then
      if cnt_q = LAST then
        cnt_q  <= (others => '0');
        duty_q <= unsigned(duty);
      else
        cnt_q <= cnt_q + 1;
      end if;
      pwm_out      <= '1' when cnt_q < duty_q else '0';
      period_start <= '1' when cnt_q = 0 else '0';
    end if;
  end process;

end architecture rtl;
