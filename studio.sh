#!/usr/bin/env bash
# HDL Studio for Linux: run ./studio.sh, or open "HDL Studio" from the app menu after setup.
# Keep the terminal window open while you use the app; close it (or Ctrl+C) to stop.
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  echo "First run: setting up the tools (takes a few minutes)..."
  bash setup-ubuntu.sh || { echo "Setup failed - see above."; read -r -p "Press Enter to close."; exit 1; }
fi
exec .venv/bin/python studio/server.py "$@"
