import base64
import hashlib
import json
import re

import pytest
from openscad import needs_openscad

from t2p import loop, report

HOSTILE = '</script><script>document.body.dataset.pwned=1</script><img src=x onerror="x()">'
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 100


def run_log(**change) -> dict:
    base = {
        "t2p": "0.1.0", "openscad": "2026.12.04", "finished": "2026-12-15T00:00:00+00:00",
        "model": "stand-in", "passed": False, "best_round": 1, "stopped": "no improvement",
        "stl_sha256": None,
        "rounds": [{
            "number": 1, "seconds": 1.0, "passed": False, "refused": False, "rendered": True,
            "parameters": {"width": 40}, "notes": HOSTILE,
            "checks": [{"name": "walls", "passed": False, "detail": HOSTILE, "value": 0.5}],
            "problems": [f"walls: {HOSTILE}"],
        }],
    }  # fmt: skip
    return base | change


def blocks(text, tag):
    return re.findall(rf"<{tag}[^>]*>(.*?)</{tag}>", text, re.S)


def sha(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def test_untrusted_text_stays_inside_the_data_block():
    page = report.page(HOSTILE, run_log(), f"// {HOSTILE}\ncube(1);", {})
    assert page.count("<script") == 2 and page.count("</script>") == 2
    # outside the data block, the only copy is the HTML-escaped <title>
    rest = page.replace(blocks(page, "script")[0], "").replace(blocks(page, "title")[0], "")
    assert "pwned" not in rest
    data = json.loads(blocks(page, "script")[0])
    assert data["description"] == HOSTILE and HOSTILE in data["code"]
    assert data["run"]["rounds"][0]["checks"][0]["detail"] == HOSTILE
    assert "&lt;/script&gt;" in blocks(page, "title")[0]


def test_csp_allows_only_the_pages_own_script_style_and_data_images():
    page = report.page("a box", run_log(), None, {"iso": PNG})
    csp = re.search(r'Content-Security-Policy" content="([^"]+)"', page).group(1)
    rules = dict(r.strip().split(" ", 1) for r in csp.split(";"))
    assert rules["default-src"] == "'none'" and rules["img-src"] == "data:"
    assert rules["script-src"] == sha(blocks(page, "script")[1])
    assert rules["style-src"] == sha(blocks(page, "style")[0])
    assert page.index("Content-Security-Policy") < page.index("<style")


def test_only_real_pngs_of_a_sane_size_are_embedded(monkeypatch):
    monkeypatch.setattr(report, "MAX_VIEW", 200)
    views = {"iso": PNG, "front": b"<svg onload=x()>", "top": PNG + b"\0" * 500}
    data = json.loads(blocks(report.page("a box", run_log(), None, views), "script")[0])
    assert list(data["views"]) == ["iso"]
    assert data["views"]["iso"].startswith("data:image/png;base64,")


def test_templates_load_nothing_and_write_no_markup():
    for name in ("page.html", "page.css", "report.js"):
        text = (report.TEMPLATE_DIR / name).read_text("utf-8")
        assert not re.search(r"https?:|url\(|@import|src=", text), name
    js = (report.TEMPLATE_DIR / "report.js").read_text("utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                 "fetch("):  # fmt: skip
        assert sink not in js


@needs_openscad
def test_write_after_a_real_run(tmp_path):
    good = json.dumps({"code": "difference() { cube([40, 30, 12]); "
                       "translate([2, 2, 2]) cube([36, 26, 12]); }",
                       "parameters": {}, "notes": "a tray"})  # fmt: skip
    loop.make("a small tray", lambda p: good, tmp_path, model="stand-in")
    out = report.write(tmp_path, "a small tray")
    data = json.loads(blocks(out.read_text("utf-8"), "script")[0])
    assert sorted(data["views"]) == ["front", "iso", "side", "top"]
    assert data["run"]["passed"] and data["description"] == "a small tray"
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "part.scad", "part.stl", "report.html", "run.json"
    ]  # fmt: skip


def test_write_without_a_part_has_no_views(tmp_path):
    (tmp_path / "run.json").write_text(json.dumps(run_log()))
    data = json.loads(blocks(report.write(tmp_path, "a box").read_text("utf-8"), "script")[0])
    assert data["views"] == {} and data["code"] is None


@pytest.mark.parametrize("missing", ["run.json"])
def test_write_needs_a_run_log(tmp_path, missing):
    with pytest.raises(FileNotFoundError):
        report.write(tmp_path, "a box")
