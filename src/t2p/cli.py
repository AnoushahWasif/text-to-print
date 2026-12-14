"""t2p: describe an object, get a printable 3D model."""

import argparse
import sys

from t2p import __version__, tools
from t2p.tools import ToolError


def cmd_tools_get(args: argparse.Namespace) -> int:
    b = tools.build()
    if tools.executable() is None:
        print(f"downloading {b.file} ({b.size / 1e6:.0f} MB) ...", file=sys.stderr)
    exe = tools.get()
    print(f"OpenSCAD {tools.VERSION}: {exe}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="t2p", description=__doc__)
    parser.add_argument("--version", action="version", version=f"t2p {__version__}")
    commands = parser.add_subparsers(dest="command")

    t = commands.add_parser("tools", help="the pinned OpenSCAD")
    t_commands = t.add_subparsers(dest="tools_command", required=True)
    g = t_commands.add_parser("get", help="download it once into .tools/ and check its hash")
    g.set_defaults(run=cmd_tools_get)

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        return args.run(args)
    except ToolError as e:
        print(f"t2p: {e}", file=sys.stderr)
        return 2
