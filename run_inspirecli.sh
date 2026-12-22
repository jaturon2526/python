#!/bin/bash
# Runs the CLI (no window) on Linux / macOS: loads config/config.yaml, builds the
# InspireCLI batch commands, writes them, then runs InspireCLI. See
# run_inspirecli.bat for the Windows version.
#
# Uses the Linux build when it is there - InspireCliGenerator-cli next to this
# script (the release .tar.gz) or dist/InspireCliGenerator-cli (a local
# `pyinstaller build_cli_linux.spec`) - so no Python is needed; otherwise
# `python3 main.py` (needs `pip install -r requirements.txt` first).

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_FILE="$PROJECT_DIR/config/config.yaml"
LOG_FILE="$PROJECT_DIR/execution_log.txt"

log_message() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" >> "$LOG_FILE"
}

log_message "Starting process..."

cd "$PROJECT_DIR" || exit 1

if [ -x "$PROJECT_DIR/InspireCliGenerator-cli" ]; then
    "$PROJECT_DIR/InspireCliGenerator-cli" "$CONFIG_FILE"
elif [ -x "$PROJECT_DIR/dist/InspireCliGenerator-cli" ]; then
    "$PROJECT_DIR/dist/InspireCliGenerator-cli" "$CONFIG_FILE"
else
    python3 main.py "$CONFIG_FILE"
fi
STATUS=$?

if [ $STATUS -ne 0 ]; then
    log_message "ERROR: process failed with exit code $STATUS"
    exit $STATUS
else
    log_message "SUCCESS: Process completed successfully."
fi

echo "------------------------------------------------" >> "$LOG_FILE"
exit 0
