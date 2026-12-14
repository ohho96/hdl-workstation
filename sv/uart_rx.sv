// uart_rx.sv - UART receiver, 8N1, LSB first.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset
//   rx         : serial line (asynchronous; synchronized inside)
//   rx_data    : last received byte, updated with rx_valid
//   rx_valid   : one-cycle pulse when a byte with a good stop bit arrives
//   rx_err     : one-cycle pulse on a framing error (stop bit was 0)
// Bit time = CLKS_PER_BIT clock cycles.
//
// FSM:
//   IDLE  --rx low-->             START (wait half a bit, recheck: still low = real start)
//   START --still low-->          DATA  (sample 8 bits, one per bit time, mid-bit)
//   START --high again-->         IDLE  (glitch rejected)
//   DATA  --8 bits-->             STOP  (sample stop bit mid-bit)
//   STOP  --stop=1-->             IDLE, rx_valid pulse
//   STOP  --stop=0-->             BREAK, rx_err pulse
//   BREAK --rx high-->            IDLE  (a held-low line is not read as new start bits)
// CDC: rx goes through a 2-flop synchronizer reset to 1 (line idle level).
`timescale 1ns/1ps
module uart_rx #(
  parameter int CLKS_PER_BIT = 16
) (
  input  logic       clk,
  input  logic       rst_n,
  input  logic       rx,
  output logic [7:0] rx_data,
  output logic       rx_valid,
  output logic       rx_err
);

  localparam int            CW   = $clog2(CLKS_PER_BIT);
  localparam logic [CW-1:0] LAST = CW'(CLKS_PER_BIT - 1);
  localparam logic [CW-1:0] HALF = CW'(CLKS_PER_BIT / 2 - 1);
  localparam logic [CW-1:0] ONE  = CW'(1);

  typedef enum logic [2:0] {S_IDLE, S_START, S_DATA, S_STOP, S_BREAK} state_t;

  logic [1:0]    sync_q;
  logic          rx_s;
  state_t        state_q, state_d;
  logic [CW-1:0] cnt_q, cnt_d;
  logic [2:0]    bit_q, bit_d;
  logic [7:0]    sh_q, sh_d;
  logic [7:0]    data_q, data_d;
  logic          valid_q, valid_d;
  logic          err_q, err_d;
  logic          bit_done;

  assign rx_s     = sync_q[1];
  assign bit_done = (cnt_q == LAST);

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sync_q  <= 2'b11;
      state_q <= S_IDLE;
      cnt_q   <= '0;
      bit_q   <= '0;
      sh_q    <= '0;
      data_q  <= '0;
      valid_q <= 1'b0;
      err_q   <= 1'b0;
    end else begin
      sync_q  <= {sync_q[0], rx};
      state_q <= state_d;
      cnt_q   <= cnt_d;
      bit_q   <= bit_d;
      sh_q    <= sh_d;
      data_q  <= data_d;
      valid_q <= valid_d;
      err_q   <= err_d;
    end
  end

  always_comb begin
    state_d = state_q;
    cnt_d   = cnt_q;
    bit_d   = bit_q;
    sh_d    = sh_q;
    data_d  = data_q;
    valid_d = 1'b0;
    err_d   = 1'b0;
    case (state_q)
      S_IDLE: begin
        cnt_d = '0;
        bit_d = '0;
        if (!rx_s) state_d = S_START;
      end
      S_START: begin
        if (cnt_q == HALF) begin
          cnt_d = '0;
          if (rx_s) state_d = S_IDLE;  // glitch: line went back high
          else      state_d = S_DATA;
        end else begin
          cnt_d = cnt_q + ONE;
        end
      end
      S_DATA: begin
        if (bit_done) begin
          cnt_d = '0;
          sh_d  = {rx_s, sh_q[7:1]};
          if (bit_q == 3'd7) state_d = S_STOP;
          else               bit_d   = bit_q + 3'd1;
        end else begin
          cnt_d = cnt_q + ONE;
        end
      end
      S_STOP: begin
        if (bit_done) begin
          cnt_d = '0;
          if (rx_s) begin
            data_d  = sh_q;
            valid_d = 1'b1;
            state_d = S_IDLE;
          end else begin
            err_d   = 1'b1;
            state_d = S_BREAK;
          end
        end else begin
          cnt_d = cnt_q + ONE;
        end
      end
      S_BREAK: begin
        if (rx_s) state_d = S_IDLE;
      end
      default: state_d = S_IDLE;
    endcase
  end

  assign rx_data  = data_q;
  assign rx_valid = valid_q;
  assign rx_err   = err_q;

endmodule
