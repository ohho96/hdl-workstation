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

endmodule
