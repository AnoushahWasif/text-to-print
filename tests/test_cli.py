import pytest

from t2p import cli


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert "t2p 0.1.0" in capsys.readouterr().out


def test_no_arguments_prints_help(capsys):
    assert cli.main([]) == 0
    assert "usage: t2p" in capsys.readouterr().out


def test_tools_get_prints_where_openscad_is(tmp_path, capsys, monkeypatch):
    exe = tmp_path / "openscad.com"
    monkeypatch.setattr(cli.tools, "executable", lambda: exe)
    monkeypatch.setattr(cli.tools, "get", lambda: exe)
    assert cli.main(["tools", "get"]) == 0
    assert capsys.readouterr().out == f"OpenSCAD 2026.12.04: {exe}\n"


def test_tools_get_failure_is_one_line(capsys, monkeypatch):
    monkeypatch.setattr(cli.tools, "executable", lambda: None)

    def fail():
        raise cli.ToolError("OpenSCAD.zip: SHA-256 doesn't match the pin")

    monkeypatch.setattr(cli.tools, "get", fail)
    assert cli.main(["tools", "get"]) == 2
    err = capsys.readouterr().err
    assert err.endswith("t2p: OpenSCAD.zip: SHA-256 doesn't match the pin\n")
