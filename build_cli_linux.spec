# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec - the command-line program for Linux (no window).

Built on Linux (CI job "Build Linux CLI", ubuntu-22.04): PyInstaller does not
cross-compile. One file, no GUI libraries:

    pip install -r requirements-dev.txt
    pyinstaller --noconfirm --clean build_cli_linux.spec
    -> dist/InspireCliGenerator-cli

It runs on Linux with glibc at least as new as the build machine's
(ubuntu-22.04 = glibc 2.35; check with `ldd --version`). It needs the Linux
InspireCLI / InspirePSCLI, and config.yaml with Linux paths.
"""

block_cipher = None

a = Analysis(  # noqa: F821 - PyInstaller names
    ["cli_main.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    # The windows and what only they use: the CLI never imports them.
    excludes=["tkinter", "customtkinter", "PySide6", "shiboken6", "PIL", "numpy",
              "inspirecli.gui", "inspirecli.gui_qt"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="InspireCliGenerator-cli",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)
