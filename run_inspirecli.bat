@echo off
:: Python port of run_inspirecli.bat (originally: Kotlin fat-jar; before that: GroovyStarter).
:: Runs the CLI/headless mode: loads config\config.yaml, builds the InspireCLI
:: batch commands, writes them, then invokes InspireCLI. Same behavior as
:: double-clicking the Kotlin jar with an explicit config path - no GUI opens.
::
:: Uses the compiled dist\InspireCliGenerator-cli.exe if you've run build_exe.bat
:: (no Python needed then); otherwise falls back to `python main.py` (needs
:: `pip install -r requirements.txt` first).

setlocal enabledelayedexpansion

set "PROJECT_DIR=%~dp0"
set "CONFIG_FILE=%PROJECT_DIR%config\config.yaml"
set "LOG_FILE=%PROJECT_DIR%execution_log.txt"
set "EXE_FILE=%PROJECT_DIR%dist\InspireCliGenerator-cli.exe"

echo [%date% %time%] Starting process... >> "%LOG_FILE%"

cd /d "%PROJECT_DIR%"

if exist "%EXE_FILE%" (
    "%EXE_FILE%" "%CONFIG_FILE%"
) else (
    python main.py "%CONFIG_FILE%"
)

if %ERRORLEVEL% NEQ 0 (
    echo [%date% %time%] ERROR: process failed with exit code %ERRORLEVEL% >> "%LOG_FILE%"
    exit /b %ERRORLEVEL%
) else (
    echo [%date% %time%] SUCCESS: Process completed successfully. >> "%LOG_FILE%"
)

echo ------------------------------------------------ >> "%LOG_FILE%"
exit /b 0
