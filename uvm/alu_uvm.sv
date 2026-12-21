// alu_uvm.sv - a small, complete UVM testbench for sv/alu.sv. Start here if UVM is new to you.
//
//   test ─ env ─┬─ agent ─┬─ sequencer  hands out transactions made by a sequence
//               │         ├─ driver     turns each transaction into pin wiggles   ──► DUT
//               │         └─ monitor    turns pins back into transactions         ◄── DUT
//               ├─ scoreboard           predicts the right answer and compares
//               └─ coverage             records which situations were really tested
//
// Why so many parts? Each one has a single job, so it can be reused: a different test only swaps
// the sequence or the transaction (see alu_equal_test at the end), never the driver or the checks.
//
// Run: hdl uvm MODS=alu      (every class named *_test below is run)
`timescale 1ns/1ps
`include "uvm_macros.svh"
import uvm_pkg::*;

localparam int WIDTH = 8;
typedef enum logic [2:0] {ADD, SUB, AND, OR, XOR, SLT, SHL, SHR} op_e;

// The bundle of wires between the testbench and the DUT. The ALU has no clock of its own; this
// clock only gives the testbench a rhythm: drive on the rising edge, look on the falling edge.
interface alu_if (input logic clk);
  logic             valid = 1'b0;  // 1 while a transaction is on the pins
  logic [WIDTH-1:0] a, b, y;
  logic [2:0]       op;
  logic             zero, carry;
endinterface

