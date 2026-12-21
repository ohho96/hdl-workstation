// rr_arbiter.sv - round-robin arbiter: shares one resource fairly between N users.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset
//   req        : bit i = user i wants the resource this cycle
//   gnt        : one-hot, same cycle: the user who gets it (0 when nobody asks)
// After user i wins, users i+1, i+2, ... go first, so nobody waits more than N-1 cycles.
//
// Hardware inferred: N flops (mask_q), a mux and a "lowest set bit" selector.
//   mask_q  : 1 for every user after the last winner
//   pick    : requests under the mask, or all requests when none are left (wrap around)
//   x & -x  : keeps only the lowest set bit of x
`timescale 1ns/1ps
module rr_arbiter #(
  parameter int N = 4
) (
  input  logic         clk,
  input  logic         rst_n,
  input  logic [N-1:0] req,
  output logic [N-1:0] gnt
);

  localparam logic [N-1:0] ONE = N'(1);

  logic [N-1:0] mask_q, mask_d;
  logic [N-1:0] masked, pick, winner;

  always_comb begin
    masked = req & mask_q;
    pick   = req;
    if (masked != '0) pick = masked;
    winner = pick & (~pick + ONE);
    mask_d = mask_q;
    if (req != '0) mask_d = ~(winner | (winner - ONE));  // everyone above the winner
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) mask_q <= '1;
    else        mask_q <= mask_d;
  end

  assign gnt = winner;

endmodule
