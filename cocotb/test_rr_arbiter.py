"""Round-robin arbiter: random requests against a model, plus fairness checks."""

import cocotb
from cocotb.triggers import FallingEdge, Timer

from tb_util import make_rng, start_and_reset

PARAMS = {"N": 5}  # not a power of two on purpose


def model(req: int, last: int, n: int) -> int | None:
    """Winner's index: the first requester after the previous winner, going round."""
    for step in range(1, n + 1):
        i = (last + step) % n
        if req >> i & 1:
            return i
    return None


async def grant(dut, req: int) -> int:
    """Apply req, read the same-cycle grant, then clock once."""
    dut.req.value = req
    await Timer(1, unit="ns")
    gnt = int(dut.gnt.value)
    await FallingEdge(dut.clk)
    return gnt


@cocotb.test()
async def random_requests(dut):
    dut.req.value = 0
    await start_and_reset(dut)
    n = len(dut.req)
    rng = make_rng(dut, 61)
    last = n - 1  # after reset user 0 goes first
    waited = [0] * n
    for cycle in range(2000):
        req = rng.getrandbits(n) & (rng.getrandbits(n) if rng.random() < 0.5 else -1)
        gnt = await grant(dut, req)
        winner = model(req, last, n)
        expected = 0 if winner is None else 1 << winner
        assert gnt == expected, f"cycle {cycle}: req={req:0{n}b} gnt={gnt:0{n}b}, expected {expected:0{n}b}"
        for i in range(n):
            waited[i] = waited[i] + 1 if req >> i & 1 and i != winner else 0
            assert waited[i] < n, f"user {i} waited {waited[i]} cycles in a row"
        last = last if winner is None else winner


@cocotb.test()
async def everyone_asking_takes_turns(dut):
    dut.req.value = 0
    await start_and_reset(dut)
    n = len(dut.req)
    order = [await grant(dut, (1 << n) - 1) for _ in range(3 * n)]
    assert order == [1 << i for i in range(n)] * 3, f"grant order {order}"
