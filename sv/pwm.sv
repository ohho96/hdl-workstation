// pwm.sv - pulse-width modulator: dims an LED or sets a motor's speed.
//
// Interface
//   clk, rst_n   : one clock domain; asynchronous active-low reset
//   duty         : on-time in cycles; 0 = always off, all ones = always on
//   pwm_out      : high for duty cycles out of every 2**WIDTH - 1
//   period_start : high during the first cycle of each period
// duty is sampled only at the end of a period, so changing it never makes a runt pulse.
//
// Hardware inferred: a period counter, a duty register, a comparator and 2 output flops.
`timescale 1ns/1ps
module pwm #(
  parameter int WIDTH = 8
) (
  input  logic             clk,
  input  logic             rst_n,
  input  logic [WIDTH-1:0] duty,
  output logic             pwm_out,
  output logic             period_start
);

  localparam logic [WIDTH-1:0] ONE  = WIDTH'(1);
  localparam logic [WIDTH-1:0] LAST = {{(WIDTH-1){1'b1}}, 1'b0};  // 2**WIDTH - 2

  logic [WIDTH-1:0] cnt_q, cnt_d;
  logic [WIDTH-1:0] duty_q, duty_d;
  logic             pwm_q, start_q;

  always_comb begin
    cnt_d  = cnt_q + ONE;
    duty_d = duty_q;
    if (cnt_q == LAST) begin
      cnt_d  = '0;
      duty_d = duty;
    end
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cnt_q   <= '0;
      duty_q  <= '0;
      pwm_q   <= 1'b0;
      start_q <= 1'b0;
    end else begin
      cnt_q   <= cnt_d;
      duty_q  <= duty_d;
      pwm_q   <= (cnt_q < duty_q);
      start_q <= (cnt_q == '0);
    end
  end

  assign pwm_out      = pwm_q;
  assign period_start = start_q;

endmodule
