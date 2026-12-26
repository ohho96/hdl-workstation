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

`ifdef FORMAL
  // Rules for formal verification: hdl formal MOD=rr_arbiter (README, "Formal verification").
  // Simulators and synthesis never see this block.
  // FORMAL_PARAMS: N=4
  // FORMAL_DEPTH: 12
  logic f_past_valid = 1'b0;          // 0 in the first cycle, so $past() is only used once it has a value
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);            // start in reset; after that, reset may come at any time

  // Fairness is checked for one requester, chosen by the solver: any one of them.
  (* anyconst *) logic [$clog2(N)-1:0] f_who;
  logic [3:0] f_wait;                 // cycles f_who has been asking without a grant
  always @(posedge clk) begin
    if (!rst_n || !req[f_who] || gnt[f_who]) f_wait <= '0;
    else                                     f_wait <= f_wait + 4'd1;
  end

  always @(posedge clk) begin
    if (rst_n) begin
      // At most one grant at a time (no two bits set).
      a_one_grant: assert ((gnt & (gnt - ONE)) == '0);
      // Only someone who is asking gets a grant, and if anyone asks, someone gets it.
      a_only_requesters: assert ((gnt & ~req) == '0);
      a_no_idle: assert (req == '0 || gnt != '0);
      // Fair: a requester that keeps asking waits fewer than N cycles.
      a_fair: assert (f_wait < 4'(N));
      // Helper rule for the proof: the mask is always ones from some position up to the top.
      a_mask_shape: assert (((mask_q << 1) & ~mask_q) == '0);
    end
    // Goal: all four ask at once, and the last one in line is served on the fourth cycle.
    c_all_served: cover (rst_n && f_wait == 4'(N - 1) && gnt[f_who]);
  end
`endif

endmodule
