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

`ifdef FORMAL
  // Rules for formal verification: hdl formal MOD=uart_tx (README, "Formal verification").
  // Simulators and synthesis never see this block.
  // FORMAL_PARAMS: CLKS_PER_BIT=2
  // FORMAL_DEPTH: 26
  logic f_past_valid = 1'b0;          // 0 in the first cycle, so $past() is only used once it has a value
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);            // start in reset; after that, reset may come at any time

  localparam int FRAME = 10 * CLKS_PER_BIT;   // start bit + 8 data bits + stop bit
  logic [7:0] f_cycles;               // clock cycles since tx_busy went high
  always @(posedge clk) begin
    if (!rst_n || !tx_busy) f_cycles <= '0;
    else                    f_cycles <= f_cycles + 8'd1;
  end

  always @(posedge clk) begin
    if (rst_n) begin
      // The line is high (idle) whenever nothing is being sent.
      a_idle_high: assert (tx_busy || tx);
      // The start bit is low and the stop bit is high.
      a_start_low: assert (state_q != S_START || !tx);
      a_stop_high: assert (state_q != S_STOP || tx);
      // A frame never lasts longer than 10 bits.
      a_not_too_long: assert (!tx_busy || f_cycles < 8'(FRAME));
      // Helper rules for the proof: the bit timer stays in range, and the time since the start
      // follows from the state, the bit number and the timer.
      a_timer_range: assert (cnt_q <= LAST);
      a_timing: assert (state_q == S_IDLE
                        || (state_q == S_START && f_cycles == 8'(cnt_q))
                        || (state_q == S_DATA  && f_cycles == 8'(CLKS_PER_BIT * (32'(bit_q) + 1) + 32'(cnt_q)))
                        || (state_q == S_STOP  && f_cycles == 8'(9 * CLKS_PER_BIT + 32'(cnt_q))));
    end
    if (f_past_valid && rst_n && $past(rst_n)) begin
      // When a frame ends, it lasted exactly 10 bits.
      a_frame_length: assert (!($past(tx_busy) && !tx_busy) || $past(f_cycles) == 8'(FRAME - 1));
    end
    // Goal: send one whole byte.
    c_byte_sent: cover (f_past_valid && rst_n && $past(rst_n) && $past(tx_busy) && !tx_busy);
  end
`endif

endmodule
