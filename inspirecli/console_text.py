"""Decoding console-program output that may be UTF-8 *or* the Windows code page.

Programs launched by this app don't agree on an output encoding: InspireCLI
writes the ANSI/OEM code page (cp874 on Thai Windows), while a .NET console
tool such as itext-utils writes UTF-8 when its output is redirected. Decoding
everything with the locale code page turned that tool's Thai text into
mojibake like "เบ€เธเธ..." in the log panel.

So each line is tried as UTF-8 first and falls back to the locale code page.
Real cp874 Thai text is almost never valid UTF-8 (its bytes don't form UTF-8
lead/continuation sequences), so the guess is reliable in practice; pure
ASCII decodes the same either way. Undecodable bytes become U+FFFD - output
is never allowed to crash a run.
"""

from __future__ import annotations

import locale
from typing import Optional

_UTF8_BOM = b"\xef\xbb\xbf"


def fallback_encoding() -> str:
    """The code page used when a line isn't valid UTF-8 (cp874 on Thai Windows)."""
    return locale.getpreferredencoding(False) or "utf-8"


def decode_console_line(raw: bytes, fallback: Optional[str] = None) -> str:
    """One line of console output -> text, without the trailing CR/LF."""
    data = raw[len(_UTF8_BOM):] if raw.startswith(_UTF8_BOM) else raw
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode(fallback or fallback_encoding(), errors="replace")
    return text.rstrip("\r\n")


def decode_console_text(raw: bytes, fallback: Optional[str] = None) -> str:
    """Whole captured output -> text, decoded line by line (a tool may mix both)."""
    return "\n".join(decode_console_line(line, fallback) for line in raw.splitlines())
