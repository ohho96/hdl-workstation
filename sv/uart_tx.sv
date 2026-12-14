// uart_tx.sv - UART transmitter, 8 data bits, no parity, 1 stop bit (8N1), LSB first.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset (line idles high)
//   tx_start   : sampled while idle; latches tx_data and starts a frame
//   tx_data    : byte to send
//   tx         : serial line, driven from a flop (glitch-free)
//   tx_busy    : high from the cycle after tx_start until the stop bit ends
// Bit time = CLKS_PER_BIT clock cycles (e.g. 50 MHz / 115200 baud ~= 434).
//
// FSM:  IDLE --tx_start--> START --bit--> DATA x8 --bit--> STOP --bit--> IDLE
// Datapath: bit-time counter, 3-bit bit index, 8-bit shift register, tx flop.
`timescale 1ns/1ps
module uart_tx #(
  parameter int CLKS_PER_BIT = 16
) (
  input  logic       clk,
  input  logic       rst_n,
  input  logic       tx_start,
  input  logic [7:0] tx_data,
  output logic       tx,
  output logic       tx_busy
);

  localparam int            CW   = $clog2(CLKS_PER_BIT);
  localparam logic [CW-1:0] LAST = CW'(CLKS_PER_BIT - 1);
  localparam logic [CW-1:0] ONE  = CW'(1);

  typedef enum logic [1:0] {S_IDLE, S_START, S_DATA, S_STOP} state_t;

  state_t        state_q, state_d;
  logic [CW-1:0] cnt_q, cnt_d;
  logic [2:0]    bit_q, bit_d;
  logic [7:0]    sh_q, sh_d;
  logic          tx_q, tx_d;
  logic          bit_done;

  assign bit_done = (cnt_q == LAST);

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state_q <= S_IDLE;
      cnt_q   <= '0;
      bit_q   <= '0;
      sh_q    <= '0;
      tx_q    <= 1'b1;
    end else begin
      state_q <= state_d;
      cnt_q   <= cnt_d;
      bit_q   <= bit_d;
      sh_q    <= sh_d;
      tx_q    <= tx_d;
    end
  end

  always_comb begin
    state_d = state_q;
    cnt_d   = cnt_q;
    bit_d   = bit_q;
    sh_d    = sh_q;
    tx_d    = tx_q;
    case (state_q)
      S_IDLE: begin
        tx_d  = 1'b1;
        cnt_d = '0;
        bit_d = '0;
        if (tx_start) begin
          sh_d    = tx_data;
          tx_d    = 1'b0;  // start bit
          state_d = S_START;
        end
      end
      S_START: begin
        if (bit_done) begin
          cnt_d   = '0;
          tx_d    = sh_q[0];
          state_d = S_DATA;
        end else begin
          cnt_d = cnt_q + ONE;
        end
      end
      S_DATA: begin
        if (bit_done) begin
          cnt_d = '0;
          if (bit_q == 3'd7) begin
            tx_d    = 1'b1;  // stop bit
            state_d = S_STOP;
          end else begin
            bit_d = bit_q + 3'd1;
            sh_d  = {1'b0, sh_q[7:1]};
            tx_d  = sh_q[1];
          end
        end else begin
          cnt_d = cnt_q + ONE;
        end
      end
      S_STOP: begin
        if (bit_done) begin
          cnt_d   = '0;
          state_d = S_IDLE;
        end else begin
          cnt_d = cnt_q + ONE;
        end
      end
      default: state_d = S_IDLE;
    endcase
  end

  assign tx      = tx_q;
  assign tx_busy = (state_q != S_IDLE);

endmodule
