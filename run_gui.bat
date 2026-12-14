@echo off
:: Double-click launcher for the desktop GUI (no arguments -> main.py opens the GUI).
:: Uses the compiled dist\InspireCliGenerator.exe if you've run build_exe.bat
:: (no Python needed then); otherwise falls back to `python main.py` (needs
:: `pip install -r requirements.txt` first).

setlocal
set "PROJECT_DIR=%~dp0"
cd /d "%PROJECT_DIR%"

if exist "%PROJECT_DIR%dist\InspireCliGenerator.exe" (
    "%PROJECT_DIR%dist\InspireCliGenerator.exe"
) else (
    python main.py
)

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo The application exited with an error ^(code %ERRORLEVEL%^).
    pause
)
