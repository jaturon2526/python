"""Port of `Main.kt` - CLI entry point.

Usage: `python main.py path/to/config.yaml`   (`--version` prints the version)

Straight port of the original Groovy `Main.groovy` / Kotlin `Main.kt`:

1. Load configuration (config.yaml, with `${a.b.c}` placeholder resolution -
   see `config_loader.py`).
2. Build one InspireCLI command line per configured output and write them to
   the `-multiple` batch file.
3. Invoke InspireCLI against that batch file.

The config path argument is required, and it must be an existing file. There
is no fallback search (the GUI's `config_loader.resolve_config_file`): an
unattended run must never pick up a different config.yaml than the one it was
given - it reports an error instead.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .runner import generate

log = logging.getLogger("Main")

if sys.platform == "win32":
    USAGE = "Usage: InspireCliGenerator-cli.exe <path\\to\\config.yaml>  (or: python main.py <path\\to\\config.yaml>)"
else:
    USAGE = "Usage: ./InspireCliGenerator-cli <path/to/config.yaml>  (or: python3 main.py <path/to/config.yaml>)"


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _log_to_console(message: str, level: str) -> None:
    if not message:
        return
    if level == "ERROR":
        log.error(message)
    elif level == "WARNING":
        log.warning(message)
    else:
        log.info(message)


def main(argv: Optional[List[str]] = None) -> int:
    _configure_logging()
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("--version", "-V"):
        print(f"Inspire CLI Generator {__version__}")
        return 0
    log.info("Inspire CLI Generator v%s", __version__)
    if not argv or not argv[0].strip():
        log.error("No configuration file given. %s", USAGE)
        return 2

    # A wrong path is a user error: one clear line, no traceback, and no
    # falling back to some other config.yaml.
    config_file = Path(argv[0])
    if not config_file.is_file():
        log.error("Failed to load configuration: file not found: %s", config_file.resolve())
        return 1
    log.info("Using configuration file: %s", config_file.resolve())

    result = generate(config_file, on_log=_log_to_console)
    return 0 if result.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
