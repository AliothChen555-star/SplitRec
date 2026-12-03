"""CLI and GUI entry point for SplitRec."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--version" in args:
        from splitrec import __version__

        print(f"SplitRec {__version__}")
        return 0
    print("SplitRec skeleton is ready. GUI and recording engine arrive in M1–M3.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
