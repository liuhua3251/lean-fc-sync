"""Command-line interface for `lean-fc-sync`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .render import (
    format_github_annotations,
    render_annotate,
    render_diff,
    render_matrix,
    write_step_summary,
)
from .sync import annotate_file, diff_files, scan_matrix


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lean-fc-sync",
        description=(
            "Synchronize and verify standalone Lean 4 Palomar repositories "
            "against google-deepmind/formal-conjectures."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"lean-fc-sync {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    # `diff` subcommand
    diff_p = subparsers.add_parser(
        "diff",
        help="Compare a standalone Challenge.lean against an upstream .lean file.",
    )
    diff_p.add_argument("local", type=Path, help="Path to standalone Challenge.lean.")
    diff_p.add_argument(
        "upstream", type=Path, help="Path to upstream formal-conjectures .lean file."
    )
    diff_p.add_argument(
        "--theorem",
        default=None,
        help="Optional declaration name to filter comparison.",
    )
    diff_p.add_argument(
        "--ignore-formal-proof",
        action="store_true",
        help="Ignore @[formal_proof ...] attribute differences.",
    )
    diff_p.add_argument(
        "--format",
        choices=("table", "markdown", "json"),
        default="table",
        help="Output format (default: table).",
    )
    diff_p.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON (shorthand for --format json).",
    )
    diff_p.add_argument(
        "--github-annotations",
        action="store_true",
        help="Emit GitHub Actions ::error and ::warning annotations.",
    )
    diff_p.add_argument(
        "--step-summary",
        action="store_true",
        help="Append Markdown summary to $GITHUB_STEP_SUMMARY.",
    )
    diff_p.add_argument(
        "--fail-on-drift",
        action="store_true",
        help="Exit with code 1 when semantic/namespace/type drift is detected.",
    )

    # `annotate` subcommand
    ann_p = subparsers.add_parser(
        "annotate",
        help="Generate a unified diff adding @[formal_proof ...] to an upstream file.",
    )
    ann_p.add_argument(
        "upstream", type=Path, help="Path to upstream formal-conjectures .lean file."
    )
    ann_p.add_argument(
        "--id",
        dest="entry_id",
        default=None,
        help="Palomar Registry entry ID (builds https://palomar-registry.org/entry.html?id=<ID>).",
    )
    ann_p.add_argument(
        "--url",
        default=None,
        help="Explicit formal_proof URL (overrides --id).",
    )
    ann_p.add_argument(
        "--theorem",
        default=None,
        help="Target declaration name (defaults to primary conjecture theorem).",
    )
    ann_p.add_argument(
        "--display-path",
        default=None,
        help="Relative path label used in unified diff headers.",
    )
    ann_p.add_argument(
        "--apply",
        action="store_true",
        help="Write the annotated file back to disk in addition to printing output.",
    )
    ann_p.add_argument(
        "--format",
        choices=("patch", "table", "markdown", "json"),
        default="patch",
        help="Output format (default: patch).",
    )
    ann_p.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON (shorthand for --format json).",
    )
    ann_p.add_argument(
        "--step-summary",
        action="store_true",
        help="Append Markdown summary to $GITHUB_STEP_SUMMARY.",
    )

    # `matrix` subcommand
    mat_p = subparsers.add_parser(
        "matrix",
        help="Scan standalone Palomar repos alongside a formal-conjectures checkout.",
    )
    mat_p.add_argument(
        "repos_dir",
        type=Path,
        help="Directory containing standalone Palomar repositories.",
    )
    mat_p.add_argument(
        "fc_dir",
        type=Path,
        help="Path to google-deepmind/formal-conjectures checkout.",
    )
    mat_p.add_argument(
        "--format",
        choices=("table", "markdown", "json"),
        default="table",
        help="Output format (default: table).",
    )
    mat_p.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON (shorthand for --format json).",
    )
    mat_p.add_argument(
        "--github-annotations",
        action="store_true",
        help="Emit GitHub Actions ::error and ::warning annotations.",
    )
    mat_p.add_argument(
        "--step-summary",
        action="store_true",
        help="Append Markdown summary to $GITHUB_STEP_SUMMARY.",
    )
    mat_p.add_argument(
        "--fail-on-drift",
        action="store_true",
        help="Exit with code 1 when any repository is drifted or missing.",
    )

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "diff":
        if not args.local.is_file():
            print(f"error: local file not found: {args.local}", file=sys.stderr)
            return 2
        if not args.upstream.is_file():
            print(f"error: upstream file not found: {args.upstream}", file=sys.stderr)
            return 2

        fmt = "json" if args.json else args.format
        res = diff_files(
            args.local,
            args.upstream,
            theorem_name=args.theorem,
            ignore_formal_proof=args.ignore_formal_proof,
        )
        print(render_diff(res, fmt=fmt))

        if args.github_annotations:
            ann_stream = sys.stderr if fmt == "json" else sys.stdout
            for line in format_github_annotations(res):
                print(line, file=ann_stream)

        if args.step_summary:
            write_step_summary(render_diff(res, fmt="markdown"))

        if args.fail_on_drift and res.has_drift:
            return 1
        return 0

    if args.command == "annotate":
        if not args.upstream.is_file():
            print(f"error: upstream file not found: {args.upstream}", file=sys.stderr)
            return 2
        if not args.entry_id and not args.url:
            print("error: one of --id or --url is required", file=sys.stderr)
            return 2

        fmt = "json" if args.json else args.format
        try:
            res = annotate_file(
                args.upstream,
                entry_id=args.entry_id,
                url=args.url,
                theorem_name=args.theorem,
                display_path=args.display_path,
            )
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

        if args.apply and res.changed:
            args.upstream.write_text(res.updated_text, encoding="utf-8")

        output = render_annotate(res, fmt=fmt)
        if output:
            sys.stdout.write(output if output.endswith("\n") else output + "\n")

        if args.step_summary:
            write_step_summary(render_annotate(res, fmt="markdown"))

        return 0

    if args.command == "matrix":
        if not args.repos_dir.is_dir():
            print(f"error: repos directory not found: {args.repos_dir}", file=sys.stderr)
            return 2
        if not args.fc_dir.is_dir():
            print(
                f"error: formal-conjectures directory not found: {args.fc_dir}",
                file=sys.stderr,
            )
            return 2

        fmt = "json" if args.json else args.format
        res = scan_matrix(args.repos_dir, args.fc_dir)
        print(render_matrix(res, fmt=fmt))

        if args.github_annotations:
            ann_stream = sys.stderr if fmt == "json" else sys.stdout
            for line in format_github_annotations(res):
                print(line, file=ann_stream)

        if args.step_summary:
            write_step_summary(render_matrix(res, fmt="markdown"))

        if args.fail_on_drift and res.has_issues:
            return 1
        return 0

    return 2
