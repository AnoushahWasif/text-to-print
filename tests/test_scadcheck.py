import random

import pytest
from openscad import needs_openscad, triangles

from t2p import render, scadcheck

TETRA = """solid s
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 10 0 0
vertex 0 10 0
endloop
endfacet
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 0 10 0
vertex 0 0 10
endloop
endfacet
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 0 0 10
vertex 10 0 0
endloop
endfacet
facet normal 0 0 1
outer loop
vertex 10 0 0
vertex 0 0 10
vertex 0 10 0
endloop
endfacet
endsolid s
"""


@pytest.fixture
def secrets(tmp_path):
    """Files outside the sandbox that model-written code should never reach."""
    folder = tmp_path / "private"
    folder.mkdir()
    (folder / "secret.stl").write_text(TETRA)
    (folder / "heights.dat").write_text("1 2 3\n4 5 6\n7 8 9\n")
    (folder / "lib.scad").write_text("module secret_part() { cube(7); }\nsecret_part();\n")
    return folder


def tricks(folder):
    p = folder.as_posix()
    return {
        "import": f'import("{p}/secret.stl");',
        "surface": f'surface(file = "{p}/heights.dat");',
        "include": f"include <{p}/lib.scad>",
        "use": f"use <{p}/lib.scad>\nsecret_part();",
    }


@needs_openscad
@pytest.mark.parametrize("name", ["import", "surface", "include", "use"])
def test_each_trick_reads_a_real_file_without_the_check(tmp_path, secrets, name):
    out = tmp_path / "out.stl"
    raw = render._run(tricks(secrets)[name], out)
    assert raw.ok and triangles(out) > 0  # the sandbox alone lets an absolute path through
    if name == "import":
        assert triangles(out) == 4  # the planted file's own triangles
    out.unlink()

    checked = render.render(tricks(secrets)[name], out)
    assert not checked.ok and checked.refused and not out.exists()
    assert checked.seconds == 0.0 and checked.errors[0].startswith("refused: line 1:")


@pytest.mark.parametrize(
    "code",
    [
        'import ("/x.stl");',
        'import\n(\n"/x.stl");',
        'import/* hidden */("/x.stl");',
        'translate([0,0,1]) import(file = "/x.stl", convexity = 3);',
        'import_stl("/x.stl");',
        'surface("C:\\\\Users\\\\me\\\\h.png");',
        'dxf_dim(file = "/x.dxf", name = "w");',
        "include</x.scad>",
        "use\t<C:/x.scad>",
        'text("hi", font = "C:/Windows/Fonts/arial.ttf");',
        'text("hi", font = "evil.OTF");',
        'module m() { import("/x.stl"); }',
        # OpenSCAD reads "use <" as a file statement even inside an expression
        "use = 2; x = use < 3; cube(1);",
    ],
)
def test_file_access_is_refused_however_it_is_written(code):
    assert scadcheck.check(code), code


@pytest.mark.parametrize(
    "code",
    [
        'echo("import(/etc/passwd) is only text");',
        '// import("/x.stl");\ncube(1);',
        "/* use <x.scad> */ cube(1);",
        "use_count = 3; cube(use_count);",
        "imported = 1; cube(imported);",
        'text("hi", font = "Liberation Sans:style=Bold");',
        "$fn = 64; sphere(5);",
        "sphere(r = 5, $fn = 256);",
        "$fa = 2; $fs = 0.4; cylinder(h = 10, r = 3);",
        "for (i = [0:2:100]) translate([i, 0, 0]) cube(1);",
        "for (i = [0:n]) cube(i);",
        "difference() { cube([60, 40, 20]); translate([2, 2, 2]) cube([56, 36, 20]); }",
    ],
)
def test_ordinary_code_is_allowed(code):
    assert scadcheck.check(code) == []


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("$fn = 1000; sphere(5);", "outside 0..256"),
        ("sphere(5, $fn = 1e9);", "outside 0..256"),
        ("$fn = -1;", "outside 0..256"),
        ("$fs = 0.01;", "outside 0.1"),
        ("$fa = 0.1;", "outside 1..360"),
        ("$fn = big; sphere(5);", "plain number"),
        ("$fn = 32 * 32;", "plain number"),
        ("$fn = 64; cylinder(h = 4, d = 9, $fn = $fn * 10);", "plain number"),
        ("$fn = 64; cylinder(h = 4, d = 9, $fn = $fa);", "plain number"),
        ("$fn = $fn + 1;", "plain number"),
        ("for (i = [0:1e6]) cube(1);", "steps; at most 10000"),
        ("for (i = [0:0.001:100]) cube(1);", "steps; at most 10000"),
        ('x = "unclosed;', "never closed"),
        ("/* unclosed", "never closed"),
    ],
)
def test_runaway_settings_and_broken_code_are_refused(code, message):
    problems = scadcheck.check(code)
    assert problems and message in problems[0]


def test_problems_say_which_line():
    code = 'cube(1);\n\n// fine\n/* two\nlines */\nimport("/x.stl");\n'
    assert scadcheck.check(code) == ["line 6: import() reads a file, which isn't allowed"]


def test_problem_list_is_capped():
    code = "\n".join('import("/x.stl");' for _ in range(100))
    assert len(scadcheck.check(code)) == scadcheck.MAX_PROBLEMS


def test_the_tokeniser_never_crashes_on_noise():
    rng = random.Random(3)
    alphabet = 'abc$fn=[]:;"/*\\\n<>()0123456789.e-+ import use include surface'
    for _ in range(2000):
        code = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 120)))
        assert isinstance(scadcheck.check(code), list)


def test_a_special_variable_passed_on_as_itself_is_fine():
    # the 14b model's coaster: $fn is checked where it's set, then passed on unchanged
    code = """$fn = 64;
difference() {
  cylinder(h = 4, d = 90, $fn = $fn);
  cylinder(h = 2.8, d = 87.6, $fn = $fn);
}
module m($fa = $fa, $fs = $fs) sphere(5);
m();"""
    assert scadcheck.check(code) == []


def test_the_refusal_shows_a_form_that_is_accepted():
    (problem,) = scadcheck.check("n = 64;\n$fn = n;")
    assert problem == (
        "line 2: $fn must be set to a plain number, like $fn = 64, not a name or a sum"
    )
    assert scadcheck.check(problem.split("like ")[1].split(",")[0] + ";") == []
