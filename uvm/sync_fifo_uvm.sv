// sync_fifo_uvm.sv - UVM testbench for sv/sync_fifo.sv. Read alu_uvm.sv first: the basics are
// explained there. New here:
//
//   - two agents, because a FIFO has two independent sides (write and read)
//   - a virtual sequence, which conducts both sides: fill, drain, random mix, reset
//   - a scoreboard with memory: a queue that behaves like a perfect FIFO
//
//   test ─ env ─┬─ wr_agent (sequencer + driver) ──► wr_en, wr_data
//               ├─ rd_agent (sequencer + driver) ──► rd_en
//               ├─ monitor     one snapshot of all pins per clock cycle
//               ├─ scoreboard  queue model: data, order, count, full, empty
//               ├─ coverage
//               └─ vsequencer  handles to both sequencers, for the virtual sequence
//
// Run: hdl uvm MODS=sync_fifo
`timescale 1ns/1ps
`include "uvm_macros.svh"
import uvm_pkg::*;

localparam int WIDTH = 8;
localparam int DEPTH = 8;

interface fifo_if (input logic clk);
  logic                   rst_n   = 1'b0;
  logic                   wr_en   = 1'b0;
  logic                   rd_en   = 1'b0;
  logic [WIDTH-1:0]       wr_data = '0;
  logic [WIDTH-1:0]       rd_data;
  logic                   full, empty;
  logic [$clog2(DEPTH):0] count;

  task automatic pulse_reset();
    @(posedge clk);
    rst_n <= 1'b0;
    repeat (2) @(posedge clk);
    rst_n <= 1'b1;
  endtask
endinterface

// ---------------------------------------------------------------- transactions
// What a driver needs: wait 'gap' cycles, then request one write (or read).
class fifo_op extends uvm_sequence_item;
  rand bit [WIDTH-1:0] data;  // ignored by the read side
  rand int unsigned    gap;
  int unsigned         max_gap = 0;
  constraint c_gap {gap <= max_gap;}
  `uvm_object_utils(fifo_op)

  function new(string name = "fifo_op");
    super.new(name);
  endfunction
endclass

// What the monitor sees: every pin, once per clock cycle.
class fifo_cycle extends uvm_sequence_item;
  bit                   in_reset, wr_en, rd_en, full, empty;
  bit [WIDTH-1:0]       wr_data, rd_data;
  bit [$clog2(DEPTH):0] count;
  `uvm_object_utils(fifo_cycle)

  function new(string name = "fifo_cycle");
    super.new(name);
  endfunction

  virtual function string convert2string();
    return $sformatf("wr_en=%0b wr_data=%02h rd_en=%0b rd_data=%02h count=%0d full=%0b empty=%0b",
                     wr_en, wr_data, rd_en, rd_data, count, full, empty);
  endfunction
endclass

// ---------------------------------------------------------------- drivers and agents
typedef uvm_sequencer #(fifo_op) fifo_sequencer;

