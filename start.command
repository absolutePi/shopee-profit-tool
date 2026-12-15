#!/bin/zsh -l
# Double-click this file to open the profit tool. Close the window to stop it.
cd "$(dirname "$0")"
python3 -c "import flask, pandas, openpyxl" 2>/dev/null || python3 -m pip install flask pandas openpyxl
python3 app.py
