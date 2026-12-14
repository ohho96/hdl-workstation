// counter.sv - parameterized up-counter with enable and registered wrap pulse.
//
// Interface
//   clk    : single clock domain, rising edge
//   rst_n  : asynchronous, active-low reset (the one reset convention for this repo)
//   en     : count enable; count advances by 1 on each clk edge where en=1
//   count  : current count, WIDTH bits, wraps from all-ones to zero
//   wrap   : one-cycle pulse, registered, high in the cycle after count rolled over
//
// Hardware inferred: WIDTH+1 flops, a WIDTH-bit incrementer, an all-ones comparator,
// and a 2:1 mux on the flop D inputs (hold vs increment). No CDC.
`timescale 1ns/1ps
module counter #(
  parameter int WIDTH = 8
) (
  input  logic             clk,
  input  logic             rst_n,
  input  logic             en,
  output logic [WIDTH-1:0] count,
  output logic             wrap
);

  localparam logic [WIDTH-1:0] ONE = WIDTH'(1);

  logic [WIDTH-1:0] count_q;
  logic             wrap_q;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      count_q <= '0;
      wrap_q  <= 1'b0;
    end else begin
      wrap_q <= en && (count_q == '1);
      if (en) begin
        count_q <= count_q + ONE;
      end
    end
  end

  assign count = count_q;
  assign wrap  = wrap_q;

endmodule
