#!/bin/bash
# Python port of run_inspirecli.sh - see run_inspirecli.bat for the full explanation.

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_FILE="$PROJECT_DIR/config/config.yaml"
LOG_FILE="$PROJECT_DIR/execution_log.txt"

log_message() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" >> "$LOG_FILE"
}

log_message "Starting process..."

cd "$PROJECT_DIR" || exit 1

python3 main.py "$CONFIG_FILE" &
PID=$!
wait $PID
STATUS=$?

if [ $STATUS -ne 0 ]; then
    log_message "ERROR: process failed with exit code $STATUS"
    exit $STATUS
else
    log_message "SUCCESS: Process completed successfully."
fi

echo "------------------------------------------------" >> "$LOG_FILE"
exit 0
