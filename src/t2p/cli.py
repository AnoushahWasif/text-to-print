"""t2p: describe an object, get a printable 3D model."""

import argparse
import sys
from pathlib import Path

from t2p import __version__, checks, llm, loop, report, tools, tweak
from t2p.checks import MeshError
from t2p.prompt import PromptError
from t2p.render import RenderError
from t2p.tools import ToolError
from t2p.tweak import TweakError


def cmd_tools_get(args: argparse.Namespace) -> int:
    b = tools.build()
    if tools.executable() is None:
        print(f"downloading {b.file} ({b.size / 1e6:.0f} MB) ...", file=sys.stderr)
    exe = tools.get()
    print(f"OpenSCAD {tools.VERSION}: {exe}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    printer = checks.Printer(bed=tuple(args.bed), min_contact=args.min_contact)
    found = checks.run(checks.load(Path(args.stl)), printer)
    for c in found:
        print(f"{'pass' if c.passed else 'FAIL'}  {c.name:<11} {c.detail}")
    failed = sum(not c.passed for c in found)
    print(f"\n{len(found) - failed} of {len(found)} checks passed", file=sys.stderr)
    return 1 if failed else 0


def cmd_make(args: argparse.Namespace) -> int:
    folder = Path(args.output)
    if folder.exists() and any(folder.iterdir()) and not args.force:
        raise ToolError(f"{folder} isn't empty; use --force to write into it")
    model = args.model
    o = loop.make(args.description, lambda p: llm.ask(p, model), folder, model=model,
                  max_fixes=args.max_fixes)  # fmt: skip
    for r in o.rounds:
        state = (
            "pass" if r.passed else ("refused" if r.refused else f"{len(r.problems)} problem(s)")
        )
        print(f"round {r.number}: {state} ({r.seconds:.0f} s)", file=sys.stderr)
        for p in r.problems[:5]:
            print(f"    {p}", file=sys.stderr)
    if o.passed:
        print(f"{o.stl}: passed every check (round {o.best})")
    elif o.stl:
        print(f"{o.stl}: best effort from round {o.best}; {o.stopped}, not every check passed")
    else:
        print(f"no part: {o.stopped}")
    print(f"log {folder / 'run.json'}", file=sys.stderr)
    print(f"report {report.write(folder, args.description)}", file=sys.stderr)
    return 0 if o.passed else 1


def cmd_tweak(args: argparse.Namespace) -> int:
    log = tweak.tweak(Path(args.folder), args.set)
    for e in log["errors"]:
        print(f"    {e}", file=sys.stderr)
    for c in log["checks"]:
        print(f"{'pass' if c['passed'] else 'FAIL'}  {c['name']:<11} {c['detail']}")
    where = Path(args.folder) / "tweak.stl"
    print(f"{where if log['rendered'] else 'not rendered'}; log {Path(args.folder) / 'tweak.json'}",
          file=sys.stderr)  # fmt: skip
    return 0 if log["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    # Windows writes piped output in the old code page, which turns "mm²" into "mm�"
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="t2p", description=__doc__)
    parser.add_argument("--version", action="version", version=f"t2p {__version__}")
    commands = parser.add_subparsers(dest="command")

    t = commands.add_parser("tools", help="the pinned OpenSCAD")
    t_commands = t.add_subparsers(dest="tools_command", required=True)
    g = t_commands.add_parser("get", help="download it once into .tools/ and check its hash")
    g.set_defaults(run=cmd_tools_get)

    c = commands.add_parser("check", help="printability checks on an STL")
    c.add_argument("stl")
    c.add_argument("--bed", nargs=3, type=float, metavar=("X", "Y", "Z"),
                   default=list(checks.Printer().bed), help="build volume in mm")  # fmt: skip
    c.add_argument("--min-contact", type=float, default=checks.Printer().min_contact,
                   help="mm² that must lie flat on the bed")  # fmt: skip
    c.set_defaults(run=cmd_check)

    m = commands.add_parser("make", help="describe a part; get a checked STL")
    m.add_argument("description")
    m.add_argument("-o", "--output", required=True, help="folder for part.stl, part.scad, run.json")
    m.add_argument("--model", default=llm.DEFAULT_MODEL, help="Ollama model (default: %(default)s)")
    m.add_argument("--max-fixes", type=int, default=loop.MAX_FIXES, choices=range(0, 6),
                   help="fix rounds after the first answer (default: %(default)s)")  # fmt: skip
    m.add_argument("--force", action="store_true", help="write into a folder that isn't empty")
    m.set_defaults(run=cmd_make)

    tw = commands.add_parser("tweak", help="change a finished part's parameters and re-check it")
    tw.add_argument("folder", help="a folder t2p make wrote")
    tw.add_argument("--set", action="append", required=True, metavar="NAME=VALUE",
                    help="a parameter's new value; repeat for more")  # fmt: skip
    tw.set_defaults(run=cmd_tweak)

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        return args.run(args)
    except (ToolError, MeshError, PromptError, TweakError, RenderError) as e:
        print(f"t2p: {e}", file=sys.stderr)
        return 2
