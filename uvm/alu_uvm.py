"""alu_uvm.py - the UVM testbench of alu_uvm.sv, written in Python with pyuvm.

Same parts, same names, same job for each part: open both files side by side. What changes is the
language. Python needs no constraint solver: item.randomize() below is ordinary code. One big plus:
it tests the SystemVerilog AND the VHDL version of the design, because cocotb talks to either
simulator.

    test - env -+- agent -+- sequencer   hands out transactions made by a sequence
                |         +- driver      turns each transaction into pin wiggles
                |         +- monitor     turns pins back into transactions
                +- scoreboard            predicts the right answer and compares
                +- coverage              records which situations were really tested

Run: hdl uvm MODS=alu
"""

import itertools

import pyuvm
from cocotb.triggers import Event, Timer
from pyuvm import (ConfigDB, uvm_agent, uvm_analysis_port, uvm_driver, uvm_env, uvm_factory, uvm_monitor,
                   uvm_sequence, uvm_sequence_item, uvm_sequencer, uvm_subscriber, uvm_test)

import cocotb
from tb_util import make_rng

PARAMS = {"WIDTH": 8}  # HDL parameters/generics used by the runner

OPS = ["ADD", "SUB", "AND", "OR", "XOR", "SLT", "SHL", "SHR"]
CORNERS = [0x00, 0x01, 0x7F, 0x80, 0xFF]


class AluBus:
    """The pins, plus the rhythm (the ALU has no clock). Plays the part of the SystemVerilog interface."""

    def __init__(self, dut):
        self.dut = dut
        self.settled = Event()  # fires once per operation, when the outputs are stable

    async def drive(self, item):
        self.dut.a.value, self.dut.b.value, self.dut.op.value = item.a, item.b, item.op
        await Timer(5, unit="ns")
        self.settled.set()
        self.settled.clear()
        await Timer(5, unit="ns")


# ---------------------------------------------------------------- transaction
class AluItem(uvm_sequence_item):
    def __init__(self, name="item"):
        super().__init__(name)
        self.a = self.b = self.op = 0
        self.y = self.zero = self.carry = 0  # results, filled in by the monitor

    def randomize(self, rng):
        """Half corner values, half anything: bugs hide at the extremes."""
        self.op = rng.randrange(8)
        self.a = rng.choice(CORNERS) if rng.random() < 0.5 else rng.getrandbits(8)
        self.b = rng.choice(CORNERS) if rng.random() < 0.5 else rng.getrandbits(8)

    def __str__(self):
        return (f"{OPS[self.op]} a={self.a:02x} b={self.b:02x} -> "
                f"y={self.y:02x} zero={self.zero} carry={self.carry}")


# ---------------------------------------------------------------- sequence
class AluRandomSeq(uvm_sequence):
    count = 500

    async def body(self):
        rng = make_rng(cocotb.top, 81)
        for _ in range(self.count):
            item = AluItem.create("item")  # create() instead of AluItem(): a test may replace the class
            await self.start_item(item)  # wait until the driver wants one
            item.randomize(rng)
            await self.finish_item(item)  # hand it over and wait until it was driven


# ---------------------------------------------------------------- driver and monitor
class AluDriver(uvm_driver):
    def build_phase(self):
        self.bus = ConfigDB().get(self, "", "BUS")

    async def run_phase(self):
        while True:
            item = await self.seq_item_port.get_next_item()
            await self.bus.drive(item)
            self.seq_item_port.item_done()


class AluMonitor(uvm_monitor):
    """Only watches. It never uses what the driver knows, so a driver bug cannot hide itself."""

    def build_phase(self):
        self.bus = ConfigDB().get(self, "", "BUS")
        self.ap = uvm_analysis_port("ap", self)  # broadcasts to everyone connected

    async def run_phase(self):
        dut = self.bus.dut
        while True:
            await self.bus.settled.wait()
            item = AluItem("seen")
            item.a, item.b, item.op = int(dut.a.value), int(dut.b.value), int(dut.op.value)
            item.y, item.zero, item.carry = int(dut.y.value), int(dut.zero.value), int(dut.carry.value)
            self.ap.write(item)


