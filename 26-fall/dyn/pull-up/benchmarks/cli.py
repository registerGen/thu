"""Benchmark commands. Load numerical libraries only for the selected workflow."""

import argparse
from collections.abc import Sequence
from pathlib import Path


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python -m benchmarks", description=__doc__)
    groups = root.add_subparsers(dest="workflow", required=True)

    research = groups.add_parser("research", help="Build a study from saved damped controls")
    commands = research.add_subparsers(dest="command", required=True)
    for name, description in (
        ("freeze", "Archive one or more run directories without overwriting a version"),
        ("analyze", "Replay the candidate pool and measure segment mechanics"),
        ("report", "Render a report and figures from checked measurements"),
        ("latex", "Refresh or check the embedded data in the Chinese course report"),
    ):
        p = commands.add_parser(name, help=description)
        p.add_argument(
            "--source", type=Path, action="append" if name == "freeze" else "store", required=True
        )
        if name == "latex":
            p.add_argument("--template", type=Path, default=Path("report.tex"))
            output = p.add_mutually_exclusive_group(required=True)
            output.add_argument("--out", type=Path, help="Separate TeX output file")
            output.add_argument("--check", action="store_true", help="Fail if embedded data are stale")
            continue
        p.add_argument("--out", type=Path, required=True)
        if name == "freeze":
            p.add_argument(
                "--include-snapshot",
                type=Path,
                help="Include controls and provenance from a frozen study",
            )
        if name == "analyze":
            p.add_argument("--jobs", type=int, default=4, help="Independent replay workers (default 4)")

    return root


def main(argv: Sequence[str] | None = None) -> int:
    cli = parser()
    args = cli.parse_args(argv)
    if args.command == "freeze":
        from .research.archive import freeze

        freeze(args.source, args.out, args.include_snapshot)
    elif args.command == "analyze":
        if args.jobs < 1:
            cli.error("--jobs must be positive")
        from .research.analysis import analyze

        analyze(args.source, args.out, args.jobs)
    elif args.command == "latex":
        from .research.latex import generate

        generate(args.source, args.template, args.out)
    else:
        from .research.report import report

        report(args.source, args.out)
    return 0
