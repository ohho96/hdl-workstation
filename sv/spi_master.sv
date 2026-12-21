// spi_master.sv - SPI master, mode 0, 8 bits, MSB first (sensors, flash, SD cards).
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset
//   start      : sampled while idle; latches tx_data and begins a transfer
//   tx_data    : byte to send          rx_data : byte received, updated with done
//   busy       : high during a transfer    done : one-cycle pulse at the end
//   sclk, mosi, miso, cs_n : the SPI bus
// sclk runs at clk / (2 * CLKS_PER_HALF); CLKS_PER_HALF must be at least 2.
//
// Mode 0: sclk idles low. Both sides change data while sclk is low (after it falls) and
// read it when sclk rises.
//
// FSM (each arrow after CLKS_PER_HALF cycles, except leaving IDLE):
//   IDLE --start--> LOW --read miso--> HIGH --shift--> LOW ... 8 bits ... HIGH --> HOLD --> IDLE
// HOLD keeps cs_n low for half a period after the last falling edge.
// CDC: miso answers our own sclk and has half a period to settle, so it isn't synchronized.
`timescale 1ns/1ps
module spi_master #(
  parameter int CLKS_PER_HALF = 4
) (
  input  logic       clk,
  input  logic       rst_n,
  input  logic       start,
  input  logic [7:0] tx_data,
  output logic [7:0] rx_data,
  output logic       busy,
  output logic       done,
  output logic       sclk,
  output logic       mosi,
  input  logic       miso,
  output logic       cs_n
);

  localparam int            CW   = $clog2(CLKS_PER_HALF);
  localparam logic [CW-1:0] LAST = CW'(CLKS_PER_HALF - 1);
  localparam logic [CW-1:0] ONE  = CW'(1);

  typedef enum logic [1:0] {S_IDLE, S_LOW, S_HIGH, S_HOLD} state_t;

  state_t        state_q, state_d;
  logic [CW-1:0] cnt_q, cnt_d;
  logic [2:0]    bit_q, bit_d;
  logic [7:0]    sh_q, sh_d;      // sends from the top, receives at the bottom
  logic          miso_q, miso_d;  // bit read at the rising edge, shifted in at the falling one
  logic [7:0]    rx_q, rx_d;
  logic          done_q, done_d;
  logic          sclk_q, cs_n_q;
  logic          half_done;

  assign half_done = (cnt_q == LAST);

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state_q <= S_IDLE;
      cnt_q   <= '0;
      bit_q   <= '0;
      sh_q    <= '0;
      miso_q  <= 1'b0;
      rx_q    <= '0;
      done_q  <= 1'b0;
      sclk_q  <= 1'b0;
      cs_n_q  <= 1'b1;
    end else begin
      state_q <= state_d;
      cnt_q   <= cnt_d;
      bit_q   <= bit_d;
      sh_q    <= sh_d;
      miso_q  <= miso_d;
      rx_q    <= rx_d;
      done_q  <= done_d;
      sclk_q  <= (state_d == S_HIGH);  // bus outputs come from flops: no glitches
      cs_n_q  <= (state_d == S_IDLE);
    end
  end

  always_comb begin
    state_d = state_q;
    cnt_d   = cnt_q + ONE;
    bit_d   = bit_q;
    sh_d    = sh_q;
    miso_d  = miso_q;
    rx_d    = rx_q;
    done_d  = 1'b0;
    if (half_done) cnt_d = '0;
    case (state_q)
      S_IDLE: begin
        cnt_d = '0;
        bit_d = '0;
        if (start) begin
          sh_d    = tx_data;
          state_d = S_LOW;
        end
      end
      S_LOW: begin
        if (half_done) begin
          miso_d  = miso;
          state_d = S_HIGH;
        end
      end
      S_HIGH: begin
        if (half_done) begin
          sh_d  = {sh_q[6:0], miso_q};
          bit_d = bit_q + 3'd1;
          if (bit_q == 3'd7) state_d = S_HOLD;
          else               state_d = S_LOW;
        end
      end
      S_HOLD: begin
        if (half_done) begin
          rx_d    = sh_q;
          done_d  = 1'b1;
          state_d = S_IDLE;
        end
      end
      default: state_d = S_IDLE;
    endcase
  end

  assign rx_data = rx_q;
  assign busy    = (state_q != S_IDLE);
  assign done    = done_q;
  assign sclk    = sclk_q;
  assign mosi    = sh_q[7];
  assign cs_n    = cs_n_q;

endmodule
