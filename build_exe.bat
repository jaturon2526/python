@echo off
:: Builds the Windows program folder, using build_exe.spec:
::   dist\InspireCliGenerator.exe       - double-click GUI (no console window)
::   dist\InspireCliGenerator-cli.exe   - console app, for run_inspirecli.bat / scheduled/batch use
::   dist\_internal\                    - libraries both exe files need (Python, Tk, Qt)
:: The GUI opens the window named by "gui" in app_state.json ("tk" default, "qt").
::
:: Both come from the same main.py (same CLI/GUI dispatch as always - no args
:: opens the GUI, a config path runs headless) - see build_exe.spec for the
:: two EXE build targets and why --collect-all/collect_data_files is needed
:: for customtkinter's theme/font files.
::
:: First-time setup (once):
::   pip install -r requirements.txt -r requirements-dev.txt
:: Then just run this script from the project folder. MUST be run on Windows
:: (PyInstaller does not cross-compile).

setlocal
set "PROJECT_DIR=%~dp0"
cd /d "%PROJECT_DIR%"

:: A running exe locks its file in dist\, and the move below could not replace it.
for %%E in (InspireCliGenerator.exe InspireCliGenerator-cli.exe) do (
    tasklist /FI "IMAGENAME eq %%E" 2>nul | "%SystemRoot%\System32\find.exe" /I "%%E" >nul && (
        echo %%E is running - close Inspire CLI Generator first, then run build_exe.bat again.
        pause
        exit /b 1
    )
)

:: --noconfirm: PyInstaller replaces its own dist\InspireCliGenerator\ without asking.
pyinstaller --noconfirm build_exe.spec
if %ERRORLEVEL% NEQ 0 goto :error

:: Move the build up into dist\ so the exe files keep their usual paths. The
:: old dist\_internal\ goes first, so no file from an older build stays behind;
:: the rest of dist\ (config\, app_state.json, ...) is left alone.
if exist dist\_internal rmdir /s /q dist\_internal
echo Moving the build into dist\ ...
:: /R:3 /W:2: a locked file is retried 3 times, 2 s apart - not robocopy's default of
:: a million times, 30 s apart, which looks like a hang.
robocopy dist\InspireCliGenerator dist /E /MOVE /R:3 /W:2 /NFL /NDL /NJH /NJS /NP >nul
if %ERRORLEVEL% GEQ 8 (
    echo A file in dist\ is in use ^(an open exe, or antivirus scanning it^) - close it and run build_exe.bat again.
    goto :error
)

echo.
echo Copying config\ and job-config\ next to the built exe files...
xcopy /E /I /Y config dist\config >nul
xcopy /E /I /Y job-config dist\job-config >nul
xcopy /E /I /Y manual dist\manual >nul

echo.
echo Done. Everything needed is now in the dist\ folder:
echo   dist\InspireCliGenerator.exe        (double-click to open the GUI)
echo   dist\InspireCliGenerator-cli.exe    (headless: InspireCliGenerator-cli.exe config\config.yaml)
echo   dist\_internal\                     (needed by both - keep it next to the exe files)
echo   dist\config\config.yaml
echo   dist\job-config\*.job
echo.
echo You can copy the whole dist\ folder (with _internal\) to another machine and run it there -
echo it does not need Python installed. run_gui.bat / run_inspirecli.bat in this
echo project folder already auto-detect dist\ and use the exe when present.
pause
exit /b 0

:error
echo.
echo Build failed - see the PyInstaller error above.
pause
exit /b 1
