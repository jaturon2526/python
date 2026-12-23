# Inspire CLI Generator - project notes

Python port of the Kotlin generator: builds InspireCLI / InspirePSCLI batch
commands from `config.yaml` and runs them. Runs as a CLI (`main.py <config>`)
or as a desktop window. Team docs (README.md, MANUAL.md, manual/) are in Thai;
code, comments and commit messages are in English.

**Replies to the user: Thai, short - 1 to 3 lines** (what was done, the result,
what is needed from them). Code, YAML, comments and git / CLI commands stay in
English and complete, ready to run.

## Two windows - every screen change goes into both

The desktop GUI exists twice, and both are kept on purpose:

- **Tk** - CustomTkinter, `inspirecli/gui.py` + `gui_*.py`. The default.
- **Qt** - PySide6, `inspirecli/gui_qt/`. Same fields and behaviour.

`"gui": "tk" | "qt"` in `app_state.json` (current folder) picks one; `--tk` /
`--qt` override it (`main.py run_window`, `app_state.load_gui_choice`). The
program writes `"gui": "tk"` when the key is missing and never changes a value
that is there. `"qt"` where PySide6 is missing falls back to Tk.

**Rule: a change to the screen (a field, a button, a dialog, a log message, a
behaviour) is made in the Tk window AND the Qt window in the same change, with
tests for both.** Anything that is not drawing goes into `inspirecli/ui_core/`
(no tkinter / customtkinter / PySide6 imports there) and both windows call it,
so the two cannot disagree:

| ui_core module | what it holds |
| --- | --- |
| `form_model.py` | config tree <-> form field keys (`TEXT_FIELDS`, `CHECK_FIELDS`, `LIST_FIELDS`, defaults, trimming) |
| `config_document.py` | open / new / save config.yaml, password encryption |
| `session.py` | Generate, Read from .wfd, Formatter Test - worker-thread safe, never touch widgets |
| `display.py` | log colours / highlights, dropdown filtering, file type / codec choices, row -> YAML helpers (`inputs_to_dict`, `cacher_to_dict`, `output_to_dict`, `external_tool_to_dict`, `param_input_to_dict`, `formatter_row_to_dict`), `ParamChoices` |
| `icons.py` | header button icons and the program icon (Pillow) |
| `command_line.py` | External Tools "Paste command": a PowerShell / cmd command -> `path` + cmd.exe-quoted `arguments` |

Where the same thing lives in each window:

| Tk | Qt |
| --- | --- |
| `gui.py` `InspireCliApp` (header, split, log, Generate / Stop, Read .wfd, About) | `gui_qt/window.py` `MainWindow` |
| `gui.py` `_build_settings_section` (Tools / Settings / Path / ICM / Database fields) | `gui_qt/config_form.py` `ConfigForm` |
| `gui_editors.py` `CacherEditor`, `InputsEditor`, `ExternalWorkflowsEditor`, `ParamInputsEditor`, `OutputsEditor`, `ExternalToolsEditor`, `FormattersEditor`, `ReadFromWfdBar` | `gui_qt/editors.py` - same class names |
| `gui_combobox.py` `SearchableComboBox` | `gui_qt/combobox.py` `SearchableComboBox` |
| `gui_widgets.py` (rows, `CollapsibleSection`, context menus) | `gui_qt/widgets.py` (`FieldGrid`, `CollapsibleSection`, `ElidedLabel`, `browse_button`) |
| `gui_icons.py` `ctk_icon` | `gui_qt/window.py` `qt_icon` |
| `gui_dpi.py` (rescale after a monitor move) | not needed - Qt handles DPI |

A new config field: add it to `form_model` first, then a widget in both
windows. `tests/test_gui_qt_window.py::test_every_plain_field_has_a_widget`
fails while the Qt form is missing one.

Section keys for collapse state (`app_state.json` `expanded_sections`) are
shared by both windows - keep them the same.

