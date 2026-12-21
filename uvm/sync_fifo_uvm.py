"""sync_fifo_uvm.py - the UVM testbench of sync_fifo_uvm.sv, written in Python with pyuvm.

Read alu_uvm.py first: the basics are explained there. New here:

  - two agents, because a FIFO has two independent sides (write and read)
  - a virtual sequence, which conducts both sides: fill, drain, random mix, reset
  - a scoreboard with memory: a Python deque that behaves like a perfect FIFO

    test - env -+- wr_agent (sequencer + driver) --> wr_en, wr_data
                +- rd_agent (sequencer + driver) --> rd_en
                +- monitor      one snapshot of all pins per clock cycle
                +- scoreboard   deque model: data, order, count, full, empty
                +- coverage

Run: hdl uvm MODS=sync_fifo
"""

import itertools
from collections import deque
from dataclasses import dataclass

import pyuvm
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge
from pyuvm import (ConfigDB, uvm_agent, uvm_analysis_port, uvm_driver, uvm_env, uvm_monitor, uvm_sequence,
                   uvm_sequence_item, uvm_sequencer, uvm_subscriber, uvm_test)

import cocotb
from tb_util import CLK_NS, make_rng, param

PARAMS = {"WIDTH": 8, "DEPTH": 8}  # HDL parameters/generics used by the runner


# ---------------------------------------------------------------- transactions
class FifoOp(uvm_sequence_item):
    """What a driver needs: wait 'gap' cycles, then request one write (or read)."""

    def __init__(self, name="op", data=0, gap=0):
        super().__init__(name)
        self.data, self.gap = data, gap


@dataclass
class FifoCycle:
    """What the monitor sees: every pin, once per clock cycle."""

    rst_n: int
    wr_en: int
    wr_data: int
    rd_en: int
    rd_data: int | None  # None while the value is unknown (nothing written there yet)
    count: int
    full: int
    empty: int


# ---------------------------------------------------------------- drivers and agents
class FifoDriver(uvm_driver):
    """The part both drivers share; each side only says how to set its own pins."""

    def build_phase(self):
        self.dut = ConfigDB().get(self, "", "DUT")
        self.set_pins(0, 0)

    def set_pins(self, request, data):
        raise NotImplementedError

    async def run_phase(self):
        await RisingEdge(self.dut.clk)
        while True:
            op = await self.seq_item_port.get_next_item()
            if op.gap:
                await ClockCycles(self.dut.clk, op.gap)
            self.set_pins(1, op.data)
            await RisingEdge(self.dut.clk)
            self.set_pins(0, op.data)  # overwritten at once if the next item has gap 0
            self.seq_item_port.item_done()


class FifoWrDriver(FifoDriver):
    def set_pins(self, request, data):
        self.dut.wr_en.value, self.dut.wr_data.value = request, data


class FifoRdDriver(FifoDriver):
    def set_pins(self, request, data):
        self.dut.rd_en.value = request


class FifoAgent(uvm_agent):
    """One agent class for both sides: the config database says which driver to use."""

    def build_phase(self):
        super().build_phase()
        self.sequencer = uvm_sequencer("sequencer", self)
        self.driver = ConfigDB().get(self, "", "DRIVER").create("driver", self)

    def connect_phase(self):
        self.driver.seq_item_port.connect(self.sequencer.seq_item_export)


# ---------------------------------------------------------------- monitor
class FifoMonitor(uvm_monitor):
    def build_phase(self):
        self.dut = ConfigDB().get(self, "", "DUT")
        self.ap = uvm_analysis_port("ap", self)

    async def run_phase(self):
        d = self.dut
        while True:
            # Everything changes just after a rising edge, so the falling edge shows the settled
            # values that the next rising edge will act on.
            await FallingEdge(d.clk)
            data = d.rd_data.value
            self.ap.write(FifoCycle(
                rst_n=int(d.rst_n.value), wr_en=int(d.wr_en.value), wr_data=int(d.wr_data.value),
                rd_en=int(d.rd_en.value), rd_data=int(data) if data.is_resolvable else None,
                count=int(d.count.value), full=int(d.full.value), empty=int(d.empty.value)))


# ---------------------------------------------------------------- scoreboard and coverage
class FifoScoreboard(uvm_subscriber):
    def build_phase(self):
        self.model = deque()  # the perfect FIFO
        self.depth = param("DEPTH", 16)
        self.writes = self.reads = 0
        self.errors = []

    def write(self, c):
        if not c.rst_n:
            self.model.clear()
        full, empty = len(self.model) == self.depth, not self.model
        if (c.count, c.full, c.empty) != (len(self.model), int(full), int(empty)):
            self.errors.append(f"STATUS: {c}, expected count={len(self.model)}")
        if not empty and c.rd_data != self.model[0]:
            self.errors.append(f"DATA: {c}, expected rd_data={self.model[0]}")
        if not c.rst_n:
            return
        # What the coming clock edge will do. The decisions use the model, not the DUT's flags.
        if c.rd_en and not empty:
            self.model.popleft()
            self.reads += 1
        if c.wr_en and not full:
            self.model.append(c.wr_data)
            self.writes += 1

    def check_phase(self):
        assert self.reads, "no data was read: nothing was really checked"
        assert not self.errors, f"{len(self.errors)} problems; first: {self.errors[0]}"

    def report_phase(self):
        self.logger.info("%d words written, %d read and checked", self.writes, self.reads)


