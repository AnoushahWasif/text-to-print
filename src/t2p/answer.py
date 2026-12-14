"""The model's answer: OpenSCAD code plus the parameters a person may change.

    {"code": "width = 80; ...", "parameters": {"width": 80, "hollow": true}, "notes": "..."}

The answer comes from a model that read someone's description, so it is untrusted. This only
checks its shape; the code itself goes through scadcheck before anything runs it.
"""

import json
import math
import re
from dataclasses import dataclass

from t2p.render import MAX_CODE

MAX_ANSWER = 256 * 1024  # bytes
MAX_PARAMETERS = 30
MAX_NOTES = 500
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")


class AnswerError(ValueError):
    pass


@dataclass(frozen=True)
class Answer:
    code: str
    parameters: dict[str, float | bool]
    notes: str


def _value(name: str, v: object) -> float | bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, int | float) and math.isfinite(v) and abs(v) < 1e6:
        return v
    raise AnswerError(f"parameter {name!r}: must be a number or true/false")


def parse(text: str) -> Answer:
    if len(text.encode("utf-8")) > MAX_ANSWER:
        raise AnswerError(f"answer is larger than {MAX_ANSWER} bytes")
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as e:
        raise AnswerError(f"answer is not JSON: {e}") from e
    if not isinstance(data, dict) or set(data) != {"code", "parameters", "notes"}:
        raise AnswerError('answer must be an object with "code", "parameters" and "notes" only')
    code, params, notes = data["code"], data["parameters"], data["notes"]
    if not isinstance(code, str) or not code.strip():
        raise AnswerError("code: must be non-empty text")
    if len(code) > MAX_CODE:
        raise AnswerError(f"code: longer than {MAX_CODE} characters")
    if not isinstance(params, dict) or len(params) > MAX_PARAMETERS:
        raise AnswerError(f"parameters: must be an object with at most {MAX_PARAMETERS} entries")
    checked = {}
    for name, v in params.items():
        if not NAME.match(name):
            raise AnswerError(f"parameter {name[:50]!r}: not an OpenSCAD name")
        checked[name] = _value(name, v)
    if not isinstance(notes, str):
        raise AnswerError("notes: must be text")
    return Answer(code, checked, " ".join(notes.split())[:MAX_NOTES])
