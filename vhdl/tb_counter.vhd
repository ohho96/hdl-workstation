-- tb_counter.vhd - self-checking VHDL-2008 testbench for counter.vhd (GHDL).
-- Reference model beside the DUT, compared on every falling edge.
-- Ends with severity failure (nonzero exit) on any mismatch. Waveform: tb_counter.ghw
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;
use std.env.all;

entity tb_counter is
end entity tb_counter;

architecture sim of tb_counter is
  constant WIDTH : positive := 4;
  constant T     : time     := 10 ns;

  signal clk   : std_logic := '0';
  signal rst_n : std_logic := '0';
  signal en    : std_logic := '0';
  signal count : std_logic_vector(WIDTH - 1 downto 0);
  signal wrap  : std_logic;

  signal model      : unsigned(WIDTH - 1 downto 0) := (others => '0');
  signal model_wrap : std_logic := '0';
  signal errors     : natural := 0;
  signal done       : boolean := false;
begin

  dut : entity work.counter
    generic map (WIDTH => WIDTH)
    port map (clk => clk, rst_n => rst_n, en => en, count => count, wrap => wrap);

  clk <= not clk after T / 2 when not done;

  model_p : process (clk, rst_n)
  begin
    if rst_n = '0' then
      model      <= (others => '0');
      model_wrap <= '0';
    elsif rising_edge(clk) then
      if en = '1' and model = 2 ** WIDTH - 1 then
        model_wrap <= '1';
      else
        model_wrap <= '0';
      end if;
      if en = '1' then
        model <= model + 1;
      end if;
    end if;
  end process;

  check_p : process (clk)
  begin
    if falling_edge(clk) and rst_n = '1' then
      if unsigned(count) /= model or wrap /= model_wrap then
        errors <= errors + 1;
        report "mismatch: count=" & to_hstring(count) & " expected=" & to_hstring(model)
          severity error;
      end if;
    end if;
  end process;

  stim_p : process
    variable seed1, seed2 : positive := 42;
    variable r            : real;
  begin
    wait for 2 * T;
    wait until falling_edge(clk);
    rst_n <= '1';

    for i in 1 to 60 loop  -- random enable, ~75% duty
      wait until falling_edge(clk);
      uniform(seed1, seed2, r);
      if r < 0.75 then en <= '1'; else en <= '0'; end if;
    end loop;

    wait until falling_edge(clk);  -- reset mid-count
    rst_n <= '0';
    wait until falling_edge(clk);
    rst_n <= '1';

    en <= '1';  -- full-speed run through a wrap
    for i in 1 to 2 ** WIDTH + 4 loop
      wait until falling_edge(clk);
    end loop;

    wait for 1 ns;
    if errors = 0 then
      report "PASS: tb_counter (VHDL)";
    else
      report "FAIL: tb_counter, " & integer'image(errors) & " errors" severity failure;
    end if;
    done <= true;
    finish;
    wait;
  end process;

end architecture sim;
