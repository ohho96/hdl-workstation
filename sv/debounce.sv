// debounce.sv - turns a bouncing push button into one clean change.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset
//   noisy      : raw button or switch (asynchronous; synchronized inside)
//   clean      : follows noisy once it has been stable for STABLE_CYCLES cycles
// STABLE_CYCLES must be at least 2. Contacts bounce for about 5-10 ms: at 50 MHz use
// 500_000. The default is small so that simulation stays short.
//
// How it works: while the input disagrees with the output, a counter runs. If they agree
// again (a bounce) it restarts. If it reaches the end, the output accepts the new level.
// CDC: noisy goes through a 2-flop synchronizer first.
`timescale 1ns/1ps
module debounce #(
  parameter int STABLE_CYCLES = 16
) (
  input  logic clk,
  input  logic rst_n,
  input  logic noisy,
  output logic clean
);

  localparam int            CW   = $clog2(STABLE_CYCLES);
  localparam logic [CW-1:0] LAST = CW'(STABLE_CYCLES - 1);
  localparam logic [CW-1:0] ONE  = CW'(1);

  logic [1:0]    sync_q;
  logic [CW-1:0] cnt_q, cnt_d;
  logic          clean_q, clean_d;
  logic          differs;

  assign differs = (sync_q[1] != clean_q);

  always_comb begin
    cnt_d   = '0;
    clean_d = clean_q;
    if (differs) begin
      if (cnt_q == LAST) clean_d = sync_q[1];
      else               cnt_d   = cnt_q + ONE;
    end
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sync_q  <= '0;
      cnt_q   <= '0;
      clean_q <= 1'b0;
    end else begin
      sync_q  <= {sync_q[0], noisy};
      cnt_q   <= cnt_d;
      clean_q <= clean_d;
    end
  end

  assign clean = clean_q;

endmodule
