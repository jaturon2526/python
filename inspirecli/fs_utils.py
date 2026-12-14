"""Small filesystem helpers shared by the GUI and the generation pipeline."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Writes `text` to `path` so the file is either fully the old content or
    fully the new content - never a truncated half-written file.

    A plain `open(path, "w")` truncates the target *before* writing; if the
    write then fails (disk full, process killed, an exception while
    serializing) the user is left with an empty or partial config.yaml. Here
    the content goes to a temp file in the *same directory* (so the final
    rename never crosses filesystems), is flushed + fsync'd, and only then
    swapped into place with `os.replace`, which is atomic on both Windows and
    POSIX. On any failure the temp file is removed and the original target is
    left untouched.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as tmp_file:
            tmp_file.write(text)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
