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
`ifndef FORMAL   // formal verification uses the rules at the end, in a style Yosys reads
  // SYNCASYNCNET waived: rst_n appears in 'disable iff', which is simulation-only, not logic.
  /* verilator lint_off SYNCASYNCNET */
  a_no_overflow: assert property (@(posedge clk) disable iff (!rst_n)
                                  count <= (AW + 1)'(DEPTH));
  a_flags_exclusive: assert property (@(posedge clk) disable iff (!rst_n) !(full && empty));
  /* verilator lint_on SYNCASYNCNET */
`endif
`endif
`endif

`ifdef FORMAL
  // Rules for formal verification: hdl formal MOD=sync_fifo (README, "Formal verification").
  // Simulators and synthesis never see this block.
  // FORMAL_PARAMS: DEPTH=4 WIDTH=2
  // FORMAL_DEPTH: 14
  logic f_past_valid = 1'b0;          // 0 in the first cycle, so $past() is only used once it has a value
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);            // start in reset; after that, reset may come at any time

  // Data check: the solver picks any one slot of the write sequence (f_ptr). When a value is
  // written there, it must come out unchanged when that slot is read.
  (* anyconst *) logic [AW:0] f_ptr;
  logic             f_written;        // f_ptr has been written and not read yet
  logic [WIDTH-1:0] f_value;          // what was written there
  always @(posedge clk) begin
    if (!rst_n) f_written <= 1'b0;
    else begin
      if (wr_ok && wr_ptr_q == f_ptr) begin
        f_written <= 1'b1;
        f_value   <= wr_data;
      end
      if (rd_ok && rd_ptr_q == f_ptr) f_written <= 1'b0;
    end
  end

  always @(posedge clk) begin
    if (rst_n) begin
      // count never goes above DEPTH, and full and empty mean what they say.
      a_no_overflow:   assert (count <= (AW + 1)'(DEPTH));
      a_full_means:    assert (full == (count == (AW + 1)'(DEPTH)));
      a_empty_means:   assert (empty == (count == '0));
      a_not_both:      assert (!(full && empty));
      // The value written to f_ptr is read back unchanged.
      a_data_kept:     assert (!(f_written && rd_ptr_q == f_ptr) || rd_data == f_value);
      // Helper rules for the proof: a written slot is between the read and write pointers,
      // and the memory still holds its value.
      a_slot_in_range: assert (!f_written || (f_ptr - rd_ptr_q) < count);
      a_slot_holds:    assert (!f_written || mem[f_ptr[AW-1:0]] == f_value);
    end
    if (f_past_valid && rst_n && $past(rst_n)) begin
      // Writing to a full FIFO, or reading from an empty one, changes nothing.
      a_full_blocks:  assert (!($past(full) && $past(wr_en) && !$past(rd_en)) || count == $past(count));
      a_empty_blocks: assert (!($past(empty) && $past(rd_en) && !$past(wr_en)) || count == $past(count));
    end
    // Goals: fill the FIFO, then empty it again.
    c_full:        cover (rst_n && full);
    c_full_then_empty: cover (f_past_valid && rst_n && empty && f_was_full);
  end
  logic f_was_full = 1'b0;
  always @(posedge clk) if (!rst_n) f_was_full <= 1'b0; else if (full) f_was_full <= 1'b1;
`endif

endmodule
