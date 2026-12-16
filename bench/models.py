"""Run the whole loop for each model on the dev or test descriptions and compare.

    uv run python bench/models.py                         # writes reports/models-dev.json
    uv run python bench/models.py --models qwen2.5-coder:3b --limit 3
    uv run python bench/models.py --models qwen2.5-coder:7b --tag feedback  # its own file

Run folders go under work/eval/ (gitignored). Only the dev split is used here: the test split
is scored once, at the end.
"""

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from t2p import llm, loop, report  # noqa: E402

DEFAULT_MODELS = ["qwen2.5-coder:3b", "qwen2.5-coder:7b"]


def share(n: int, total: int) -> float:
    return round(n / total, 3) if total else 0.0


def name(tag: str) -> str:
    if not re.fullmatch(r"[a-z0-9-]{1,30}", tag):
        raise argparse.ArgumentTypeError("lower-case letters, digits and dashes, at most 30")
    return tag


def run_model(model: str, descriptions: list[str], folder: Path, reports: bool = False) -> dict:
    rows = []
    for i, text in enumerate(descriptions):
        started = time.monotonic()
        o = loop.make(text, lambda p, m=model: llm.ask(p, m), folder / f"{i:02d}", model=model)
        if reports:
            report.write(folder / f"{i:02d}", text)
        first = o.rounds[0]
        best = next(r for r in o.rounds if r.number == o.best)
        rows.append({
            "description": text,
            "first_parsed": not any(p.startswith(("answer:", "model:")) for p in first.problems),
            "first_refused": first.refused,
            "first_rendered": first.rendered,
            "first_passed": first.passed,
            "passed": o.passed,
            "rendered": best.rendered,
            "rounds": len(o.rounds),
            "stopped": o.stopped,
            "failed_checks": [c["name"] for c in best.checks if not c["passed"]],
            "seconds": round(time.monotonic() - started, 1),
        })  # fmt: skip
        print(f"{model} {i:02d} passed={o.passed} rounds={len(o.rounds)} "
              f"{rows[-1]['seconds']:.0f}s  {text[:50]}", flush=True)  # fmt: skip
    n = len(rows)
    return {
        "model": model,
        "descriptions": n,
        "first_answer_parsed": share(sum(r["first_parsed"] for r in rows), n),
        "first_answer_refused": share(sum(r["first_refused"] for r in rows), n),
        "first_answer_rendered": share(sum(r["first_rendered"] for r in rows), n),
        "first_answer_passed": share(sum(r["first_passed"] for r in rows), n),
        "passed_after_fixes": share(sum(r["passed"] for r in rows), n),
        "rendered_after_fixes": share(sum(r["rendered"] for r in rows), n),
        "mean_rounds": round(sum(r["rounds"] for r in rows) / n, 2) if n else 0,
        "median_seconds": sorted(r["seconds"] for r in rows)[n // 2] if n else 0,
        "stopped": dict(Counter(r["stopped"] for r in rows)),
        "failed_checks": dict(Counter(c for r in rows for c in r["failed_checks"])),
        "runs": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--limit", type=int, default=None, help="only the first N descriptions")
    parser.add_argument("--split", choices=["dev", "test"], default="dev",
                        help="test is scored once, at the end")  # fmt: skip
    parser.add_argument("--reports", action="store_true", help="also write each report.html")
    parser.add_argument("--tag", type=name, default="",
                        help="a re-run after a change: own report and work folder")  # fmt: skip
    args = parser.parse_args()
    suffix = f"-{args.tag}" if args.tag else ""
    texts = json.loads((ROOT / "eval" / "descriptions.json").read_text("utf-8"))[args.split]
    texts = texts[: args.limit] if args.limit else texts
    results = [
        run_model(
            m,
            texts,
            ROOT / "work" / "eval" / f"{args.split}{suffix}" / m.replace(":", "-"),
            args.reports,
        )
        for m in args.models
    ]
    report = {
        "split": args.split,
        "note": "Ollama on this laptop's CPU, temperature 0; up to 3 fix rounds per description",
        "results": results,
    }
    out = ROOT / "reports" / f"models-{args.split}{suffix}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
