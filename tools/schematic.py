"""Draw a module as a schematic (SVG), using Yosys for the circuit and nothing else.

    python tools/schematic.py debounce                       # block view of sv/debounce.sv
    python tools/schematic.py debounce --view gates          # AND/OR/XOR/NOT/MUX gates and flip-flops
    python tools/schematic.py debounce --lang vhdl
    python tools/schematic.py alu --view gates --param WIDTH=2   # smaller version, easier to read

Views
  blocks  what the code describes: registers, adders, comparators, multiplexers, memories
  gates   what synthesis turns it into: single-bit gates and flip-flops
The file is written to build/schematic/<module>.<lang>.<view>.svg; open it in any browser.

How it works: Yosys writes a JSON netlist. This script places the cells in columns so signals run
left to right (feedback runs back), orders each column to reduce crossings, then routes every net
with one vertical segment per gap. Clock and reset are written on the flip-flops, not wired.
"""

import argparse
import json
import re
import subprocess
import sys
from bisect import bisect_left, insort
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "schematic"
LANGS = {"sv": ("sv", ".sv"), "vhdl": ("vhdl", ".vhd")}
MAX_CELLS = 700  # beyond this a drawing is unreadable and slow
GRID = 10


class SchematicError(RuntimeError):
    pass


# ---------------------------------------------------------------- netlist from Yosys

def netlist(module: str, lang: str, view: str, params: dict[str, int]) -> dict:
    folder, ext = LANGS[lang]
    src = ROOT / folder / f"{module}{ext}"
    if not src.exists():
        raise SchematicError(f"{folder}/{module}{ext} does not exist")
    OUT.mkdir(parents=True, exist_ok=True)
    base = OUT / f"{module}.{lang}.{view}"
    if lang == "vhdl":  # GHDL elaborates the VHDL into Verilog for Yosys (as in synth.py)
        generics = [f"-g{k}={v}" for k, v in params.items()]
        g = subprocess.run(["ghdl", "--synth", "--std=08", "--out=verilog", *generics, str(src), "-e", module],
                           capture_output=True, text=True, cwd=OUT)
        if g.returncode != 0:
            raise SchematicError("GHDL could not read the VHDL file:\n" + g.stderr.strip())
        converted = base.with_suffix(".ghdl.v")
        converted.write_text(g.stdout, encoding="utf-8")
        steps = [f"read_verilog {converted.as_posix()}"]
    else:
        steps = [f"read_verilog -sv {src.relative_to(ROOT).as_posix()}"]
        steps += [f"chparam -set {k} {v} {module}" for k, v in params.items()]
    steps += [f"hierarchy -check -top {module}"]
    if view == "gates":
        steps += [f"synth -flatten -nofsm -top {module}", "abc -g AND,OR,XOR,MUX", "opt_clean -purge"]
    else:
        # -noff keeps the load/hold multiplexers visible instead of folding them into enables
        steps += ["proc", "flatten", "opt -noff", "wreduce", "opt -noff", "memory -nomap", "opt_clean -purge"]
    path = base.with_suffix(".json")
    steps += [f"write_json {path.as_posix()}"]
    p = subprocess.run(["yosys", "-q", "-p", "; ".join(steps)], capture_output=True, text=True, cwd=ROOT)
    if p.returncode != 0:
        text = (p.stderr + p.stdout).strip()
        err = [l for l in text.splitlines() if "ERROR" in l]
        raise SchematicError("Yosys could not read the design:\n" + (err[0] if err else text[-600:]))
    mods = json.loads(path.read_text(encoding="utf-8"))["modules"]
    top = [m for m in mods.values() if int(m["attributes"].get("top", "0"), 2)] or list(mods.values())
    return top[0]


# ---------------------------------------------------------------- graph

OPS = {"$add": "+", "$sub": "−", "$mul": "×", "$div": "÷", "$mod": "%", "$neg": "−", "$eq": "=", "$ne": "≠",
       "$eqx": "=", "$nex": "≠", "$lt": "<", "$le": "≤", "$gt": ">", "$ge": "≥", "$shl": "<<", "$shr": ">>",
       "$sshl": "<<", "$sshr": ">>>", "$shift": ">>", "$shiftx": "[ ]", "$logic_not": "=0",
       "$reduce_or": "≠0", "$reduce_bool": "≠0"}
WORDS = {"+": "adder", "−": "subtractor", "×": "multiplier", "=": "equal?", "≠": "different?", "<": "less than?",
         "≤": "less or equal?", ">": "greater than?", "≥": "greater or equal?", "<<": "shift left", ">>": "shift right",
         "=0": "is it zero?", "≠0": "is any bit 1?", "[ ]": "pick a bit"}
GATES = {"and": "and", "or": "or", "xor": "xor", "xnor": "xnor", "nand": "nand", "nor": "nor", "not": "not",
         "logic_and": "and", "logic_or": "or", "reduce_and": "and", "reduce_xor": "xor", "reduce_xnor": "xnor",
         "buf": "buf", "pos": "buf"}


