"""Port of `Main.kt` - CLI entry point.

Usage: `python main.py [path/to/config.yaml]`   (`--version` prints the version)

Straight port of the original Groovy `Main.groovy` / Kotlin `Main.kt`:

1. Load configuration (config.yaml, with `${a.b.c}` placeholder resolution -
   see `config_loader.py`).
2. Build one InspireCLI command line per configured output and write them to
   the `-multiple` batch file.
3. Invoke InspireCLI against that batch file.

The config path argument is optional - when omitted, the same fallback search
`config_loader.resolve_config_file` uses runs (config/config.yaml, then
config.yaml, in the current directory), same as the Kotlin version, so existing
`run_inspirecli.bat` / `.sh` invocations keep working unchanged.
"""

from __future__ import annotations

import logging
import sys
from typing import List, Optional

from . import __version__
from .config_loader import ConfigNotFoundError, resolve_config_file
from .runner import generate

log = logging.getLogger("Main")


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
    explicit_path = argv[0] if argv else None

    try:
        config_file = resolve_config_file(explicit_path)
        log.info("Using configuration file: %s", config_file.resolve())
    except ConfigNotFoundError as e:
        return _config_not_found(e)

    result = generate(config_file, on_log=_log_to_console)
    return 0 if result.success else 1


def _config_not_found(error: ConfigNotFoundError) -> int:
    """A missing config.yaml is a user error: one clear line, no traceback."""
    log.error("Failed to load configuration: %s", error)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
