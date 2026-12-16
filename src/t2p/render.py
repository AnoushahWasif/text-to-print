"""Run OpenSCAD on untrusted code and get an STL, inside limits.

The code comes from a language model, so it is treated as hostile. OpenSCAD runs as a child
process with an argument list (never a shell) in an empty temporary folder, with no library
path, so a relative import or include finds nothing. The process is watched: it is killed when
it runs out of time, uses too much memory, or writes too big a file. The code check
(scadcheck.py) refuses file access before this runs; this is the second layer, not the only one.
"""

import contextlib
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from t2p import scadcheck, tools

TIMEOUT = 60.0  # seconds
MEMORY_MB = 2048
MAX_STL = 200 * 1024 * 1024  # bytes
MAX_CODE = 200_000  # characters
MAX_LINES = 20  # OpenSCAD messages kept
POLL = 0.1  # seconds
# OpenSCAD's messages start with these words; anything else is progress chatter
MESSAGE = re.compile(r"^(ERROR|WARNING|TRACE|DEPRECATED):\s*(.*)$")


class RenderError(RuntimeError):
    pass


@dataclass
class Result:
    ok: bool
    stl: Path | None
    seconds: float
    peak_mb: float
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # "time", "memory" or "size" when the render was killed; "watch" when its memory couldn't
    # be read, so the memory limit couldn't be kept
    stopped: str | None = None
    refused: bool = False  # the code check refused it, so OpenSCAD never ran


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() not in {"OPENSCADPATH"}}
    if os.name != "nt":
        # GitHub's runners have no FUSE; the AppImage unpacks itself instead
        env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
    return env


# Preview cameras: rotation x, y, z in degrees; --viewall picks the distance
VIEWS = {
    "iso": "0,0,0,55,0,25,0",
    "front": "0,0,0,90,0,0,0",
    "side": "0,0,0,90,0,90,0",
    "top": "0,0,0,0,0,0,0",
}
STL = ("model.stl", ("--export-format=binstl",))


def png(view: str) -> tuple[str, tuple[str, ...]]:
    return ("model.png", ("--render", "--imgsize=800,600", f"--camera={VIEWS[view]}",
                          "--viewall", "--autocenter", "--projection=p",
                          "--colorscheme=Tomorrow"))  # fmt: skip


DEFINE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")


def define_args(defines: dict[str, float | bool]) -> list[str]:
    """-D overrides, which OpenSCAD evaluates as expressions: so only an OpenSCAD name, and a
    value Python formats itself as a plain number or true/false."""
    args = []
    for name, value in defines.items():
        if not isinstance(name, str) or not DEFINE_NAME.match(name):
            raise RenderError(f"{name!r} isn't an OpenSCAD name")
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, int | float) and math.isfinite(value) and abs(value) < 1e6:
            text = repr(value)
        else:
            raise RenderError(f"{name}: {value!r} isn't a plain number or true/false")
        args += ["-D", f"{name}={text}"]
    return args


def command(
    exe: Path,
    output: tuple[str, tuple[str, ...]] = STL,
    defines: dict[str, float | bool] | None = None,
) -> list[str]:
    # every argument is fixed here or built by define_args; names are relative to the empty
    # working folder, and nothing from the model is an argument
    name, extra = output
    return [str(exe), "--backend=manifold", *extra, *define_args(defines or {}), "-o", name,
            "model.scad"]  # fmt: skip


def _tree_mb(p: psutil.Process) -> float | None:
    """Memory of the process and its children, or None when it can't be read. A limit that
    can't be measured can't be kept, so the caller stops the render rather than treat it as 0."""
    total = 0
    try:
        procs = [p, *p.children(recursive=True)]
    except psutil.NoSuchProcess:
        return 0.0  # it has just exited
    except (psutil.Error, OSError):  # OSError: Windows short of memory (WinError 1455)
        return None
    for q in procs:
        try:
            total += q.memory_info().rss
        except psutil.NoSuchProcess:  # it has just exited; caught first, as it's a psutil.Error
            continue
        except (psutil.Error, OSError):
            return None
    return total / 1e6


def _kill(p: psutil.Process) -> None:
    try:
        procs = [*p.children(recursive=True), p]
    except (psutil.Error, OSError):  # still kill the one process we know about
        procs = [p]
    for q in procs:
        with contextlib.suppress(psutil.Error):
            q.kill()
    psutil.wait_procs(procs, timeout=5)


