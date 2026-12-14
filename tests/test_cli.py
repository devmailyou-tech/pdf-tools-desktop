from pdf_tools.cli import main


def test_cli_list_and_run(sample_pdf, out, capsys):
    assert main(["list"]) == 0
    assert "merge" in capsys.readouterr().out
    assert main(["run", "rotate", str(sample_pdf), "-o", str(out), "-p", "angle=180"]) == 0
    assert capsys.readouterr().out.strip().endswith("sample_rotation180.pdf")


def test_cli_reports_errors(sample_pdf, out, capsys):
    assert main(["run", "remove_pages", str(sample_pdf), "-o", str(out), "-p", "pages=99"]) == 1
    assert "hors limites" in capsys.readouterr().err
