"""Plain explanations for OpenSCAD mistakes the models make again and again.

OpenSCAD's parser only says "syntax error in file model.scad, line 6", and a model told just that
sends the same code back. Each hint here is for a mistake seen in the evaluation runs.
"""

import re

# operations and shapes a model writes as if they returned a value
SHAPES = (
    "difference", "union", "intersection", "hull", "minkowski", "translate", "rotate", "scale",
    "mirror", "color", "offset", "linear_extrude", "rotate_extrude", "cube", "sphere", "cylinder",
    "polyhedron", "square", "circle", "polygon", "text",
)  # fmt: skip
PARSE_ERROR = re.compile(r"syntax error in file \S+, line \d+")
SHAPE_VARIABLE = re.compile(rf"^\s*([A-Za-z_]\w*)\s*=\s*({'|'.join(SHAPES)})\s*\(")
MAX_LINES = 3
UNKNOWN = re.compile(r"Ignoring unknown (module|function|variable) ['\"]([^'\"]+)['\"]"
                     r"(?: in file \S+, line (\d+))?")  # fmt: skip
# names the models reach for that OpenSCAD spells differently
BUILT_IN = {"pi": "PI", "box": "cube", "cuboid": "cube", "rectangle": "square", "cone": "cylinder"}
MAX_NAMES = 5


def explain(code: str, errors: list[str]) -> str:
    """A hint for a failed render, or "" when none applies."""
    if not any(PARSE_ERROR.search(e) for e in errors):
        return ""
    found = []
    for n, line in enumerate(code.splitlines(), 1):
        m = SHAPE_VARIABLE.match(line.split("//")[0])
        if m:
            found.append((n, m.group(1), m.group(2)))
    if not found:
        return ""
    where = "; ".join(f"line {n}: {name} = {op}(...)" for n, name, op in found[:MAX_LINES])
    name = found[0][1]
    return (
        f"a shape is stored in a variable ({where}). OpenSCAD can't do that: variables hold "
        f"only numbers, booleans, strings and lists. Write module {name}() {{ ... }} instead, "
        f"and draw it with {name}();"
    )


def unknown(warnings: list[str]) -> str:
    """Names OpenSCAD ignored, or "". It only warns about them, so whatever they were meant to
    build is silently left out, and the error the model sees is just "top level object is
    empty"."""
    lines: dict[tuple[str, str], list[str]] = {}
    for w in warnings:
        m = UNKNOWN.search(w)
        if m:
            seen = lines.setdefault((m.group(1), m.group(2)), [])
            if m.group(3) and m.group(3) not in seen:
                seen.append(m.group(3))
    if not lines:
        return ""
    named = []
    for (kind, name), at in list(lines.items())[:MAX_NAMES]:
        where = [f"line{'s' if len(at) > 1 else ''} {', '.join(at)}"] if at else []
        if name in BUILT_IN:
            where.append(f"OpenSCAD's own is {BUILT_IN[name]}")
        named.append(f"{kind} {name}" + (f" ({'; '.join(where)})" if where else ""))
    return (
        f"OpenSCAD ignored names it doesn't know, and left out what they were meant to build: "
        f"{', '.join(named)}. Define each one, or use OpenSCAD's own"
    )
