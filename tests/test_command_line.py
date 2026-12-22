"""ui_core.command_line: a PowerShell / cmd command pasted into External
Tools -> path + arguments that run the same through cmd.exe."""

import subprocess
import sys

import pytest

from inspirecli.ui_core.command_line import PasteCommandError, cmd_quote, parse_pasted_command

SAMPLE = r"""[Console]::OutputEncoding = [Text.Encoding]::UTF8
& 'C:\tools\itext-utils-v1.8.0\itext-utils.exe' split `
  -i "D:\docs\ตัวอย่าง archive\In put" `
  -o "D:\docs\ตัวอย่าง archive\Output" --file-pattern "WELCOME_*.pdf" `
  --split-by text --region 93.5,306.8,403.9,14 `
  --match '(?<!\d)\d{3}-?\d-?\d{5}-?\d(?!\d)' --strip "-" `
  --compress `
  --export-index "D:\docs\ตัวอย่าง archive\Output"
"""

SAMPLE_ARGV = [
    "split", "-i", r"D:\docs\ตัวอย่าง archive\In put", "-o", r"D:\docs\ตัวอย่าง archive\Output",
    "--file-pattern", "WELCOME_*.pdf", "--split-by", "text", "--region", "93.5,306.8,403.9,14",
    "--match", r"(?<!\d)\d{3}-?\d-?\d{5}-?\d(?!\d)", "--strip", "-", "--compress",
    "--export-index", r"D:\docs\ตัวอย่าง archive\Output",
]


def test_powershell_script_becomes_path_and_cmd_arguments():
    pasted = parse_pasted_command(SAMPLE)
    assert pasted.path == r"C:\tools\itext-utils-v1.8.0\itext-utils.exe"
    assert pasted.warnings == []
    assert pasted.arguments == (
        r'split -i "D:\docs\ตัวอย่าง archive\In put" -o "D:\docs\ตัวอย่าง archive\Output" '
        r"--file-pattern WELCOME_*.pdf --split-by text --region 93.5,306.8,403.9,14 "
        r'--match "(?<!\d)\d{3}-?\d-?\d{5}-?\d(?!\d)" --strip - --compress '
        r'--export-index "D:\docs\ตัวอย่าง archive\Output"'
    )


@pytest.mark.skipif(sys.platform != "win32", reason="checks what cmd.exe passes on")
def test_the_program_receives_the_same_arguments_through_cmd(tmp_path):
    out = tmp_path / "argv.txt"
    code = f"import sys;open(r'{out}','w',encoding='utf-8').write('\\n'.join(sys.argv[1:]))"
    arguments = parse_pasted_command(SAMPLE).arguments
    # Same form as external_tools.run_external_tool: "<path>" <arguments>, shell=True.
    subprocess.run(f'"{sys.executable}" -c "{code}" {arguments}', shell=True, check=True)
    assert out.read_text(encoding="utf-8").split("\n") == SAMPLE_ARGV


@pytest.mark.parametrize("arg, quoted", [
    ("plain", "plain"),
    ("a b", '"a b"'),
    ("x<y", '"x<y"'),
    ("a|b&c^d", '"a|b&c^d"'),
    ('say "hi"', r'"say \"hi\""'),
    ("C:\\out dir\\", '"C:\\out dir\\\\"'),
    ("", '""'),
])
def test_cmd_quote(arg, quoted):
    assert cmd_quote(arg) == quoted


def test_powershell_quotes_and_escapes():
    pasted = parse_pasted_command("& 'C:\\Program Files\\t.exe' 'it''s' \"a`\"b\" `$x")
    assert pasted.path == "C:\\Program Files\\t.exe"
    assert pasted.arguments == r"""it's "a\"b" $x"""
    assert pasted.warnings == []  # `$ is a literal dollar, not a variable


def test_powershell_variable_is_reported():
    pasted = parse_pasted_command('& tool.exe -o "$env:TEMP\\out"')
    assert pasted.arguments == '-o $env:TEMP\\out'
    assert any("variable" in w for w in pasted.warnings)


def test_percent_is_reported():
    pasted = parse_pasted_command("& tool.exe '100%'")
    assert any("%" in w for w in pasted.warnings)


def test_cmd_command_keeps_its_arguments():
    pasted = parse_pasted_command('"C:\\Program Files\\t.exe" -a "x y" ^\n  -b 2\n')
    assert pasted.path == "C:\\Program Files\\t.exe"
    assert pasted.arguments == '-a "x y" -b 2'


def test_unquoted_cmd_program():
    pasted = parse_pasted_command("chcp 65001 > nul\ntool.exe -v")
    assert (pasted.path, pasted.arguments) == ("tool.exe", "-v")


@pytest.mark.parametrize("text, words", [
    ("", "empty"),
    ("   \n ", "empty"),
    ("[Console]::OutputEncoding = [Text.Encoding]::UTF8\n", "No command"),
    ("& a.exe\n& b.exe\n", "more than one"),
    ("& a.exe -x | Out-File log.txt", "one program"),
    ("& 'a.exe", "not closed"),
])
def test_errors_have_a_message(text, words):
    with pytest.raises(PasteCommandError, match=words):
        parse_pasted_command(text)


def test_config_placeholders_are_kept_quoted_without_a_warning():
    pasted = parse_pasted_command(
        "& 'C:\\t\\x.exe' split `\n  -i \"${path.input}\" `\n  -o ${path.output}\\out --name '${settings.name}'"
    )
    assert pasted.arguments == 'split -i "${path.input}" -o "${path.output}\\out" --name "${settings.name}"'
    assert pasted.warnings == []
