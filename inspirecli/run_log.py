"""One log file per Generate run: everything shown in the log box (already
password-masked), with a timestamp and level, written to
``<settings.inspireLog>/generate_YYYYMMDD_HHMMSS.log``.

Why our own file rather than InspireCLI's ``-l``: with the InspirePSCLI
engine the jobs run on the Production Server, whose ``-l`` would write on the
server - one file shared by parallel jobs. The client already receives each
job's log (``qjm``) and the dispatcher's own lines (which server, exit
codes, summary), so this file is the complete record of the run.
"""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, TextIO

LogCallback = Callable[[str, str], None]

RUN_LOG_PREFIX = "generate_"


class RunLog:
    def __init__(self, path: Path, stream: TextIO) -> None:
        self.path = path
        self._stream = stream
        self._lock = threading.Lock()

    @staticmethod
    def open(directory: str, now: Optional[datetime] = None) -> "RunLog":
        """Creates the directory if needed. Raises OSError when it can't."""
        folder = Path(directory)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
        path = folder / f"{RUN_LOG_PREFIX}{stamp}.log"
        counter = 1
        while path.exists():  # two runs in the same second
            path = folder / f"{RUN_LOG_PREFIX}{stamp}_{counter}.log"
            counter += 1
        return RunLog(path, path.open("w", encoding="utf-8", newline="\n"))

    def write(self, message: str, level: str) -> None:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        with self._lock:
            if self._stream.closed:
                return
            self._stream.write(f"{stamp} {level:<7} {message}\n" if message else "\n")
            self._stream.flush()  # a crash or hung job must not lose what came before

    def tee(self, emit: LogCallback) -> LogCallback:
        def both(message: str, level: str) -> None:
            emit(message, level)
            self.write(message, level)

        return both

    def close(self) -> None:
        with self._lock:
            self._stream.close()
