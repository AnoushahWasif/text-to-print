"""Change a run's parameters and render again, without asking the model.

OpenSCAD's -D overrides a top-level variable, but evaluates the value as an expression, so the
values here are parsed into Python numbers or booleans first and only the run's own parameter
names are accepted (render.define_args checks both again).
"""

import json
import math
from dataclasses import asdict
from pathlib import Path

from t2p import checks, render
from t2p.checks import Printer
from t2p.loop import sha


class TweakError(ValueError):
    pass


def value(text: str) -> float | bool:
    low = text.strip().lower()
    if low in {"true", "false"}:
        return low == "true"
    try:
        v = float(low)
    except ValueError as e:
        raise TweakError(f"{text!r}: a number or true/false") from e
    if not math.isfinite(v) or abs(v) >= 1e6:
        raise TweakError(f"{text!r}: a number under a million")
    return int(v) if v.is_integer() else v


def parse(sets: list[str], allowed: dict[str, object]) -> dict[str, float | bool]:
    out: dict[str, float | bool] = {}
    for item in sets:
        name, eq, text = item.partition("=")
        name = name.strip()
        if not eq:
            raise TweakError(f"{item!r}: write it as name=value")
        if name not in allowed:
            known = ", ".join(sorted(allowed)) or "none"
            raise TweakError(f"{name!r} isn't a parameter of this part (it has: {known})")
        out[name] = value(text)
    return out


def tweak(folder: Path, sets: list[str], printer: Printer | None = None) -> dict:
    printer = printer or Printer()
    try:
        run = json.loads((folder / "run.json").read_text("utf-8"))
        code = (folder / "part.scad").read_text("utf-8")
    except OSError as e:
        raise TweakError(f"{folder} has no finished run ({e.strerror})") from e
    best = next(r for r in run["rounds"] if r["number"] == run["best_round"])
    overrides = parse(sets, best.get("parameters") or {})
    out = folder / "tweak.stl"
    out.unlink(missing_ok=True)
    result = render.render(code, out, defines=overrides)
    found = checks.run(checks.load(out), printer) if result.ok else []
    log = {
        "overrides": overrides,
        "rendered": result.ok,
        "errors": result.errors,
        "checks": [asdict(c) for c in found],
        "passed": result.ok and all(c.passed for c in found),
        "stl_sha256": sha(out.read_bytes()) if result.ok else None,
    }
    (folder / "tweak.json").write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8",
                                       newline="\n")  # fmt: skip
    return log
