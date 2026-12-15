"""One page to judge faithfulness by hand: each test description beside its iso preview.

    uv run python bench/sheet.py      # writes work/eval/test/sheet.html (gitignored)

The checks say whether a part can print; only a person can say whether it is the part that was
asked for. The page lists every run, numbered, so the marks (yes / partly / no) can be written
into eval/faithfulness-test.json.
"""

import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = "qwen2.5-coder-7b"


def row(i: int, folder: Path) -> str:
    page = (folder / "report.html").read_text("utf-8")
    data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>',
                                page, re.S).group(1))  # fmt: skip
    run = data["run"]
    src = data["views"].get("iso", "")
    verdict = (
        "passed every check"
        if run["passed"]
        else (
            f"best effort: {run['stopped']}" if run["stl_sha256"] else f"no part: {run['stopped']}"
        )
    )
    # only t2p's own PNG data URIs are used as images; everything else is escaped text
    img = (
        f'<img src="{src}" alt="">'
        if src.startswith("data:image/png;base64,")
        else "<p>no preview</p>"
    )
    return (f"<tr><td>{i + 1}</td><td>{html.escape(data['description'])}<br>"
            f"<small>{html.escape(verdict)}</small></td><td>{img}</td></tr>")  # fmt: skip


def main() -> None:
    base = ROOT / "work" / "eval" / "test" / MODEL
    runs = sorted(p for p in base.iterdir() if (p / "report.html").is_file())
    if not runs:
        sys.exit("no test runs yet: run bench/models.py --split test --reports first")
    rows = "\n".join(row(i, f) for i, f in enumerate(runs))
    out = base.parent / "sheet.html"
    out.write_text(
        "<!doctype html><meta charset=utf-8>"
        "<meta http-equiv=Content-Security-Policy content=\"default-src 'none'; img-src data:; "
        "style-src 'unsafe-inline'\"><title>Faithfulness</title>"
        "<style>body{font:15px system-ui;margin:16px}td{border-bottom:1px solid #ccc;"
        "padding:8px;vertical-align:top}img{width:320px}small{color:#666}</style>"
        "<h1>Does each part look like what was asked?</h1>"
        "<p>For each number: yes, partly or no.</p>"
        f"<table>{rows}</table>",
        encoding="utf-8",
    )
    print(f"wrote {out.relative_to(ROOT)} ({len(runs)} parts)")


if __name__ == "__main__":
    main()
