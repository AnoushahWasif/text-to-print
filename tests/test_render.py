import psutil
import pytest
from openscad import needs_openscad, triangles

from t2p import render
from t2p.render import RenderError

HEAVY = "$fn = 256; for (i = [0:200]) translate([i * 3, 0, 0]) sphere(1);"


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
    # the sandbox on its own: render() would refuse this before OpenSCAD runs
    r = render._run('import("secret.stl");', tmp_path / "out.stl")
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


def test_preview_commands_are_fixed_per_view(tmp_path):
    for view in render.VIEWS:
        args = render.command(tmp_path / "openscad.com", render.png(view))
        assert args[-3:] == ["-o", "model.png", "model.scad"]
        assert f"--camera={render.VIEWS[view]}" in args and "--render" in args
    with pytest.raises(RenderError, match="no view 'under'"):
        render.preview("cube(1);", tmp_path / "x.png", "under")


def test_refused_code_is_never_previewed(tmp_path):
    r = render.preview('import("/etc/passwd");', tmp_path / "x.png")
    assert r.refused and not (tmp_path / "x.png").exists()


@needs_openscad
@pytest.mark.parametrize("view", sorted(render.VIEWS))
def test_each_view_renders_a_png(tmp_path, view):
    out = tmp_path / f"{view}.png"
    tray = "difference() { cube([60, 40, 20]); translate([3, 3, 3]) cube([54, 34, 20]); }"
    r = render.preview(tray, out, view)
    assert r.ok, r.errors
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and out.stat().st_size > 2000


def test_repeated_messages_dont_crowd_out_the_rest():
    loop = 'WARNING: Ignoring unknown variable "pi" in file model.scad, line 6\n' * 50
    last = "WARNING: Ignoring unknown module 'chamfered_cube' in file model.scad, line 17"
    _, warnings = render.messages(loop + last)
    assert warnings == [
        'Ignoring unknown variable "pi" in file model.scad, line 6',
        "Ignoring unknown module 'chamfered_cube' in file model.scad, line 17",
    ]


class Fake:
    """A stand-in process whose memory reading fails in a chosen way."""

    def __init__(self, error=None, rss=50e6):
        self.error, self.rss = error, rss

    def children(self, recursive=False):
        if self.error:
            raise self.error
        return []

    def memory_info(self):
        return type("Mem", (), {"rss": self.rss})()


def test_memory_is_the_whole_tree_or_unknown():
    assert render._tree_mb(Fake()) == 50.0
    assert render._tree_mb(Fake(psutil.NoSuchProcess(1))) == 0.0  # it has just exited
    # can't be read, so the limit can't be kept: not 0 MB
    assert render._tree_mb(Fake(psutil.AccessDenied(1))) is None
    assert render._tree_mb(Fake(OSError(22, "The paging file is too small"))) is None


@needs_openscad
@pytest.mark.parametrize("error", [OSError(22, "The paging file is too small"),
                                   psutil.AccessDenied(1)])  # fmt: skip
def test_a_render_whose_memory_cant_be_read_is_stopped(tmp_path, monkeypatch, error):
    # as in the 14b dev run: Windows short of memory while a render was being watched
    def fail(self, recursive=False):
        raise error

    before = openscad_processes()
    monkeypatch.setattr(psutil.Process, "children", fail)
    out = tmp_path / "heavy.stl"
    r = render.render(HEAVY, out)
    assert not r.ok and r.stopped == "watch" and not out.exists()
    assert r.errors[0] == ("render stopped: its memory couldn't be measured, so the 2048 MB "
                           "limit couldn't be kept")  # fmt: skip
    assert openscad_processes() <= before  # killed, even without its list of children


def test_a_child_that_exits_while_being_measured_is_not_a_failure():
    # 5 of 200 plain cube renders were stopped before this: the root process exited between
    # listing it and reading its memory
    class Gone(Fake):
        def memory_info(self):
            raise psutil.NoSuchProcess(1)

    class Parent(Fake):
        def children(self, recursive=False):
            return [Gone()]

    assert render._tree_mb(Parent()) == 50.0


@needs_openscad
def test_plain_renders_are_never_stopped_by_the_watch(tmp_path):
    results = [render.render("cube(10);", tmp_path / f"{i}.stl") for i in range(100)]
    assert [r.stopped for r in results if not r.ok] == []
