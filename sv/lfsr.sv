// lfsr.sv - Fibonacci LFSR, shifts left, feedback = XOR of the tapped bits.
//
// Interface
//   clk, rst_n : asynchronous active-low reset loads RESET_VALUE
//   load       : load seed_in this cycle (has priority over en)
//   en         : advance one step
//   q          : current state
// Default TAPS 8'hB8 = bits 7,5,4,3 = x^8 + x^6 + x^5 + x^4 + 1, a maximal-length
// polynomial: the sequence visits all 255 nonzero states. The all-zero state locks up,
// so never load 0.
//
// Hardware inferred: WIDTH flops and an XOR tree over the tapped bits.
`timescale 1ns/1ps
module lfsr #(
  parameter int               WIDTH       = 8,
  parameter logic [WIDTH-1:0] TAPS        = 8'hB8,
  parameter logic [WIDTH-1:0] RESET_VALUE = WIDTH'(1)
) (
  input  logic             clk,
  input  logic             rst_n,
  input  logic             en,
  input  logic             load,
  input  logic [WIDTH-1:0] seed_in,
  output logic [WIDTH-1:0] q
);

  logic [WIDTH-1:0] q_q;
  logic             fb;

  assign fb = ^(q_q & TAPS);

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      q_q <= RESET_VALUE;
    end else if (load) begin
      q_q <= seed_in;
    end else if (en) begin
      q_q <= {q_q[WIDTH-2:0], fb};
    end
  end

  assign q = q_q;

endmodule
