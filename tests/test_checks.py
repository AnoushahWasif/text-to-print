"""Each check against hand-made meshes with one known fault. A check that misses its fault is a
bug, and one that flags a sound part is a false alarm."""

import struct

import numpy as np
import pytest
import trimesh
from openscad import needs_openscad

from t2p import checks, render
from t2p.checks import MeshError, Printer


def box(x=20.0, y=20.0, z=10.0, at=(0.0, 0.0, 0.0)) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=(x, y, z))
    m.apply_translation(np.array(at) + [x / 2, y / 2, z / 2])
    return m


def result(mesh, name, printer=None):
    return next(c for c in checks.basic(mesh, printer or Printer()) if c.name == name)


def test_a_sound_box_passes_everything():
    found = checks.basic(box())
    assert [c.name for c in found] == ["closed", "oriented", "one body", "on the bed", "fits"]
    assert all(c.passed for c in found), [c.detail for c in found if not c.passed]
    assert result(box(), "on the bed").value == pytest.approx(400.0)


def test_a_missing_face_is_an_open_mesh():
    m = box()
    m.update_faces(np.arange(len(m.faces)) != 0)  # drop one triangle
    c = result(m, "closed")
    assert not c.passed and c.value == 3.0 and "holes" in c.detail


def test_an_inside_out_box_is_caught():
    m = box()
    m.invert()
    c = result(m, "oriented")
    assert not c.passed and "inside out" in c.detail


def test_one_flipped_face_is_inconsistent():
    m = box()
    faces = m.faces.copy()
    faces[0] = faces[0][::-1]
    m = trimesh.Trimesh(m.vertices, faces, process=False)
    c = result(m, "oriented")
    assert not c.passed and "different ways" in c.detail


def test_a_floating_part_is_a_second_body():
    m = trimesh.util.concatenate([box(), box(5, 5, 5, at=(5, 5, 30))])
    c = result(m, "one body")
    assert not c.passed and c.value == 2.0
    assert (
        "main part is 20.0 x 20.0 x 10.0 mm at x 0.0 to 20.0, y 0.0 to 20.0, z 0.0 to 10.0"
        in c.detail
    )
    assert (
        "a 5.0 x 5.0 x 5.0 mm part at x 5.0 to 10.0, y 5.0 to 10.0, z 30.0 to 35.0, "
        "20.0 mm from it" in c.detail
    )


def test_the_main_part_is_the_biggest_whatever_the_order():
    m = trimesh.util.concatenate([box(5, 5, 5, at=(50, 0, 0)), box(40, 40, 4)])
    c = result(m, "one body")
    assert "main part is 40.0 x 40.0 x 4.0 mm" in c.detail and "10.0 mm from it" in c.detail


def test_a_part_that_only_touches_is_zero_away():
    # meshes that touch but were never merged into one surface, as concatenating two boxes
    m = trimesh.util.concatenate([box(), box(5, 5, 5, at=(0, 0, 10))])
    c = result(m, "one body")
    assert "0.0 mm from it" in c.detail


def test_many_loose_parts_are_capped():
    pins = [box(1, 1, 1, at=(30 + 3 * i, 0, 0)) for i in range(6)]
    c = result(trimesh.util.concatenate([box(), *pins]), "one body")
    assert c.value == 7.0 and "7 separate parts" in c.detail
    assert c.detail.count("mm from it") == checks.MAX_NAMED and "3 more" in c.detail


def test_a_loose_part_and_a_sealed_hollow_are_both_named():
    outer, inner = box(44, 34, 19), box(40, 30, 15, at=(2, 2, 2))
    inner.invert()
    m = trimesh.util.concatenate([outer, inner, box(5, 5, 5, at=(0, 0, 40))])
    c = result(m, "one body")
    assert "2 separate parts" in c.detail and "21.0 mm from it" in c.detail
    assert "sealed empty space inside (18000 mm³)" in c.detail


def test_a_sphere_barely_touches_the_bed():
    m = trimesh.creation.icosphere(subdivisions=3, radius=10)
    m.apply_translation([0, 0, 10])
    c = result(m, "on the bed")
    assert not c.passed and c.value < 1.0 and "tip over" in c.detail


