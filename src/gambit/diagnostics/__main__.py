"""Command line entry point.

    python -m gambit.diagnostics PAGE.html --url ORIGINAL_URL [--retrieved-at TIMESTAMP]

Analyses one saved HTML file and prints the diagnosis as JSON. It never uses the network or
the database. Exit code 0: analysed. 2: the file, address or timestamp could not be used.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .html_signals import analyze_html


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m gambit.diagnostics",
        description="Analyse one saved HTML page offline and print the diagnosis as JSON.",
    )
    parser.add_argument("file", help="saved HTML file")
    parser.add_argument("--url", required=True, help="the page's original address")
    parser.add_argument(
        "--retrieved-at",
        help="when the HTML was saved (ISO-8601). Never guessed: leave it out if unknown.",
    )
    args = parser.parse_args(argv)

    path = Path(args.file)
    try:
        diagnosis = analyze_html(
            path.read_bytes(), url=args.url, retrieved_at=args.retrieved_at, source_file=path.name
        )
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(diagnosis, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
