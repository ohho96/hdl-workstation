// edge_detect.sv - synchronizes an asynchronous input and flags its edges.
//
// Interface
//   async_in : signal from another clock domain or a pin (e.g. a button, after debounce)
//   sync_out : async_in after a 2-flop synchronizer (2-3 cycles of latency)
//   rise     : one-cycle pulse when sync_out goes 0 -> 1
//   fall     : one-cycle pulse when sync_out goes 1 -> 0
// CDC: async_in is a single bit, so a 2-flop synchronizer is enough. Only the first flop
// may go metastable; nothing reads it except the second flop. Never synchronize a
// multi-bit bus this way.
//
// Hardware inferred: 3 flops in a chain and two 2-input AND gates.
`timescale 1ns/1ps
module edge_detect (
  input  logic clk,
  input  logic rst_n,
  input  logic async_in,
  output logic sync_out,
  output logic rise,
  output logic fall
);

  // [0] = metastability flop, [1] = synchronized value, [2] = previous synchronized value
  logic [2:0] sync_q;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sync_q <= '0;
    end else begin
      sync_q <= {sync_q[1:0], async_in};
    end
  end

  assign sync_out = sync_q[1];
  assign rise     =  sync_q[1] & ~sync_q[2];
  assign fall     = ~sync_q[1] &  sync_q[2];

endmodule
