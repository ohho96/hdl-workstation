// shift_reg.sv - shift register with parallel load: parallel-to-serial and back.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset
//   load       : copy d into the register (wins over en)
//   en         : shift right by one; ser_in enters at the top bit
//   ser_out    : bit 0, the next bit to leave (LSB first)
//   q          : the whole register
//
// Hardware inferred: WIDTH flops, each with a small mux choosing load, shift or hold.
`timescale 1ns/1ps
module shift_reg #(
  parameter int WIDTH = 8
) (
  input  logic             clk,
  input  logic             rst_n,
  input  logic             load,
  input  logic             en,
  input  logic [WIDTH-1:0] d,
  input  logic             ser_in,
  output logic [WIDTH-1:0] q,
  output logic             ser_out
);

  logic [WIDTH-1:0] sh_q, sh_d;

  always_comb begin
    sh_d = sh_q;
    if (load)    sh_d = d;
    else if (en) sh_d = {ser_in, sh_q[WIDTH-1:1]};
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) sh_q <= '0;
    else        sh_q <= sh_d;
  end

  assign q       = sh_q;
  assign ser_out = sh_q[0];

endmodule
