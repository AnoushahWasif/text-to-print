"""Shared by tests that run the real OpenSCAD."""

import os
import struct

import pytest

from t2p import tools

EXE = tools.executable()
# CI sets T2P_REQUIRE_OPENSCAD so a missing OpenSCAD fails there instead of skipping
needs_openscad = pytest.mark.skipif(
    EXE is None and not os.environ.get("T2P_REQUIRE_OPENSCAD"),
    reason="run `t2p tools get` first",
)


def triangles(stl) -> int:
    data = stl.read_bytes()
    (count,) = struct.unpack("<I", data[80:84])
    assert len(data) == 84 + 50 * count  # a well-formed binary STL
    return count
