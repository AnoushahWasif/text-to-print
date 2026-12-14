"""Printability checks on a rendered mesh.

Each check measures something (an area, a size, a count), compares it with a printer setting and
says why it failed. They are geometric only: nothing here knows about strength or material.
"""

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh

MAX_BYTES = 200 * 1024 * 1024
MAX_TRIANGLES = 5_000_000
FLAT = 0.999  # cos of the angle within which a face counts as lying flat on the bed
ON_BED = 0.01  # mm above the lowest point that still counts as touching the bed


class MeshError(ValueError):
    pass


@dataclass(frozen=True)
class Printer:
    bed: tuple[float, float, float] = (220.0, 220.0, 250.0)  # mm, x y z
    nozzle: float = 0.4  # mm
    min_wall: float = 0.8  # mm
    max_overhang: float = 45.0  # degrees from vertical
    min_contact: float = 20.0  # mm² of flat area on the bed


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str
    value: float | None = None


def load(path: Path) -> trimesh.Trimesh:
    """An STL from disk, after checking it is the size it claims to be."""
    try:
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise MeshError(f"{path.name}: larger than {MAX_BYTES} bytes")
        data = path.read_bytes()
    except OSError as e:
        raise MeshError(f"{path.name}: cannot read ({e.strerror})") from e
    if len(data) >= 84 and data[:5].lower() != b"solid":
        (count,) = struct.unpack("<I", data[80:84])
        if len(data) != 84 + 50 * count:
            raise MeshError(f"{path.name}: says {count} triangles but is {len(data)} bytes")
        if count > MAX_TRIANGLES:
            raise MeshError(f"{path.name}: {count} triangles; at most {MAX_TRIANGLES}")
    try:
        mesh = trimesh.load(trimesh.util.wrap_as_stream(data), file_type="stl", force="mesh")
    except Exception as e:  # trimesh raises many kinds on a broken file
        raise MeshError(f"{path.name}: not a readable STL ({e})") from e
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise MeshError(f"{path.name}: no triangles")
    if len(mesh.faces) > MAX_TRIANGLES:
        raise MeshError(f"{path.name}: {len(mesh.faces)} triangles; at most {MAX_TRIANGLES}")
    return mesh


def closed(mesh: trimesh.Trimesh) -> Check:
    if mesh.is_watertight:
        return Check("closed", True, "every edge is shared by exactly two faces")
    holes = int(len(trimesh.grouping.group_rows(mesh.edges_sorted, require_count=1)))
    return Check("closed", False, f"{holes} edge(s) with only one face: the mesh has holes",
                 float(holes))  # fmt: skip


def oriented(mesh: trimesh.Trimesh) -> Check:
    if not mesh.is_winding_consistent:
        return Check("oriented", False, "neighbouring faces point different ways")
    if mesh.is_watertight and mesh.volume <= 0:
        return Check("oriented", False, "inside out: the faces point inwards", float(mesh.volume))
    return Check("oriented", True, "faces point outwards consistently")


def one_body(mesh: trimesh.Trimesh) -> Check:
    bodies = len(mesh.split(only_watertight=False))
    if bodies == 1:
        return Check("one body", True, "a single connected part", 1.0)
    return Check(
        "one body", False,
        f"{bodies} separate parts: one may be floating, or they need printing apart",
        float(bodies),
    )  # fmt: skip


def on_bed(mesh: trimesh.Trimesh, printer: Printer) -> Check:
    """Flat area at the lowest point: what holds the part down on the bed."""
    z0 = mesh.bounds[0][2]
    down = mesh.face_normals[:, 2] < -FLAT
    low = np.all(mesh.vertices[mesh.faces][:, :, 2] <= z0 + ON_BED, axis=1)
    area = float(mesh.area_faces[down & low].sum())
    if area >= printer.min_contact:
        return Check("on the bed", True, f"{area:.0f} mm² flat on the bed", area)
    return Check(
        "on the bed", False,
        f"only {area:.1f} mm² flat on the bed (at least {printer.min_contact:g}): "
        "it may tip over or come loose",
        area,
    )  # fmt: skip


def fits(mesh: trimesh.Trimesh, printer: Printer) -> Check:
    size = mesh.extents
    over = [f"{a} {s:.0f} > {b:g}" for a, s, b in zip("xyz", size, printer.bed, strict=True)
            if s > b]  # fmt: skip
    dims = " x ".join(f"{s:.1f}" for s in size)
    if not over:
        return Check("fits", True, f"{dims} mm fits the build volume", float(max(size)))
    return Check("fits", False, f"{dims} mm: too big ({', '.join(over)} mm)", float(max(size)))


def basic(mesh: trimesh.Trimesh, printer: Printer = Printer()) -> list[Check]:
    return [closed(mesh), oriented(mesh), one_body(mesh), on_bed(mesh, printer),
            fits(mesh, printer)]  # fmt: skip