## Tests

- `python -m pytest -q` (all must pass), `ruff check .`
- `python -m pip_audit -r requirements.txt -r requirements-dev.txt` - CI runs it
  on every push and it blocks the exe build; fix a finding by raising the
  version in requirements*.txt.
- Qt tests run headless (`QT_QPA_PLATFORM=offscreen`) and are skipped without
  PySide6: `tests/test_gui_qt_*.py`, `tests/test_app_icon.py`.
- `tests/conftest.py` turns any `QMessageBox` a test did not patch into a
  failure - a modal dialog would otherwise hang the run. Patch it with
  `monkeypatch.setattr` when a test expects one.
- Worker-thread results arrive through Qt signals: in tests, loop on
  `qapp.processEvents()` (+ `window.flush_log()`) until every expected effect
  is there, not only the first one.
- Screenshots of the Qt window offscreen need `QT_QPA_FONTDIR=C:/Windows/Fonts`
  and several `processEvents()` after a layout change before `grab()`.
- CI runs the tests on Linux too (the `lint-test` job, also before every exe
  build), so a test that passes here on Windows can still fail there:
  - Paths: a picked path goes through `display.slash_path` (PureWindowsPath),
    never `Path(x).as_posix()` - on Linux that leaves `C:\a\b` as it is.
  - Hidden widgets: Linux Qt holds back the resize event of a widget that is
    not shown. `show()` + `processEvents()` (and `close()`) before checking
    anything that depends on its size.
  - The job installs Qt's system libraries (libEGL, ...) and DejaVu fonts with
    `QT_QPA_FONTDIR`; a new `.so` missing there shows up as an ImportError
    while collecting `tests/test_gui_qt_*.py`.

## Qt pitfalls already handled - keep them

- `SearchableComboBox` ignores the mouse wheel unless it has focus (otherwise
  scrolling the form changes values).
- A read-only dropdown never silently changes a saved value that is not in its
  list (Outputs File type / Codec keep it listed; reported, not reset).
- Log highlight spans are Python indices; Qt positions are UTF-16 - convert
  with `utf16_offset` (emoji count as two).
- The log panel is written in batches (`LOG_BATCH_LINES` per `LOG_FLUSH_MS`),
  capped at `LOG_MAX_LINES`, and keeps the reader's place.
- Widgets are only touched on the UI thread: workers emit `_WorkerSignals`
  (`log_line`, `generate_done`, `ui_call`).
- CustomTkinter puts its own logo on a window 200 ms after it opens unless
  `iconbitmap` was called first - set the program icon right after creating
  any `CTk` / `CTkToplevel`.

## Build (Windows)

