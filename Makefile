# Windows: run via hdl.cmd (MSYS2 UCRT64). macOS / Linux: run 'make <target>' (see setup-mac.sh / setup-ubuntu.sh).
BUILD := build
PY    := .venv/bin/python
UNAME := $(shell uname -s 2>/dev/null)
ifneq ($(filter Windows_NT,$(OS))$(findstring MINGW,$(UNAME))$(findstring MSYS,$(UNAME)),)
# Native Verilator can't resolve its built-in /ucrt64/... path; give it a Windows path.
export VERILATOR_ROOT ?= C:/msys64/ucrt64/share/verilator
# Call the binary directly: the Perl 'verilator' wrapper fails to resolve its path on Windows.
VERILATOR := verilator_bin
# Verilator --binary runs $MAKE; MSYS2 UCRT64 names it mingw32-make.
export MAKE
# MSYS2 GCC 16.2 can't link std::string at -Os (Verilator's default); build its C++ at -O2.
VL_OPT := -MAKEFLAGS "OPT_FAST=-O2 OPT_SLOW=-O2 OPT_GLOBAL=-O2"
else
VERILATOR := verilator
VL_OPT :=
endif

# --quiet hides Verilator's report; versions before ~5.024 (e.g. Ubuntu 24.04's 5.020) reject it.
VL_QUIET := $(shell $(VERILATOR) --quiet --version >/dev/null 2>&1 && echo --quiet)

