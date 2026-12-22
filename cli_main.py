"""Entry point of the Linux command-line build (build_cli_linux.spec).

CLI only: no window, so the build carries no Tk / Qt / Pillow. Same as
`python main.py <config.yaml>` - the config path is required.

    ./InspireCliGenerator-cli config/config.yaml
    ./InspireCliGenerator-cli --version
"""

from __future__ import annotations

import sys

from inspirecli.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
