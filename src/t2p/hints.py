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
