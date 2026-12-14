"""Outputs File type filtering by the output's kind from `<wfd> -h`
("Output" vs "Data Output") - pure logic plus OutputsEditor methods bound
onto a stub (no Tk window)."""

from inspirecli.gui_editors import OutputsEditor
from inspirecli.ui_core.display import CODEC_CHOICES, FILE_TYPE_CHOICES, NO_CODEC, NO_FILE_TYPE
from inspirecli.inspire_service import parse_workflow_outputs
from inspirecli.output_file_type import file_types_for_output_kind, resolve_output_type

OUTPUT_TYPES = [
    "AFP", "PS2", "PS3", "DOCX", "IMAGE", "TNO", "PDF", "PDF_FIXED", "RASTER", "TEXT",
]  # Inspire Designer 17.0 SP8 Engine order
DATA_OUTPUT_TYPES = [
    "CSV", "FLAT", "PURE_FLAT", "NULL", "TSD", "XML", "XLSX", "JSON", "DEFINITION_IN_JSON", "ESD",
]  # Inspire Designer 17.0 SP8 Data Output order


def test_output_kind_offers_print_types_only():
    assert file_types_for_output_kind("Output") == OUTPUT_TYPES


def test_data_output_kind_offers_data_types_only_in_requested_order():
    assert file_types_for_output_kind("Data Output") == DATA_OUTPUT_TYPES
    assert file_types_for_output_kind("  data   output ") == DATA_OUTPUT_TYPES


def test_unknown_kind_offers_every_type():
    assert file_types_for_output_kind(None) == OUTPUT_TYPES + DATA_OUTPUT_TYPES
    assert file_types_for_output_kind("Archive Output") == OUTPUT_TYPES + DATA_OUTPUT_TYPES
    assert FILE_TYPE_CHOICES == [NO_FILE_TYPE] + OUTPUT_TYPES + DATA_OUTPUT_TYPES


def test_multi_is_no_longer_offered_or_resolved():
    assert "MULTI" not in FILE_TYPE_CHOICES
    assert resolve_output_type("MULTI") is None


def test_kinds_come_from_the_help_text_markers():
    help_text = (
        "Outputs:\n"
        "CreditCardWfd-CC_PickupReport (Output)\n"
        "CreditCardWfd-CC_ReturnFile (Data Output)\n"
    )
    outputs = parse_workflow_outputs(help_text)
    assert [(o.name, o.kind) for o in outputs] == [
        ("CreditCardWfd-CC_PickupReport", "Output"),
        ("CreditCardWfd-CC_ReturnFile", "Data Output"),
    ]


class _Box:
    def __init__(self, value):
        self.value = value
        self.values = []

    def get(self):
        return self.value

    def set(self, value):
        self.value = value

    def configure(self, values=None):
        if values is not None:
            self.values = list(values)


class _CodecBox(_Box):
    """Codec dropdown: records whether it is shown (packed) or hidden."""

    def __init__(self, value=None):
        super().__init__(value or NO_CODEC)
        self.shown = False

    def winfo_ismapped(self):
        return self.shown

    def pack(self, **_kwargs):
        self.shown = True

    def pack_forget(self):
        self.shown = False


class _FakeEditor:
    file_type_choices_for = OutputsEditor.file_type_choices_for
    _refresh_file_types = OutputsEditor._refresh_file_types
    _refresh_codec = staticmethod(OutputsEditor._refresh_codec)
    to_list = OutputsEditor.to_list
    file_type_mismatches = OutputsEditor.file_type_mismatches
    set_known_outputs = OutputsEditor.set_known_outputs

    def __init__(self, rows):
        self.known_outputs = []
        self.known_output_kinds = {}
        self.rows = [
            {
                "module": _Box(name), "file_type": _Box(file_type), "codec": _CodecBox(),
                "config": _Box("x.job"), "filename": _Box(""),
            }
            for name, file_type in rows
        ]


def _editor_after_read(rows):
    editor = _FakeEditor(rows)
    editor.set_known_outputs(
        ["CC_Preview", "CC_ReturnFile"], {"CC_Preview": "Output", "CC_ReturnFile": "Data Output"}
    )
    return editor


def test_read_filters_each_rows_choices_by_its_kind():
    editor = _editor_after_read([("CC_Preview", "PDF"), ("CC_ReturnFile", "JSON"), ("Typed", NO_FILE_TYPE)])
    assert editor.rows[0]["file_type"].values == [NO_FILE_TYPE] + OUTPUT_TYPES
    assert editor.rows[1]["file_type"].values == [NO_FILE_TYPE] + DATA_OUTPUT_TYPES
    assert editor.rows[2]["file_type"].values == FILE_TYPE_CHOICES


def test_read_keeps_a_mismatched_value_but_reports_it():
    editor = _editor_after_read([("CC_ReturnFile", "PDF"), ("CC_Preview", "PDF")])
    assert editor.rows[0]["file_type"].get() == "PDF"  # never changed silently
    assert editor.file_type_mismatches() == ["CC_ReturnFile: PDF is not a Data Output type"]


def test_picking_a_module_clears_a_type_that_does_not_fit():
    editor = _editor_after_read([("CC_ReturnFile", "PDF")])
    row = editor.rows[0]
    editor._refresh_file_types(row, reset_invalid=True)
    assert row["file_type"].get() == NO_FILE_TYPE

    row["module"].value, row["file_type"].value = "CC_Preview", "PS3"
    editor._refresh_file_types(row, reset_invalid=True)
    assert row["file_type"].get() == "PS3"


# ------------------------------------------------------------------ data codec


def test_codec_dropdown_is_shown_for_data_output_types_only():
    editor = _FakeEditor([("Report", "CSV"), ("Print", "PDF"), ("Unset", NO_FILE_TYPE)])
    for row in editor.rows:
        editor._refresh_codec(row)
    assert [row["codec"].shown for row in editor.rows] == [True, False, False]
    assert CODEC_CHOICES == [NO_CODEC, "UTF-8", "windows-874-2000"]

    editor.rows[1]["file_type"].set("XLSX")  # Print switched to a Data Output type
    editor._refresh_codec(editor.rows[1])
    assert editor.rows[1]["codec"].shown is True
    editor.rows[0]["file_type"].set("PDF")
    editor._refresh_codec(editor.rows[0])
    assert editor.rows[0]["codec"].shown is False


def test_codec_is_saved_only_when_chosen():
    editor = _FakeEditor([("Report", "CSV"), ("Other", "TSD")])
    editor.rows[0]["codec"].set("windows-874-2000")
    saved = editor.to_list()
    assert saved[0]["dataCodec"] == "windows-874-2000"
    assert "dataCodec" not in saved[1]
