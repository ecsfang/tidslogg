#!/bin/bash
# Merge the time log and the day marks (vacation, holidays, ...) into the 2026 timesheet.
# Usage: ./update2026.sh   (run from the project directory)

LOG="$HOME/tidslogg.txt"
MARKS="$HOME/tidslogg-dagar.txt"
SHEET_FILE="$HOME/Documents/TimeSheets/Timesheet-2026.ods"

python3 ./insert-time.py "$LOG" "$SHEET_FILE" 2026 1 2 "$MARKS"