"""A command pasted into External Tools -> its `path` and `arguments`.

People test a tool in PowerShell first, so the paste is often a PowerShell
script, for example::

    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    & 'C:\\tools\\tool.exe' split `
      -i "D:\\in folder" --match '(?<!\\d)\\d{3}(?!\\d)' --strip "-"

`external_tools.run_external_tool` runs `"<path>" <arguments>` through
cmd.exe (shell=True), so PowerShell syntax has to be rewritten: backtick line
continuations are joined, the call operator `&` and console-encoding lines
are dropped (the log already decodes UTF-8 output - `console_text.py`), and
every argument is re-quoted for cmd.exe: PowerShell's 'single quotes' mean
nothing to cmd, and an unquoted `<`, `>`, `|`, `&` or `^` would be a cmd
operator. A config placeholder such as `"${path.input}"` is not a PowerShell
variable: it is kept, in quotes, and filled in at Generate time
(`config_loader`) - its value may hold spaces. A plain cmd command (optionally continued with `^`) is split into
the program and the rest, which is kept as it is.

No tkinter / PySide6 here: both windows call `parse_pasted_command`.
"""

from __future__ import annotations

import re
from typing import List, NamedTuple

from ..config_loader import _PLACEHOLDER as CONFIG_PLACEHOLDER  # ${path.input} etc.

# Lines that only set up the PowerShell console; they have no cmd.exe meaning.
_SETUP_LINE = re.compile(
    r"^\s*(\[Console\]::(Output|Input)Encoding\s*=|\$OutputEncoding\s*=|chcp(\.com)?\s+\d+\s*(>\s*nul)?\s*$)",
    re.IGNORECASE,
)
# A cmd argument needs quotes when it holds one of these (space / tab split
# arguments; the rest are cmd.exe operators outside quotes).
_NEEDS_QUOTES = set(' \t&|<>^()"')
# In PowerShell a backtick escapes the next character inside "..." and bare words.
_PS_ESCAPES = {"n": "\n", "t": "\t", "0": "\0", "`": "`", '"': '"', "$": "$", "'": "'"}


PASTE_COMMAND_TEXT = "Paste command"
PASTE_COMMAND_TITLE = "Paste command"
PASTE_COMMAND_TIP = (
    "Adds a tool from a command copied to the clipboard (PowerShell or cmd, "
    "several lines are fine) - fills Path and Arguments."
)


class PastedCommand(NamedTuple):
    path: str
    arguments: str
    warnings: List[str]


class PasteCommandError(ValueError):
    """The text is not one command we can turn into path + arguments; the
    message is shown to the user as it is."""


def parse_pasted_command(text: str) -> PastedCommand:
    """`text` (PowerShell or cmd, one or several lines) -> path + arguments
    ready for an External Tools row. Raises PasteCommandError with a message
    for the user when it cannot."""
    if not text or not text.strip():
        raise PasteCommandError("The clipboard is empty - copy the command first.")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if _looks_like_powershell(text):
        return _from_powershell(text)
    return _from_cmd(text)


def _looks_like_powershell(text: str) -> bool:
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    return any(
        line.startswith("&") or line.endswith("`") or line.startswith("[Console]::") or line.startswith("$")
        for line in lines
    ) or "'" in text


def _statements(text: str, continuation: str) -> List[str]:
    """Joins continued lines and drops empty, comment and console-setup lines."""
    joined = re.sub(r"[ \t]*" + re.escape(continuation) + r"[ \t]*\n[ \t]*", " ", text)
    statements = []
    for line in joined.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "::", "REM ", "rem ")) or _SETUP_LINE.match(stripped):
            continue
        if stripped.lower() in ("@echo off", "echo off", "setlocal"):
            continue
        statements.append(stripped)
    return statements


def _single_statement(statements: List[str]) -> str:
    if not statements:
        raise PasteCommandError("No command found in the pasted text.")
    if len(statements) > 1:
        raise PasteCommandError(
            "The pasted text holds more than one command. Paste one command per tool "
            "(add a row for each)."
        )
    return statements[0]


# ----------------------------------------------------------------- PowerShell