def messages(text: str) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    for line in text.splitlines():
        m = MESSAGE.match(line.strip())
        if not m:
            continue
        msg = m.group(2).strip()[:300]
        kept = errors if m.group(1) == "ERROR" else warnings
        # a loop repeats the same warning; repeats would push the others past the cap
        if msg not in kept:
            kept.append(msg)
    return errors[:MAX_LINES], warnings[:MAX_LINES]


def render(
    code: str,
    out: Path,
    timeout: float = TIMEOUT,
    memory_mb: float = MEMORY_MB,
    max_stl: int = MAX_STL,
    exe: Path | None = None,
    defines: dict[str, float | bool] | None = None,
) -> Result:
    """Check code, then render it to out (binary STL). Refused code is never run.

    out is written only when the render succeeds.
    """
    if len(code) > MAX_CODE:
        raise RenderError(f"code is longer than {MAX_CODE} characters")
    problems = scadcheck.check(code)
    if problems:
        return Result(False, None, 0.0, 0.0, [f"refused: {p}" for p in problems], refused=True)
    return _run(code, out, timeout, memory_mb, max_stl, exe, defines=defines)


def preview(code: str, out: Path, view: str = "iso", timeout: float = TIMEOUT) -> Result:
    """A PNG of the part from one of VIEWS, through the same check and sandbox."""
    if view not in VIEWS:
        raise RenderError(f"no view {view!r}; one of {sorted(VIEWS)}")
    problems = scadcheck.check(code)
    if problems:
        return Result(False, None, 0.0, 0.0, [f"refused: {p}" for p in problems], refused=True)
    return _run(code, out, timeout, output=png(view))


def _run(
    code: str,
    out: Path,
    timeout: float = TIMEOUT,
    memory_mb: float = MEMORY_MB,
    max_stl: int = MAX_STL,
    exe: Path | None = None,
    output: tuple[str, tuple[str, ...]] = STL,
    defines: dict[str, float | bool] | None = None,
) -> Result:
    """Render without the code check. Only tests call this, to prove what the check stops."""
    if len(code) > MAX_CODE:
        raise RenderError(f"code is longer than {MAX_CODE} characters")
    exe = exe or tools.executable()
    if exe is None:
        raise RenderError("OpenSCAD isn't downloaded yet; run: t2p tools get")

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="t2p-render-", ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        (folder / "model.scad").write_text(code, encoding="utf-8")
        stl = folder / output[0]  # the file OpenSCAD writes: an STL or a PNG
        log = folder / "openscad.log"
        peak, stopped = 0.0, None
        with log.open("wb") as sink:
            proc = subprocess.Popen(
                command(exe, output, defines), cwd=folder, env=_env(), stdin=subprocess.DEVNULL,
                stdout=sink, stderr=subprocess.STDOUT,
            )  # fmt: skip
            watch = psutil.Process(proc.pid)
            while proc.poll() is None:
                mb = _tree_mb(watch)
                peak = max(peak, mb or 0.0)
                if mb is None:
                    stopped = "watch"
                elif time.monotonic() - started > timeout:
                    stopped = "time"
                elif peak > memory_mb:
                    stopped = "memory"
                elif stl.is_file() and stl.stat().st_size > max_stl:
                    stopped = "size"
                if stopped:
                    _kill(watch)
                    proc.wait()
                    break
                time.sleep(POLL)
        seconds = round(time.monotonic() - started, 2)
        output = log.read_text("utf-8", errors="replace")
        errors, warnings = messages(output)
        if stopped:
            if stopped == "watch":
                errors.insert(0, "render stopped: its memory couldn't be measured, so the "
                                 f"{memory_mb:g} MB limit couldn't be kept")  # fmt: skip
            else:
                limit = {"time": f"{timeout:g} s", "memory": f"{memory_mb:g} MB",
                         "size": f"{max_stl} bytes"}[stopped]  # fmt: skip
                errors.insert(0, f"render stopped: over the {stopped} limit ({limit})")
        elif proc.returncode != 0 and not errors:
            # no ERROR line: OpenSCAD itself didn't start properly, so say what it printed
            last = (output.strip().splitlines() or ["no output"])[-1].strip()[:300]
            errors.append(f"OpenSCAD exited with code {proc.returncode}: {last}")
        if stl.is_file() and stl.stat().st_size > max_stl and not stopped:
            stopped = "size"
            errors.insert(0, f"render stopped: over the size limit ({max_stl} bytes)")
        ok = not stopped and proc.returncode == 0 and stl.is_file() and not errors
        if ok:
            shutil.move(stl, out)
        return Result(ok, out if ok else None, seconds, round(peak, 1), errors, warnings, stopped)
