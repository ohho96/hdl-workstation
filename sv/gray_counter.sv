// gray_counter.sv - counter whose Gray-code output changes exactly one bit per step.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset
//   en         : count this cycle
//   bin        : ordinary binary count
//   gray       : the same count in Gray code, straight from flops (no glitches)
//
// Why Gray code: when a counter is read from another clock domain, a binary step such as
// 0111 -> 1000 changes four bits and may be caught half-way, giving a wild value. With one
// changing bit the reader sees the old or the new count, never garbage. Asynchronous
// FIFOs pass their pointers between clocks this way.
// Conversion: gray = bin ^ (bin >> 1).
`timescale 1ns/1ps
module gray_counter #(
  parameter int WIDTH = 4
) (
  input  logic             clk,
  input  logic             rst_n,
  input  logic             en,
  output logic [WIDTH-1:0] bin,
  output logic [WIDTH-1:0] gray
);

  localparam logic [WIDTH-1:0] ONE = WIDTH'(1);

  logic [WIDTH-1:0] bin_q, bin_d;
  logic [WIDTH-1:0] gray_q, gray_d;

  always_comb begin
    bin_d = bin_q;
    if (en) bin_d = bin_q + ONE;
    gray_d = bin_d ^ (bin_d >> 1);
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      bin_q  <= '0;
      gray_q <= '0;
    end else begin
      bin_q  <= bin_d;
      gray_q <= gray_d;
    end
  end

  assign bin  = bin_q;
  assign gray = gray_q;

`ifdef FORMAL
  // Rules for formal verification: hdl formal MOD=gray_counter (README, "Formal verification").
  // Simulators and synthesis never see this block.
  // FORMAL_PARAMS: WIDTH=3
  // FORMAL_DEPTH: 12
  logic f_past_valid = 1'b0;          // 0 in the first cycle, so $past() is only used once it has a value
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);            // start in reset; after that, reset may come at any time

  always @(posedge clk) begin
    if (rst_n) begin
      // gray is always the Gray code of bin.
      a_is_gray: assert (gray == (bin ^ (bin >> 1)));
    end
    if (f_past_valid && rst_n && $past(rst_n)) begin
      // The point of Gray code: at most one bit changes per clock, exactly one when counting.
      // (gray ^ $past(gray) has a 1 for each bit that changed; x & (x - 1) clears the lowest 1.)
      a_one_bit: assert (((gray ^ $past(gray)) & ((gray ^ $past(gray)) - ONE)) == '0);
      a_moves:   assert (!$past(en) || gray != $past(gray));
    end
    // Goal: count all the way round, from all-ones back to zero.
    c_round: cover (f_past_valid && rst_n && $past(rst_n) && $past(bin) == '1 && bin == '0);
  end
`endif

endmodule
