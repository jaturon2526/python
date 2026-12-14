"""console_text: UTF-8 first, Windows code page (cp874) as the fallback."""

from inspirecli.console_text import decode_console_line, decode_console_text

THAI = "สรุปผล หน้าทั้งหมด : 5"


def test_utf8_thai_is_decoded_as_utf8():
    assert decode_console_line(THAI.encode("utf-8") + b"\r\n", fallback="cp874") == THAI


def test_cp874_thai_falls_back_to_the_code_page():
    assert decode_console_line(THAI.encode("cp874") + b"\n", fallback="cp874") == THAI


def test_utf8_bom_is_dropped():
    assert decode_console_line(b"\xef\xbb\xbf" + "ไทย".encode("utf-8"), fallback="cp874") == "ไทย"


def test_ascii_is_unchanged_and_bad_bytes_never_raise():
    assert decode_console_line(b"Job finished\n", fallback="cp874") == "Job finished"
    assert decode_console_line(b"\xff\xfe\n", fallback="ascii") == "��"


def test_mixed_output_is_decoded_line_by_line():
    raw = THAI.encode("utf-8") + b"\n" + THAI.encode("cp874") + b"\r\nplain\n"
    assert decode_console_text(raw, fallback="cp874").splitlines() == [THAI, THAI, "plain"]
