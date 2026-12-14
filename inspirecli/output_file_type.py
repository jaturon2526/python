"""Port of `service/OutputFileType.kt`.

Two families of output "file type" flags:

- ``OutputFileType`` - rendered/print formats, passed to InspireCLI as ``-e <flag>``.
- ``DataOutputFileType`` - structured data-extract formats, passed as
  ``-dataoutputtype <flag>`` (InspireCLI "Data Output Parameters"). Before
  1.16.8 nothing was passed, so a Data Output always wrote the type set in the
  workflow's Data Output module (Nov 2026: CSV chosen, .xlsx written).

The Kotlin version uses a `sealed interface OutputTypeFlag` so the compiler
guarantees a resolved output type is always one or the other (never some third,
invalid thing) - the old Groovy version threw a NullPointerException at runtime
when a `FileType` string in config.yaml didn't match any enum, because
`!(null instanceof DataOutputFileType)` is `true`, so it went on to read `.flag`
on `null`. Python has no sealed interfaces, so instead we model both families as
`Enum` subclasses and let ``resolve_output_type`` return ``None`` for anything
unresolved - callers (``InspireService.create_batch_command``) then just skip
emitting ``-e`` for ``None``, same fixed behaviour as the Kotlin port.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional, Union

OutputTypeFlag = Union["OutputFileType", "DataOutputFileType"]


class OutputFileType(Enum):
    """Rendered/print output formats - passed to InspireCLI as `-e <flag>`.

    Flags are the InspireCLI documentation's engine names ("-e String ...
    Available engines"); member order follows Inspire Designer's Engine list
    (17.0 SP8) and is the GUI dropdown's order. Engines not listed here are
    not offered yet (added on request)."""

    AFP = ("AFP", "Advance Function Presentation")
    PS2 = ("PS2", "Post Script File (AdobePostScript2)")
    PS3 = ("PS3", "Post Script File (AdobePostScript3)")
    DOCX = ("Docx", "Microsoft Word document")
    IMAGE = ("Image", "Image files")
    TNO = ("InspireNative", "Inspire Native engine communicates print jobs via a TNO spool file")
    PDF = ("PDF", "Portable Document File")
    PDF_FIXED = ("PDFFix", "PDF Fixed Resolution")
    RASTER = ("Raster", "Raster images")
    TEXT = ("Text", "Text file")
    # MULTI ("Multi", Multi Engine) is intentionally not offered: not supported
    # yet. A config.yaml that still says `fileType: MULTI` resolves to None, so
    # the run warns and falls back to the .job file's own format.

    def __init__(self, flag: str, description: str) -> None:
        self.flag = flag
        self.description = description


class DataOutputFileType(Enum):
    """Structured data-extract output formats - passed as `-dataoutputtype <flag>`.

    The File types Inspire Designer offers for a Data Output module (17.0
    SP8), in its order - also the GUI dropdown's order. Flags: the InspireCLI
    documentation's values (CSV, XML, FLAT, TSD, PureFlat, Null,
    DefinitionInJSON, ESD) plus XLSX and JSON, which Designer offers but the
    documentation does not list. Designer's "Data Center" and "Flat XML" are
    not here yet: their command-line values are not known."""

    CSV = ("CSV", "Comma-Separated Values (CSV)")
    FLAT = ("FLAT", "flat data (FLT)")
    PURE_FLAT = ("PureFlat", "flat data, pure (no record structure)")
    NULL = ("Null", "If selected, no output is generated.")
    TSD = ("TSD", "Transactional Data Format (TSD)")
    XML = ("XML", "XML file")
    XLSX = ("XLSX", "XLSX file")
    JSON = ("JSON", "JavaScript Object Notation")
    DEFINITION_IN_JSON = ("DefinitionInJSON", "the data definition, in JSON")
    ESD = ("ESD", "ESD file")

    def __init__(self, flag: str, description: str) -> None:
        self.flag = flag
        self.description = description


# `-datacodec` choices for a Data Output (InspireCLI "Data Output
# Parameters": "Specifies an encoding for the output file"), named as Inspire
# Designer's Codepage lists them. Offered on request (Nov 2026): Thai data
# goes out as UTF-8 or the Windows Thai code page.
DATA_CODECS = ("UTF-8", "windows-874-2000")


def is_data_output_type(name: Optional[str]) -> bool:
    """`name` (a File type as in config.yaml) is a Data Output type."""
    return isinstance(resolve_output_type(name), DataOutputFileType)


def resolve_output_type(name: Optional[str]) -> Optional[OutputTypeFlag]:
    """Resolve a raw string from config.yaml (e.g. "PDF", "JSON") against
    OutputFileType first and DataOutputFileType second - same fallback order as
    the original Main.groovy / Main.kt. Returns None for a blank/missing value or
    a name that matches neither enum.
    """
    if not name:
        return None
    try:
        return OutputFileType[name]
    except KeyError:
        pass
    try:
        return DataOutputFileType[name]
    except KeyError:
        return None


def file_types_for_output_kind(kind: Optional[str]) -> List[str]:
    """File type names that fit a workflow output of `kind` - the marker
    InspireCLI `-h` prints after each output name:

    - "Output"      (e.g. `CC_Preview (Output)`)          -> OutputFileType names
    - "Data Output" (e.g. `CC_ReturnFile (Data Output)`)  -> DataOutputFileType names
    - unknown/None (not read from the .wfd yet, or a name typed by hand) -> both
    """
    normalized = " ".join((kind or "").split()).lower()
    if normalized == "output":
        return [t.name for t in OutputFileType]
    if normalized == "data output":
        return [t.name for t in DataOutputFileType]
    return [t.name for t in OutputFileType] + [t.name for t in DataOutputFileType]
