// alu.sv - purely combinational ALU (no clock, no reset).
//
// op  | name | y                      | carry
// ----+------+------------------------+-------------------------
// 000 | ADD  | a + b                  | carry out
// 001 | SUB  | a - b                  | borrow (1 when a < b unsigned)
// 010 | AND  | a & b                  | 0
// 011 | OR   | a | b                  | 0
// 100 | XOR  | a ^ b                  | 0
// 101 | SLT  | 1 if a < b (signed)    | 0
// 110 | SHL  | a << 1                 | bit shifted out (a[MSB])
// 111 | SHR  | a >> 1 (logical)       | bit shifted out (a[0])
// zero = (y == 0) for every op.
//
// Hardware inferred: one WIDTH+1 adder/subtractor, bitwise gates, a signed comparator,
// wiring for the shifts, and an 8:1 mux on y selected by op.
`timescale 1ns/1ps
module alu #(
  parameter int WIDTH = 8
) (
  input  logic [WIDTH-1:0] a,
  input  logic [WIDTH-1:0] b,
  input  logic [2:0]       op,
  output logic [WIDTH-1:0] y,
  output logic             zero,
  output logic             carry
);

  localparam logic [2:0] OP_ADD = 3'd0;
  localparam logic [2:0] OP_SUB = 3'd1;
  localparam logic [2:0] OP_AND = 3'd2;
  localparam logic [2:0] OP_OR  = 3'd3;
  localparam logic [2:0] OP_XOR = 3'd4;
  localparam logic [2:0] OP_SLT = 3'd5;
  localparam logic [2:0] OP_SHL = 3'd6;
  localparam logic [2:0] OP_SHR = 3'd7;

  logic [WIDTH:0] wide;  // one extra bit captures carry/borrow

  always_comb begin
    wide  = '0;
    y     = '0;
    carry = 1'b0;
    case (op)
      OP_ADD: begin
        wide  = {1'b0, a} + {1'b0, b};
        y     = wide[WIDTH-1:0];
        carry = wide[WIDTH];
      end
      OP_SUB: begin
        wide  = {1'b0, a} - {1'b0, b};
        y     = wide[WIDTH-1:0];
        carry = wide[WIDTH];
      end
      OP_AND: y = a & b;
      OP_OR:  y = a | b;
      OP_XOR: y = a ^ b;
      OP_SLT: y = {{(WIDTH-1){1'b0}}, $signed(a) < $signed(b)};
      OP_SHL: begin
        y     = {a[WIDTH-2:0], 1'b0};
        carry = a[WIDTH-1];
      end
      OP_SHR: begin
        y     = {1'b0, a[WIDTH-1:1]};
        carry = a[0];
      end
      default: y = '0;
    endcase
  end

  assign zero = (y == '0);

endmodule
