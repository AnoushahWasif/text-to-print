import os
import struct

import psutil
import pytest

from t2p import render, tools
from t2p.render import RenderError

EXE = tools.executable()
# CI sets T2P_REQUIRE_OPENSCAD so a missing OpenSCAD fails there instead of skipping
needs_openscad = pytest.mark.skipif(
    EXE is None and not os.environ.get("T2P_REQUIRE_OPENSCAD"),
    reason="run `t2p tools get` first",
)
HEAVY = "$fn = 256; for (i = [0:200]) translate([i * 3, 0, 0]) sphere(1);"


def triangles(stl) -> int:
    data = stl.read_bytes()
    (count,) = struct.unpack("<I", data[80:84])
    assert len(data) == 84 + 50 * count  # a well-formed binary STL
    return count


def openscad_processes() -> set[int]:
    found = set()
    for p in psutil.process_iter(["name"]):
        if "openscad" in (p.info["name"] or "").lower():
            found.add(p.pid)
    return found


def test_command_names_only_files_in_the_sandbox(tmp_path):
    args = render.command(tmp_path / "openscad.com")
    assert args[1:] == ["--backend=manifold", "--export-format=binstl", "-o", "model.stl",
                        "model.scad"]  # fmt: skip


def test_library_path_is_cleared(monkeypatch):
    monkeypatch.setenv("OPENSCADPATH", "C:/somewhere/libraries")
    assert "OPENSCADPATH" not in render._env()


def test_messages_keeps_errors_and_warnings_only():
    text = (
        "Geometries in cache: 1\n"
        "ERROR: Parser error: syntax error in file model.scad, line 2\n"
        "WARNING: Can't open import file 'x.stl'\n"
        "Total rendering time: 0:00:00.012\n"
        "TRACE: called by 'cube'\n"
    )
    assert render.messages(text) == (
        ["Parser error: syntax error in file model.scad, line 2"],
        ["Can't open import file 'x.stl'", "called by 'cube'"],
    )
    many = "\n".join(f"ERROR: e{i} " + "x" * 500 for i in range(50))
    errors, _ = render.messages(many)
    assert len(errors) == render.MAX_LINES and all(len(e) <= 300 for e in errors)


def test_too_long_code_or_no_openscad_is_refused(tmp_path, monkeypatch):
    with pytest.raises(RenderError, match="longer than"):
        render.render("x" * (render.MAX_CODE + 1), tmp_path / "a.stl")
    monkeypatch.setattr(render.tools, "executable", lambda: None)
    with pytest.raises(RenderError, match="t2p tools get"):
        render.render("cube(1);", tmp_path / "a.stl")


@needs_openscad
def test_a_cube_renders_to_a_binary_stl(tmp_path):
    out = tmp_path / "cube.stl"
    r = render.render("cube(10);", out)
    assert r.ok and r.stl == out and r.errors == [] and r.stopped is None
    assert triangles(out) == 12
    assert list(tmp_path.iterdir()) == [out]


@needs_openscad
@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("cube(10)\nsphere(;", "syntax error in file model.scad, line 2"),
        ("x = 3;", "top level object is empty"),
    ],
)
def test_bad_code_fails_with_openscads_message(tmp_path, code, error):
    out = tmp_path / "bad.stl"
    r = render.render(code, out)
    assert not r.ok and r.stl is None and not out.exists()
    assert any(error in e for e in r.errors)


@needs_openscad
def test_a_relative_import_finds_nothing_in_the_sandbox(tmp_path, monkeypatch):
    # a file the code names, sitting in the folder the command is started from
    monkeypatch.chdir(tmp_path)
    (tmp_path / "secret.stl").write_text("solid secret\nendsolid secret\n")
    r = render.render('import("secret.stl");', tmp_path / "out.stl")
    assert not r.ok
    assert any("Can't open import file" in w for w in r.warnings)


@needs_openscad
@pytest.mark.parametrize(
    ("limits", "stopped"),
    [({"timeout": 2}, "time"), ({"memory_mb": 150, "timeout": 60}, "memory")],
)
def test_runaway_renders_are_killed_and_leave_nothing(tmp_path, limits, stopped):
    before = openscad_processes()
    out = tmp_path / "heavy.stl"
    r = render.render(HEAVY, out, **limits)
    assert not r.ok and r.stopped == stopped and not out.exists()
    assert r.errors[0].startswith(f"render stopped: over the {stopped} limit")
    assert r.seconds < 15
    assert openscad_processes() <= before  # nothing left running


@needs_openscad
def test_an_stl_over_the_size_cap_is_refused(tmp_path):
    out = tmp_path / "big.stl"
    r = render.render("cube(10);", out, max_stl=100)
    assert not r.ok and r.stopped == "size" and not out.exists()
