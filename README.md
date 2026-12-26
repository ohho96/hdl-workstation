# HDL workstation (SystemVerilog + VHDL, Windows 11)

Open-source simulation setup on native Windows through MSYS2 (UCRT64), with a small library of common digital blocks. Each block is written twice, once in SystemVerilog and once in VHDL-2008, with the same ports and behavior, and one cocotb (Python) test verifies both versions.

## Module library

Sixteen examples in learning order. HDL Studio groups them the same way (`studio/catalog.json`).

| Module | What it is | What the test checks |
|---|---|---|
| **Beginner** | | |
| `seven_seg` | Hex digit to 7-segment display | All 16 digits against a list of lit segments |
| `ripple_adder` | Adder built from a chain of full adders | Every input combination at 4 bits |
| `alu` | Combinational ALU: ADD, SUB, AND, OR, XOR, SLT, SHL, SHR, plus zero/carry flags | Every op on corner operands (0, 1, max, sign bit), 2,000 random vectors |
| `counter` | Up-counter with enable and a wrap pulse | Matches a model under random enable, reset mid-count |
| `shift_reg` | Shift register with parallel load | A byte out and a byte in at the same time; random load/shift against a model |
| **Intermediate** | | |
| `pwm` | Pulse-width modulator (LED dimmer) | Measures every duty value; duty changes mid-period never disturb the pulse |
| `edge_detect` | 2-flop synchronizer plus rise/fall pulses | 100 input changes at random sub-clock times give exactly one pulse each; latency is 2 cycles |
| `debounce` | Push-button debouncer | Random bounces are ignored; the output changes once, on the exact cycle |
| `gray_counter` | Counter with a Gray-code output | Exactly one bit changes per step; all codes are visited |
| `lfsr` | 8-bit maximal-length LFSR with load | Matches a model each step, visits all 255 states, load and hold |
| `traffic_light` | Traffic lights for a crossing: FSM with a timer | Exact sequence and durations; the two roads never both leave red |
| **Advanced** | | |
| `rr_arbiter` | Round-robin arbiter | Random requests against a model; nobody waits more than N-1 cycles |
| `sync_fifo` | Single-clock FIFO, first-word fall-through | Random traffic vs. a queue model; must reach full, empty, overflow and underflow attempts; reset with data inside |
| `uart_tx` | UART transmitter, 8N1 | A Python receiver decodes every frame; back-to-back frames; frame lasts exactly 10 bit times |
| `uart_rx` | UART receiver, 8N1, framing-error detect | A Python transmitter sends back-to-back bytes; a bad stop bit raises `rx_err` and recovers; a short glitch is ignored |
| `spi_master` | SPI master, mode 0, 8 bits | A Python SPI device swaps bytes with it; checks `sclk`/`cs_n` cycle by cycle |

The bigger blocks (UART, SPI, traffic light) use two-process FSMs and have the design notes (interface, FSM, CDC) in their file headers. `counter` also has native self-checking testbenches in each language (`sv/tb_counter.sv`, `vhdl/tb_counter.vhd`) as examples of a testbench without cocotb.

## Installed tools

| Tool | Version | Use |
|---|---|---|
| Verilator | 5.054 | SV lint + fast compiled simulation (`--binary --timing`) |
| Icarus Verilog | 13.0 | SV event-driven simulation, cocotb backend |
| GHDL (LLVM) | 6.1.0 | VHDL-2008 analysis/simulation, cocotb backend |
| Yosys | 0.66 | Synthesis check: latches, flip-flop/LUT estimate (VHDL via GHDL `--synth`) |
| GTKWave | 3.3.128 | Waveforms (VCD, FST, GHW) |
| cocotb | 2.1.0 | Python testbenches (in `.venv`) |
| GCC / make / Python | 16.2 / 4.4.1 / 3.14 | MSYS2 UCRT64 |

Everything lives in `C:\msys64`. Tools run from the **MSYS2 UCRT64** shell (Start menu), or from PowerShell through `hdl.ps1`.

**New or reinstalled machine:** `.\setup.ps1` installs MSYS2, the packages and the Python environment, then runs a quick check. It's safe to run again, and only installs what's missing. `.\setup.ps1 -Update` also upgrades every MSYS2 package. After an upgrade, rerun `.\hdl.ps1`: a newer GCC or Verilator can bring new problems like the `-Os` one below.

## HDL Studio (the app)