SV_RTL   := $(filter-out sv/tb_%,$(wildcard sv/*.sv))
VHDL_RTL := $(filter-out vhdl/tb_%,$(wildcard vhdl/*.vhd))
WAVE     := gtkwave -S tools/gtkwave_top.tcl

# Knobs (all optional):
#   MODS="uart_rx alu"   modules for cocotb targets (default: all)
#   SEED=1234            replay one random run
#   SEEDS=20             number of random seeds for 'regress'
#   MOD=uart_tx LANG=vhdl  module/language for 'wave'
#   NAME=my_block        name for 'new'
MODS  ?= all
SEEDS ?= 10
LANG  ?= sv
SEED_ARG := $(if $(SEED),--seed $(SEED))

.PHONY: all help lint sim-sv-icarus sim-sv-verilator sim-vhdl cocotb cocotb-sv cocotb-vhdl \
        regress synth coverage formal board-check schematic uvm uvm-fetch new studio ai-status ai-fix ai-port wave wave-sv wave-vhdl clean

all: lint synth sim-sv-icarus sim-sv-verilator sim-vhdl cocotb formal

help:
	@echo "Targets: hdl <target> [VAR=value ...]   (hdl.cmd works in any terminal; .\hdl.ps1 needs PowerShell 7)"
	@echo "  studio         open HDL Studio (editor + run buttons + AI assistant)"
	@echo "  all            lint + synth + counter native sims + every cocotb test (default)"
	@echo "  lint           Verilator -Wall on all SV, GHDL syntax check on all VHDL"
	@echo "  cocotb         all modules, SV (Icarus) then VHDL (GHDL)   [MODS= SEED=]"
	@echo "  cocotb-sv      SV only                                    [MODS= SEED=]"
	@echo "  cocotb-vhdl    VHDL only                                  [MODS= SEED=]"
	@echo "  synth          Yosys: latch check + FF/LUT estimate, SV and VHDL [MODS=]"
	@echo "  formal         prove the rules in the SV designs           [MOD=... or MODS=\"a b\"]"
	@echo "  board-check    build each example for the virtual board and test it [MODS=... LANG=sv|vhdl]"
	@echo "  coverage       run the test, then show what it exercised     MOD=... [LANG=vhdl]"
	@echo "  schematic      draw the circuit as an SVG file            MOD=... [LANG=vhdl VIEW=gates PARAM=WIDTH=2]"
	@echo "  uvm            UVM testbenches (SystemVerilog and Python) [MODS= FLAVOR=sv|py-sv|py-vhdl SEED=]"
	@echo "  regress        random-seed regression, both languages     [MODS= SEEDS=]"
	@echo "  new            create a module skeleton (sv + vhdl + test) NAME=..."
	@echo "  wave           GTKWave with top-level signals shown       MOD=... [LANG=vhdl]"
	@echo "AI ($(AI_MODEL_NOTE)):"
	@echo "  ai-status      check Ollama and the model"
	@echo "  ai-fix         diagnose + fix a failing module, kept only if checks pass  MOD=... [LANG=]"
	@echo "  ai-port        translate to the other language, verified by the shared test  MOD=... TO=vhdl|sv [FORCE=1]"
	@echo "  sim-sv-icarus / sim-sv-verilator / sim-vhdl   counter native testbenches"
	@echo "  clean          delete build/"
	@echo "Modules: $(patsubst cocotb/test_%.py,%,$(wildcard cocotb/test_*.py))"

lint:
	@for f in $(SV_RTL); do echo "verilator lint $$f"; \
	  $(VERILATOR) --lint-only -Wall $(VL_QUIET) $$f || exit 1; done
	ghdl -s --std=08 $(VHDL_RTL)

sim-sv-icarus:
	mkdir -p $(BUILD)/icarus
	iverilog -g2012 -Wall -o $(BUILD)/icarus/tb.vvp sv/counter.sv sv/tb_counter.sv
	cd $(BUILD)/icarus && vvp -N tb.vvp

sim-sv-verilator:
	$(VERILATOR) --binary --timing --assert -j 0 $(VL_OPT) --top-module tb_counter \
	  --Mdir $(BUILD)/verilator sv/counter.sv sv/tb_counter.sv
	cd $(BUILD)/verilator && ./Vtb_counter

sim-vhdl:
	mkdir -p $(BUILD)/ghdl
	cd $(BUILD)/ghdl && ghdl -a --std=08 ../../vhdl/counter.vhd ../../vhdl/tb_counter.vhd \
	  && ghdl -e --std=08 tb_counter && ghdl -r --std=08 tb_counter --wave=tb_counter.ghw

cocotb: cocotb-sv cocotb-vhdl

cocotb-sv:
	$(PY) cocotb/run.py icarus $(MODS) $(SEED_ARG)

cocotb-vhdl:
	$(PY) cocotb/run.py ghdl $(MODS) $(SEED_ARG)

synth:
	$(PY) tools/synth.py $(MODS)

board-check:
	$(PY) tools/board_check.py $(MODS) --lang $(if $(filter command line,$(origin LANG)),$(LANG),both)

formal:
	$(PY) tools/formal.py $(MOD) $(MODS)

coverage:
	@test -n "$(MOD)" || { echo "usage: make coverage MOD=uart_tx [LANG=vhdl]"; exit 2; }
	$(PY) cocotb/run.py $(if $(filter vhdl,$(LANG)),ghdl,icarus) $(MOD)
	$(PY) tools/coverage.py $(MOD) --lang $(if $(filter vhdl,$(LANG)),vhdl,sv)

VIEW ?= blocks
schematic:
	@test -n "$(MOD)" || { echo "usage: make schematic MOD=debounce [LANG=vhdl] [VIEW=gates] [PARAM=WIDTH=2]"; exit 2; }
	$(PY) tools/schematic.py $(MOD) --lang $(if $(filter vhdl,$(LANG)),vhdl,sv) --view $(VIEW) $(foreach p,$(PARAM),--param $(p))

# Not part of 'all': the first run downloads the UVM library and each build takes about half a minute.
uvm:
	$(PY) tools/uvm.py run $(MODS) $(if $(FLAVOR),--flavor $(FLAVOR)) $(SEED_ARG)

uvm-fetch:
	$(PY) tools/uvm.py fetch

regress:
	$(PY) cocotb/run.py icarus $(MODS) --seeds $(SEEDS)
	$(PY) cocotb/run.py ghdl $(MODS) --seeds $(SEEDS)

# ---- local AI (tools/ai.py). LANG is passed only when given on the command line.
AI_MODEL_NOTE := provider set in HDL Studio settings or HDL_AI_PROVIDER
AI_LANG  = $(if $(filter command line environment,$(origin LANG)),--lang $(LANG))
AI_FLAGS = $(if $(THINK),--think) $(if $(ATTEMPTS),--attempts $(ATTEMPTS))  # THINK=1: slower reasoning mode
AI_NEED_MOD = @test -n "$(MOD)" || { echo "usage: make $@ MOD=<module>"; exit 2; }

ai-status:
	$(PY) tools/ai.py status

ai-fix:
	$(AI_NEED_MOD)
	$(PY) tools/ai.py fix $(MOD) $(AI_LANG) $(AI_FLAGS)

ai-port:
	$(AI_NEED_MOD)
	@test -n "$(TO)" || { echo "usage: make ai-port MOD=<module> TO=vhdl|sv [FORCE=1]"; exit 2; }
	$(PY) tools/ai.py port $(MOD) --to $(TO) $(if $(FORCE),--force) $(AI_FLAGS)


studio:
	$(PY) studio/server.py

new:
	@test -n "$(NAME)" || { echo "usage: make new NAME=my_block"; exit 2; }
	$(PY) cocotb/new_module.py $(NAME)

# Waveform of a cocotb run; runs the test first if there is no dump yet.
WAVE_SIM  := $(if $(filter vhdl,$(LANG)),ghdl,icarus)
WAVE_FILE := $(BUILD)/cocotb_$(WAVE_SIM)/$(MOD)/$(MOD).$(if $(filter vhdl,$(LANG)),ghw,fst)
wave:
	@test -n "$(MOD)" || { echo "usage: make wave MOD=uart_tx [LANG=vhdl]"; exit 2; }
	@test -f $(WAVE_FILE) || $(PY) cocotb/run.py $(WAVE_SIM) $(MOD)
	$(WAVE) $(WAVE_FILE) &

wave-sv: sim-sv-icarus
	$(WAVE) $(BUILD)/icarus/tb_counter.vcd &

wave-vhdl: sim-vhdl
	$(WAVE) $(BUILD)/ghdl/tb_counter.ghw &

clean:
	rm -rf $(BUILD) cocotb/__pycache__ cocotb/results.xml
