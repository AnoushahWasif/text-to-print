"""t2p: describe an object, get a printable 3D model."""

import argparse
import sys
from pathlib import Path

from t2p import __version__, checks, tools
from t2p.checks import MeshError
from t2p.tools import ToolError


def cmd_tools_get(args: argparse.Namespace) -> int:
    b = tools.build()
    if tools.executable() is None:
        print(f"downloading {b.file} ({b.size / 1e6:.0f} MB) ...", file=sys.stderr)
    exe = tools.get()
    print(f"OpenSCAD {tools.VERSION}: {exe}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    printer = checks.Printer(bed=tuple(args.bed), min_contact=args.min_contact)
    found = checks.basic(checks.load(Path(args.stl)), printer)
    for c in found:
        print(f"{'pass' if c.passed else 'FAIL'}  {c.name:<11} {c.detail}")
    failed = sum(not c.passed for c in found)
    print(f"\n{len(found) - failed} of {len(found)} checks passed", file=sys.stderr)
    return 1 if failed else 0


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

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        return args.run(args)
    except (ToolError, MeshError) as e:
        print(f"t2p: {e}", file=sys.stderr)
        return 2
