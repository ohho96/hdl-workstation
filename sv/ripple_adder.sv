// ripple_adder.sv - adds two numbers the way you do on paper, one column at a time.
//
// Interface (combinational: no clock, no reset)
//   a, b : numbers to add      cin  : carry in
//   sum  : low WIDTH bits      cout : carry out of the top bit
//
// Hardware inferred: WIDTH full adders in a chain (2 XORs plus the carry gates each).
// The carry "ripples" from bit 0 to the top, so a wider adder is a slower adder.
// In real designs just write a + b: tools then pick a faster structure. This version shows
// what is inside. A for loop in RTL is not repeated in time; it makes WIDTH copies.
`timescale 1ns/1ps
module ripple_adder #(
  parameter int WIDTH = 8
) (
  input  logic [WIDTH-1:0] a,
  input  logic [WIDTH-1:0] b,
  input  logic             cin,
  output logic [WIDTH-1:0] sum,
  output logic             cout
);

  logic carry;

  always_comb begin
    carry = cin;
    sum   = '0;
    for (int i = 0; i < WIDTH; i++) begin
      sum[i] = a[i] ^ b[i] ^ carry;
      carry  = (a[i] & b[i]) | (carry & (a[i] ^ b[i]));
    end
    cout = carry;
  end

endmodule
