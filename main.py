"""Entry point for inspire-cli-generator (Python port).

- `python main.py`                    -> launches the desktop GUI: the window
                                           named by "gui" in app_state.json
                                           ("tk" = CustomTkinter, the default;
                                           "qt" = the PySide6 window)
- `python main.py --qt` / `--tk`      -> launches that window, whatever
                                           app_state.json says
- `python main.py path/to/config.yaml` -> runs headless (CLI/batch mode), no GUI
- `python main.py --version`           -> prints the program version
- `python main.py --cli`               -> runs headless using the normal config
                                           search (config/config.yaml, then
                                           config.yaml, in the current directory)

This mirrors the Kotlin project's two entry points (`Main.kt` for CLI,
`WebServer.kt` for the browser UI) collapsed into one launcher, matching how
`run_inspirecli.bat` / `.sh` are meant to be used unattended (CLI mode) versus
how a person double-clicks the app to configure and run it by hand (GUI mode).
"""

from __future__ import annotations

import sys


def main() -> int:
    args = sys.argv[1:]

    if args and args[0] in ("--qt", "--tk"):
        return run_window(args[0][2:], chosen_by_flag=True)

    if args and args[0] != "--cli":
        from inspirecli.cli import main as cli_main

        return cli_main(args)

    if args and args[0] == "--cli":
        from inspirecli.cli import main as cli_main

        return cli_main(args[1:])

    from inspirecli import app_state

    app_state.ensure_gui_choice()  # so "gui" can be found in app_state.json
    return run_window(app_state.load_gui_choice(), chosen_by_flag=False)


def run_window(gui: str, chosen_by_flag: bool) -> int:
    """Opens the "qt" or "tk" window. "qt" without PySide6 (not installed,
    or an exe built without it): asked for with --qt -> an error; chosen in
    app_state.json -> the CustomTkinter window opens instead, so the program
    always starts."""
    from inspirecli.resources import set_windows_app_id

    set_windows_app_id()
    if gui == "qt":
        try:
            from inspirecli.gui_qt import run_qt
        except ImportError as e:
            message = f"The Qt window is not available here ({e}). Install it with: pip install -r requirements.txt"
            print(message, file=sys.stderr)
            if chosen_by_flag:
                return 1
        else:
            return run_qt()

    from inspirecli.gui import run_gui

    run_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
