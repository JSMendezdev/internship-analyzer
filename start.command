#!/bin/bash
# Double-click this file (macOS) to start the Internship Analyzer and open it in your browser.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "First-time setup is needed. See 'Setup' in README.md."
  read -r -p "Press Return to close."
  exit 1
fi
(sleep 1.5 && open "http://127.0.0.1:8737") &
exec .venv/bin/python -m analyzer.web
