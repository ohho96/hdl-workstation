#!/usr/bin/env bash
# Set up the HDL workstation on macOS (Apple Silicon or Intel). Safe to run again.
#
#   bash setup-mac.sh            install tools, create .venv, run a quick check
#   bash setup-mac.sh --update   also upgrade the tools
#
# Installs with Homebrew: verilator, icarus-verilog, ghdl, yosys, z3, python, make; GTKWave (optional).
set -euo pipefail
cd "$(dirname "$0")"

step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }

step "Homebrew"
if ! command -v brew >/dev/null; then
  echo "Homebrew is not installed. Install it from https://brew.sh (one command in Terminal), then run this again."
  exit 1
fi
brew --version | head -1

step "HDL tools (skips ones already installed)"
PKGS=(verilator icarus-verilog ghdl yosys z3 python@3.13 make)
for p in "${PKGS[@]}"; do
  if brew list --formula "$p" >/dev/null 2>&1; then
    [[ "${1:-}" == "--update" ]] && brew upgrade "$p" || echo "  $p: installed"
  else
    brew install "$p"
  fi
done
if ! brew list --cask gtkwave >/dev/null 2>&1 && ! command -v gtkwave >/dev/null; then
  echo "  Installing GTKWave (waveform viewer). If this fails, everything else still works."
  brew install --cask gtkwave || echo "  GTKWave could not be installed; the Waveform button will not work."
fi

step "Python packages (.venv)"
PY="$(brew --prefix python@3.13)/bin/python3.13"
[[ -x .venv/bin/python ]] || "$PY" -m venv .venv
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

step "UVM library for the UVM examples"
.venv/bin/python tools/uvm.py fetch || echo "  Could not download it now; 'make uvm' will try again."

step "Tool versions"
verilator --version; yosys -V; iverilog -V 2>&1 | sed -n 1p; ghdl --version | sed -n 1p
.venv/bin/python -c "import cocotb; print('cocotb', cocotb.__version__)"

step "Quick check: lint, synthesis and counter test in both languages"
make lint synth cocotb MODS=counter

chmod +x studio.command setup-mac.sh
step "Local AI (optional)"
if command -v ollama >/dev/null; then
  make ai-status || echo "  Ollama is installed but not ready (start the Ollama app)."
else
  echo "  Ollama not installed: use Claude / OpenAI / Gemini in HDL Studio settings, or install Ollama from ollama.com."
fi

printf '\n\033[32mSetup OK.\033[0m Double-click studio.command in Finder (or run ./studio.command) to open HDL Studio.\n'
