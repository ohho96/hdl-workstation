-- uart_tx.vhd - VHDL-2008 twin of sv/uart_tx.sv. 8N1, LSB first, two-process FSM.
-- tx_start is sampled while idle; tx_busy is high until the stop bit ends.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity uart_tx is
  generic (
    CLKS_PER_BIT : positive := 16
  );
  port (
    clk      : in  std_logic;
    rst_n    : in  std_logic;
    tx_start : in  std_logic;
    tx_data  : in  std_logic_vector(7 downto 0);
    tx       : out std_logic;
    tx_busy  : out std_logic
  );
end entity uart_tx;

architecture rtl of uart_tx is
  type state_t is (S_IDLE, S_START, S_DATA, S_STOP);

  signal state_q, state_d : state_t;
  signal cnt_q, cnt_d     : natural range 0 to CLKS_PER_BIT - 1;
  signal bit_q, bit_d     : natural range 0 to 7;
  signal sh_q, sh_d       : std_logic_vector(7 downto 0);
  signal tx_q, tx_d       : std_logic;
begin

  regs : process (clk, rst_n)
  begin
    if rst_n = '0' then
      state_q <= S_IDLE;
      cnt_q   <= 0;
      bit_q   <= 0;
      sh_q    <= (others => '0');
      tx_q    <= '1';
    elsif rising_edge(clk) then
      state_q <= state_d;
      cnt_q   <= cnt_d;
      bit_q   <= bit_d;
      sh_q    <= sh_d;
      tx_q    <= tx_d;
    end if;
  end process;

  next_state : process (all)
  begin
    state_d <= state_q;
    cnt_d   <= cnt_q;
    bit_d   <= bit_q;
    sh_d    <= sh_q;
    tx_d    <= tx_q;
    case state_q is
      when S_IDLE =>
        tx_d  <= '1';
        cnt_d <= 0;
        bit_d <= 0;
        if tx_start = '1' then
          sh_d    <= tx_data;
          tx_d    <= '0';
          state_d <= S_START;
        end if;
      when S_START =>
        if cnt_q = CLKS_PER_BIT - 1 then
          cnt_d   <= 0;
          tx_d    <= sh_q(0);
          state_d <= S_DATA;
        else
          cnt_d <= cnt_q + 1;
        end if;
      when S_DATA =>
        if cnt_q = CLKS_PER_BIT - 1 then
          cnt_d <= 0;
          if bit_q = 7 then
            tx_d    <= '1';
            state_d <= S_STOP;
          else
            bit_d <= bit_q + 1;
            sh_d  <= '0' & sh_q(7 downto 1);
            tx_d  <= sh_q(1);
          end if;
        else
          cnt_d <= cnt_q + 1;
        end if;
      when S_STOP =>
        if cnt_q = CLKS_PER_BIT - 1 then
          cnt_d   <= 0;
          state_d <= S_IDLE;
        else
          cnt_d <= cnt_q + 1;
        end if;
    end case;
  end process;

  tx      <= tx_q;
  tx_busy <= '0' when state_q = S_IDLE else '1';

end architecture rtl;
