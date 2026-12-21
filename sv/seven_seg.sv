// seven_seg.sv - shows a hex digit (0-9, A-F) on a seven-segment display.
//
// Interface (combinational: no clock, no reset)
//   hex : digit to show
//   seg : {g,f,e,d,c,b,a}, 1 = segment lit. Invert it for a common-anode display.
//
//      aaa
//     f   b
//      ggg
//     e   c
//      ddd
//
// Hardware inferred: a 16-entry lookup table, one 4-input LUT per segment.
`timescale 1ns/1ps
module seven_seg (
  input  logic [3:0] hex,
  output logic [6:0] seg
);

  always_comb begin
    case (hex)       //   gfedcba
      4'h0:    seg = 7'b0111111;
      4'h1:    seg = 7'b0000110;
      4'h2:    seg = 7'b1011011;
      4'h3:    seg = 7'b1001111;
      4'h4:    seg = 7'b1100110;
      4'h5:    seg = 7'b1101101;
      4'h6:    seg = 7'b1111101;
      4'h7:    seg = 7'b0000111;
      4'h8:    seg = 7'b1111111;
      4'h9:    seg = 7'b1101111;
      4'hA:    seg = 7'b1110111;
      4'hB:    seg = 7'b1111100;  // lowercase b
      4'hC:    seg = 7'b0111001;
      4'hD:    seg = 7'b1011110;  // lowercase d
      4'hE:    seg = 7'b1111001;
      4'hF:    seg = 7'b1110001;
      default: seg = 7'b0000000;
    endcase
  end

endmodule
