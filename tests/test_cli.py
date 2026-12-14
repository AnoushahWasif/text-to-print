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


def test_check_prints_each_check_and_exits_by_result(tmp_path, capsys):
    import trimesh

    good = tmp_path / "box.stl"
    m = trimesh.creation.box(extents=(20, 20, 10))
    m.apply_translation([10, 10, 5])
    m.export(good)
    assert cli.main(["check", str(good)]) == 0
    out, err = capsys.readouterr()
    assert out.splitlines()[0].startswith("pass  closed")
    assert "7 of 7 checks passed" in err

    assert cli.main(["check", str(good), "--bed", "10", "10", "10"]) == 1
    out, _ = capsys.readouterr()
    assert "FAIL  fits" in out and "too big" in out


def test_check_of_a_broken_file_is_one_line(tmp_path, capsys):
    bad = tmp_path / "bad.stl"
    bad.write_bytes(b"\0" * 80 + (10**6).to_bytes(4, "little"))
    assert cli.main(["check", str(bad)]) == 2
    assert capsys.readouterr().err.startswith("t2p: bad.stl: says 1000000 triangles")


def test_make_runs_the_loop_and_reports(tmp_path, capsys, monkeypatch):
    from openscad import EXE

    if EXE is None:
        pytest.skip("run `t2p tools get` first")
    good = '{"code": "cube([40, 30, 10]);", "parameters": {}, "notes": "a block"}'
    asked = []
    monkeypatch.setattr(cli.llm, "ask", lambda p, model: asked.append(model) or good)
    out = tmp_path / "run"
    assert cli.main(["make", "a block", "-o", str(out), "--model", "qwen2.5-coder:3b"]) == 0
    o, err = capsys.readouterr()
    assert o.startswith(f"{out / 'part.stl'}: passed every check (round 1)")
    assert "round 1: pass" in err and asked == ["qwen2.5-coder:3b"]
    assert f"report {out / 'report.html'}" in err and (out / "report.html").is_file()


def test_make_wont_write_into_a_full_folder(tmp_path, capsys, monkeypatch):
    (tmp_path / "mine.txt").write_text("keep")
    monkeypatch.setattr(cli.llm, "ask", lambda p, model: pytest.fail("asked the model"))
    assert cli.main(["make", "a block", "-o", str(tmp_path)]) == 2
    assert "isn't empty" in capsys.readouterr().err
    assert cli.main(["make", "  ", "-o", str(tmp_path / "new")]) == 2
    assert "description is empty" in capsys.readouterr().err


def test_tweak_refuses_an_unknown_parameter_in_one_line(tmp_path, capsys):
    import json

    (tmp_path / "run.json").write_text(json.dumps(
        {"best_round": 1, "rounds": [{"number": 1, "parameters": {"width": 60}}]}))  # fmt: skip
    (tmp_path / "part.scad").write_text("width = 60; cube(width);")
    assert cli.main(["tweak", str(tmp_path), "--set", "depth=5"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("t2p: 'depth' isn't a parameter of this part (it has: width)")
