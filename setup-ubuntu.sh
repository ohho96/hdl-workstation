#!/usr/bin/env bash
# Set up the HDL workstation on Ubuntu (24.04 or newer recommended) or Debian. Safe to run again.
#
#   bash setup-ubuntu.sh            install tools, create .venv, add a menu entry, run a quick check
#   bash setup-ubuntu.sh --update   also upgrade the tools
#
# Installs with apt (asks for your password once): verilator, iverilog, ghdl, yosys, gtkwave, z3,
# python3-venv, make, g++. Ubuntu 22.04's Verilator (4.038) is too old for the native Verilator
# simulation; everything else works there.
set -euo pipefail
cd "$(dirname "$0")"
HERE="$(pwd)"

step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }
warn() { printf '\033[33m  %s\033[0m\n' "$1"; }

step "System"
if ! command -v apt-get >/dev/null; then
  echo "This script needs apt (Ubuntu or Debian). On other Linux, install verilator, iverilog, ghdl,"
  echo "yosys, gtkwave, python3 (with venv), make and g++ with your package manager, then run:"
  echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && make lint synth cocotb MODS=counter"
  exit 1
fi
. /etc/os-release 2>/dev/null && echo "  $PRETTY_NAME"

step "HDL tools (apt; skips ones already installed)"
PKGS=(verilator iverilog ghdl yosys gtkwave z3 python3 python3-venv python3-pip make g++)
# ghwdump (reads VHDL waveforms for the viewer and for coverage) is a separate package on newer releases.
if apt-cache show ghdl-tools >/dev/null 2>&1; then PKGS+=(ghdl-tools); fi
# Keep a Verilator built from source (e.g. in /usr/local): apt's copy would be a second, older one.
VL_PATH=$(command -v verilator || true)
if [[ -n "$VL_PATH" ]] && ! dpkg -s verilator >/dev/null 2>&1; then
  echo "  using your own Verilator: $VL_PATH"
  PKGS=("${PKGS[@]:1}")   # verilator is first in the list
fi
MISSING=()
for p in "${PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || MISSING+=("$p"); done
if [[ ${#MISSING[@]} -gt 0 || "${1:-}" == "--update" ]]; then
  sudo apt-get update
  sudo apt-get install -y "${PKGS[@]}"   # also upgrades listed packages that are already installed
else
  echo "  all installed"
fi

# Verilator 5 is needed for --binary/--timing (native Verilator simulation).
VMAJ=$(verilator --version | sed -n 's/^Verilator \([0-9]*\).*/\1/p')
if [[ "${VMAJ:-0}" -lt 5 ]]; then
  warn "Verilator $(verilator --version | awk '{print $2}') is older than 5.0: 'make sim-sv-verilator' will not work."
  warn "Lint, Icarus, GHDL, cocotb, synthesis and HDL Studio are fine. For Verilator 5, use Ubuntu 24.04+."
fi
if ! ghdl --synth --std=08 vhdl/counter.vhd -e counter >/dev/null 2>&1; then
  warn "This GHDL has no built-in synthesis: the VHDL half of the synthesis check will fail."
fi

step "Python packages (.venv)"
[[ -x .venv/bin/python ]] || python3 -m venv .venv
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

step "UVM library for the UVM examples"
.venv/bin/python tools/uvm.py fetch || warn "Could not download it now; 'make uvm' will try again."

step "Tool versions"
verilator --version; yosys -V; iverilog -V 2>&1 | sed -n 1p; ghdl --version | sed -n 1p
.venv/bin/python -c "import cocotb; print('cocotb', cocotb.__version__)"

step "Quick check: lint, synthesis and counter test in both languages"
make lint synth cocotb MODS=counter

step "HDL Studio menu entry"
chmod +x studio.sh setup-ubuntu.sh
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
cat > "$APPS/hdl-studio.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=HDL Studio
Comment=Write, run and debug SystemVerilog and VHDL
Exec="$HERE/studio.sh"
Path=$HERE
Icon=utilities-terminal
Terminal=true
Categories=Development;Electronics;
EOF
echo "  added 'HDL Studio' to the app menu ($APPS/hdl-studio.desktop)"

step "Local AI (optional)"
if command -v ollama >/dev/null; then
  make ai-status || echo "  Ollama is installed but not ready (run: ollama serve)."
else
  echo "  Ollama not installed: use Claude / OpenAI / Gemini in HDL Studio settings,"
  echo "  or install Ollama from https://ollama.com (works with NVIDIA GPUs on Linux)."
fi

printf '\n\033[32mSetup OK.\033[0m Open "HDL Studio" from the app menu, or run ./studio.sh\n'
