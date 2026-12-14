"""The pinned portable OpenSCAD, downloaded once into the gitignored .tools/ folder.

The 2026.12.04 development snapshot: its Manifold backend rendered a test part in 0.29 s, where
the 2021.01 stable release took 31.3 s (docs/ARCHITECTURE.md, decision 2). The Windows zip and
the Linux AppImage of the same build are pinned by URL, size and SHA-256. Their PGP signatures
were checked by hand when they were pinned (a signing subkey of OpenSCAD's published key
E2EB DADD 336F F516 ADD5 1A78 F3E1 2CCC 2216 4A0F), so nothing here needs gpg.
"""

import hashlib
import os
import shutil
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

VERSION = "2026.12.04"
BASE = "https://files.openscad.org/snapshots/"
TOOLS_DIR = Path(__file__).resolve().parents[2] / ".tools"
CHUNK = 1 << 20


class ToolError(RuntimeError):
    pass


@dataclass(frozen=True)
class Build:
    file: str
    sha256: str
    size: int
    exe: str  # path of the program inside the unpacked folder

    @property
    def url(self) -> str:
        return BASE + self.file


BUILDS = {
    "win32": Build(
        f"OpenSCAD-{VERSION}-x86-64.zip",
        "4b085f89208e290aa03623531d35d27bf4b417c9d1e17118362fff1984cf322f",
        70_981_594,
        f"OpenSCAD-{VERSION}-x86-64/openscad.com",
    ),
    "linux": Build(
        f"OpenSCAD-{VERSION}-x86_64.AppImage",
        "df5e36901da2b9067d4f5c71b593bd4a519395d3e896d508fe4377aa433ffe13",
        84_589_048,
        f"OpenSCAD-{VERSION}-x86_64.AppImage",
    ),
}


def build(platform: str = sys.platform) -> Build:
    key = "linux" if platform.startswith("linux") else platform
    if key not in BUILDS:
        raise ToolError(f"no pinned OpenSCAD for {platform}; only Windows and Linux so far")
    return BUILDS[key]


def folder(root: Path = TOOLS_DIR) -> Path:
    return root / f"openscad-{VERSION}"


def executable(root: Path = TOOLS_DIR, platform: str = sys.platform) -> Path | None:
    """The unpacked OpenSCAD program, if it's there."""
    path = folder(root) / build(platform).exe
    return path if path.is_file() else None


def _fetch(url: str):  # a seam for tests
    return urllib.request.urlopen(url, timeout=60)


def download(b: Build, dest: Path) -> None:
    """Stream b to dest, checking size and SHA-256 on the way; nothing is left on failure."""
    part = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    got = 0
    try:
        with _fetch(b.url) as r, part.open("wb") as out:
            while chunk := r.read(CHUNK):
                got += len(chunk)
                if got > b.size:
                    raise ToolError(f"{b.file}: larger than the pinned {b.size} bytes")
                h.update(chunk)
                out.write(chunk)
        if got != b.size:
            raise ToolError(f"{b.file}: {got} bytes, the pin says {b.size}")
        if h.hexdigest() != b.sha256:
            raise ToolError(f"{b.file}: SHA-256 doesn't match the pin")
        os.replace(part, dest)
    except OSError as e:
        raise ToolError(f"{b.file}: download failed ({e})") from e
    finally:
        part.unlink(missing_ok=True)


def _odd(name: str) -> bool:
    # a drive letter, a backslash or a leading slash means something different on each OS;
    # a normal archive has none of them, so refuse them by name everywhere
    return ":" in name or "\\" in name or name.startswith("/")


def unzip(archive: Path, into: Path) -> None:
    """Extract archive into `into`, refusing any entry that would land outside it."""
    base = into.resolve()
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            target = (base / info.filename).resolve()
            link = (info.external_attr >> 16) & 0o170000 == 0o120000
            if _odd(info.filename) or link or not target.is_relative_to(base):
                raise ToolError(
                    f"{archive.name}: entry {info.filename!r} points outside the folder"
                )
        z.extractall(base)


def get(root: Path = TOOLS_DIR, platform: str = sys.platform) -> Path:
    """The pinned OpenSCAD, downloading and unpacking it the first time."""
    found = executable(root, platform)
    if found:
        return found
    b = build(platform)
    root.mkdir(parents=True, exist_ok=True)
    staging = root / f".openscad-{VERSION}.part"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    try:
        archive = staging / b.file
        download(b, archive)
        if b.file.endswith(".zip"):
            unzip(archive, staging)
            archive.unlink()
        else:
            archive.chmod(0o755)
        os.replace(staging, folder(root))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    found = executable(root, platform)
    if not found:
        raise ToolError(f"{b.file} unpacked, but {b.exe} isn't in it")
    return found
