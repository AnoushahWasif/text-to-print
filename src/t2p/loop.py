"""From a description to a checked part: ask, check, render, check the mesh, and send the
problems back for a bounded number of fix rounds.

Every round is kept and written to run.json, so a report can show how the model got there.
"""

import hashlib
import json
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from t2p import __version__, answer, checks, hints, prompt, render, tools
from t2p.answer import AnswerError
from t2p.checks import MeshError, Printer

MAX_FIXES = 3

FIX = """{rules}

Your previous answer had these problems:
{problems}

Your previous code, as JSON text:
{code}

Fix the problems and answer with the whole corrected program, in the same JSON shape."""


def sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


@dataclass
class Round:
    number: int
    seconds: float
    code_sha256: str | None = None
    parameters: dict = field(default_factory=dict)
    notes: str = ""
    refused: bool = False
    rendered: bool = False
    checks: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.rendered and not self.problems


@dataclass
class Outcome:
    passed: bool
    best: int  # round number of the result
    stopped: str  # "passed", "round limit", "no improvement", "model error"
    rounds: list[Round]
    stl: Path | None
    code: str | None


def fix_prompt(description: str, code: str | None, problems: list[str], printer: Printer) -> str:
    rules = prompt.build(description, printer)
    listed = "\n".join(f"- {p}" for p in problems)
    return FIX.format(rules=rules.rstrip(), problems=listed, code=json.dumps(code or ""))


def attempt(raw: str, number: int, folder: Path, printer: Printer, started: float):
    """One round from the model's raw answer. Returns the round and its code."""
    try:
        a = answer.parse(raw)
    except AnswerError as e:
        return Round(number, round(time.monotonic() - started, 2), problems=[f"answer: {e}"]), None
    rnd = Round(number, 0.0, sha(a.code), a.parameters, a.notes)
    result = render.render(a.code, folder / f"round-{number}.stl")
    rnd.refused = result.refused
    if not result.ok:
        rnd.problems = [f"render: {e}" for e in result.errors] or ["render: failed"]
        # added to the first problem, not as another one, so the count that decides whether a
        # round improved stays the same
        found = [h for h in (hints.explain(a.code, result.errors), hints.unknown(result.warnings))
                 if h]  # fmt: skip
        if found:
            rnd.problems[0] = (rnd.problems[0].rstrip(".")
                               + f". Likely cause: {'. Also: '.join(found)}")  # fmt: skip
    else:
        rnd.rendered = True
        try:
            found = checks.run(checks.load(result.stl), printer)
        except MeshError as e:
            found, rnd.problems = [], [f"mesh: {e}"]
        rnd.checks = [asdict(c) for c in found]
        rnd.problems += [f"{c.name}: {c.detail}" for c in found if not c.passed]
    rnd.seconds = round(time.monotonic() - started, 2)
    return rnd, a.code


def _better(a: Round, b: Round) -> bool:
    return (a.rendered, -len(a.problems)) > (b.rendered, -len(b.problems))


def make(
    description: str,
    ask: Callable[[str], str],
    folder: Path,
    printer: Printer | None = None,
    model: str = "unknown",
    max_fixes: int = MAX_FIXES,
) -> Outcome:
    """Run the loop; the result's STL and run.json are written into folder."""
    printer = printer or Printer()
    folder.mkdir(parents=True, exist_ok=True)
    text = prompt.build(description, printer)  # refuses a bad description before any asking
    rounds: list[Round] = []
    codes: dict[int, str] = {}
    stopped = "round limit"
    for number in range(1, max_fixes + 2):
        started = time.monotonic()
        try:
            raw = ask(text)
        except Exception as e:  # the model client's errors end the run, not the program
            rounds.append(Round(number, round(time.monotonic() - started, 2),
                                problems=[f"model: {e}"]))  # fmt: skip
            stopped = "model error"
            break
        rnd, code = attempt(raw, number, folder, printer, started)
        rounds.append(rnd)
        if code is not None:
            codes[number] = code
        if rnd.passed:
            stopped = "passed"
            break
        # rendering at all counts as progress, even with as many problems as before
        if len(rounds) > 1 and not _better(rnd, rounds[-2]):
            stopped = "no improvement"
            break
        text = fix_prompt(description, code, rnd.problems, printer)

    best = rounds[0]
    for r in rounds[1:]:
        if _better(r, best):
            best = r
    stl = None
    if best.rendered:
        stl = folder / "part.stl"
        shutil.copyfile(folder / f"round-{best.number}.stl", stl)
    for r in rounds:
        (folder / f"round-{r.number}.stl").unlink(missing_ok=True)
    outcome = Outcome(best.passed, best.number, stopped, rounds, stl, codes.get(best.number))
    if outcome.code is not None:
        (folder / "part.scad").write_text(outcome.code, encoding="utf-8", newline="\n")
    write_log(folder, description, model, printer, outcome)
    return outcome


def write_log(folder: Path, description: str, model: str, printer: Printer, o: Outcome) -> None:
    log = {
        "t2p": __version__,
        "openscad": tools.VERSION,
        "finished": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": model,
        "description_sha256": sha(description),
        "printer": asdict(printer),
        "passed": o.passed,
        "best_round": o.best,
        "stopped": o.stopped,
        "rounds": [asdict(r) | {"passed": r.passed} for r in o.rounds],
        "stl_sha256": sha(o.stl.read_bytes()) if o.stl else None,
    }
    (folder / "run.json").write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8",
                                     newline="\n")  # fmt: skip