// The part both drivers share; each side only says how to set its own pins.
virtual class fifo_driver extends uvm_driver #(fifo_op);
  virtual fifo_if vif;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    if (!uvm_config_db#(virtual fifo_if)::get(this, "", "vif", vif)) `uvm_fatal("NOVIF", "no interface was set")
  endfunction

  pure virtual task set_pins(bit request, bit [WIDTH-1:0] data);

  virtual task run_phase(uvm_phase phase);
    @(posedge vif.clk);
    forever begin
      seq_item_port.get_next_item(req);
      repeat (req.gap) @(posedge vif.clk);
      set_pins(1'b1, req.data);
      @(posedge vif.clk);
      set_pins(1'b0, req.data);  // overwritten at once if the next item has gap 0
      seq_item_port.item_done();
    end
  endtask
endclass

class fifo_wr_driver extends fifo_driver;
  `uvm_component_utils(fifo_wr_driver)
  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction
  virtual task set_pins(bit request, bit [WIDTH-1:0] data);
    vif.wr_en   <= request;
    vif.wr_data <= data;
  endtask
endclass

class fifo_rd_driver extends fifo_driver;
  `uvm_component_utils(fifo_rd_driver)
  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction
  virtual task set_pins(bit request, bit [WIDTH-1:0] data);
    vif.rd_en <= request;
  endtask
endclass

// One agent class for both sides: the parameter picks the driver.
class fifo_agent #(type DRIVER = fifo_wr_driver) extends uvm_agent;
  `uvm_component_param_utils(fifo_agent #(DRIVER))
  fifo_sequencer sequencer;
  DRIVER         driver;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    sequencer = fifo_sequencer::type_id::create("sequencer", this);
    driver    = DRIVER::type_id::create("driver", this);
  endfunction

  virtual function void connect_phase(uvm_phase phase);
    driver.seq_item_port.connect(sequencer.seq_item_export);
  endfunction
endclass

// ---------------------------------------------------------------- monitor
class fifo_monitor extends uvm_monitor;
  `uvm_component_utils(fifo_monitor)
  virtual fifo_if vif;
  uvm_analysis_port #(fifo_cycle) ap;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    ap = new("ap", this);
    if (!uvm_config_db#(virtual fifo_if)::get(this, "", "vif", vif)) `uvm_fatal("NOVIF", "no interface was set")
  endfunction

  // Everything changes just after a rising edge, so the falling edge shows the settled values
  // that the next rising edge will act on.
  virtual task run_phase(uvm_phase phase);
    forever begin
      fifo_cycle c;
      @(negedge vif.clk);
      c = fifo_cycle::type_id::create("c");
      c.in_reset = !vif.rst_n;
      c.wr_en    = vif.wr_en;
      c.wr_data  = vif.wr_data;
      c.rd_en    = vif.rd_en;
      c.rd_data  = vif.rd_data;
      c.count    = vif.count;
      c.full     = vif.full;
      c.empty    = vif.empty;
      ap.write(c);
    end
  endtask
endclass

// ---------------------------------------------------------------- scoreboard
class fifo_scoreboard extends uvm_scoreboard;
  `uvm_component_utils(fifo_scoreboard)
  uvm_analysis_imp #(fifo_cycle, fifo_scoreboard) imp;
  bit [WIDTH-1:0] model[$];  // the perfect FIFO
  int unsigned    writes, reads;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    imp = new("imp", this);
  endfunction

  virtual function void write(fifo_cycle c);
    bit is_full, is_empty;
    if (c.in_reset) model.delete();
    is_full  = (model.size() == DEPTH);
    is_empty = (model.size() == 0);
    if (int'(c.count) != model.size() || c.full != is_full || c.empty != is_empty)
      `uvm_error("STATUS", $sformatf("%s, expected count=%0d", c.convert2string(), model.size()))
    if (!is_empty && c.rd_data !== model[0])
      `uvm_error("DATA", $sformatf("%s, expected rd_data=%02h", c.convert2string(), model[0]))
    if (c.in_reset) return;
    // What the coming clock edge will do. The decisions use the model, not the DUT's flags.
    if (c.rd_en && !is_empty) begin
      void'(model.pop_front());
      reads++;
    end
    if (c.wr_en && !is_full) begin
      model.push_back(c.wr_data);
      writes++;
    end
  endfunction

  virtual function void check_phase(uvm_phase phase);
    if (reads == 0) `uvm_error("EMPTY", "no data was read: nothing was really checked")
  endfunction

  virtual function void report_phase(uvm_phase phase);
    `uvm_info("SCORE", $sformatf("%0d words written, %0d read and checked", writes, reads), UVM_NONE)
  endfunction
endclass

// ---------------------------------------------------------------- coverage
class fifo_coverage extends uvm_subscriber #(fifo_cycle);
  `uvm_component_utils(fifo_coverage)
  fifo_cycle c;

  covergroup cg;
    cp_level: coverpoint c.count {bins empty = {0}; bins low = {[1:DEPTH/2]};
                                  bins high = {[DEPTH/2+1:DEPTH-1]}; bins full = {DEPTH};}
    cp_wr:    coverpoint c.wr_en;
    cp_rd:    coverpoint c.rd_en;
    // Includes the nasty ones: write while full, read while empty, both at once
    all:      cross cp_level, cp_wr, cp_rd;
  endgroup

  function new(string name, uvm_component parent);
    super.new(name, parent);
    cg = new();
  endfunction

  virtual function void write(fifo_cycle t);
    c = t;
    if (!c.in_reset) cg.sample();
  endfunction

  virtual function void report_phase(uvm_phase phase);
    `uvm_info("COVER", $sformatf("functional coverage %0.1f%%", cg.get_inst_coverage()), UVM_NONE)
  endfunction
endclass

// ---------------------------------------------------------------- environment
class fifo_vsequencer extends uvm_sequencer;
  `uvm_component_utils(fifo_vsequencer)
  virtual fifo_if vif;
  fifo_sequencer  wr, rd;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction
endclass

class fifo_env extends uvm_env;
  `uvm_component_utils(fifo_env)
  fifo_agent #(fifo_wr_driver) wr_agent;
  fifo_agent #(fifo_rd_driver) rd_agent;
  fifo_monitor                 monitor;
  fifo_scoreboard              scoreboard;
  fifo_coverage                coverage;
  fifo_vsequencer              vsequencer;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    wr_agent   = fifo_agent#(fifo_wr_driver)::type_id::create("wr_agent", this);
    rd_agent   = fifo_agent#(fifo_rd_driver)::type_id::create("rd_agent", this);
    monitor    = fifo_monitor::type_id::create("monitor", this);
    scoreboard = fifo_scoreboard::type_id::create("scoreboard", this);
    coverage   = fifo_coverage::type_id::create("coverage", this);
    vsequencer = fifo_vsequencer::type_id::create("vsequencer", this);
  endfunction

  virtual function void connect_phase(uvm_phase phase);
    monitor.ap.connect(scoreboard.imp);
    monitor.ap.connect(coverage.analysis_export);
    vsequencer.wr  = wr_agent.sequencer;
    vsequencer.rd  = rd_agent.sequencer;
    vsequencer.vif = monitor.vif;
  endfunction
endclass

// ---------------------------------------------------------------- sequences
// 'count' requests on one side, each after a random pause of 0..max_gap cycles.
class fifo_burst_seq extends uvm_sequence #(fifo_op);
  `uvm_object_utils(fifo_burst_seq)
  int unsigned count = 1, max_gap = 0;

  function new(string name = "fifo_burst_seq");
    super.new(name);
  endfunction

  virtual task body();
    repeat (count) begin
      fifo_op op = fifo_op::type_id::create("op");
      start_item(op);
      op.max_gap = max_gap;
      if (!op.randomize()) `uvm_fatal("RAND", "randomize() failed")
      finish_item(op);
    end
  endtask
endclass

// The conductor: has no pins of its own, starts sequences on both real sequencers.
class fifo_full_vseq extends uvm_sequence;
  `uvm_object_utils(fifo_full_vseq)
  `uvm_declare_p_sequencer(fifo_vsequencer)

  function new(string name = "fifo_full_vseq");
    super.new(name);
  endfunction

  task burst(uvm_sequencer_base side, int unsigned count, int unsigned max_gap);
    fifo_burst_seq seq = fifo_burst_seq::type_id::create("seq");
    seq.count   = count;
    seq.max_gap = max_gap;
    seq.start(side, this);
  endtask

  task both(int unsigned count, int unsigned wr_gap, int unsigned rd_gap);
    fork
      burst(p_sequencer.wr, count, wr_gap);
      burst(p_sequencer.rd, count, rd_gap);
    join
  endtask

  virtual task body();
    p_sequencer.vif.pulse_reset();
    `uvm_info("VSEQ", "fill past full, then drain past empty", UVM_LOW)
    burst(p_sequencer.wr, DEPTH + 3, 0);
    burst(p_sequencer.rd, DEPTH + 3, 0);
    `uvm_info("VSEQ", "both sides at full speed, then fast writer, then fast reader", UVM_LOW)
    both(50, 0, 0);
    both(200, 0, 3);
    both(200, 3, 0);
    `uvm_info("VSEQ", "reset while data is inside, then carry on", UVM_LOW)
    burst(p_sequencer.wr, DEPTH / 2, 0);
    p_sequencer.vif.pulse_reset();
    both(100, 2, 2);
  endtask
endclass

// ---------------------------------------------------------------- test
class fifo_full_test extends uvm_test;
  `uvm_component_utils(fifo_full_test)
  fifo_env env;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    env = fifo_env::type_id::create("env", this);
  endfunction

  virtual task run_phase(uvm_phase phase);
    fifo_full_vseq vseq = fifo_full_vseq::type_id::create("vseq");
    phase.raise_objection(this);
    phase.get_objection().set_drain_time(this, 20ns);
    vseq.start(env.vsequencer);
    phase.drop_objection(this);
  endtask
endclass

// ---------------------------------------------------------------- top level
module top;
  logic clk = 1'b0;
  always #5 clk = ~clk;

  fifo_if bus (.clk(clk));
  sync_fifo #(.WIDTH(WIDTH), .DEPTH(DEPTH)) dut (
    .clk(clk), .rst_n(bus.rst_n),
    .wr_en(bus.wr_en), .wr_data(bus.wr_data), .full(bus.full),
    .rd_en(bus.rd_en), .rd_data(bus.rd_data), .empty(bus.empty), .count(bus.count)
  );

  initial begin
    if ($test$plusargs("waves")) begin
      $dumpfile("waves.vcd");
      $dumpvars(0, top);
    end
    uvm_config_db#(virtual fifo_if)::set(null, "*", "vif", bus);
    run_test();
  end
endmodule
