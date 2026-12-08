#!/usr/bin/env bash
# macOS: double-click to open the practice window.
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Not set up yet. Run ./setup_mac.sh in this folder first."
  read -r -p "Press Enter to close."
  exit 1
fi
exec .venv/bin/python gui.py
