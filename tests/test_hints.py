from openscad import needs_openscad

from t2p import hints, render

# dev description 0, as qwen2.5-coder:7b answered it twice
SHAPE_IN_VARIABLE = """width = 40;
height = 30;
depth = 15;
wall_thickness = 2;

box = difference() {
  cube([width, height, depth], center = true);
  translate([0, 0, 2]) cube([36, 26, depth], center = true);
};

box;"""
PARSE = "Parser error: syntax error in file model.scad, line 6"


def test_a_shape_in_a_variable_is_explained():
    hint = hints.explain(SHAPE_IN_VARIABLE, [PARSE, "Can't parse file 'model.scad'!"])
    assert "line 6: box = difference(...)" in hint
    assert "module box() { ... }" in hint and "box();" in hint


def test_no_hint_without_a_parse_error():
    # an unused shape variable only warns; the render failed for some other reason
    assert hints.explain(SHAPE_IN_VARIABLE, ["Current top level object is empty."]) == ""


def test_no_hint_for_an_ordinary_syntax_error():
    assert hints.explain("cube(10)\nsphere(5);", [PARSE]) == ""


def test_numbers_and_calls_to_own_functions_are_not_shapes():
    code = "w = 40;\nr = radius(3);\nc = cube_size;\npts = [for (i = [0:5]) i];\ncube(w);"
    assert hints.explain(code, [PARSE]) == ""


def test_commented_out_lines_are_ignored():
    assert hints.explain("// box = union() { cube(1); }\ncube(1)", [PARSE]) == ""


def test_several_lines_are_capped():
    code = "\n".join(f"p{i} = cube({i + 1});" for i in range(5))
    hint = hints.explain(code, [PARSE])
    assert hint.count("line ") == hints.MAX_LINES and "module p0()" in hint


@needs_openscad
def test_openscad_names_the_line_the_hint_looks_for(tmp_path):
    result = render.render(SHAPE_IN_VARIABLE, tmp_path / "box.stl")
    assert not result.ok
    assert any("line 6" in e for e in result.errors), result.errors
    assert "box = difference" in hints.explain(SHAPE_IN_VARIABLE, result.errors)


# dev 7's warnings, as OpenSCAD wrote them (after repeats were dropped)
DEV_7 = [
    'Ignoring unknown variable "pi" in file model.scad, line 6',
    "undefined operation (number * undefined) in file model.scad, line 6",
    "Ignoring unknown module 'chamfered_cube' in file model.scad, line 17",
]


def test_unknown_names_are_listed_with_their_lines():
    hint = hints.unknown(DEV_7)
    assert "variable pi (line 6; OpenSCAD's own is PI)" in hint
    assert "module chamfered_cube (line 17)" in hint
    assert "undefined operation" not in hint


def test_a_name_used_on_several_lines_is_named_once():
    warnings = [f"Ignoring unknown module 'box' in file model.scad, line {n}" for n in (9, 12, 12)]
    hint = hints.unknown(warnings)
    assert hint.count("module box") == 1 and "(lines 9, 12; OpenSCAD's own is cube)" in hint


def test_unknown_functions_and_names_without_a_line():
    hint = hints.unknown(["Ignoring unknown function 'rounded' in file model.scad, line 3",
                          "Ignoring unknown variable 'w'"])  # fmt: skip
    assert "function rounded (line 3)" in hint and "variable w." in hint


def test_no_unknown_names_no_hint():
    assert hints.unknown(["Viewall and autocenter disabled in favor of $vp*"]) == ""
    assert hints.unknown([]) == ""


def test_the_names_listed_are_capped():
    warnings = [f"Ignoring unknown module 'm{i}' in file model.scad, line {i}" for i in range(9)]
    assert hints.unknown(warnings).count("module m") == hints.MAX_NAMES


@needs_openscad
def test_openscad_warns_in_the_form_the_hint_reads(tmp_path):
    code = "module tray() { difference() { box([120, 20, 10]); box([40, 20, 10]); } }\ntray();"
    result = render.render(code, tmp_path / "tray.stl")
    assert not result.ok and result.errors == ["Current top level object is empty."]
    assert "module box (line 1; OpenSCAD's own is cube)" in hints.unknown(result.warnings)
