@echo off
:: Double-click launcher for the new Qt window (python main.py --qt).
:: Opens the Qt window whatever "gui" says in app_state.json (run_gui.bat
:: follows it). Needs Python and `pip install -r requirements.txt`; with the
:: exe, run dist\InspireCliGenerator.exe --qt instead.

setlocal
set "PROJECT_DIR=%~dp0"
cd /d "%PROJECT_DIR%"

python main.py --qt

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo The application exited with an error ^(code %ERRORLEVEL%^).
    pause
)