class Node:
    """A cell, a port or a bundle. Pins are (name, y offset); all offsets are on the grid."""

    def __init__(self, kind, label="", title="", src=""):
        self.kind, self.label, self.title, self.src = kind, label, title, src
        self.w = self.h = 20
        self.ins: list[tuple[str, int]] = []
        self.outs: list[tuple[str, int]] = []
        self.texts: dict[str, str] = {}  # input pin -> constant or clock name written at the pin
        self.names: dict[str, str] = {}  # pin -> name shown inside the box
        self.layer = 0
        self.x = self.y = 0


def text_w(s: str, size: float = 11) -> int:
    return int(len(s) * size * 0.62) + 1


def up(v: float) -> int:
    return int(-(-v // GRID) * GRID)


def box(node: Node, ins: list[str], outs: list[str], names: dict[str, str], top: int = 0) -> None:
    """Rectangle with named pins; top reserves room for a caption above it."""
    node.names = names
    rows = max(len(ins), len(outs), 1)
    node.h = top + rows * 20
    node.ins = [(p, top + 10 + 20 * i) for i, p in enumerate(ins)]
    node.outs = [(p, top + 10 + 20 * i) for i, p in enumerate(outs)]
    left = max([text_w(names.get(p, "")) for p in ins] or [0])
    right = max([text_w(names.get(p, "")) for p in outs] or [0])
    node.w = up(max(40, left + right + 24))


def make_cell(name: str, cell: dict, names_of) -> Node:
    t, conns, dirs = cell["type"], cell["connections"], cell["port_directions"]
    ins = [p for p in conns if dirs.get(p) == "input" and conns[p]]
    outs = [p for p in conns if dirs.get(p) != "input" and conns[p]]
    src = cell.get("attributes", {}).get("src", "").split("|")[0]
    m = re.match(r"((?:sv|vhdl)/\w+\.\w+):(\d+)", src)
    where = f"{m.group(1)}:{m.group(2)}" if m else ""
    plain = t.lower().strip("$_").rstrip("_")

    if "Q" in outs and re.search(r"dff|dlatch", plain):  # flip-flop or latch
        n = Node("ff", names_of(conns["Q"]), "", where)
        clock = next((p for p in ("CLK", "C", "EN" if "dlatch" in plain else "CLK") if p in ins), None)
        show = {"D": "D", "Q": "Q", "EN": "EN", "E": "EN", "ARST": "R", "SRST": "R", "R": "R", "AD": "AD",
                "ALOAD": "AL", "L": "AL"}
        order = [p for p in ("D", "AD", "EN", "E", "ALOAD", "L", "CLK", "C", "ARST", "SRST", "R") if p in ins]
        box(n, order, outs, {p: show.get(p, "") for p in order + outs}, top=20)
        width = len(conns["Q"])
        n.title = (f"{'latch' if 'dlatch' in plain else 'register' if width > 1 else 'flip-flop'} {n.label}"
                   f"{f' ({width} flip-flops)' if width > 1 else ''}")
        n.w = max(n.w, 60)
        n.clock = clock
        return n
    if plain == "logic_not" and len(conns["A"]) == 1:
        plain = "not"
    if plain in GATES:
        g = GATES[plain]
        n = Node(g, "", {"buf": "buffer"}.get(g, g.upper() + " gate"), where)
        if len(ins) == 1 and g in ("not", "buf"):
            n.w, n.h, n.ins, n.outs = 30, 20, [(ins[0], 10)], [(outs[0], 10)]
        elif len(ins) == 1:  # reduction: one bus in, every bit goes to the gate
            n.w, n.h, n.ins, n.outs = 40, 40, [(ins[0], 20)], [(outs[0], 20)]
            n.title += " over all bits"
        else:
            n.w, n.h, n.ins, n.outs = 40, 40, [(ins[0], 10), (ins[1], 30)], [(outs[0], 20)]
        width = max(len(conns[p]) for p in ins)
        if width > 1 and len(ins) > 1:
            n.title += f" x{width} (bit by bit)"
        return n
    if plain == "mux":
        n = Node("mux", "", "multiplexer: S picks input 0 or 1", where)
        n.w, n.h = 30, 60
        n.ins, n.outs = [("A", 10), ("B", 30), ("S", 50)], [("Y", 20)]
        return n
    if t in OPS:
        n = Node("op", OPS[t], WORDS.get(OPS[t], t), where)
        n.w = n.h = 40
        n.ins = [(ins[0], 20)] if len(ins) == 1 else [(ins[0], 10), (ins[1], 30)]
        n.outs = [(outs[0], 20)]
        return n
    n = Node("box", t.strip("$_"), t.strip("$_"), where)
    show = {p: p for p in ins + outs}
    if t == "$pmux":
        n.label, n.title = "select", "selector: the active S line picks one of the inputs"
        show = {"A": "default", "B": "choices", "S": "select", "Y": ""}
    elif t.startswith("$mem"):
        par = cell["parameters"]
        size, width = int(par["SIZE"], 2), int(par["WIDTH"], 2)
        writes = int(par.get("WR_PORTS", "0"), 2)
        n.label = f"{'memory' if writes else 'table'} {size}×{width}"
        n.title = f"{'memory' if writes else 'lookup table'}: {size} words of {width} bits"
        ins = [p for p in ins if p in ("RD_ADDR",) or (writes and p in ("WR_ADDR", "WR_DATA", "WR_EN", "WR_CLK"))]
        show = {"RD_ADDR": "read addr", "WR_ADDR": "write addr", "WR_DATA": "write data", "WR_EN": "write en",
                "WR_CLK": "", "RD_DATA": "data"}
        n.clock = "WR_CLK"
    box(n, ins, outs, show, top=20)
    n.w = max(n.w, up(text_w(n.label) + 10))
    return n


def build(mod: dict):
    """Return (nodes, nets). A net is (driver node, pin) with its sinks: (node, pin, slice label)."""
    public: dict[tuple, str] = {}
    bit_name: dict[int, str] = {}
    for name, nn in mod["netnames"].items():
        if nn.get("hide_name") or "$" in name:
            continue
        key = tuple(nn["bits"])
        better = key not in public or (name.endswith("_q"), -len(name)) > (public[key].endswith("_q"), -len(public[key]))
        if better:
            public[key] = name
        for i, b in enumerate(nn["bits"]):
            nm = f"{name}[{i}]" if len(nn["bits"]) > 1 else name
            if isinstance(b, int) and (b not in bit_name or name.endswith("_q")):
                bit_name[b] = nm

    def names_of(bits) -> str:
        if tuple(bits) in public:
            return public[tuple(bits)]
        first = [bit_name.get(b, "") for b in bits if b in bit_name]
        if not first:
            return ""
        roots = {f.split("[")[0] for f in first}
        return first[0] if len(bits) == 1 else roots.pop() if len(roots) == 1 else ""

    nodes: list[Node] = []
    driver: dict[int, tuple[Node, str, int]] = {}  # bit -> node, pin, index in the pin
    pin_bits: dict[tuple[int, str], list] = {}
    sinks: list[tuple[Node, str, list]] = []

    def port(name, p):
        width = len(p["bits"])
        label = f"{name}[{width - 1}:0]" if width > 1 else name
        n = Node("in" if p["direction"] == "input" else "out", label, f"{p['direction']} {label}")
        n.w, n.h = up(text_w(label) + 24), 20
        return n

    for name, p in mod["ports"].items():
        n = port(name, p)
        nodes.append(n)
        if n.kind == "in":
            n.outs = [("Y", 10)]
            pin_bits[id(n), "Y"] = p["bits"]
            for i, b in enumerate(p["bits"]):
                driver[b] = (n, "Y", i)
        else:
            n.ins = [("A", 10)]
            sinks.append((n, "A", p["bits"]))
    cells = {k: c for k, c in mod["cells"].items() if c["type"] not in ("$scopeinfo", "$assert", "$assume", "$cover", "$check")}
    if len(cells) > MAX_CELLS:
        raise SchematicError(f"This view has {len(cells)} cells, too many to read (limit {MAX_CELLS}). "
                             "Use the block view, or a smaller version, for example --param WIDTH=2.")
    for name, c in cells.items():
        n = make_cell(name, c, names_of)
        nodes.append(n)
        for pin, _ in n.outs:
            bits = c["connections"][pin]
            pin_bits[id(n), pin] = bits
            for i, b in enumerate(bits):
                if isinstance(b, int):
                    driver[b] = (n, pin, i)
        for pin, _ in n.ins:
            sinks.append((n, pin, c["connections"][pin]))

    nets: dict[tuple[int, str], dict] = {}

    def connect(drv: Node, dpin: str, n: Node, pin: str, label: str) -> None:
        bits = pin_bits[id(drv), dpin]
        net = nets.setdefault((id(drv), dpin), {"drv": drv, "pin": dpin, "sinks": [], "width": len(bits),
                                                "name": names_of(bits)})
        net["sinks"].append((n, pin, label))

    def const_text(bits) -> str:
        s = "".join(str(b) for b in reversed(bits))
        if len(s) == 1:
            return s
        if set(s) <= {"0", "1"}:
            return f"{len(s)}'d{int(s, 2)}" if len(s) <= 32 else f"{len(s)}'h{int(s, 2):x}"
        return f"{len(s)}'b{s}" if len(s) <= 8 else f"{len(s)}'bx"

    for n, pin, bits in sinks:
        if pin == getattr(n, "clock", None) or (n.kind == "ff" and pin in ("ARST", "SRST", "R")):
            d = driver.get(bits[0])
            if d and d[0].kind == "in":  # clock and reset: written at the pin
                n.texts[pin] = d[0].label
                d[0].global_net = True
                continue
        runs: list[dict] = []  # split the pin into pieces that come from one place
        for b in bits:
            d = driver.get(b) if isinstance(b, int) else None
            last = runs[-1] if runs else None
            if d is None:
                if last and last["d"] is None:
                    last["bits"].append(b if not isinstance(b, int) else "x")
                else:
                    runs.append({"d": None, "bits": [b if not isinstance(b, int) else "x"]})
            elif last and last["d"] and last["d"][0] is d[0] and last["d"][1] == d[1] and d[2] == last["hi"] + 1 and last["rep"] == 1:
                last["hi"] += 1
            elif last and last["d"] and last["d"] == d and last["lo"] == last["hi"]:
                last["rep"] += 1
            else:
                runs.append({"d": d, "lo": d[2], "hi": d[2], "rep": 1})

        def slice_label(r) -> str:
            full = len(pin_bits[id(r["d"][0]), r["d"][1]])
            if r["hi"] - r["lo"] + 1 == full and r["rep"] == 1:
                return ""
            s = f"[{r['hi']}:{r['lo']}]" if r["hi"] > r["lo"] else f"[{r['lo']}]" if full > 1 else ""
            return s + (f"×{r['rep']}" if r["rep"] > 1 else "")

        if len(runs) == 1:
            r = runs[0]
            if r["d"] is None:
                n.texts[pin] = const_text(r["bits"])
            else:
                connect(r["d"][0], r["d"][1], n, pin, slice_label(r))
            continue
        j = Node("join", "", f"joins {len(runs)} pieces into {len(bits)} bits (top input = highest bits)")
        j.w, j.h = 10, 20 * len(runs)
        j.outs = [("Y", 10 * len(runs))]
        pin_bits[id(j), "Y"] = bits
        nodes.append(j)
        for i, r in enumerate(reversed(runs)):  # highest bits on top
            p = f"I{i}"
            j.ins.append((p, 10 + 20 * i))
            if r["d"] is None:
                j.texts[p] = const_text(r["bits"])
            else:
                connect(r["d"][0], r["d"][1], j, p, slice_label(r))
        connect(j, "Y", n, pin, "")
    return nodes, list(nets.values())


# ---------------------------------------------------------------- layout

class Dummy(Node):
    """Where a net passes through a column without stopping."""

    def __init__(self, layer):
        super().__init__("wire")
        self.w = self.h = 0
        self.layer = layer
        self.ins = self.outs = [("", 0)]


def assign_layers(nodes, nets) -> int:
    succ = {id(n): [] for n in nodes}
    for net in nets:
        for s, _, _ in net["sinks"]:
            succ[id(net["drv"])].append(s)
    state: dict[int, int] = {}
    order, back = [], set()
    # Start from the inputs, so that feedback paths are the ones found to point backwards
    for root in sorted(nodes, key=lambda n: {"in": 0, "ff": 1}.get(n.kind, 2)):
        if id(root) in state:
            continue
        state[id(root)] = 1
        stack = [(root, iter(succ[id(root)]))]
        while stack:
            n, it = stack[-1]
            for s in it:
                if id(s) not in state:
                    state[id(s)] = 1
                    stack.append((s, iter(succ[id(s)])))
                    break
                if state[id(s)] == 1:
                    back.add((id(n), id(s)))
            else:
                state[id(n)] = 2
                order.append(n)
                stack.pop()
    order.reverse()
    for n in nodes:
        n.layer = 0 if n.kind == "in" else 1
    for n in order:
        for s in succ[id(n)]:
            if (id(n), id(s)) not in back:
                s.layer = max(s.layer, n.layer + 1)
    # Pull cells right, next to what they feed (shorter wires)
    for n in reversed(order):
        ahead = [s.layer for s in succ[id(n)] if (id(n), id(s)) not in back and s.kind != "out"]
        if n.kind not in ("in", "out") and ahead:
            n.layer = max(n.layer, min(ahead) - 1)
    last = max([n.layer for n in nodes if n.kind != "out"] or [0]) + 1
    for n in nodes:
        if n.kind == "out":
            n.layer = last
    return last + 1


def isotonic(items, want, weight, gap):
    """Closest positions to 'want' that keep the order and the spacing (pool adjacent violators)."""
    offs, o = [], 0
    for i, it in enumerate(items):
        offs.append(o)
        o += it.h + (gap(it, items[i + 1]) if i + 1 < len(items) else 0)
    blocks = []
    for i in range(len(items)):
        blocks.append([(want[i] - offs[i]) * weight[i], weight[i], 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            v, w, c = blocks.pop()
            blocks[-1][0] += v
            blocks[-1][1] += w
            blocks[-1][2] += c
    out, i = [], 0
    for v, w, c in blocks:
        for _ in range(c):
            out.append(v / w + offs[i])
            i += 1
    return out


def layout(nodes, nets):
    count = assign_layers(nodes, nets)
    layers: list[list[Node]] = [[] for _ in range(count)]
    wired = {id(net["drv"]) for net in nets}
    loose = [n for n in nodes if n.kind == "in" and id(n) not in wired]  # clock, reset, unused inputs
    for n in nodes:
        if n not in loose:
            layers[n.layer].append(n)

    # links[k]: what each net must join in the gap before column k: (left points, right points)
    links: list[list[dict]] = [[] for _ in range(count + 1)]
    for net in nets:
        dl = net["drv"].layer
        hi = max([s.layer for s, _, _ in net["sinks"]])
        lo = min([s.layer for s, _, _ in net["sinks"]])
        dummies = {}
        for k in [*range(dl + 1, hi), *(range(lo, dl + 1) if lo <= dl else ())]:
            dummies[k] = Dummy(k)
            layers[k].append(dummies[k])
        net["dummies"] = dummies
        for k in range(min(lo, dl + 1), max(hi, dl + 1) + 1):
            left = [(dummies[k - 1], "")] if k - 1 in dummies else []
            if k - 1 == dl:
                left.append((net["drv"], net["pin"]))
            right = [(s, p) for s, p, _ in net["sinks"] if s.layer == k]
            if k in dummies:
                right.append((dummies[k], ""))
            if left or right:
                links[k].append({"net": net, "L": left, "R": right})

    pin_y = {}
    for layer in layers:
        for n in layer:
            for p, dy in n.ins + n.outs:
                pin_y[id(n), p] = dy

    near: dict[int, dict[str, list]] = {id(n): {"L": [], "R": []} for layer in layers for n in layer}
    for k in range(count + 1):
        for ln in links[k]:
            for a, pa in ln["L"]:
                for b, pb in ln["R"]:
                    near[id(b)]["L"].append((a, pin_y[id(a), pa], pin_y[id(b), pb]))
                    near[id(a)]["R"].append((b, pin_y[id(b), pb], pin_y[id(a), pa]))
            for side in ("L", "R"):  # a feedback turn joins two points on the same side
                for a, pa in ln[side]:
                    for b, pb in ln[side]:
                        if a is not b:
                            near[id(a)][side].append((b, pin_y[id(b), pb], pin_y[id(a), pa]))

    def gap(a, b):
        return 10 if a.kind == b.kind == "wire" else 20

    def stack():
        for layer in layers:
            y = 0
            for i, n in enumerate(layer):
                n.y = y
                y += n.h + (gap(n, layer[i + 1]) if i + 1 < len(layer) else 0)

    def crossings() -> int:
        total = 0
        for k in range(1, count):
            pairs = sorted((a.y + pin_y[id(a), pa], b.y + pin_y[id(b), pb])
                           for ln in links[k] for a, pa in ln["L"] for b, pb in ln["R"])
            seen: list[float] = []
            for _, r in pairs:
                total += len(seen) - bisect_left(seen, r + 0.5)
                insort(seen, r)
        return total

    stack()
    best, best_order = None, [list(l) for l in layers]
    small = sum(map(len, layers)) < 1500
    for sweep in range(24 if small else 10):
        down = sweep % 2 == 0
        for k in (range(1, count) if down else range(count - 2, -1, -1)):
            side = "L" if down else "R"

            def key(n):
                pts = near[id(n)][side] or near[id(n)]["R" if down else "L"]
                return sum(o.y + oy - my for o, oy, my in pts) / len(pts) if pts else n.y
            keyed = [(key(n), i, n) for i, n in enumerate(layers[k])]
            layers[k] = [n for _, _, n in sorted(keyed, key=lambda t: t[:2])]
            y = 0
            for i, n in enumerate(layers[k]):
                n.y = y
                y += n.h + (gap(n, layers[k][i + 1]) if i + 1 < len(layers[k]) else 0)
        c = crossings()
        if best is None or c < best:
            best, best_order = c, [list(l) for l in layers]
    layers = best_order
    stack()

    for it in range(30):
        for k in (range(count) if it % 2 == 0 else range(count - 1, -1, -1)):
            want, weight = [], []
            for n in layers[k]:
                pts = near[id(n)]["L"] + near[id(n)]["R"]
                want.append(sum(o.y + oy - my for o, oy, my in pts) / len(pts) if pts else n.y)
                weight.append(4 if n.kind == "wire" else 1)
            for n, y in zip(layers[k], isotonic(layers[k], want, weight, gap)):
                n.y = y
    first = min([n.y for n in layers[0]] or [0])
    for i, n in enumerate(loose):  # stack them right above the other inputs
        n.y = first - 40 * (len(loose) - i)
    layers[0] = loose + layers[0]
    top = min(n.y for layer in layers for n in layer)
    for layer in layers:  # onto the grid, keeping the spacing
        y = None
        for i, n in enumerate(layer):
            n.y = round((n.y - top) / GRID) * GRID
            if y is not None:
                n.y = max(n.y, y + gap(layer[i - 1], n))
            y = n.y + n.h
    return layers, links, pin_y


def assign_tracks(link_list, pin_y) -> int:
    """Give each net in a gap its own vertical line. A net leaving on the left at height y must
    turn before a net that enters on the right at the same height, or they would overlap. When
    nets wait for each other in a circle, one of them gets an extra bend at a height of its own."""
    def measure(ln):
        ln["ly"] = sorted({n.y + pin_y[id(n), p] for n, p in ln["L"]})
        ln["ry"] = sorted({n.y + pin_y[id(n), p] for n, p in ln["R"]})
        ys = ln["ly"] + ln["ry"]
        ln["lo"], ln["hi"], ln["track"] = min(ys), max(ys), None

    for ln in link_list:
        measure(ln)
    todo = [ln for ln in link_list if ln["lo"] != ln["hi"]]
    left_at = {y: ln for ln in todo for y in ln["ly"]}
    for ln in todo:
        ln["after"] = [left_at[y] for y in ln["ry"] if y in left_at and left_at[y] is not ln]
    track, bends = 0, set()
    while todo:
        ready = [l for l in todo if all(a["track"] is not None and a["track"] < track for a in l["after"])]
        if not ready:
            waited_on = {id(a) for l in todo for a in l["after"]}
            first = next(l for l in todo if id(l) in waited_on and l["R"] and l["after"])
            y = (first["lo"] + first["hi"]) // 20 * 10 + 5  # between grid lines, so nothing else runs there
            while y in bends:
                y += 10
            bends.add(y)
            bend = Dummy(0)
            bend.y = y
            pin_y[id(bend), ""] = 0
            second = {"net": first["net"], "L": [(bend, "")], "R": first["R"]}
            bend.turn = (first, second)
            first["R"] = [(bend, "")]
            measure(first)
            measure(second)
            second["after"], first["after"] = [*first["after"], first], []
            link_list.append(second)
            todo.append(second)
            continue
        end, placed = None, set()
        for ln in sorted(ready, key=lambda l: (l["lo"], l["hi"])):
            if end is None or ln["lo"] > end:
                ln["track"], end = track, ln["hi"]
                placed.add(id(ln))
        todo = [l for l in todo if id(l) not in placed]
        track += 1
    return track


# ---------------------------------------------------------------- drawing

STYLE = """
.sch{font-family:'Segoe UI',system-ui,sans-serif;font-size:11px;background:var(--sch-bg,#fff)}
.sch text{fill:var(--sch-text,#222)}.sch .cap{font-weight:600}.sch .dim{fill:var(--sch-dim,#667);font-size:10px}
.sch .body{fill:var(--sch-fill,#eef3fb);stroke:var(--sch-line,#2b4a7a);stroke-width:1.5}
.sch .ff .body{fill:var(--sch-ff,#e6f4e9);stroke:var(--sch-ffline,#2c7a3f)}
.sch .port .body{fill:var(--sch-port,#fdf3dc);stroke:var(--sch-portline,#a77a18)}
.sch .join .body{fill:var(--sch-line,#2b4a7a);stroke:none}.sch .mark{fill:none;stroke:var(--sch-ffline,#2c7a3f);stroke-width:1.3}
.sch .net path{fill:none;stroke:var(--sch-wire,#556);stroke-width:1.2}.sch .net.bus path{stroke-width:2.6}
.sch .net path.hit{stroke:transparent;stroke-width:9;pointer-events:stroke}
.sch .net circle{fill:var(--sch-wire,#556)}
.sch .net:hover path:not(.hit){stroke:var(--sch-hot,#d9480f)}.sch .net:hover circle{fill:var(--sch-hot,#d9480f)}
.sch .cell:hover .body{stroke:var(--sch-hot,#d9480f)}.sch .cell[data-src]{cursor:pointer}
"""


def draw_cell(n: Node) -> str:
    x, y, w, h = n.x, n.y, n.w, n.h
    out = []
    cls = {"ff": "cell ff", "in": "cell port", "out": "cell port", "join": "cell join"}.get(n.kind, "cell")

    def path(d, c="body"):
        out.append(f'<path class="{c}" d="{d}"/>')

    def text(tx, ty, s, anchor="middle", c="", size=None):
        out.append(f'<text x="{tx}" y="{ty}" text-anchor="{anchor}"{f" class={quoteattr(c)}" if c else ""}'
                   f'{f" font-size={quoteattr(str(size))}" if size else ""}>{escape(s)}</text>')

    def stubs(tip, back):  # pin stubs where the symbol does not reach the pin
        for _, dy in n.ins:
            path(f"M{x} {y + dy}H{x + back}", "mark")
        for _, dy in n.outs:
            path(f"M{x + tip} {y + dy}H{x + w}", "mark")

    k = n.kind
    if k == "in":
        path(f"M{x} {y}H{x + w - 10}L{x + w} {y + 10}L{x + w - 10} {y + 20}H{x}Z")
        text(x + (w - 8) / 2, y + 14, n.label)
        if getattr(n, "global_net", False):
            text(x + (w - 8) / 2, y + 31, "to every register", c="dim")
    elif k == "out":
        path(f"M{x} {y}H{x + w - 10}L{x + w} {y + 10}L{x + w - 10} {y + 20}H{x}Z")
        text(x + (w - 8) / 2, y + 14, n.label)
    elif k == "join":
        path(f"M{x + 3} {y + 2}H{x + 7}V{y + h - 2}H{x + 3}Z")
        out.append(f'<path class="net-stub" style="fill:none;stroke:var(--sch-wire,#556);stroke-width:2.6" d="M{x + 5} {y + n.outs[0][1]}H{x + w}"/>')
        for _, dy in n.ins:
            out.append(f'<path style="fill:none;stroke:var(--sch-wire,#556);stroke-width:1.2" d="M{x} {y + dy}H{x + 5}"/>')
    elif k in ("not", "buf"):
        stubs(26 if k == "not" else 22, 4)
        path(f"M{x + 4} {y}L{x + 20} {y + 10}L{x + 4} {y + 20}Z")
        if k == "not":
            out.append(f'<circle class="body" cx="{x + 23}" cy="{y + 10}" r="3"/>')
    elif k in ("and", "nand"):
        stubs(34, 4)
        path(f"M{x + 4} {y + 4}H{x + 16}A16 16 0 0 1 {x + 16} {y + 36}H{x + 4}Z")
        if k == "nand":
            out.append(f'<circle class="body" cx="{x + 35}" cy="{y + 20}" r="3"/>')
    elif k in ("or", "nor", "xor", "xnor"):
        stubs(35, 8)
        if k[0] == "x":
            path(f"M{x + 2} {y + 4}Q{x + 9} {y + 20} {x + 2} {y + 36}", "body\" style=\"fill:none")
        path(f"M{x + 5} {y + 4}Q{x + 24} {y + 4} {x + 35} {y + 20}Q{x + 24} {y + 36} {x + 5} {y + 36}Q{x + 13} {y + 20} {x + 5} {y + 4}Z")
        if k in ("nor", "xnor"):
            out.append(f'<circle class="body" cx="{x + 37}" cy="{y + 20}" r="3"/>')
    elif k == "mux":
        path(f"M{x} {y + 50}H{x + 15}V{y + 34}", "mark")
        path(f"M{x + 26} {y + 20}H{x + w}", "mark")
        path(f"M{x + 4} {y}L{x + 26} {y + 9}V{y + 31}L{x + 4} {y + 40}Z")
        path(f"M{x} {y + 10}H{x + 4}M{x} {y + 30}H{x + 4}", "mark")
        text(x + 11, y + 14, "0", c="dim")
        text(x + 11, y + 34, "1", c="dim")
    elif k == "op":
        stubs(36, 6)
        out.append(f'<circle class="body" cx="{x + 20}" cy="{y + 20}" r="16"/>')
        text(x + 20, y + 25, n.label, size=15 if len(n.label) < 2 else 12)
    else:  # flip-flop or box
        path(f"M{x} {y + 20}H{x + w}V{y + h}H{x}Z")
        text(x + w / 2, y + 15, n.label, c="cap")
        for p, dy in n.ins:
            if p == getattr(n, "clock", None):
                path(f"M{x} {y + dy - 5}L{x + 8} {y + dy}L{x} {y + dy + 5}", "mark")
            text(x + 5, y + dy + 4, n.names.get(p, ""), "start", "dim")
        for p, dy in n.outs:
            text(x + w - 5, y + dy + 4, n.names.get(p, ""), "end", "dim")
    for p, dy in n.ins:
        if p in n.texts:
            out.append(f'<path style="fill:none;stroke:var(--sch-wire,#556);stroke-width:1.2" d="M{x - 6} {y + dy}H{x}"/>')
            text(x - 8, y + dy + 4, n.texts[p], "end", "dim")
    attr = f' data-src={quoteattr(n.src)}' if n.src else ""
    tip = n.title + (f"  ({n.src})" if n.src else "")
    return f'<g class="{cls}"{attr}><title>{escape(tip)}</title>{"".join(out)}</g>'


def render(module: str, nodes, nets, subtitle: str) -> str:
    layers, links, pin_y = layout(nodes, nets)
    slice_at = {(id(s), p): lab for net in nets for s, p, lab in net["sinks"] if lab}
    # Horizontal positions: columns, separated by gaps wide enough for their vertical lines
    x, gaps, spans = 20, [], []
    for k, layer in enumerate(layers):
        tracks = assign_tracks(links[k], pin_y)
        notes = [text_w(t, 10) + 12 for n in layer for t in n.texts.values()]
        notes += [text_w(slice_at[id(n), p], 10) + 8 for n in layer for p, _ in n.ins if (id(n), p) in slice_at]
        start = x + (26 if k else 0)
        gaps.append(start)
        x = up(start + max(tracks - 1, 0) * GRID + max([14, *notes])) if k else x
        w = max([n.w for n in layer] or [0])
        for n in layer:
            n.x = x + (w - n.w if n.kind == "in" else 0)
        spans.append((x, x + w))
        x += w
    height = max(n.y + n.h for layer in layers for n in layer) + 80
    width = x + 24
    oy = 50

    def px(k, n, side):  # where a net touches column k, coming from the left (L) or going on (R)
        if hasattr(n, "turn"):  # the extra bend: runs between the net's two vertical lines
            return gaps[k + 1 if side == "L" else k] + n.turn[0 if side == "L" else 1]["track"] * GRID
        if n.kind == "wire":
            return spans[k][1] if side == "L" else spans[k][0]
        return n.x + n.w if side == "L" else n.x

    segs: dict[int, list[str]] = {}
    dots: dict[int, list[tuple]] = {}
    for k in range(len(layers)):
        for ln in links[k]:
            d, i = segs.setdefault(id(ln["net"]), []), id(ln["net"])
            tx = gaps[k] + (ln["track"] or 0) * GRID
            pts = [(px(k - 1, n, "L"), n.y + pin_y[id(n), p]) for n, p in ln["L"]]
            pts += [(px(k, n, "R"), n.y + pin_y[id(n), p]) for n, p in ln["R"]]
            if ln["lo"] == ln["hi"]:
                d.append(f"M{min(p[0] for p in pts)} {ln['lo']}H{max(p[0] for p in pts)}")
                continue
            d.append(f"M{tx} {ln['lo']}V{ln['hi']}")
            for qx, qy in pts:
                d.append(f"M{tx} {qy}H{qx}")
            for y in set(ln["ly"] + ln["ry"]):
                deg = (y in ln["ly"]) + (y in ln["ry"]) + (y > ln["lo"]) + (y < ln["hi"])
                if deg > 2:
                    dots.setdefault(i, []).append((tx, y))
    wires = []
    for net in nets:
        d = segs.get(id(net), [])
        for k, dm in net["dummies"].items():
            if spans[k][0] != spans[k][1]:
                d.append(f"M{spans[k][0]} {dm.y}H{spans[k][1]}")
        w = net["width"]
        extra = "".join(f'<circle cx="{cx}" cy="{cy}" r="{3 if w == 1 else 3.6}"/>' for cx, cy in dots.get(id(net), []))
        drv = net["drv"]
        if w > 1:
            extra += (f'<text class="dim" x="{drv.x + drv.w + 4}" y="{drv.y + pin_y[id(drv), net["pin"]] - 5}">{w}</text>')
        for s, p, lab in net["sinks"]:
            if lab:
                extra += (f'<text class="dim" text-anchor="end" x="{s.x - 3}" y="{s.y + pin_y[id(s), p] - 4}">{escape(lab)}</text>')
        name = net["name"] or (drv.label if drv.kind == "in" else "") or "internal wire"
        name = name.split("[")[0] + f"[{w - 1}:0]" if w > 1 else name
        p = "".join(d)
        wires.append(f'<g class="net{" bus" if w > 1 else ""}"><title>{escape(name)}</title>'
                     f'<path class="hit" d="{p}"/><path d="{p}"/>{extra}</g>')
    cells = "".join(draw_cell(n) for layer in layers for n in layer if n.kind != "wire")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" class="sch" viewBox="0 0 {width} {height}" width="{width}" height="{height}">'
            f'<style>{STYLE}</style><text x="20" y="24" class="cap" font-size="15">{escape(module)}</text>'
            f'<text x="{28 + text_w(module, 15)}" y="24" class="dim">{escape(subtitle)}</text>'
            f'<g transform="translate(0 {oy})">{"".join(wires)}{cells}</g></svg>')


def parameters(module: str, lang: str) -> dict[str, int]:
    """Number parameters (generics) of a module and their defaults, read from the source."""
    folder, ext = LANGS[lang]
    try:
        text = (ROOT / folder / f"{module}{ext}").read_text(encoding="utf-8")
    except OSError:
        return {}
    if lang == "sv":
        head = re.search(r"\bmodule\s+" + module + r"\b\s*#\s*\((.*?)\)\s*\(", text, re.S)
        found = re.findall(r"(\w+)\s*=\s*(\d+)\s*(?:,|$|//|\n)", head.group(1)) if head else []
    else:
        head = re.search(r"\bgeneric\s*\((.*?)\)\s*;", text, re.S | re.I)
        found = re.findall(r"(\w+)\s*:\s*(?:positive|natural|integer)[^;:]*:=\s*(\d+)", head.group(1), re.I) if head else []
    return {k: int(v) for k, v in found}


def summary(nodes) -> str:
    kinds: dict[str, int] = {}
    for n in nodes:
        if n.kind not in ("in", "out", "join"):
            key = {"ff": "register", "op": "operator", "box": "block", "mux": "MUX", "not": "NOT", "buf": "buffer"}.get(n.kind, n.kind.upper())
            kinds[key] = kinds.get(key, 0) + 1
    return ", ".join(f"{v} {k}{'s' if v > 1 and k.islower() else ''}" for k, v in sorted(kinds.items(), key=lambda t: -t[1])) or "wires only"


def make(module: str, lang: str = "sv", view: str = "blocks", params: dict[str, int] | None = None) -> tuple[Path, str]:
    nodes, nets = build(netlist(module, lang, view, params or {}))
    text = summary(nodes)
    if view == "gates":
        text = text.replace("registers", "flip-flops").replace("register", "flip-flop")
    given = "".join(f", {k}={v}" for k, v in (params or {}).items())
    label = {"sv": "SystemVerilog", "vhdl": "VHDL"}[lang]
    svg = render(module, nodes, nets, f"{label}, {'gates' if view == 'gates' else 'blocks'}{given}: {text}")
    path = OUT / f"{module}.{lang}.{view}.svg"
    path.write_text(svg, encoding="utf-8", newline="\n")
    return path, text


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module")
    ap.add_argument("--lang", choices=list(LANGS), default="sv")
    ap.add_argument("--view", choices=["blocks", "gates"], default="blocks")
    ap.add_argument("--param", action="append", default=[], metavar="NAME=VALUE", help="parameter/generic value")
    args = ap.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z]\w*", args.module):
        ap.error("bad module name")
    params = {}
    for p in args.param:
        m = re.fullmatch(r"([A-Za-z]\w*)=(\d+)", p)
        if not m:
            ap.error(f"--param needs NAME=number, got {p}")
        params[m.group(1)] = int(m.group(2))
    try:
        path, text = make(args.module, args.lang, args.view, params)
    except SchematicError as exc:
        print(f"ERROR: {exc}")
        return 1
    print(f"{path.relative_to(ROOT).as_posix()}  ({text})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
