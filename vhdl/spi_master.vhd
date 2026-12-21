-- spi_master.vhd - VHDL-2008 twin of sv/spi_master.sv. Mode 0, 8 bits, MSB first.
-- sclk = clk / (2 * CLKS_PER_HALF), CLKS_PER_HALF at least 2. miso is read as sclk rises and
-- mosi changes as sclk falls; HOLD keeps cs_n low half a period after the last bit.
library ieee;
use ieee.std_logic_1164.all;

entity spi_master is
  generic (
    CLKS_PER_HALF : positive := 4
  );
  port (
    clk     : in  std_logic;
    rst_n   : in  std_logic;
    start   : in  std_logic;
    tx_data : in  std_logic_vector(7 downto 0);
    rx_data : out std_logic_vector(7 downto 0);
    busy    : out std_logic;
    done    : out std_logic;
    sclk    : out std_logic;
    mosi    : out std_logic;
    miso    : in  std_logic;
    cs_n    : out std_logic
  );
end entity spi_master;

architecture rtl of spi_master is
  type state_t is (S_IDLE, S_LOW, S_HIGH, S_HOLD);

  signal state_q, state_d : state_t;
  signal cnt_q, cnt_d     : natural range 0 to CLKS_PER_HALF - 1;
  signal bit_q, bit_d     : natural range 0 to 7;
  signal sh_q, sh_d       : std_logic_vector(7 downto 0);  -- sends from the top, receives at the bottom
  signal miso_q, miso_d   : std_logic;
  signal rx_q, rx_d       : std_logic_vector(7 downto 0);
  signal done_q, done_d   : std_logic;
  signal sclk_q, cs_n_q   : std_logic;
begin

  regs : process (clk, rst_n)
  begin
    if rst_n = '0' then
      state_q <= S_IDLE;
      cnt_q   <= 0;
      bit_q   <= 0;
      sh_q    <= (others => '0');
      miso_q  <= '0';
      rx_q    <= (others => '0');
      done_q  <= '0';
      sclk_q  <= '0';
      cs_n_q  <= '1';
    elsif rising_edge(clk) then
      state_q <= state_d;
      cnt_q   <= cnt_d;
      bit_q   <= bit_d;
      sh_q    <= sh_d;
      miso_q  <= miso_d;
      rx_q    <= rx_d;
      done_q  <= done_d;
      sclk_q  <= '1' when state_d = S_HIGH else '0';  -- bus outputs come from flops
      cs_n_q  <= '1' when state_d = S_IDLE else '0';
    end if;
  end process;

  next_state : process (all)
    -- A variable, not a signal: it updates together with cnt_q, so cnt_q + 1 below can never
    -- leave its range, not even for one simulation step.
    variable half_done : boolean;
  begin
    half_done := cnt_q = CLKS_PER_HALF - 1;
    state_d <= state_q;
    bit_d   <= bit_q;
    sh_d    <= sh_q;
    miso_d  <= miso_q;
    rx_d    <= rx_q;
    done_d  <= '0';
    if half_done or state_q = S_IDLE then
      cnt_d <= 0;
    else
      cnt_d <= cnt_q + 1;
    end if;
    case state_q is
      when S_IDLE =>
        bit_d <= 0;
        if start = '1' then
          sh_d    <= tx_data;
          state_d <= S_LOW;
        end if;
      when S_LOW =>
        if half_done then
          miso_d  <= miso;
          state_d <= S_HIGH;
        end if;
      when S_HIGH =>
        if half_done then
          sh_d <= sh_q(6 downto 0) & miso_q;
          if bit_q = 7 then
            bit_d   <= 0;
            state_d <= S_HOLD;
          else
            bit_d   <= bit_q + 1;
            state_d <= S_LOW;
          end if;
        end if;
      when S_HOLD =>
        if half_done then
          rx_d    <= sh_q;
          done_d  <= '1';
          state_d <= S_IDLE;
        end if;
    end case;
  end process;

  rx_data <= rx_q;
  busy    <= '0' when state_q = S_IDLE else '1';
  done    <= done_q;
  sclk    <= sclk_q;
  mosi    <= sh_q(7);
  cs_n    <= cs_n_q;

end architecture rtl;
