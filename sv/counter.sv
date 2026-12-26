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

`ifdef FORMAL
  // Rules for formal verification: hdl formal MOD=counter (README, "Formal verification").
  // Simulators and synthesis never see this block.
  // FORMAL_PARAMS: WIDTH=3
  // FORMAL_DEPTH: 12
  logic f_past_valid = 1'b0;          // 0 in the first cycle, so $past() is only used once it has a value
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);            // start in reset; after that, reset may come at any time

  always @(posedge clk) begin
    if (f_past_valid && rst_n && $past(rst_n)) begin
      // With en low, the count holds; with en high, it goes up by exactly one.
      a_hold: assert ($past(en) || count == $past(count));
      a_step: assert (!$past(en) || count == $past(count) + ONE);
      // wrap pulses exactly in the cycle after the count rolled over from all-ones.
      a_wrap: assert (wrap == ($past(en) && $past(count) == '1));
    end
    // Goal: show inputs that make the counter wrap.
    c_wrap: cover (rst_n && wrap);
  end
`endif

endmodule
