# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec - builds standalone Windows .exe files from main.py.

MUST be run on Windows (PyInstaller does not cross-compile - a build done on
Linux/macOS produces a Linux/macOS binary, not a .exe).

    pip install -r requirements.txt -r requirements-dev.txt   (adds pyinstaller)
    pyinstaller build_exe.spec

Produces two executables from the same main.py (one Analysis, two EXE targets
sharing one folder of libraries - see the blocks near the bottom):

  dist/InspireCliGenerator/InspireCliGenerator.exe       windowed (no console) - the GUI
  dist/InspireCliGenerator/InspireCliGenerator-cli.exe   console - for run_inspirecli.bat /
                                                         scheduled, headless runs
  dist/InspireCliGenerator/_internal/                    Python, Tk, Qt, ... (both use it)

build_exe.bat and CI then move that folder's contents up into dist/, so the
exe files stay at dist/InspireCliGenerator.exe / dist/InspireCliGenerator-cli.exe
(the paths run_*.bat, the manual and scheduled tasks use) next to dist/_internal/.

A folder build, not one-file: it includes the Qt window (PySide6, LGPL - its
libraries stay separate, replaceable files, which is what the LGPL asks for)
and starts faster, with nothing to unpack on every launch.

Both need config/ and job-config/ next to them at run time (same as the Kotlin
jar needed config/config.yaml next to it) - build_exe.bat copies those
automatically after building; do it by hand if you run `pyinstaller` directly.
"""

import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

# Program version: read (not imported) from inspirecli/__init__.py, the single
# source of truth, and stamped into each .exe's Properties > Details tab.
_init = (Path(SPECPATH) / "inspirecli" / "__init__.py").read_text(encoding="utf-8")  # noqa: F821 - SPECPATH is set by PyInstaller
_match = re.search(r'^__version__\s*=\s*"(\d+)\.(\d+)\.(\d+)"', _init, re.MULTILINE)
if _match is None:
    raise SystemExit('inspirecli/__init__.py must define __version__ = "X.Y.Z"')
VERSION = ".".join(_match.groups())
_VERSION_TUPLE = tuple(int(part) for part in _match.groups()) + (0,)


def _version_info(file_name: str, description: str) -> VSVersionInfo:
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=_VERSION_TUPLE, prodvers=_VERSION_TUPLE, mask=0x3F, flags=0x0,
                          OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "Chanwanich"),
                StringStruct("FileDescription", description),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", file_name),
                StringStruct("OriginalFilename", f"{file_name}.exe"),
                StringStruct("ProductName", "Inspire CLI Generator"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )


# customtkinter ships its own theme JSON + font files that PyInstaller does not
# discover on its own; without collecting them explicitly the compiled exe
# crashes on launch looking for a file like "blue.json". This is the fix
# customtkinter's own docs recommend for PyInstaller builds.
datas = collect_data_files("customtkinter")
# The HTML user manual ("User Manual" button) - see inspirecli/resources.py.
datas += [("manual", "manual")]
# The program icon the windows load at run time (inspirecli/resources.py APP_ICON).
APP_ICON = "inspirecli/assets/app.ico"
datas += [(APP_ICON, "inspirecli/assets")]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Both windows are included: "gui" in app_state.json picks one (see app_state.py).
    # numpy: an optional extra of Pillow, not used here (~27 MB).
    excludes=["numpy"],
    noarchive=False,
)

# Qt files the program does not use: software OpenGL (~20 MB, plain widgets
# never need it) and Qt's own translations (~7 MB, the window is English).
_UNUSED_QT = ("pyside6/opengl32sw.dll", "pyside6/translations/")


def _used(entry):
    return not entry[0].replace("\\", "/").lower().startswith(_UNUSED_QT)


a.binaries = [entry for entry in a.binaries if _used(entry)]
a.datas = [entry for entry in a.datas if _used(entry)]
pyz = PYZ(a.pure)

# exclude_binaries: the libraries go into the shared folder (COLLECT below),
# not into each exe. No UPX: it is not installed here, and compressing Qt's
# DLLs is a known cause of crashes.
#
# Windowed build - no console window - this is the one users double-click for the GUI.
exe_gui = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="InspireCliGenerator",
    icon=APP_ICON,
    console=False,
    upx=False,
    version=_version_info("InspireCliGenerator", "Inspire CLI Generator"),
)

# Console build - keeps a visible console/log output - for run_inspirecli.bat and
# scheduled/unattended runs (`InspireCliGenerator-cli.exe config\config.yaml`).
exe_cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="InspireCliGenerator-cli",
    icon=APP_ICON,
    console=True,
    upx=False,
    version=_version_info("InspireCliGenerator-cli", "Inspire CLI Generator (console)"),
)

coll = COLLECT(
    exe_gui,
    exe_cli,
    a.binaries,
    a.datas,
    upx=False,
    name="InspireCliGenerator",
)
