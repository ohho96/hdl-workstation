// sync_fifo.sv - single-clock FIFO, first-word fall-through.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset clears the pointers
//   wr_en      : write wr_data this cycle; ignored while full
//   rd_en      : pop the head this cycle; ignored while empty
//   rd_data    : current head of the FIFO, valid whenever empty = 0 (no read latency)
//   count      : number of stored words, 0..DEPTH
// DEPTH must be a power of two.
//
// Design: DEPTH x WIDTH storage plus two (AW+1)-bit pointers. The extra MSB tells
// full (same index, different wrap bit) from empty (pointers equal).
// Storage is not reset: only the pointers need it.
`timescale 1ns/1ps
module sync_fifo #(
  parameter int WIDTH = 8,
  parameter int DEPTH = 16
) (
  input  logic                   clk,
  input  logic                   rst_n,
  input  logic                   wr_en,
  input  logic [WIDTH-1:0]       wr_data,
  output logic                   full,
  input  logic                   rd_en,
  output logic [WIDTH-1:0]       rd_data,
  output logic                   empty,
  output logic [$clog2(DEPTH):0] count
);

  localparam int AW = $clog2(DEPTH);
  localparam logic [AW:0] PTR_ONE = (AW + 1)'(1);

  logic [WIDTH-1:0] mem [DEPTH];
  logic [AW:0]      wr_ptr_q;
  logic [AW:0]      rd_ptr_q;
  logic             wr_ok;
  logic             rd_ok;

  assign full    = (wr_ptr_q[AW] != rd_ptr_q[AW]) && (wr_ptr_q[AW-1:0] == rd_ptr_q[AW-1:0]);
  assign empty   = (wr_ptr_q == rd_ptr_q);
  assign count   = wr_ptr_q - rd_ptr_q;
  assign wr_ok   = wr_en && !full;
  assign rd_ok   = rd_en && !empty;
  assign rd_data = mem[rd_ptr_q[AW-1:0]];

  always_ff @(posedge clk) begin
    if (wr_ok) begin
      mem[wr_ptr_q[AW-1:0]] <= wr_data;
    end
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      wr_ptr_q <= '0;
      rd_ptr_q <= '0;
    end else begin
      if (wr_ok) wr_ptr_q <= wr_ptr_q + PTR_ONE;
      if (rd_ok) rd_ptr_q <= rd_ptr_q + PTR_ONE;
    end
  end

  // Assertions are simulation-only: skipped by synthesis (Yosys defines SYNTHESIS) and by
  // Icarus (no concurrent SVA support). Verilator lints them.
`ifndef SYNTHESIS
`ifndef __ICARUS__
  // SYNCASYNCNET waived: rst_n appears in 'disable iff', which is simulation-only, not logic.
  /* verilator lint_off SYNCASYNCNET */
  a_no_overflow: assert property (@(posedge clk) disable iff (!rst_n)
                                  count <= (AW + 1)'(DEPTH));
  a_flags_exclusive: assert property (@(posedge clk) disable iff (!rst_n) !(full && empty));
  /* verilator lint_on SYNCASYNCNET */
`endif
`endif

endmodule
