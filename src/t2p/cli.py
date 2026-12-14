"""t2p command line. Commands arrive once the architecture is agreed."""

import argparse

from t2p import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="t2p", description=__doc__)
    parser.add_argument("--version", action="version", version=f"t2p {__version__}")
    parser.parse_args(argv)
    parser.print_help()
    return 0
