import json

import pytest
from openscad import needs_openscad

from t2p import loop
from t2p.loop import sha

GOOD = "width = 40;\ncube([width, 30, 10]);"
FLOATING = "cube(10);\ntranslate([0, 0, 20]) cube(5);"  # one body fails
TOO_BIG = "cube([300, 10, 10]);"  # fits fails
TWO_FAULTS = "cube([300, 10, 10]);\ntranslate([0, 0, 20]) cube(5);"  # fits and one body


def reply(code: str, **params) -> str:
    return json.dumps({"code": code, "parameters": params, "notes": "n"})


class Scripted:
    """A stand-in model that answers from a list and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


@needs_openscad
def test_a_good_first_answer_passes_in_one_round(tmp_path):
    model = Scripted(reply(GOOD, width=40))
    o = loop.make("a 40 mm block", model, tmp_path, model="stand-in")
    assert o.passed and o.stopped == "passed" and o.best == 1 and len(o.rounds) == 1
    assert o.stl == tmp_path / "part.stl" and o.stl.is_file()
    assert (tmp_path / "part.scad").read_text() == GOOD
    assert sorted(p.name for p in tmp_path.iterdir()) == ["part.scad", "part.stl", "run.json"]


@needs_openscad
def test_problems_are_sent_back_and_fixed(tmp_path):
    model = Scripted(reply(FLOATING), reply(GOOD))
    o = loop.make("a block", model, tmp_path)
    assert o.passed and o.best == 2 and [r.passed for r in o.rounds] == [False, True]
    fix = model.prompts[1]
    assert "one body: 2 separate parts" in fix
    assert json.dumps(FLOATING) in fix  # its previous code, as JSON text
    assert '"a block"' in fix  # and the description again


@needs_openscad
def test_a_round_that_doesnt_improve_stops_the_loop(tmp_path):
    model = Scripted(reply(FLOATING), reply(TOO_BIG), reply(GOOD))
    o = loop.make("a block", model, tmp_path)
    assert not o.passed and o.stopped == "no improvement" and len(o.rounds) == 2
    assert model.answers == [reply(GOOD)]  # never asked a third time


@needs_openscad
def test_the_round_limit(tmp_path):
    # two faults, then one: better, but not passing, and only one fix round allowed
    model = Scripted(reply(TWO_FAULTS), reply(FLOATING), reply(GOOD))
    o = loop.make("a block", model, tmp_path, max_fixes=1)
    assert [len(r.problems) for r in o.rounds] == [2, 1]
    assert o.stopped == "round limit" and not o.passed and o.best == 2
    assert model.answers == [reply(GOOD)]


@needs_openscad
def test_garbage_and_refused_code_are_fed_back(tmp_path):
    model = Scripted("Sure! cube(10);", reply('import("/etc/passwd");'), reply(GOOD))
    o = loop.make("a block", model, tmp_path, max_fixes=3)
    # garbage: 1 problem; refused import: 1 problem (no better), so it stops at round 2
    assert o.stopped == "no improvement" and not o.passed
    assert "answer: answer is not JSON" in model.prompts[1]
    assert o.rounds[1].refused and o.stl is None and not (tmp_path / "part.stl").exists()


@needs_openscad
def test_the_best_round_is_kept_when_none_passes(tmp_path):
    model = Scripted(reply("cube(1)\nsphere(;"), reply(FLOATING), reply(TOO_BIG))
    o = loop.make("a block", model, tmp_path, max_fixes=2)
    # round 1 didn't render; rounds 2 and 3 each render with one problem: round 2 is kept
    assert not o.passed and o.best == 2 and o.code == FLOATING
    assert o.stl.is_file()


def test_a_model_error_ends_the_run(tmp_path):
    model = Scripted(RuntimeError("can't reach Ollama at http://127.0.0.1:11434"))
    o = loop.make("a block", model, tmp_path)
    assert o.stopped == "model error" and not o.passed and o.stl is None
    assert o.rounds[0].problems == ["model: can't reach Ollama at http://127.0.0.1:11434"]


def test_a_bad_description_is_refused_before_asking(tmp_path):
    model = Scripted()
    with pytest.raises(loop.prompt.PromptError):
        loop.make("   ", model, tmp_path)
    assert model.prompts == []


@needs_openscad
def test_run_log_records_every_round(tmp_path):
    model = Scripted(reply(FLOATING), reply(GOOD, width=40))
    o = loop.make("a 40 mm block", model, tmp_path, model="stand-in")
    log = json.loads((tmp_path / "run.json").read_text())
    assert log["model"] == "stand-in" and log["passed"] and log["stopped"] == "passed"
    assert log["description_sha256"] == sha("a 40 mm block")
    assert [r["code_sha256"] for r in log["rounds"]] == [sha(FLOATING), sha(GOOD)]
    assert log["rounds"][1]["parameters"] == {"width": 40}
    assert [c["name"] for c in log["rounds"][1]["checks"]][-2:] == ["overhangs", "walls"]
    assert log["stl_sha256"] == sha(o.stl.read_bytes())
    assert "a 40 mm block" not in (tmp_path / "run.json").read_text()  # only its hash


@needs_openscad
def test_a_shape_in_a_variable_comes_back_with_a_hint(tmp_path):
    code = "box = difference() {\n  cube(20);\n  translate([2, 2, 2]) cube(16);\n};\nbox;"
    model = Scripted(reply(code), reply(GOOD))
    o = loop.make("an open box", model, tmp_path)
    assert o.passed and o.best == 2
    first = o.rounds[0].problems
    assert len(first) == 2  # the hint is part of the parse error, not a third problem
    assert (
        "Likely cause: a shape is stored in a variable (line 1: box = difference(...))" in first[0]
    )
    assert "module box() { ... }" in model.prompts[1]


@needs_openscad
def test_a_round_that_renders_at_last_counts_as_progress(tmp_path):
    # round 1 can't be parsed (2 problems), round 2 renders with 2 failed checks: as many
    # problems, but closer, so it gets another round
    model = Scripted(reply("cube([10, 10, 10);"), reply(TWO_FAULTS), reply(GOOD))
    o = loop.make("a block", model, tmp_path)
    assert [len(r.problems) for r in o.rounds[:2]] == [2, 2]
    assert o.passed and o.best == 3 and model.answers == []


@needs_openscad
def test_names_openscad_ignored_come_back_with_a_hint(tmp_path):
    code = "module tray() { difference() { box([40, 30, 10]); box([36, 26, 10]); } }\ntray();"
    model = Scripted(reply(code), reply(GOOD))
    o = loop.make("a tray", model, tmp_path)
    assert o.passed and o.best == 2 and len(o.rounds[0].problems) == 1
    assert "top level object is empty. Likely cause: OpenSCAD ignored names" in model.prompts[1]
    assert "module box (line 1; OpenSCAD's own is cube)" in model.prompts[1]