def test_a_part_resting_on_a_tiny_foot_fails():
    # a 2 x 2 mm foot under a big block: 4 mm², under the 20 mm² default
    m = trimesh.util.concatenate([box(2, 2, 3), box(40, 40, 10, at=(-19, -19, 3))])
    assert result(m, "on the bed").value == pytest.approx(4.0)
    assert not result(m, "on the bed").passed


@pytest.mark.parametrize(("size", "axis"), [((300, 20, 10), "x 300"), ((20, 20, 260), "z 260")])
def test_too_big_for_the_bed(size, axis):
    c = result(box(*size), "fits")
    assert not c.passed and axis in c.detail


def test_printer_settings_change_the_verdict():
    small = Printer(bed=(100.0, 100.0, 100.0), min_contact=500.0)
    assert not result(box(150, 20, 10), "fits", small).passed
    assert not result(box(), "on the bed", small).passed


def binary_stl(path, triangles: int, claim: int | None = None):
    count = triangles if claim is None else claim
    path.write_bytes(b"\0" * 80 + struct.pack("<I", count) + b"\0" * 50 * triangles)
    return path


def test_load_reads_a_real_stl(tmp_path):
    path = tmp_path / "box.stl"
    box().export(path)
    assert len(checks.load(path).faces) == 12


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda p: binary_stl(p, 2, claim=10_000_000), "says 10000000 triangles"),
        (lambda p: binary_stl(p, 0), "no triangles"),
        (lambda p: p.write_bytes(b"\x00\x01garbage" * 3), "not a readable STL|no triangles"),
        (lambda p: None, "cannot read"),
    ],
)
def test_broken_files_are_refused(tmp_path, make, message):
    path = tmp_path / "bad.stl"
    make(path)
    with pytest.raises(MeshError, match=message):
        checks.load(path)


def test_size_and_triangle_caps(tmp_path, monkeypatch):
    path = tmp_path / "box.stl"
    box().export(path)
    monkeypatch.setattr(checks, "MAX_TRIANGLES", 5)
    with pytest.raises(MeshError, match="at most 5"):
        checks.load(path)
    monkeypatch.setattr(checks, "MAX_BYTES", 10)
    with pytest.raises(MeshError, match="larger than 10 bytes"):
        checks.load(path)


@needs_openscad
@pytest.mark.parametrize(
    ("code", "failing"),
    [
        ("cube([40, 30, 10]);", set()),
        ("cube(10); translate([0, 0, 20]) cube(5);", {"one body"}),
        ("$fn = 64; translate([0, 0, 10]) sphere(10);", {"on the bed"}),
        ("cube([300, 10, 10]);", {"fits"}),
    ],
)
def test_checks_on_real_openscad_output(tmp_path, code, failing):
    out = tmp_path / "part.stl"
    assert render.render(code, out).ok
    found = checks.basic(checks.load(out))
    assert {c.name for c in found if not c.passed} == failing


PARTS = {
    "block": "cube([20, 20, 10]);",
    "plate": "cube([20, 20, 0.5]);",
    "thin tray": "difference() { cube([40, 30, 15]); "
    "translate([0.5, 0.5, 2]) cube([39, 29, 20]); }",
    "tray": "difference() { cube([40, 30, 15]); translate([2, 2, 2]) cube([36, 26, 20]); }",
    "mushroom": "cylinder(h = 20, r = 4, $fn = 48); "
    "translate([0, 0, 20]) cylinder(h = 4, r = 15, $fn = 96);",
    "slope 40": "rotate([90, 0, 0]) linear_extrude(20) "
    "polygon([[0, 0], [30, 0], [30 + 20 * tan(40), 20], [0, 20]]);",
    "slope 60": "rotate([90, 0, 0]) linear_extrude(20) "
    "polygon([[0, 0], [30, 0], [30 + 20 * tan(60), 20], [0, 20]]);",
    "hole": "difference() { cube([40, 20, 20]); "
    "translate([-1, 10, 10]) rotate([0, 90, 0]) cylinder(h = 42, r = 4, $fn = 48); }",
}


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    folder = tmp_path_factory.mktemp("parts")
    out = {}
    for name, code in PARTS.items():
        path = folder / f"{name}.stl"
        assert render.render(code, path).ok, name
        out[name] = {c.name: c for c in checks.run(checks.load(path))}
    return out


