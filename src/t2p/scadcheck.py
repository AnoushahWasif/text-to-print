"""Refuse OpenSCAD code that reads files or could run away, before it is rendered.

The sandbox (render.py) runs OpenSCAD in an empty folder, which hides relative paths, but an
absolute path still reaches a real file: `import("C:/...")`, `surface(file="/...")`, `include`
and `use`. This check is the other layer. It reads the code the way OpenSCAD's own lexer does
(comments, strings and numbers), so a word inside a string or a comment doesn't count, and a
comment can't hide a call.
"""

import math
import re
from dataclasses import dataclass

# functions that read a file; refused wherever the name appears
FILE_FUNCTIONS = {
    "import", "import_stl", "import_off", "import_dxf", "surface", "dxf_dim", "dxf_cross",
}  # fmt: skip
# statements that load another .scad file (or a font): only when followed by "<"
FILE_STATEMENTS = {"include", "use"}
FONT_FILE = re.compile(r"[/\\]|\.(ttf|otf|ttc|woff2?)$", re.IGNORECASE)
LIMITS = {"$fn": (0, 256), "$fa": (1, 360), "$fs": (0.1, math.inf)}
EXAMPLE = {"$fn": "64", "$fa": "12", "$fs": "2"}  # shown in the refusal, so a model can copy it
MAX_STEPS = 10_000  # elements in a literal range like [0:1:9999]
MAX_PROBLEMS = 20

NUMBER = re.compile(r"(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
NAME = re.compile(r"\$?[A-Za-z_][A-Za-z0-9_]*")
OPERATORS = ("<=", ">=", "==", "!=", "&&", "||")


@dataclass(frozen=True)
class Token:
    kind: str  # "name", "number", "string", "op"
    text: str
    line: int


def tokens(code: str) -> tuple[list[Token], list[str]]:
    """OpenSCAD's tokens, without comments, and any lexing problems."""
    out: list[Token] = []
    problems: list[str] = []
    i, line, n = 0, 1, len(code)
    while i < n:
        c = code[i]
        if c == "\n":
            line += 1
            i += 1
        elif c.isspace():
            i += 1
        elif code.startswith("//", i):
            end = code.find("\n", i)
            i = n if end < 0 else end
        elif code.startswith("/*", i):
            end = code.find("*/", i + 2)
            if end < 0:
                problems.append(f"line {line}: a /* comment is never closed")
                break
            line += code.count("\n", i, end)
            i = end + 2
        elif c == '"':
            j, start = i + 1, line
            while j < n and code[j] != '"':
                if code[j] == "\\":
                    j += 1
                elif code[j] == "\n":
                    line += 1
                j += 1
            if j >= n:
                problems.append(f"line {start}: a string is never closed")
                break
            out.append(Token("string", code[i + 1 : j], start))
            i = j + 1
        elif m := NUMBER.match(code, i):
            out.append(Token("number", m.group(), line))
            i = m.end()
        elif m := NAME.match(code, i):
            out.append(Token("name", m.group(), line))
            i = m.end()
        else:
            op = next((o for o in OPERATORS if code.startswith(o, i)), c)
            out.append(Token("op", op, line))
            i += len(op)
    return out, problems


def _literal(ts: list[Token], k: int) -> tuple[float | None, int]:
    """A plain number at ts[k], with an optional sign; returns (value, index after it)."""
    sign = 1.0
    if k < len(ts) and ts[k].kind == "op" and ts[k].text in "+-":
        sign = -1.0 if ts[k].text == "-" else 1.0
        k += 1
    if k < len(ts) and ts[k].kind == "number":
        return sign * float(ts[k].text), k + 1
    return None, k


def check(code: str) -> list[str]:
    """Problems that mean the code must not be rendered; empty when it's fine."""
    ts, problems = tokens(code)
    for k, t in enumerate(ts):
        nxt = ts[k + 1] if k + 1 < len(ts) else None
        if t.kind == "name" and t.text in FILE_FUNCTIONS:
            problems.append(f"line {t.line}: {t.text}() reads a file, which isn't allowed")
        elif (
            t.kind == "name" and t.text in FILE_STATEMENTS and nxt is not None
            and nxt.text in {"<", "<="}
        ):  # fmt: skip
            problems.append(f"line {t.line}: {t.text} <...> loads a file, which isn't allowed")
        elif t.kind == "name" and t.text in LIMITS and nxt is not None and nxt.text == "=":
            value, after = _literal(ts, k + 2)
            # $fn = $fn passes on a value that was already checked where it was set
            itself = value is None and k + 2 < len(ts) and ts[k + 2].text == t.text
            if itself:
                after = k + 3
            ends = after >= len(ts) or ts[after].text in {";", ",", ")"}
            low, high = LIMITS[t.text]
            if itself and ends:
                continue
            if value is None or not ends:
                problems.append(f"line {t.line}: {t.text} must be set to a plain number, like "
                                f"{t.text} = {EXAMPLE[t.text]}, not a name or a sum")  # fmt: skip
            elif not low <= value <= high:
                problems.append(f"line {t.line}: {t.text} = {value:g} is outside {low:g}..{high:g}")
        elif t.kind == "name" and t.text == "font" and nxt is not None and nxt.text == "=":
            value = ts[k + 2] if k + 2 < len(ts) else None
            if value is not None and value.kind == "string" and FONT_FILE.search(value.text):
                problems.append(f"line {t.line}: font names a file, which isn't allowed")
        elif t.kind == "op" and t.text == "[":
            problems += _range(ts, k)
    return problems[:MAX_PROBLEMS]


def _range(ts: list[Token], k: int) -> list[str]:
    """A literal range [start:end] or [start:step:end] with too many elements."""
    values, j = [], k + 1
    while True:
        v, j = _literal(ts, j)
        if v is None:
            return []
        values.append(v)
        if j < len(ts) and ts[j].text == ":" and len(values) < 3:
            j += 1
            continue
        break
    if len(values) < 2 or j >= len(ts) or ts[j].text != "]":
        return []
    start, step, end = (values[0], 1.0, values[1]) if len(values) == 2 else values
    if step == 0 or (end - start) / step < 0:
        return []
    steps = math.floor((end - start) / step) + 1
    if steps > MAX_STEPS:
        return [f"line {ts[k].line}: a range of {steps} steps; at most {MAX_STEPS}"]
    return []
