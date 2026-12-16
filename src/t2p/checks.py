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
    max_overhang_area: float = 100.0  # mm² of overhang tolerated (short bridges, hole tops)
    min_contact: float = 20.0  # mm² of flat area on the bed
    # share of the sampled surface allowed under min_wall: a sharp edge is thin right at the
    # edge (about 1% on a 60° wedge), while real thin walls cover far more (56% on a tray with
    # 0.5 mm walls, 95% on a 0.5 mm plate)
    max_thin: float = 0.05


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
    parts = mesh.split(only_watertight=False)
    if len(parts) == 1:
        return Check("one body", True, "a single connected part", 1.0)
    # a closed surface facing inwards is a sealed empty space inside a solid, not a second part;
    # saying so matters, because "a part may be floating" sends a model the wrong way
    hollows = [p for p in parts if p.is_watertight and p.volume < 0]
    solids = [p for p in parts if not (p.is_watertight and p.volume < 0)]
    sealed = ""
    if hollows:
        space = -sum(p.volume for p in hollows)
        sealed = (f"a sealed empty space inside ({space:.0f} mm³): the top closes over a hollow, "
                  "so it can't print. Leave the top open, or make that part solid")  # fmt: skip
    if len(solids) == 1:
        return Check("one body", False, sealed, float(len(parts)))
    # the model can only move a part it can find, so say which one, where, and how far off
    main, *rest = sorted(solids, key=lambda p: -p.area)
    shown = [f"a {_size(p)} part at {_place(p)}, {_gap(main, p):.1f} mm from it" for p in
             rest[:MAX_NAMED]]  # fmt: skip
    if len(rest) > MAX_NAMED:
        shown.append(f"{len(rest) - MAX_NAMED} more")
    detail = (
        f"{len(solids)} separate parts. The main part is {_size(main)} at {_place(main)}; "
        f"{'; '.join(shown)}. Move each one to overlap the main part, or leave it out"
    )
    return Check("one body", False, f"{detail}. Also {sealed}" if sealed else detail,
                 float(len(parts)))  # fmt: skip


MAX_NAMED = 3  # extra parts described one by one; more would crowd the fix prompt
MAX_POINTS = 20_000  # vertices compared per part when measuring a gap


def _size(p: trimesh.Trimesh) -> str:
    return " x ".join(f"{s:.1f}" for s in p.extents) + " mm"


def _place(p: trimesh.Trimesh) -> str:
    lo, hi = p.bounds
    return ", ".join(f"{a} {lo[i]:.1f} to {hi[i]:.1f}" for i, a in enumerate("xyz"))


def _gap(a: trimesh.Trimesh, b: trimesh.Trimesh) -> float:
    """Shortest distance between two bodies, from each one's vertices to the other's surface.
    Two skew edges can come a little closer than any vertex does, so this can slightly
    overstate a gap, never invent one where the parts touch at a vertex or face."""

    def nearest(points: np.ndarray, to: trimesh.Trimesh) -> float:
        if len(points) > MAX_POINTS:
            points = points[np.random.default_rng(0).choice(len(points), MAX_POINTS, False)]
        return float(trimesh.proximity.closest_point(to, points)[1].min())

    return min(nearest(b.vertices, a), nearest(a.vertices, b))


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


def overhangs(mesh: trimesh.Trimesh, printer: Printer) -> Check:
    """Downward-facing area steeper than the limit, not counting the bottom on the bed."""
    # a face tilted t degrees from vertical, facing down, has normal z = -sin(t)
    steep = mesh.face_normals[:, 2] < -np.sin(np.radians(printer.max_overhang))
    z0 = mesh.bounds[0][2]
    on_bed_faces = np.all(mesh.vertices[mesh.faces][:, :, 2] <= z0 + ON_BED, axis=1)
    area = float(mesh.area_faces[steep & ~on_bed_faces].sum())
    limit = f"over {printer.max_overhang:g}° from vertical"
    if area <= printer.max_overhang_area:
        return Check("overhangs", True, f"{area:.0f} mm² {limit}", area)
    return Check(
        "overhangs", False,
        f"{area:.0f} mm² {limit} (at most {printer.max_overhang_area:g}): it needs supports",
        area,
    )  # fmt: skip


def thickness(mesh: trimesh.Trimesh, samples: int = 2000, seed: int = 7) -> np.ndarray:
    """Local wall thickness at points spread over the surface: the distance from each point,
    straight inwards, to the other side. NaN where a ray finds nothing (an open mesh)."""
    points, faces = trimesh.sample.sample_surface(mesh, samples, seed=seed)
    inward = -mesh.face_normals[faces]
    start = points + inward * 1e-4  # just inside, so the ray doesn't hit its own face
    hits, rays, _ = mesh.ray.intersects_location(start, inward, multiple_hits=False)
    out = np.full(len(points), np.nan)
    out[rays] = np.linalg.norm(hits - start[rays], axis=1) + 1e-4
    return out


def walls(mesh: trimesh.Trimesh, printer: Printer, samples: int = 2000) -> Check:
    t = thickness(mesh, samples)
    measured = t[~np.isnan(t)]
    if len(measured) == 0:
        return Check("walls", False, "no wall could be measured (is the mesh closed?)")
    thinnest = float(measured.min())
    share = float(np.mean(measured < printer.min_wall))
    if share <= printer.max_thin:
        return Check("walls", True, f"thinnest {thinnest:.2f} mm", thinnest)
    return Check(
        "walls", False,
        f"{share:.0%} of the surface is on walls under {printer.min_wall:g} mm "
        f"(thinnest {thinnest:.2f} mm): too thin to print well",
        thinnest,
    )  # fmt: skip


def basic(mesh: trimesh.Trimesh, printer: Printer = Printer()) -> list[Check]:
    return [closed(mesh), oriented(mesh), one_body(mesh), on_bed(mesh, printer),
            fits(mesh, printer)]  # fmt: skip


def run(mesh: trimesh.Trimesh, printer: Printer = Printer()) -> list[Check]:
    """Every check. Overhangs and walls need a closed, outward-facing mesh to mean anything."""
    found = basic(mesh, printer)
    if found[0].passed and found[1].passed:
        found += [overhangs(mesh, printer), walls(mesh, printer)]
    return found