def _from_powershell(text: str) -> PastedCommand:
    statement = _single_statement(_statements(text, "`"))
    if statement.startswith("&"):
        statement = statement[1:].lstrip()
    tokens, warnings = _powershell_tokens(statement)
    if not tokens:
        raise PasteCommandError("No program found in the pasted command.")
    path, args = tokens[0], tokens[1:]
    if any("%" in arg for arg in args):
        warnings.append("An argument contains % - cmd.exe reads %NAME% as an environment variable; check it.")
    return PastedCommand(path, " ".join(_quote_arg(arg) for arg in args), warnings)


def _quote_arg(arg: str) -> str:
    """cmd_quote, and always quoted when it holds a config placeholder: the
    value Generate puts there (a folder) may contain spaces."""
    quoted = cmd_quote(arg)
    if CONFIG_PLACEHOLDER.search(arg) and not quoted.startswith('"'):
        quoted = f'"{quoted}"'
    return quoted


def _powershell_tokens(statement: str) -> "tuple[List[str], List[str]]":
    tokens: List[str] = []
    warnings: List[str] = []
    i, n = 0, len(statement)
    while i < n:
        while i < n and statement[i] in " \t":
            i += 1
        if i >= n:
            break
        if statement[i] in ";|":
            raise PasteCommandError(
                f"'{statement[i]}' joins several commands - External Tools runs one program per row."
            )
        token: List[str] = []
        while i < n and statement[i] not in " \t":
            ch = statement[i]
            if ch == "'":
                end = i + 1
                while True:
                    end = statement.find("'", end)
                    if end == -1:
                        raise PasteCommandError("A ' quote is not closed in the pasted command.")
                    if statement[end + 1:end + 2] == "'":  # '' = one literal quote
                        end += 2
                        continue
                    break
                token.append(statement[i + 1:end].replace("''", "'"))
                i = end + 1
            elif ch == '"':
                i += 1
                while True:
                    if i >= n:
                        raise PasteCommandError('A " quote is not closed in the pasted command.')
                    ch = statement[i]
                    if ch == "`" and i + 1 < n:
                        token.append(_PS_ESCAPES.get(statement[i + 1], statement[i + 1]))
                        i += 2
                    elif ch == '"':
                        i += 1
                        break
                    else:
                        if _is_variable(statement, i):
                            _warn_variable(warnings)
                        token.append(ch)
                        i += 1
            elif ch == "`" and i + 1 < n:
                token.append(_PS_ESCAPES.get(statement[i + 1], statement[i + 1]))
                i += 2
            elif ch in ";|":
                break
            else:
                if not token and _is_variable(statement, i):
                    _warn_variable(warnings)
                token.append(ch)
                i += 1
        tokens.append("".join(token))
    return tokens, warnings


def _is_variable(statement: str, i: int) -> bool:
    """A PowerShell variable starts at `i` ($name, ${...}, $(...)) - but not
    a config placeholder like ${path.input}, which Generate fills in."""
    if statement[i] != "$" or i + 1 >= len(statement):
        return False
    if CONFIG_PLACEHOLDER.match(statement, i):
        return False
    return statement[i + 1].isalpha() or statement[i + 1] in "{("


def _warn_variable(warnings: List[str]) -> None:
    message = "The command uses a PowerShell variable ($...) - it is copied as text; replace it with its value."
    if message not in warnings:
        warnings.append(message)


def cmd_quote(arg: str) -> str:
    """One argument -> how it is written on a cmd.exe line so the program
    receives exactly `arg` (Windows argv rules: `\\"` for a quote, backslashes
    before a quote doubled)."""
    if arg and not any(ch in _NEEDS_QUOTES for ch in arg):
        return arg
    out = ['"']
    backslashes = 0
    for ch in arg:
        if ch == "\\":
            backslashes += 1
            continue
        if ch == '"':
            out.append("\\" * (backslashes * 2 + 1) + '"')
        else:
            out.append("\\" * backslashes + ch)
        backslashes = 0
    out.append("\\" * (backslashes * 2) + '"')
    return "".join(out)


# ----------------------------------------------------------------- cmd


def _from_cmd(text: str) -> PastedCommand:
    statement = _single_statement(_statements(text, "^"))
    if statement.startswith('"'):
        end = statement.find('"', 1)
        if end == -1:
            raise PasteCommandError('A " quote is not closed in the pasted command.')
        path, rest = statement[1:end], statement[end + 1:]
    else:
        path, _, rest = statement.partition(" ")
    if not path:
        raise PasteCommandError("No program found in the pasted command.")
    return PastedCommand(path, rest.strip(), [])