@needs_openscad
@pytest.mark.parametrize(
    ("part", "overhang_ok", "walls_ok"),
    [
        ("block", True, True),
        ("plate", True, False),  # 0.5 mm, under the 0.8 mm minimum
        ("thin tray", True, False),  # 0.5 mm walls
        ("tray", True, True),  # 2 mm walls
        ("mushroom", False, True),  # a flat cap over a thin stem
        ("slope 40", True, True),  # 40° from vertical: no supports
        ("slope 60", False, True),  # 60°: needs supports; its sharp edge isn't a thin wall
        # a known false alarm: the top of an 8 mm horizontal hole counts as overhang, though
        # small holes usually print without supports
        ("hole", False, True),
    ],
)
def test_overhang_and_wall_verdicts(rendered, part, overhang_ok, walls_ok):
    found = rendered[part]
    assert found["overhangs"].passed is overhang_ok, found["overhangs"].detail
    assert found["walls"].passed is walls_ok, found["walls"].detail


@needs_openscad
def test_the_numbers_behind_the_verdicts(rendered):
    assert rendered["block"]["walls"].value == pytest.approx(10.0, abs=0.01)
    assert rendered["tray"]["walls"].value == pytest.approx(2.0, abs=0.01)
    assert rendered["plate"]["walls"].value == pytest.approx(0.5, abs=0.01)
    assert rendered["block"]["overhangs"].value == 0.0  # its bottom is on the bed
    assert rendered["slope 60"]["overhangs"].value == pytest.approx(800.0, rel=0.01)
    assert rendered["hole"]["overhangs"].value == pytest.approx(251.0, rel=0.02)


def test_open_or_inside_out_meshes_skip_overhangs_and_walls():
    m = box()
    m.update_faces(np.arange(len(m.faces)) != 0)
    assert [c.name for c in checks.run(m)] == [c.name for c in checks.basic(m)]
    assert [c.name for c in checks.run(box())][-2:] == ["overhangs", "walls"]


def test_thickness_is_the_distance_to_the_other_side():
    t = checks.thickness(box(20, 20, 3), samples=500)
    assert np.nanmin(t) == pytest.approx(3.0, abs=0.01)
    assert not np.isnan(t).any()


def test_overhang_limits_follow_the_printer_settings():
    # two overlapping boxes, not merged: the cap's whole 30 x 30 underside faces down
    m = trimesh.util.concatenate([box(4, 4, 10), box(30, 30, 2, at=(-13, -13, 10))])
    strict = checks.overhangs(m, Printer(max_overhang_area=100.0))
    loose = checks.overhangs(m, Printer(max_overhang_area=1000.0))
    assert strict.value == pytest.approx(900) and not strict.passed and loose.passed


def test_a_sealed_hollow_is_named_as_one_not_as_a_floating_part():
    # the model's "open box": the inner cut stops below the top, so the box is sealed
    outer = box(44, 34, 19)
    inner = box(40, 30, 15, at=(2, 2, 2))
    inner.invert()  # the hollow's surface faces inwards, as in a real render
    c = result(trimesh.util.concatenate([outer, inner]), "one body")
    assert not c.passed and "sealed empty space inside (18000 mm³)" in c.detail
    assert "floating" not in c.detail


@needs_openscad
def test_the_models_sealed_box_from_openscad(tmp_path):
    code = "difference() { cube([44, 34, 19]); translate([2, 2, 2]) cube([40, 30, 15]); }"
    out = tmp_path / "box.stl"
    assert render.render(code, out).ok
    c = next(c for c in checks.run(checks.load(out)) if c.name == "one body")
    assert "sealed empty space" in c.detail