- `build_exe.bat` (or CI `build-exe` job): PyInstaller folder build from
  `build_exe.spec`, both windows included, then moved up so
  `dist\InspireCliGenerator.exe`, `dist\InspireCliGenerator-cli.exe` and
  `dist\_internal\` sit side by side. `_internal\` must always go with the exe.
- Folder build, not one-file: Qt is LGPL (libraries stay separate files) and it
  starts faster. Left out on purpose: numpy, Qt `opengl32sw.dll`, Qt
  translations (~113 MB total).
- Close the program before building - a running exe is locked; the script
  checks and stops.
- Linux: CLI only (no window), CI job `build-linux-cli` on ubuntu-22.04
  (glibc 2.35+) from `build_cli_linux.spec` (entry `cli_main.py`, one file,
  Tk / Qt / Pillow excluded) -> `InspireCliGenerator-cli-linux-vX.Y.Z.tar.gz`
  in the Release. Keep everything the CLI imports (`cli.py` -> `runner` ...)
  free of GUI / Windows-only imports; `wrong_executable` accepts names
  without `.exe`.
- Program icon: `inspirecli/assets/app.ico`, generated by
  `python -m inspirecli.ui_core.icons` from `render_app_icon` (a test checks the
  file matches the code).

## Repo conventions

- Files use CRLF line endings; keep them when editing.
- pre-commit runs end-of-file-fixer: files end with exactly one newline.
- Conventional commit messages (`feat(gui_qt): ...`, `fix(...)`, `build: ...`).
- Never commit `config/config.yaml`, `secret.key` or `app_state.json`.

## Releases

- Steps are in README.md ("ขั้นตอนออก release"): bump `__version__` in
  `inspirecli/__init__.py`, add a `- **X.Y.Z — ...**` entry to the MANUAL.md
  changelog (section 9; the Release notes start with it, then CI adds the
  commits since the previous tag by type), set the version and
  date in `manual/index.html` (hero chips + footer), tag `vX.Y.Z`, push.
- A tag run: Lint + tests -> Build Windows exe + Build Linux CLI (tag must
  equal `__version__`) -> GitHub Release with `InspireCliGenerator-vX.Y.Z.zip`
  and `InspireCliGenerator-cli-linux-vX.Y.Z.tar.gz`.
- **A pushed tag is never moved or deleted.** If its CI fails or something is
  missing, fix it and release the next version (v1.17.0 -> v1.17.1). Fix CI
  on `main` first and let its Lint + tests pass before tagging.
- After a push or a tag, check CI and the Release with `gh` (below) instead of
  asking the user to look at the Actions / Releases pages.

## GitHub CLI (`gh`)

- Installed with winget (user scope) and logged in as `jaturon2526` (keyring).
  It is not on PATH (Git Bash or PowerShell): call it from **PowerShell** by
  its full path:
  `$gh = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\GitHub.cli_Microsoft.Winget.Source_8wekyb3d8bbwe\bin\gh.exe"`
  then `& $gh ...`. In the commands below, `gh` means `& $gh`.
- Always pass `-R jaturon2526/python` (the repo is public).
  - `gh run list -R jaturon2526/python -L 5`
  - `gh run watch <id> -R jaturon2526/python --exit-status` (run in the background)
  - `gh run view <id> -R jaturon2526/python --log-failed`
  - `gh release view vX.Y.Z -R jaturon2526/python`
- If it is logged out, the user runs
  `gh auth login --hostname github.com --git-protocol https --web` - never
  ask for a token.

## Docs go with behaviour

A change the user can see (a field, a button, a log message, a CLI option, the
build output) also updates the Thai docs in the same change: `manual/index.html`
(the in-app User Manual), `MANUAL.md`, and README.md when it is about build /
CI / files. User-facing changes get a changelog entry at the next release.

## Security

- Processes: InspireCLI, InspirePSCLI and IPS are started with an argv list and
  no shell (`inspire_service.py`, `ips_client.py`, `pscli_dispatch.py`) - keep
  it that way for anything new. The one exception is on purpose:
  `external_tools.run_external_tool` uses `shell=True`, because an External
  Tool is a command line the user writes in config.yaml.
- Passwords in config.yaml: `ENC2:` (AES-GCM; old `ENC:` still read) with
  `secret.key` next to config.yaml (`encryption.py`,
  `ui_core/config_document.py`). Never write a password or the key to the log,
  the console or an exception message. `secret.key` is only created when it
  is missing - never overwrite or delete it in code. Decided: stay on
  `secret.key`, no DPAPI - the dist folder is copied to other machines, and
  DPAPI would tie config.yaml to one Windows user on one machine.
- Do not open or print `config/config.yaml`, `secret.key` or `.env` on this
  machine (real passwords / tokens); use `config/config.example.yaml` or test
  fixtures.
- Catch specific exceptions. A broad `except Exception` is only for "never
  fatal" paths and carries `# noqa: BLE001 - <reason>`.
- SonarQube: steps in README.md ("สแกน SonarQube"), settings in
  `sonar-project.properties`. The token comes from `SONAR_TOKEN` at run time -
  never in a file, never printed.
