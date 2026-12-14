// tb_counter.sv - self-checking testbench for counter.sv.
// Runs on Icarus (iverilog -g2012) and Verilator (--binary --timing).
// Reference model runs beside the DUT; outputs are compared on every falling edge.
// Exits nonzero ($fatal) on any mismatch. Waveform: tb_counter.vcd
//   In GTKWave look at: clk, rst_n, en, count, wrap, model, model_wrap.
`timescale 1ns/1ps
module tb_counter;
  localparam int WIDTH = 4;  // small width so wraparound happens often

  logic             clk = 1'b0;
  logic             rst_n = 1'b0;
  logic             en = 1'b0;
  logic [WIDTH-1:0] count;
  logic             wrap;

  logic [WIDTH-1:0] model;
  logic             model_wrap;
  int               errors = 0;

  counter #(.WIDTH(WIDTH)) dut (.*);

  always #5 clk = ~clk;

  // Reference model
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      model      <= '0;
      model_wrap <= 1'b0;
    end else begin
      model_wrap <= en && (model == '1);
      if (en) model <= model + 1'b1;
    end
  end

  // Scoreboard
  always @(negedge clk) begin
    if (rst_n && (count !== model || wrap !== model_wrap)) begin
      errors++;
      $error("t=%0t count=%h expected=%h wrap=%b expected=%b",
             $time, count, model, wrap, model_wrap);
    end
  end

`ifndef __ICARUS__
  // Protocol invariant: with en low, count must hold.
  a_hold: assert property (@(posedge clk) disable iff (!rst_n) !en |=> $stable(count));
`endif

  initial begin
    $dumpfile("tb_counter.vcd");
    $dumpvars(0, tb_counter);

    repeat (2) @(negedge clk);
    rst_n = 1'b1;

    // Random enable, ~75% duty, long enough for several wraps
    repeat (60) begin
      @(negedge clk);
      en = ($urandom_range(0, 3) != 0);
    end

    // Reset in the middle of counting
    @(negedge clk) rst_n = 1'b0;
    @(negedge clk) rst_n = 1'b1;

    // Full-speed run through a wrap
    en = 1'b1;
    repeat (2 ** WIDTH + 4) @(negedge clk);

    if (errors == 0) $display("PASS: tb_counter (SystemVerilog)");
    else             $fatal(1, "FAIL: tb_counter, %0d errors", errors);
    $finish;
  end
endmodule