# ---------------------------------------------------------------- agent
class AluAgent(uvm_agent):
    """Everything that belongs to one interface, packed together for reuse."""

    def build_phase(self):
        super().build_phase()
        self.sequencer = uvm_sequencer("sequencer", self)
        self.driver = AluDriver.create("driver", self)
        self.monitor = AluMonitor.create("monitor", self)

    def connect_phase(self):
        self.driver.seq_item_port.connect(self.sequencer.seq_item_export)


# ---------------------------------------------------------------- scoreboard and coverage
class AluScoreboard(uvm_subscriber):
    def build_phase(self):
        self.checked, self.errors = 0, []

    @staticmethod
    def predict(op, a, b):
        """Truth table on plain integers, not copied from the RTL. Returns (y, carry)."""
        signed = [v - 256 if v > 127 else v for v in (a, b)]
        result, carry = {
            "ADD": (a + b, a + b > 255), "SUB": (a - b, a < b),
            "AND": (a & b, 0), "OR": (a | b, 0), "XOR": (a ^ b, 0),
            "SLT": (signed[0] < signed[1], 0),
            "SHL": (a * 2, a > 127), "SHR": (a // 2, a % 2 == 1),
        }[OPS[op]]
        return result % 256, int(carry)

    def write(self, item):
        self.checked += 1
        y, carry = self.predict(item.op, item.a, item.b)
        if (item.y, item.zero, item.carry) != (y, int(y == 0), carry):
            self.errors.append(f"{item}, expected y={y:02x} zero={int(y == 0)} carry={carry}")

    def check_phase(self):
        assert self.checked, "nothing was checked: is the monitor connected?"
        assert not self.errors, f"{len(self.errors)} of {self.checked} operations wrong; first: {self.errors[0]}"

    def report_phase(self):
        self.logger.info("%d operations checked", self.checked)


class AluCoverage(uvm_subscriber):
    """Every operation with a zero and a non-zero result, and corner operands on both sides."""

    goal = ({("zero", op, z) for op, z in itertools.product(OPS, (0, 1))}
            | {("corner", side, v) for side, v in itertools.product("ab", CORNERS)})

    def build_phase(self):
        self.seen = set()

    def write(self, item):
        self.seen |= {("zero", OPS[item.op], item.zero), ("corner", "a", item.a), ("corner", "b", item.b)}

    def report_phase(self):
        missing = self.goal - self.seen
        self.logger.info("functional coverage %.1f%%%s", 100 * (1 - len(missing) / len(self.goal)),
                         f", not seen: {sorted(missing)}" if missing else "")


# ---------------------------------------------------------------- environment and tests
class AluEnv(uvm_env):
    def build_phase(self):
        self.agent = AluAgent.create("agent", self)
        self.scoreboard = AluScoreboard.create("scoreboard", self)
        self.coverage = AluCoverage.create("coverage", self)

    def connect_phase(self):
        self.agent.monitor.ap.connect(self.scoreboard.analysis_export)
        self.agent.monitor.ap.connect(self.coverage.analysis_export)


@pyuvm.test()
class AluRandomTest(uvm_test):
    def build_phase(self):
        ConfigDB().set(None, "*", "BUS", AluBus(cocotb.top))
        self.env = AluEnv.create("env", self)

    async def run_phase(self):
        self.raise_objection()  # "keep simulating, I'm busy"
        await AluRandomSeq("seq").start(self.env.agent.sequencer)
        self.drop_objection()


class AluEqualItem(AluItem):
    """a == b makes SUB and XOR give zero, which rarely happens by chance."""

    def randomize(self, rng):
        super().randomize(rng)
        self.b = self.a


@pyuvm.test()
class AluEqualTest(AluRandomTest):
    def build_phase(self):
        # Factory override: from now on, AluItem.create() gives an AluEqualItem
        uvm_factory().set_type_override_by_type(AluItem, AluEqualItem)
        super().build_phase()