class FifoCoverage(uvm_subscriber):
    """Every fill level crossed with write and read requests, including write while full."""

    goal = set(itertools.product(("empty", "low", "high", "full"), (0, 1), (0, 1)))

    def build_phase(self):
        self.depth = param("DEPTH", 16)
        self.seen = set()

    def write(self, c):
        if c.rst_n:
            level = ("empty" if c.count == 0 else "full" if c.count == self.depth
                     else "low" if c.count <= self.depth // 2 else "high")
            self.seen.add((level, c.wr_en, c.rd_en))

    def report_phase(self):
        missing = self.goal - self.seen
        self.logger.info("functional coverage %.1f%%%s", 100 * (1 - len(missing) / len(self.goal)),
                         f", not seen: {sorted(missing)}" if missing else "")


# ---------------------------------------------------------------- environment
class FifoEnv(uvm_env):
    def build_phase(self):
        ConfigDB().set(self, "wr_agent", "DRIVER", FifoWrDriver)
        ConfigDB().set(self, "rd_agent", "DRIVER", FifoRdDriver)
        self.wr_agent = FifoAgent.create("wr_agent", self)
        self.rd_agent = FifoAgent.create("rd_agent", self)
        self.monitor = FifoMonitor.create("monitor", self)
        self.scoreboard = FifoScoreboard.create("scoreboard", self)
        self.coverage = FifoCoverage.create("coverage", self)

    def connect_phase(self):
        self.monitor.ap.connect(self.scoreboard.analysis_export)
        self.monitor.ap.connect(self.coverage.analysis_export)


# ---------------------------------------------------------------- sequences
class FifoBurstSeq(uvm_sequence):
    """'count' requests on one side, each after a random pause of 0..max_gap cycles."""

    def __init__(self, name, rng, count, max_gap):
        super().__init__(name)
        self.rng, self.count, self.max_gap = rng, count, max_gap

    async def body(self):
        for _ in range(self.count):
            op = FifoOp("op", self.rng.getrandbits(8), self.rng.randint(0, self.max_gap))
            await self.start_item(op)
            await self.finish_item(op)


class FifoFullVseq(uvm_sequence):
    """The conductor: has no pins of its own, starts sequences on both real sequencers."""

    def __init__(self, name, env, dut):
        super().__init__(name)
        self.env, self.dut, self.depth = env, dut, param("DEPTH", 16)
        self.rng = make_rng(dut, 82)

    async def burst(self, agent, count, max_gap):
        await FifoBurstSeq("seq", self.rng, count, max_gap).start(agent.sequencer)

    async def both(self, count, wr_gap, rd_gap):
        tasks = [cocotb.start_soon(self.burst(self.env.wr_agent, count, wr_gap)),
                 cocotb.start_soon(self.burst(self.env.rd_agent, count, rd_gap))]
        for task in tasks:
            await task

    async def pulse_reset(self):
        await RisingEdge(self.dut.clk)
        self.dut.rst_n.value = 0
        await ClockCycles(self.dut.clk, 2)
        self.dut.rst_n.value = 1

    async def body(self):
        await self.pulse_reset()
        # Fill past full, then drain past empty
        await self.burst(self.env.wr_agent, self.depth + 3, 0)
        await self.burst(self.env.rd_agent, self.depth + 3, 0)
        # Both sides at full speed, then a fast writer, then a fast reader
        await self.both(50, 0, 0)
        await self.both(200, 0, 3)
        await self.both(200, 3, 0)
        # Reset while data is inside, then carry on
        await self.burst(self.env.wr_agent, self.depth // 2, 0)
        await self.pulse_reset()
        await self.both(100, 2, 2)


# ---------------------------------------------------------------- test
@pyuvm.test()
class FifoFullTest(uvm_test):
    def build_phase(self):
        self.dut = cocotb.top
        self.dut.rst_n.value = 0
        ConfigDB().set(None, "*", "DUT", self.dut)
        self.env = FifoEnv.create("env", self)

    async def run_phase(self):
        self.raise_objection()
        Clock(self.dut.clk, CLK_NS, unit="ns").start()
        await FifoFullVseq("vseq", self.env, self.dut).start()
        await ClockCycles(self.dut.clk, 2)  # lets the monitor see the last item
        self.drop_objection()
