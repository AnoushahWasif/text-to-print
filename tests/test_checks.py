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
    assert not c.passed and c.value == 2.0 and "floating" in c.detail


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
