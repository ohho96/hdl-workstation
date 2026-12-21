-- traffic_light.vhd - VHDL-2008 twin of sv/traffic_light.sv.
-- Lamps are red & yellow & green. Six-state Moore FSM with a down-counting timer; an all-red
-- state separates the two roads. Durations are 1 to 256 cycles. Reset starts all red.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity traffic_light is
  generic (
    GREEN_CYCLES  : positive := 8;
    YELLOW_CYCLES : positive := 3;
    RED_CYCLES    : positive := 2
  );
  port (
    clk      : in  std_logic;
    rst_n    : in  std_logic;
    ns_light : out std_logic_vector(2 downto 0);
    ew_light : out std_logic_vector(2 downto 0)
  );
end entity traffic_light;

architecture rtl of traffic_light is
  -- The timer counts down to 0, so it is loaded with duration - 1
  constant T_GREEN  : unsigned(7 downto 0) := to_unsigned(GREEN_CYCLES - 1, 8);
  constant T_YELLOW : unsigned(7 downto 0) := to_unsigned(YELLOW_CYCLES - 1, 8);
  constant T_RED    : unsigned(7 downto 0) := to_unsigned(RED_CYCLES - 1, 8);

  constant RED    : std_logic_vector(2 downto 0) := "100";
  constant YELLOW : std_logic_vector(2 downto 0) := "010";
  constant GREEN  : std_logic_vector(2 downto 0) := "001";

  type state_t is (S_NS_GREEN, S_NS_YELLOW, S_RED_TO_EW, S_EW_GREEN, S_EW_YELLOW, S_RED_TO_NS);

  signal state_q, state_d : state_t;
  signal timer_q, timer_d : unsigned(7 downto 0);
begin

  regs : process (clk, rst_n)
  begin
    if rst_n = '0' then
      state_q <= S_RED_TO_NS;
      timer_q <= T_RED;
    elsif rising_edge(clk) then
      state_q <= state_d;
      timer_q <= timer_d;
    end if;
  end process;

  next_state : process (all)
  begin
    state_d <= state_q;
    timer_d <= timer_q - 1;
    if timer_q = 0 then
      case state_q is
        when S_NS_GREEN  => state_d <= S_NS_YELLOW; timer_d <= T_YELLOW;
        when S_NS_YELLOW => state_d <= S_RED_TO_EW; timer_d <= T_RED;
        when S_RED_TO_EW => state_d <= S_EW_GREEN;  timer_d <= T_GREEN;
        when S_EW_GREEN  => state_d <= S_EW_YELLOW; timer_d <= T_YELLOW;
        when S_EW_YELLOW => state_d <= S_RED_TO_NS; timer_d <= T_RED;
        when S_RED_TO_NS => state_d <= S_NS_GREEN;  timer_d <= T_GREEN;
      end case;
    end if;
  end process;

  lamps : process (all)
  begin
    ns_light <= RED;
    ew_light <= RED;
    case state_q is
      when S_NS_GREEN  => ns_light <= GREEN;
      when S_NS_YELLOW => ns_light <= YELLOW;
      when S_EW_GREEN  => ew_light <= GREEN;
      when S_EW_YELLOW => ew_light <= YELLOW;
      when others      => null;
    end case;
  end process;

end architecture rtl;
