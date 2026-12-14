"""A report page for one run: one self-contained HTML file in the run's folder.

The description is someone's typing and everything else came from a model, so it goes in as
JSON that the page's script reads and sets with textContent. A Content-Security-Policy lets only
the page's own script and stylesheet run (pinned by hash), and images only from data: URIs.
"""

import base64
import hashlib
import html
import json
import os
import re
from pathlib import Path

from t2p import render

TEMPLATE_DIR = Path(__file__).with_name("report")
MAX_VIEW = 2 * 1024 * 1024  # bytes of one preview PNG


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def _data(obj: object) -> str:
    """JSON that is safe inside a <script> element: no '<', '>' or '&' can close it early."""
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def page(description: str, run: dict, code: str | None, views: dict[str, bytes]) -> str:
    template = (TEMPLATE_DIR / "page.html").read_text("utf-8")
    style = (TEMPLATE_DIR / "page.css").read_text("utf-8")
    script = (TEMPLATE_DIR / "report.js").read_text("utf-8")
    pngs = {
        name: "data:image/png;base64," + base64.b64encode(png).decode()
        for name, png in views.items()
        if png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) <= MAX_VIEW
    }
    data = {"description": description, "run": run, "code": code, "views": pngs}
    csp = (
        f"default-src 'none'; script-src {_hash(script)}; style-src {_hash(style)}; "
        "img-src data:; base-uri 'none'; form-action 'none'"
    )
    parts = {
        "CSP": csp,
        "TITLE": html.escape(f"t2p: {description[:80]}"),
        "STYLE": style,
        "DATA": _data(data),
        "SCRIPT": script,
    }
    # one pass, so text inside the data can never be read as another placeholder
    return re.sub(r"\{\{([A-Z]+)\}\}", lambda m: parts[m.group(1)], template)


def write(folder: Path, description: str) -> Path:
    """Render the previews for folder/part.scad and write folder/report.html."""
    run = json.loads((folder / "run.json").read_text("utf-8"))
    scad = folder / "part.scad"
    code = scad.read_text("utf-8") if scad.is_file() else None
    views: dict[str, bytes] = {}
    if code is not None and run.get("stl_sha256"):
        for view in render.VIEWS:
            png = folder / f"view-{view}.png"
            if render.preview(code, png, view).ok:
                views[view] = png.read_bytes()
                png.unlink()
    out = folder / "report.html"
    part = out.with_name(out.name + ".part")
    part.write_text(page(description, run, code, views), encoding="utf-8", newline="\n")
    os.replace(part, out)
    return out
