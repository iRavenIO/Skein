"""Parse command-line arguments."""

import argparse
from collections.abc import Sequence

from skein import __version__


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skein")
    parser.add_argument("--version", action="version", version=f"skein {__version__}")
    parser.parse_args(argv)
    return 0
