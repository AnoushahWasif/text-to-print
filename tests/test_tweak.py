import json

import pytest
from openscad import needs_openscad

from t2p import checks, loop, render, tweak
from t2p.render import RenderError
from t2p.tweak import TweakError

TRAY = (
    "width = 60;\nwall = 2;\nhollow = true;\n"
    "difference() {\n  cube([width, 40, 20]);\n"
    "  if (hollow) translate([wall, wall, wall]) cube([width - 2 * wall, 40 - 2 * wall, 20]);\n}\n"
)


@pytest.mark.parametrize(
    ("defines", "args"),
    [
        ({"width": 90}, ["-D", "width=90"]),
        ({"wall": 1.5, "hollow": False}, ["-D", "wall=1.5", "-D", "hollow=false"]),
        ({}, []),
    ],
)
def test_define_args_are_plain_names_and_values(defines, args):
    assert render.define_args(defines) == args


@pytest.mark.parametrize(
    "defines",
    [
        {'width; import("/etc/passwd")': 1},
        {"$fn": 1000},
        {"width": '90); import("x"'},
        {"width": float("nan")},
        {"width": 1e9},
        {"w": None},
    ],
)
def test_define_args_refuse_anything_else(defines):
    with pytest.raises(RenderError):
        render.define_args(defines)


@pytest.mark.parametrize(("text", "v"), [("90", 90), ("1.5", 1.5), (" TRUE ", True),
                                          ("false", False), ("-3", -3)])  # fmt: skip
def test_values_become_python_numbers_or_booleans(text, v):
    assert tweak.value(text) == v and type(tweak.value(text)) is type(v)


@pytest.mark.parametrize("text", ["", "abc", "1e9", "nan", "inf", "90); import(1"])
def test_other_values_are_refused(text):
    with pytest.raises(TweakError):
        tweak.value(text)


def test_only_the_runs_own_parameters_can_be_set():
    allowed = {"width": 60, "wall": 2}
    assert tweak.parse(["width=90", " wall = 3"], allowed) == {"width": 90, "wall": 3}
    with pytest.raises(TweakError, match="isn't a parameter of this part"):
        tweak.parse(["depth=5"], allowed)
    with pytest.raises(TweakError, match="name=value"):
        tweak.parse(["width"], allowed)


@pytest.fixture
def finished(tmp_path):
    good = json.dumps({"code": TRAY, "parameters": {"width": 60, "wall": 2, "hollow": True},
                       "notes": "a tray"})  # fmt: skip
    loop.make("a tray", lambda p: good, tmp_path)
    return tmp_path


@needs_openscad
def test_a_tweak_renders_the_new_size_and_checks_it(finished):
    log = tweak.tweak(finished, ["width=90"])
    assert log["rendered"] and log["passed"] and log["overrides"] == {"width": 90}
    mesh = checks.load(finished / "tweak.stl")
    assert mesh.extents[0] == pytest.approx(90.0)
    assert checks.load(finished / "part.stl").extents[0] == pytest.approx(60.0)  # untouched


@needs_openscad
def test_a_tweak_can_make_a_part_fail_its_checks(finished):
    log = tweak.tweak(finished, ["wall=0.4"])
    assert log["rendered"] and not log["passed"]
    assert any(c["name"] == "walls" and not c["passed"] for c in log["checks"])
    saved = json.loads((finished / "tweak.json").read_text())
    assert saved["overrides"] == {"wall": 0.4}


def test_a_folder_without_a_run_is_refused(tmp_path):
    with pytest.raises(TweakError, match="no finished run"):
        tweak.tweak(tmp_path, ["width=1"])