**Double-click `studio.cmd`** (or run `hdl studio`). A window opens with everything in one place:

| Area | What it does |
|---|---|
| **Modules** (left) | Your designs. **+ New** creates a module that already works, in both languages, with a test. A dot shows the last result: green passed, red failed. |
| **Editor** (middle) | Tabs for the SystemVerilog file, the VHDL file and the test, with syntax colours. **Ctrl+S** saves. |
| **Schematic** (tab) | Draws the circuit your code describes. See [Schematics](#schematics). |
| **UVM (SV)**, **UVM (Python)** (tabs) | The UVM testbenches, for modules that have them (`alu`, `sync_fifo`). **▶ Run** on these tabs, or the **UVM** button, runs them. See [UVM examples](#uvm-examples). |
| **Board** (tab) | A virtual board: the design's ports become switches, buttons, LEDs and displays, and it runs live. See [Virtual board](#virtual-board). |
| **Prove** (button) | Formal verification: checks the rules written in the design for every possible input. See [Formal verification](#formal-verification). |
| **Coverage** (button) | Runs the test, then shows which lines, branches, bits and states it exercised. See [Code coverage](#code-coverage). |
| **Waves** (tab) | The signals of the last run over time. See [Waveforms in HDL Studio](#waveforms-in-hdl-studio). |
| **Run buttons** (top) | **▶ Run** (Ctrl+Enter) saves, then runs Check → Synthesize → Test, and stops at the first failure. Each step can also run on its own. **Waveform** runs the test and shows its waves. |
| **Output** (bottom) | What the tools printed. Red `file:line` links jump to the line, and failing lines are marked in the editor. |
| **AI assistant** (right) | Chat about your code. **Explain the error**, **Fix it (verified)** (the change is kept only if all three steps pass), **Translate** to the other language (verified the same way), and **Write code for me**. Complete files in a reply get a **Put in tab** button. |
| **Errors** (top right) | Every failed step is saved automatically, and marked fixed when that step passes again. From here you can reopen an error, ask the AI about it, or **Copy for Claude Code** to fix it later. |
| **AI settings** | Choose **Local AI** (free, private, runs on your GPU) or **Claude**, **OpenAI** or **Gemini**. Those three need an API key from the company's website and are billed by it. |

Keep the black "HDL Studio server" window open while you use the app; closing it stops the app. The app only accepts connections from this PC.

**Privacy:** with a cloud AI, the open module, its test and the last output are sent to that company whenever you use the assistant. Keys are stored in `%USERPROFILE%\.hdl-studio\settings.json`, outside the project, so they never reach GitHub. Instead of saving a key in the app, you can set the `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `GEMINI_API_KEY` environment variable.

**Saved errors** are kept in the `errors/` folder (not uploaded to GitHub). Each one is a readable `.md` file with the tool output and the source at the time of the failure. To get help with one later, tell Claude Code: *"Fix the saved error in errors/<name>.md"*.

## macOS

Everything above also works on a Mac (Apple Silicon or Intel):

1. Install [Homebrew](https://brew.sh) if you don't have it.
2. In Terminal, in this folder: `bash setup-mac.sh`. This installs Verilator, Icarus, GHDL, Yosys, Python and GTKWave, then runs a quick check.
3. **Double-click `studio.command`** in Finder to open HDL Studio. The first time, macOS may say it's from an unidentified developer: right-click it, choose **Open**, then **Open** again.

From Terminal, use `make <target>` wherever this README says `hdl <target>` (for example `make cocotb MODS=uart_tx`). On a Mac, local AI needs [Ollama](https://ollama.com) and a model small enough for your Mac's memory. Otherwise choose Claude, OpenAI or Gemini in **AI settings**.

## Ubuntu (Linux)

Everything above also works on Ubuntu 24.04 or newer, and on Debian:

1. Get the project: `git clone https://github.com/ohho96/hdl-workstation.git && cd hdl-workstation`
2. Run `bash setup-ubuntu.sh`. It installs Verilator, Icarus, GHDL, Yosys, GTKWave and Python with `apt` (it asks for your password once), sets up the Python environment, runs a quick check, and adds **HDL Studio** to your app menu.
3. Open **HDL Studio** from the app menu, or run `./studio.sh`. The app opens in its own window if Chrome, Chromium, Edge or Brave is installed. Otherwise it opens in a tab of your default browser.

In a terminal, use `make <target>` wherever this README says `hdl <target>`. On **Ubuntu 22.04**, everything works except `make sim-sv-verilator`, because its Verilator (4.038) is too old for Verilator's own simulator. The setup script warns you about this. For the local AI on Linux, install [Ollama](https://ollama.com), which uses an NVIDIA GPU, or choose Claude, OpenAI or Gemini in **AI settings**.

## Run

Use `hdl <target>` from any terminal in this folder (`hdl.cmd`). `.\hdl.ps1` does the same thing, but only in PowerShell 7: on this PC, Windows PowerShell 5.1 blocks unsigned scripts (`AllSigned`), and `hdl.cmd` isn't affected by that.

`.\hdl.ps1 help` lists every target and the modules it found.

```powershell
.\hdl.ps1                          # everything: lint, synth, counter native sims, all cocotb tests, formal
.\hdl.ps1 lint                     # Verilator -Wall on every SV file, GHDL on every VHDL file
.\hdl.ps1 cocotb                   # all modules, SV (Icarus) then VHDL (GHDL)
.\hdl.ps1 cocotb-vhdl MODS=uart_rx # one module, one language
.\hdl.ps1 cocotb MODS="alu lfsr"   # a few modules
.\hdl.ps1 synth                    # latch check + FF/LUT estimate, both languages
.\hdl.ps1 formal                     # prove the rules in the SV designs (MOD=sync_fifo for one)
.\hdl.ps1 board-check                # build each example for the virtual board and test it
.\hdl.ps1 coverage MOD=sync_fifo    # what the test exercised (add LANG=vhdl for VHDL)
.\hdl.ps1 schematic MOD=debounce    # draw the circuit (add VIEW=gates for gates)
.\hdl.ps1 uvm MODS=alu             # UVM testbenches, SystemVerilog and Python
.\hdl.ps1 regress SEEDS=50         # 50 fresh random seeds per module, both languages
.\hdl.ps1 cocotb-sv MODS=sync_fifo SEED=1367781027   # replay one seed
.\hdl.ps1 wave MOD=uart_tx         # GTKWave, signals already shown (runs the test if needed)
.\hdl.ps1 wave MOD=uart_tx LANG=vhdl
.\hdl.ps1 new NAME=pwm             # new module skeleton (sv + vhdl + test), passes from the start
.\hdl.ps1 clean
```

Each cocotb run ends with a per-module summary table. Any failure makes the command exit nonzero, so the targets work in scripts and CI.

**Random seeds.** By default each test uses a fixed seed, so runs repeat exactly. `regress` uses fresh seeds to find bugs the fixed traffic misses. A failing seed is printed with the command to replay it, and every test logs its seed at the start.

**Synthesis check.** `synth` runs each module through Yosys: SystemVerilog directly, VHDL after GHDL converts it. It reports:

```
        module         lang    FFs  LUTs  latches  check
  PASS  sync_fifo      sv      138   145        0  ok
  PASS  sync_fifo      vhdl    138   141        0  ok
  PASS  uart_rx        sv       30    26        0  ok
  ...
```

- **latches**: any latch fails the check, with the file and line. Usually an `always_comb` or `process` is missing a default or an `else`.
- **check**: Yosys finds combinational loops, multiple drivers and undriven signals.
- **FFs / LUTs**: a generic estimate with 4-input LUTs (`python tools/synth.py --lut 6` for 6-input). Real FPGA tools will differ somewhat. State machines keep the encoding you wrote, so the counts reflect your RTL.
- **SV vs VHDL**: the two versions of a module should need the same number of flip-flops. A difference is printed as a NOTE, and usually means they don't describe the same registers.

Modules are synthesized with their HDL default parameters (e.g. FIFO DEPTH=16), not the test values. Netlists and logs go in `build/synth/<lang>/`.

**Waveforms.** `wave` loads `tools/gtkwave_top.tcl`, which adds the top module's signals (clock and reset first), rejoins the buses that GHDL dumps as single bits, hides parameters, and zooms to fit.

## Waveforms in HDL Studio

The **Waves** tab shows how every signal changed during the last test or UVM run, without leaving the app. Each run records a waveform, so there's nothing to turn on.

- When a test fails, the red bar has a **Show in waves at …** button. It opens the waves at the moment of the failure, marked with a red dashed line.
- Click to place the cursor: the value of each signal at that time is shown next to its name. **←** and **→** jump to the previous or next change of the selected signal; **↑** and **↓** select another signal.
- Ctrl+wheel (or the wheel over the time scale) zooms, dragging moves along, **Fit** shows the whole run.
- Buses are shown in hex, decimal, signed decimal or binary. State machines show their state names, in both languages.
- **Signals...** adds internal signals, or the testbench's, and the × next to a name hides it. Your choice is remembered per module.
- The list at the top left picks which run to show: the SystemVerilog or VHDL test, or a UVM run.
- **GTKWave** opens the same file in GTKWave, which has more tools (analog view, signal search, saving a layout).

`tools/waves.py` reads the files: VCD directly, FST through `fst2vcd` and GHW through `ghwdump`, which come with GTKWave and GHDL (tested on Windows; on macOS and Ubuntu the tab tells you if one of them is missing). Waveforms with more than 1.5 million changes are too slow to draw in the page, so they're left to GTKWave. From the command line, `hdl wave MOD=uart_tx` still opens GTKWave.

## Virtual board

Open the **Board** tab and press **Build board**. The design's ports become controls you can use while it runs:

| Port | On the board |
|---|---|
| the clock (`clk`) | **Run** / **Pause**, **Step** (any number of cycles) and a speed from 1 to 1,000,000 cycles per second |
| the reset (`rst_n`) | a red **Reset** button, active while held; the board resets the design when it starts |
| a 1-bit input | a switch |
| a wider input | one switch per bit, plus a box to type the number |
| a 1-bit output | an LED, with a count of how often it went from 0 to 1, so one-cycle pulses aren't missed. A fast-changing output glows at the share of the time it was on, so a PWM output dims. |
| a wider output | a row of LEDs and the value in hex and decimal (signed too, when that differs) |

Some examples get special parts: a 7-segment digit (`seven_seg`), two traffic lights (`traffic_light`), a text box that sends characters through `uart_tx` and reads the serial line back as text, a text box that sends characters into `uart_rx`, a bouncy button (`debounce`), a duty slider (`pwm`), one-cycle **Pulse** buttons (`sync_fifo`), and `spi_master` with `miso` wired to `mosi`, so each byte comes back.

- **● Record** saves the signals while the board runs, and **Show in waves** opens them in the Waves tab. A recording stops by itself after 200,000 cycles, so the file stays quick to open.
- **Parameters** appear in the bar: change one (say `STABLE_CYCLES=4` on `debounce`) and press **Build board** again. The board also asks for a rebuild when the file has changed since it was built.
- **VHDL** runs as GHDL synthesizes it, which is what an FPGA would run. Simulation-only code, such as `report`, is left out.
- **Your own modules** get a board automatically, from their ports. To choose the parts, add `board/<module>.json`:

```json
{
  "speed": 100,
  "params": { "CLKS_PER_BIT": 4 },
  "note": "Shown above the board.",
  "ports": {
    "noisy":   { "widget": "button", "bounce": 30 },
    "start":   { "widget": "pulse" },
    "duty":    { "widget": "slider" },
    "op":      { "widget": "choice", "choices": ["ADD", "SUB"] },
    "seg":     { "widget": "seven_seg" },
    "light":   { "widget": "traffic", "label": "Main road" },
    "tx":      { "uart": "CLKS_PER_BIT" },
    "rx":      { "widget": "uart_in", "uart": "CLKS_PER_BIT" },
    "rx_data": { "capture": "rx_valid", "text": true },
    "miso":    { "widget": "loop", "from": "mosi" }
  }
}
```

`button` is high while held (`bounce`: it bounces for that many cycles, like a real switch); `pulse` is high for one clock cycle per press; `uart` decodes an output, or drives an input, as a serial line with that parameter's clocks per bit; `capture` lists the output's value on every cycle where another output is 1. The `uart_tx` layout also shows the `extras` entry for its send box.

How it works: `tools/board.py` reads the ports with Yosys (VHDL goes through `ghdl --synth` first), writes a small C++ program around the Verilator model, and compiles it, which takes about 3 s. HDL Studio keeps the program running and sends it short commands: set an input, run N cycles, read the outputs. The commands are listed at the top of `tools/board.py`, and `python tools/board.py try <module>` lets you type them yourself. `tools/board_check.py` builds every example in both languages and checks known answers (the digits, counting, a UART byte round trip, the arbiter taking turns, and so on).

## Formal verification

A test tries some inputs. Formal verification tries all of them. You write **rules** that must always hold, and the solver either proves that nothing can break them, or finds the shortest sequence of inputs that does. Press **Prove** in HDL Studio, or run `hdl formal` (`MOD=sync_fifo` for one module).

Six designs come with rules: `counter`, `gray_counter`, `rr_arbiter`, `sync_fifo`, `traffic_light` and `uart_tx`. For example:

| Design | Some of its rules | Goals |
|---|---|---|
| `sync_fifo` | count never above DEPTH; `full` and `empty` mean what they say; a value written comes out unchanged | fill it, then empty it |
| `rr_arbiter` | never two grants; only to a requester; nobody waits N cycles or more | the last in line is served |
| `traffic_light` | one road is always red; green is never followed straight by red | every green and yellow phase |
| `uart_tx` | idle line high; start bit low, stop bit high; a frame is exactly 10 bits | send one byte |

Each rule comes out **proven** (holds for every input sequence), **broken** (with a waveform of the shortest failure: **Show in waves**, and the error is saved in **Errors**), or **not proven** (see below). Each **goal** (`cover`) comes with a waveform of inputs that reach it, which is a quick way to see how a design behaves without writing a test.

The rules are at the end of the SystemVerilog file, in a block that simulators and synthesis skip:

```systemverilog
`ifdef FORMAL
  // FORMAL_PARAMS: DEPTH=4 WIDTH=2     small parameters keep the proof fast
  // FORMAL_DEPTH: 14                   clock cycles to search (default 20)
  logic f_past_valid = 1'b0;            // so $past() is only used once it has a value
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);              // start in reset

  always @(posedge clk) begin
    if (rst_n) begin
      a_no_overflow: assert (count <= DEPTH);   // a rule: name, colon, assert
    end
    if (f_past_valid && rst_n && $past(rst_n)) begin
      a_full_blocks: assert (!($past(full) && $past(wr_en) && !$past(rd_en)) || count == $past(count));
    end
    c_full: cover (rst_n && full);              // a goal: show me inputs that get here
  end
`endif
```

Things to know:

- **Write rules inside `always @(posedge clk)`**, as above. The free Yosys doesn't accept the `assert property (@(posedge clk) a |-> b)` style. `$past(x)` is the value of `x` one clock earlier; "a implies b" is written `!a || b`.
- **Name every rule and goal** (`a_name:`, `c_name:`): the report and the links use the names.
- **Not proven** means nothing broke within `FORMAL_DEPTH` cycles, but the proof didn't close. The proof checks that any run of good cycles leads to another good one, and it can start from states the design never really reaches. The fix is a **helper rule** that says which states are real, such as `a_state_valid: assert (state_q <= S_RED_TO_NS);` in `traffic_light`, or `a_timing` in `uart_tx`. Helper rules are proven too, so they can't hide a bug.
- **A broken rule can be the rule's fault.** A first version of the `uart_tx` frame rule was rejected by the solver: it forgot that the frame counter only means something while sending. Read the waveform before changing the design.
- **Proven is for the parameters shown** (for example DEPTH=4). Small values keep the proof quick and catch the same logic bugs as large ones.
- **New modules** (**+ New**) come with two starter rules and a goal to edit.
- SystemVerilog only: the free Yosys can't read VHDL rules.

How it works: Yosys reads the design with its rules (`read_verilog -formal`) and writes it as logic equations. `yosys-smtbmc`, which comes with Yosys, asks the Z3 solver three things: is there a break within N cycles (bounded model check), do N good cycles always lead to a good one (induction, which makes the proof complete), and which inputs reach each goal. `tools/formal.py` runs this and writes `build/formal/<module>/`. It's the same method as SymbiYosys, which isn't packaged for Windows, so nothing extra is installed. As a check of the checker, 14 bugs were planted across the six designs, and each one broke a rule.

## Code coverage

A passing test only shows that nothing went wrong on the inputs it tried. Coverage shows how much of the design those inputs reached. Press **Coverage** in HDL Studio (or run `hdl coverage MOD=sync_fifo`): it runs the test, then measures:

| Measure | Question it answers | Languages |
|---|---|---|
| **Lines run** | Did every line of code run at least once? | SystemVerilog |
| **Branches and conditions** | Did every `if` go both ways, every `case` item happen, every condition such as `wr_en && !full` come out both true and false? | SystemVerilog |
| **Bits toggled** | Did every bit of every signal go both 0→1 and 1→0? | both |
| **States visited** | Did each state machine reach every state? | both |

In the editor, line numbers turn green (ran, with the count on hover), red (never ran) or yellow (a branch or condition there only went one way). The report under the output lists every gap with a link to its line. The colours go away while you edit, because the line numbers move.

Reading the gaps:

- A red `default:` in a `case` that already lists every state is normal: it can't happen, and it's there for safety.
- `rst_n` not toggling both ways means the test only reset the design at the start. Resetting in the middle of operation is a common source of bugs, so it's worth testing.
- A test can reach every line and still miss things: a FIFO test that never fills the FIFO reaches all lines (they're mostly `assign`), but `full` never changes and its condition only goes one way. That's why there are four measures.
- Coverage says what the test reached, not whether the outputs were right. That's still the test's job.

How it works: Icarus and GHDL, which run the tests, can't count lines (GHDL can only with its GCC back end, not this one). So `tools/coverage.py` plays the inputs that the test drove, recorded in the waveform, back into a Verilator build of the same SystemVerilog design with coverage turned on. It also compares the design's outputs in the replay with the original run, and warns if they differ, so a replay that went differently isn't trusted. Toggle and state coverage are read from the waveform directly, which is why they work for VHDL too. Results go to `build/coverage/`.

## Schematics

The **Schematic** tab in HDL Studio (or `hdl schematic MOD=debounce`) draws any module, from either language:

- **Blocks** shows what the code describes: registers, adders, comparators, multiplexers, memories.
- **Gates** shows what synthesis makes of it: AND, OR, XOR, NOT, MUX and flip-flops.

Signals run left to right. Thick wires are buses, with their width next to them. Clock and reset are written on the registers instead of being wired. Point at a wire or part for its name; in the SystemVerilog view, click a part to jump to the line that made it. Drag to move, Ctrl+wheel to zoom.

Gate drawings grow quickly with width. Set a small value in the parameter boxes (for example `WIDTH` 2 on `ripple_adder`) to get one you can follow; your file isn't changed. **Save SVG** saves the picture. On the command line: `hdl schematic MOD=ripple_adder VIEW=gates PARAM=WIDTH=2`, written to `build/schematic/`.

`tools/schematic.py` does the drawing itself from the Yosys netlist, so nothing extra is installed. Drawings over 700 cells are refused, because nobody could read them.

## UVM examples

UVM is the standard way companies build testbenches for large chips. There are two examples, each in two versions with the same structure, so you can compare them side by side:

| | `alu` (start here) | `sync_fifo` |
|---|---|---|
| **Shows** | Sequence, driver, monitor, agent, scoreboard, coverage, factory override | Two agents, virtual sequence, scoreboard with memory, reset in the middle |
| **SystemVerilog** | `uvm/alu_uvm.sv` | `uvm/sync_fifo_uvm.sv` |
| **Python** (pyuvm) | `uvm/alu_uvm.py` | `uvm/sync_fifo_uvm.py` |

- The **SystemVerilog** version uses the official Accellera UVM 2020.3.1 library and runs on Verilator. Building takes about half a minute; after that, a rerun without changes starts at once.
- The **Python** version uses [pyuvm](https://github.com/pyuvm/pyuvm) on cocotb. It starts in seconds and tests the VHDL design too.

```powershell
.\hdl.ps1 uvm                              # all of them
.\hdl.ps1 uvm MODS=alu FLAVOR=sv SEED=42   # FLAVOR: sv, py-sv or py-vhdl
```

To write your own, copy `uvm/alu_uvm.sv` to `uvm/<module>_uvm.sv` (or the `.py` file). Classes named `*_test` are run automatically.

`setup` downloads the library (0.7 MB, checked against a fixed checksum) into `third_party/`, which isn't uploaded to GitHub, and installs the Z3 solver, which `randomize()` with constraints needs. UVM support in Verilator is recent: this was tested with 5.054 on Windows. The version in Ubuntu 24.04 (5.020) is probably too old for the SystemVerilog version; the Python version doesn't need Verilator.

## AI from the command line

The same verified AI features work from the terminal. They use the provider chosen in HDL Studio's settings, local [Ollama](https://ollama.com) by default, or whatever `HDL_AI_PROVIDER` (`ollama`, `anthropic`, `openai`, `gemini`) and `HDL_AI_MODEL` specify.

```powershell
hdl ai-status                      # Ollama running? model loaded? how much is on the GPU
hdl ai-fix MOD=uart_tx             # diagnose a failing module and fix it, verified
hdl ai-fix MOD=uart_tx LANG=sv     # one language only
hdl ai-port MOD=pwm TO=vhdl        # write vhdl/pwm.vhd from sv/pwm.sv, verified
hdl ai-port MOD=pwm TO=sv FORCE=1  # replace an existing file (backed up, restored on failure)
```

- **`ai-fix`** reruns lint, synthesis and the cocotb test. It gives the model the real failure output plus the RTL and test with line numbers, then applies the corrected file the model returns. **The change is kept only if lint, synthesis and the test then pass**; otherwise it's reverted, and the model retries with the new failure (3 attempts, `ATTEMPTS=n`). Originals are backed up in `build/ai/backup/`.
- **`ai-port`** translates a module to the other language using the house style, with an existing module pair as the example. It accepts the result only when it passes lint, has **the same flip-flop count** as the source in synthesis, and passes **the shared cocotb test**. If all attempts fail, the last one is saved in `build/ai/<module>.attempt.*` and nothing in `sv/` or `vhdl/` changes.

**Model:** `qwen3.6:latest` (36B mixture-of-experts, Q4), already installed. About 14 GB of it sits on the GPU and the rest in system RAM. Once it's loaded it reads about 1,000 tokens/s and writes about 80 tokens/s, so a typical attempt takes 15–30 s. Loading takes about 50 s, and the model then stays loaded for 30 minutes. To try another model: `$env:HDL_AI_MODEL = "<name>"`.

**What testing showed** (so you know what to expect):

| Task | Result |
|---|---|
| Port `sync_fifo` SV → VHDL | Passed on attempt 1 (14 s) |
| Port `uart_rx` SV → VHDL | Passed on attempt 2: it fixed its own lint error |
| Fix an injected off-by-one bit bug in `uart_tx.sv` | Fixed on attempt 3; failed all 3 before the test reported the bit pattern |
| Free-form explanation of a failure | **Wrong** (blamed a harmless warning; reasoned itself out of the right answer) |
| Free-form code review | **Wrong** on all 6 points it raised |

That's why only verified features are offered: the tools decide whether the AI was right. Two things made a big difference:
- **Failure messages that state the evidence.** `tb_util.assert_bytes_equal` names patterns like "each bit arrives one slot late". Clear test messages help the AI as much as they help you.
- **Writing down gotchas in the model's instructions** (`CONVENTIONS` in `tools/ai.py`). The VHDL "`use` clauses apply only to the next design unit" rule turned a failed port into a first-try pass.

`THINK=1` turns on the model's reasoning mode. It's slower, capped at 8,000 tokens, and in testing it often used the whole cap without answering, so it's off by default.

## VS Code

Open the `hdl-workstation` folder in VS Code.

- It offers to install the recommended extensions: SystemVerilog and VHDL highlighting, a VHDL language server, and Python.
- Tasks call `hdl.cmd`, so they work in either PowerShell version.
- **Ctrl+Shift+B** runs lint. **HDL: synthesis check** runs `synth`. **Ctrl+Shift+P → Tasks: Run Task → HDL: …** runs tests, regressions, waveforms, the new-module scaffold, **AI fix** or **AI port**, with a module picker.
- Errors from Verilator, Icarus, GHDL, Yosys and failed cocotb assertions show up in the **Problems** panel. Click one to jump to the line.

## Adding a module

```powershell
.\hdl.ps1 new NAME=my_block
```

This creates `sv/my_block.sv`, `vhdl/my_block.vhd` and `cocotb/test_my_block.py`: a register with enable that already passes in both languages. It also adds the module to the VS Code pickers. Replace the logic, keeping port names the same in both languages, because one Python test drives either. Then extend the test. Set `PARAMS = {...}` in the test file for the parameters/generics to test with.

Modules are found automatically from `cocotb/test_*.py`, so there's no list to edit. A module with only an SV or only a VHDL version is skipped for the other language.

Test helpers in `cocotb/tb_util.py`: `start_and_reset(dut)` starts the clock and resets the design, `make_rng(dut, default_seed)` returns a seeded random generator, and `param("NAME", default)` reads a parameter value.

## Layout

```
sv/<module>.sv           SystemVerilog RTL (async active-low reset throughout)
vhdl/<module>.vhd        VHDL-2008 twin, same ports
cocotb/test_<module>.py  one Python test for both languages (+ PARAMS)
cocotb/tb_util.py        clock/reset, seed and parameter helpers
cocotb/run.py            runner: python cocotb/run.py icarus|ghdl [modules] [--seed N | --seeds N]
cocotb/new_module.py     module scaffold
tools/gtkwave_top.tcl    GTKWave startup script
tools/synth.py           Yosys synthesis check
tools/formal.py          formal verification (Yosys + yosys-smtbmc + Z3)
tools/board.py           virtual board: builds a live Verilator model of a module
tools/board_check.py     tests every example on the virtual board
board/<module>.json      optional board layouts (which parts to show)
tools/coverage.py        code coverage (replays the test's inputs into Verilator)
tools/waves.py           reads waveform files for HDL Studio's Waves tab
tools/schematic.py       schematic drawings (Yosys netlist to SVG)
tools/uvm.py             UVM runner and library download
tools/ai.py              AI fix / port, verified by the tools
tools/llm.py             one interface to Ollama, Claude, OpenAI, Gemini
studio/                  HDL Studio app (server.py + static/ page)
studio.cmd               double-click to start HDL Studio
errors/                  saved failures (local only)
uvm/<module>_uvm.sv      UVM testbench, SystemVerilog
uvm/<module>_uvm.py      UVM testbench, Python (pyuvm)
third_party/             UVM library (downloaded, not in git)
sv/tb_counter.sv         native SV testbench example (reference model, scoreboard, SVA)
vhdl/tb_counter.vhd      native VHDL testbench example
setup.ps1, requirements.txt   reinstall the toolchain
.vscode/                 tasks, problem matchers, recommended extensions
Makefile, hdl.cmd, hdl.ps1   targets / launchers (hdl.cmd works in any terminal)
```

## Windows workarounds (already handled in Makefile / run.py)

- **Verilator wrapper:** the Perl `verilator` script can't resolve its own path on Windows. The Makefile calls `verilator_bin` directly and sets `VERILATOR_ROOT=C:/msys64/ucrt64/share/verilator`.
- **Verilator make:** `--binary` runs `$MAKE`, which is `mingw32-make` here, so the Makefile exports it.
- **GCC 16.2 `-Os` bug:** MSYS2 GCC 16.2 fails to link `std::string` at `-Os`, which is Verilator's default. C++ builds at `-O2` instead (`VL_OPT`).
- **cocotb + GHDL:** the VPI DLL needs `libghdlvpi.dll` (in `ucrt64\lib`) and cocotb's `libs` on PATH. `run.py` sets both, and runs from the build folder because that's where GHDL puts its executable.

## Limits

- **No mixed-language simulation.** SV and VHDL simulate separately. For mixed designs, use a vendor simulator (AMD Vivado xsim, or Questa-Intel FPGA Starter).
- **Partial SV support.** Icarus doesn't support concurrent SVA, so assertions (in `tb_counter.sv` and `sync_fifo.sv`) are skipped under `__ICARUS__`. Verilator checks them in `sim-sv-verilator` and lints them in every module. Yosys's open-source parser doesn't accept concurrent SVA either, so they're also wrapped in `` `ifndef SYNTHESIS `` (the formal rules use a style it does read; see [Formal verification](#formal-verification)). Icarus also rejects `?:` between enum values, so the FSMs use `if`/`else` there, and it can't run UVM: the SystemVerilog UVM examples use Verilator.
- **cocotb runs on Icarus and GHDL only.** cocotb 2.1 doesn't build its Verilator library on Windows, so Verilator runs only the native `tb_counter` testbench, the SystemVerilog UVM examples and the coverage replay. The FIFO's SVA assertions therefore run only in its UVM test (`hdl uvm MODS=sync_fifo`). The cocotb FIFO test checks the same rules (count never exceeds DEPTH, full and empty are never both high) through its model.
- **Virtual board: one clock, ports up to 64 bits.** A design with several clocks, or a wider port, can't go on the board. One board runs at a time.
- **No NVC or Surfer.** They aren't in MSYS2 or winget. You can install them from their own release pages.

## License

MIT. See [LICENSE](LICENSE).
