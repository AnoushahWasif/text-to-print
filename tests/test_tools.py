import hashlib
import io
import stat
import zipfile

import pytest

from t2p import tools
from t2p.tools import Build, ToolError


def make_zip(entries: dict[str, bytes], symlink: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in entries.items():
            z.writestr(name, body)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/etc/passwd")
    return buf.getvalue()


@pytest.fixture
def serve(monkeypatch):
    """Pin a made-up build for this platform and serve its bytes, counting downloads."""
    calls = []

    def pin(body: bytes, file: str, exe: str, sha: str | None = None, size: int | None = None):
        b = Build(file, sha or hashlib.sha256(body).hexdigest(), size or len(body), exe)
        monkeypatch.setattr(tools, "BUILDS", {"win32": b, "linux": b})
        monkeypatch.setattr(tools, "_fetch", lambda url: calls.append(url) or io.BytesIO(body))
        return b

    return pin, calls


def test_windows_zip_is_downloaded_once_checked_and_unpacked(tmp_path, serve):
    pin, calls = serve
    pin(make_zip({"OpenSCAD/openscad.com": b"exe", "OpenSCAD/lib.dll": b"x"}),
        "OpenSCAD.zip", "OpenSCAD/openscad.com")  # fmt: skip
    exe = tools.get(tmp_path, "win32")
    assert exe == tools.folder(tmp_path) / "OpenSCAD/openscad.com"
    assert exe.read_bytes() == b"exe"
    assert tools.get(tmp_path, "win32") == exe and len(calls) == 1
    # only the unpacked folder is left: no zip, no staging folder
    assert [p.name for p in tmp_path.iterdir()] == [tools.folder(tmp_path).name]
    assert not (tools.folder(tmp_path) / "OpenSCAD.zip").exists()


def test_linux_appimage_is_kept_and_made_runnable(tmp_path, serve):
    pin, _ = serve
    pin(b"\x7fELF fake appimage", "OpenSCAD.AppImage", "OpenSCAD.AppImage")
    exe = tools.get(tmp_path, "linux")
    assert exe.read_bytes() == b"\x7fELF fake appimage"
    if tools.os.name != "nt":
        assert exe.stat().st_mode & 0o111


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"sha": "0" * 64}, "SHA-256"),
        ({"size": 5}, "larger than"),
        ({"size": 10**6}, "the pin says"),
    ],
)
def test_a_download_that_doesnt_match_the_pin_leaves_nothing(tmp_path, serve, change, message):
    pin, _ = serve
    pin(make_zip({"a/openscad.com": b"exe"}), "OpenSCAD.zip", "a/openscad.com", **change)
    with pytest.raises(ToolError, match=message):
        tools.get(tmp_path, "win32")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("entries", "symlink"),
    [
        ({"../escape.txt": b"x"}, None),
        ({"a/../../escape.txt": b"x"}, None),
        ({"/abs/escape.txt": b"x"}, None),
        ({"C:/escape.txt": b"x"}, None),
        ({"a\\..\\..\\escape.txt": b"x"}, None),
        ({"a/openscad.com": b"exe"}, "a/link"),
    ],
)
def test_zip_entries_outside_the_folder_are_refused(tmp_path, serve, entries, symlink):
    pin, _ = serve
    pin(make_zip({"a/openscad.com": b"exe", **entries}, symlink), "OpenSCAD.zip", "a/openscad.com")
    with pytest.raises(ToolError, match="outside the folder"):
        tools.get(tmp_path / "tools", "win32")
    assert list(tmp_path.glob("**/escape.txt")) == []
    assert list((tmp_path / "tools").iterdir()) == []


def test_an_archive_without_the_program_is_refused(tmp_path, serve):
    pin, _ = serve
    pin(make_zip({"other/readme.txt": b"x"}), "OpenSCAD.zip", "a/openscad.com")
    with pytest.raises(ToolError, match="isn't in it"):
        tools.get(tmp_path, "win32")


def test_a_failed_connection_is_one_clear_error(tmp_path, serve, monkeypatch):
    pin, _ = serve
    pin(b"x", "OpenSCAD.zip", "a/openscad.com")

    def refuse(url):
        raise OSError("connection refused")

    monkeypatch.setattr(tools, "_fetch", refuse)
    with pytest.raises(ToolError, match="download failed"):
        tools.get(tmp_path, "win32")
    assert list(tmp_path.iterdir()) == []


def test_only_windows_and_linux_are_pinned():
    assert tools.build("win32").file.endswith(".zip")
    assert tools.build("linux").file.endswith(".AppImage")
    with pytest.raises(ToolError, match="no pinned OpenSCAD for darwin"):
        tools.build("darwin")


def test_the_pins_are_the_checked_snapshot():
    for b in tools.BUILDS.values():
        assert b.url.startswith("https://files.openscad.org/snapshots/OpenSCAD-2026.12.04")
        assert len(b.sha256) == 64 and b.size > 50_000_000
