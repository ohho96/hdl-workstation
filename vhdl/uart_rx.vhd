-- uart_rx.vhd - VHDL-2008 twin of sv/uart_rx.sv. 8N1, LSB first.
-- Start bit rechecked at mid-bit (glitch rejection), data sampled mid-bit, framing error
-- enters BREAK until the line returns high. rx is synchronized by 2 flops reset to '1'.
library ieee;
use ieee.std_logic_1164.all;

entity uart_rx is
  generic (
    CLKS_PER_BIT : positive := 16
  );
  port (
    clk      : in  std_logic;
    rst_n    : in  std_logic;
    rx       : in  std_logic;
    rx_data  : out std_logic_vector(7 downto 0);
    rx_valid : out std_logic;
    rx_err   : out std_logic
  );
end entity uart_rx;

architecture rtl of uart_rx is
  type state_t is (S_IDLE, S_START, S_DATA, S_STOP, S_BREAK);

  signal sync_q             : std_logic_vector(1 downto 0);
  signal rx_s               : std_logic;
  signal state_q, state_d   : state_t;
  signal cnt_q, cnt_d       : natural range 0 to CLKS_PER_BIT - 1;
  signal bit_q, bit_d       : natural range 0 to 7;
  signal sh_q, sh_d         : std_logic_vector(7 downto 0);
  signal data_q, data_d     : std_logic_vector(7 downto 0);
  signal valid_q, valid_d   : std_logic;
  signal err_q, err_d       : std_logic;
begin

  rx_s <= sync_q(1);

  regs : process (clk, rst_n)
  begin
    if rst_n = '0' then
      sync_q  <= "11";
      state_q <= S_IDLE;
      cnt_q   <= 0;
      bit_q   <= 0;
      sh_q    <= (others => '0');
      data_q  <= (others => '0');
      valid_q <= '0';
      err_q   <= '0';
    elsif rising_edge(clk) then
      sync_q  <= sync_q(0) & rx;
      state_q <= state_d;
      cnt_q   <= cnt_d;
      bit_q   <= bit_d;
      sh_q    <= sh_d;
      data_q  <= data_d;
      valid_q <= valid_d;
      err_q   <= err_d;
    end if;
  end process;

  next_state : process (all)
  begin
    state_d <= state_q;
    cnt_d   <= cnt_q;
    bit_d   <= bit_q;
    sh_d    <= sh_q;
    data_d  <= data_q;
    valid_d <= '0';
    err_d   <= '0';
    case state_q is
      when S_IDLE =>
        cnt_d <= 0;
        bit_d <= 0;
        if rx_s = '0' then
          state_d <= S_START;
        end if;
      when S_START =>
        if cnt_q = CLKS_PER_BIT / 2 - 1 then
          cnt_d <= 0;
          if rx_s = '1' then
            state_d <= S_IDLE;
          else
            state_d <= S_DATA;
          end if;
        else
          cnt_d <= cnt_q + 1;
        end if;
      when S_DATA =>
        if cnt_q = CLKS_PER_BIT - 1 then
          cnt_d <= 0;
          sh_d  <= rx_s & sh_q(7 downto 1);
          if bit_q = 7 then
            state_d <= S_STOP;
          else
            bit_d <= bit_q + 1;
          end if;
        else
          cnt_d <= cnt_q + 1;
        end if;
      when S_STOP =>
        if cnt_q = CLKS_PER_BIT - 1 then
          cnt_d <= 0;
          if rx_s = '1' then
            data_d  <= sh_q;
            valid_d <= '1';
            state_d <= S_IDLE;
          else
            err_d   <= '1';
            state_d <= S_BREAK;
          end if;
        else
          cnt_d <= cnt_q + 1;
        end if;
      when S_BREAK =>
        if rx_s = '1' then
          state_d <= S_IDLE;
        end if;
    end case;
  end process;

  rx_data  <= data_q;
  rx_valid <= valid_q;
  rx_err   <= err_q;

end architecture rtl;
