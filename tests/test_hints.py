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