// ---------------------------------------------------------------- transaction
// One ALU operation. "rand" fields are chosen by randomize(), within the constraints.
class alu_item extends uvm_sequence_item;
  rand bit [WIDTH-1:0] a, b;
  rand op_e            op;
  bit [WIDTH-1:0]      y;  // results, filled in by the monitor
  bit                  zero, carry;

  // Bugs hide at the extremes, so pick them far more often than pure chance would.
  constraint c_corners {
    a dist {8'h00 := 2, 8'h01 := 2, 8'h7F := 2, 8'h80 := 2, 8'hFF := 2, [8'h02:8'hFE] :/ 10};
    b dist {8'h00 := 2, 8'h01 := 2, 8'h7F := 2, 8'h80 := 2, 8'hFF := 2, [8'h02:8'hFE] :/ 10};
  }

  `uvm_object_utils(alu_item)  // registers the class with the factory

  function new(string name = "alu_item");
    super.new(name);
  endfunction

  virtual function string convert2string();
    return $sformatf("%s a=%02h b=%02h -> y=%02h zero=%0b carry=%0b", op.name(), a, b, y, zero, carry);
  endfunction
endclass

// ---------------------------------------------------------------- sequence
// A sequence is the stimulus: a list of transactions, made on demand.
class alu_random_seq extends uvm_sequence #(alu_item);
  `uvm_object_utils(alu_random_seq)
  int unsigned count = 500;

  function new(string name = "alu_random_seq");
    super.new(name);
  endfunction

  virtual task body();
    repeat (count) begin
      // type_id::create instead of new(): this lets a test replace the class (factory override)
      alu_item item = alu_item::type_id::create("item");
      start_item(item);  // wait until the driver wants one
      if (!item.randomize()) `uvm_fatal("RAND", "randomize() failed: do the constraints conflict?")
      finish_item(item);  // hand it over and wait until it was driven
    end
  endtask
endclass

// ---------------------------------------------------------------- driver
class alu_driver extends uvm_driver #(alu_item);
  `uvm_component_utils(alu_driver)
  virtual alu_if vif;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    if (!uvm_config_db#(virtual alu_if)::get(this, "", "vif", vif)) `uvm_fatal("NOVIF", "no interface was set")
  endfunction

  virtual task run_phase(uvm_phase phase);
    @(posedge vif.clk);
    forever begin
      seq_item_port.get_next_item(req);
      vif.a     <= req.a;
      vif.b     <= req.b;
      vif.op    <= req.op;
      vif.valid <= 1'b1;
      @(posedge vif.clk);
      vif.valid <= 1'b0;  // overwritten at once if another item is waiting
      seq_item_port.item_done();
    end
  endtask
endclass

// ---------------------------------------------------------------- monitor
// Only watches. It never uses what the driver knows, so a driver bug cannot hide itself.
class alu_monitor extends uvm_monitor;
  `uvm_component_utils(alu_monitor)
  virtual alu_if vif;
  uvm_analysis_port #(alu_item) ap;  // broadcasts to everyone connected

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    ap = new("ap", this);
    if (!uvm_config_db#(virtual alu_if)::get(this, "", "vif", vif)) `uvm_fatal("NOVIF", "no interface was set")
  endfunction

  virtual task run_phase(uvm_phase phase);
    forever begin
      @(negedge vif.clk);
      if (vif.valid) begin
        alu_item item = alu_item::type_id::create("item");
        item.a     = vif.a;
        item.b     = vif.b;
        item.op    = op_e'(vif.op);
        item.y     = vif.y;
        item.zero  = vif.zero;
        item.carry = vif.carry;
        ap.write(item);
      end
    end
  endtask
endclass

// ---------------------------------------------------------------- agent
// Everything that belongs to one interface, packed together for reuse.
class alu_agent extends uvm_agent;
  `uvm_component_utils(alu_agent)
  uvm_sequencer #(alu_item) sequencer;
  alu_driver                driver;
  alu_monitor               monitor;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    sequencer = uvm_sequencer#(alu_item)::type_id::create("sequencer", this);
    driver    = alu_driver::type_id::create("driver", this);
    monitor   = alu_monitor::type_id::create("monitor", this);
  endfunction

  virtual function void connect_phase(uvm_phase phase);
    driver.seq_item_port.connect(sequencer.seq_item_export);
  endfunction
endclass

// ---------------------------------------------------------------- scoreboard
class alu_scoreboard extends uvm_scoreboard;
  `uvm_component_utils(alu_scoreboard)
  uvm_analysis_imp #(alu_item, alu_scoreboard) imp;
  int unsigned checked;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    imp = new("imp", this);
  endfunction

  // Called by the monitor's ap.write(). The model works on plain integers, written from the
  // truth table and not copied from the RTL.
  virtual function void write(alu_item item);
    int unsigned a = item.a, b = item.b, result = 0;
    int          sa = $signed(item.a), sb = $signed(item.b);
    bit          carry = 0;
    bit [WIDTH-1:0] y;
    case (item.op)
      ADD: begin result = a + b;   carry = (a + b > 255); end
      SUB: begin result = a - b;   carry = (a < b);       end
      AND: result = a & b;
      OR:  result = a | b;
      XOR: result = a ^ b;
      SLT: result = (sa < sb) ? 1 : 0;
      SHL: begin result = a * 2;   carry = (a > 127);     end
      SHR: begin result = a / 2;   carry = (a % 2 == 1);  end
    endcase
    y = result[WIDTH-1:0];
    checked++;
    if (item.y !== y || item.carry !== carry || item.zero !== (y == 0))
      `uvm_error("MISMATCH", $sformatf("%s, expected y=%02h zero=%0b carry=%0b",
                                       item.convert2string(), y, y == 0, carry))
  endfunction

  virtual function void check_phase(uvm_phase phase);
    if (checked == 0) `uvm_error("EMPTY", "nothing was checked: is the monitor connected?")
  endfunction

  virtual function void report_phase(uvm_phase phase);
    `uvm_info("SCORE", $sformatf("%0d operations checked", checked), UVM_NONE)
  endfunction
endclass

// ---------------------------------------------------------------- coverage
// A passing test only means something if the interesting cases happened. This counts them.
class alu_coverage extends uvm_subscriber #(alu_item);
  `uvm_component_utils(alu_coverage)
  alu_item item;

  covergroup cg;
    cp_op:    coverpoint item.op;
    cp_a:     coverpoint item.a {bins zero = {0}; bins one = {1}; bins max_pos = {8'h7F};
                                 bins min_neg = {8'h80}; bins ones = {8'hFF}; bins other = default;}
    cp_b:     coverpoint item.b {bins zero = {0}; bins one = {1}; bins max_pos = {8'h7F};
                                 bins min_neg = {8'h80}; bins ones = {8'hFF}; bins other = default;}
    cp_carry: coverpoint item.carry;
    cp_zero:  coverpoint item.zero;
    op_x_zero: cross cp_op, cp_zero;  // every operation, with a zero and a non-zero result
  endgroup

  function new(string name, uvm_component parent);
    super.new(name, parent);
    cg = new();
  endfunction

  virtual function void write(alu_item t);
    item = t;
    cg.sample();
  endfunction

  virtual function void report_phase(uvm_phase phase);
    `uvm_info("COVER", $sformatf("functional coverage %0.1f%%", cg.get_inst_coverage()), UVM_NONE)
  endfunction
endclass

// ---------------------------------------------------------------- environment
class alu_env extends uvm_env;
  `uvm_component_utils(alu_env)
  alu_agent      agent;
  alu_scoreboard scoreboard;
  alu_coverage   coverage;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    agent      = alu_agent::type_id::create("agent", this);
    scoreboard = alu_scoreboard::type_id::create("scoreboard", this);
    coverage   = alu_coverage::type_id::create("coverage", this);
  endfunction

  virtual function void connect_phase(uvm_phase phase);
    agent.monitor.ap.connect(scoreboard.imp);
    agent.monitor.ap.connect(coverage.analysis_export);
  endfunction
endclass

// ---------------------------------------------------------------- tests
class alu_random_test extends uvm_test;
  `uvm_component_utils(alu_random_test)
  alu_env env;

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    env = alu_env::type_id::create("env", this);
  endfunction

  virtual task run_phase(uvm_phase phase);
    alu_random_seq seq = alu_random_seq::type_id::create("seq");
    phase.raise_objection(this);  // "keep simulating, I'm busy"
    phase.get_objection().set_drain_time(this, 20ns);  // lets the monitor see the last item
    seq.start(env.agent.sequencer);
    phase.drop_objection(this);
  endtask
endclass

// Same testbench, different stimulus. a == b makes SUB and XOR give zero, which rarely
// happens by chance.
class alu_equal_item extends alu_item;
  `uvm_object_utils(alu_equal_item)
  constraint c_equal {a == b;}

  function new(string name = "alu_equal_item");
    super.new(name);
  endfunction
endclass

class alu_equal_test extends alu_random_test;
  `uvm_component_utils(alu_equal_test)

  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction

  virtual function void build_phase(uvm_phase phase);
    // Factory override: from now on, creating an alu_item gives an alu_equal_item
    alu_item::type_id::set_type_override(alu_equal_item::get_type());
    super.build_phase(phase);
  endfunction
endclass

// ---------------------------------------------------------------- top level
module top;
  logic clk = 1'b0;
  always #5 clk = ~clk;

  alu_if bus (.clk(clk));
  alu #(.WIDTH(WIDTH)) dut (
    .a(bus.a), .b(bus.b), .op(bus.op), .y(bus.y), .zero(bus.zero), .carry(bus.carry)
  );

  initial begin
    if ($test$plusargs("waves")) begin
      $dumpfile("waves.vcd");
      $dumpvars(0, top);
    end
    uvm_config_db#(virtual alu_if)::set(null, "*", "vif", bus);
    run_test();  // the test's name comes from +UVM_TESTNAME=...
  end
endmodule
