#!/usr/bin/env bash
# HDL Studio for macOS: double-click in Finder. Keep the Terminal window open while you use the app.
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  echo "First run: setting up the tools (takes a few minutes)..."
  bash setup-mac.sh || { echo "Setup failed - see above."; read -r -p "Press Return to close."; exit 1; }
fi
exec .venv/bin/python studio/server.py "$@"
