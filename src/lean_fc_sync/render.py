"""Output formatters (table, markdown, JSON) and GitHub Actions integrations."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Mapping, Optional, Sequence, Union

from .sync import AnnotateResult, DiffResult, MatrixResult


def _escape_gh_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_gh_prop(value: str) -> str:
    return (
        _escape_gh_data(value)
        .replace(":", "%3A")
        .replace(",", "%2C")
    )


def _format_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Render a plain-text aligned ASCII table (safe in non-TTY environments)."""
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))

    def fmt_row(cells: Sequence[str]) -> str:
        return " | ".join(cell.ljust(widths[idx]) for idx, cell in enumerate(cells)).rstrip()

    sep = "-+-".join("-" * w for w in widths)
    lines = [fmt_row(headers), sep]
    for row in rows:
        lines.append(fmt_row(row))
    return "\n".join(lines)


def _format_markdown_table(
    headers: Sequence[str], rows: Sequence[Sequence[str]]
) -> str:
    def escape_md(cell: str) -> str:
        return cell.replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(escape_md(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(escape_md(c) for c in row) + " |")
    return "\n".join(lines)


def render_diff(result: DiffResult, fmt: str = "table") -> str:
    """Render a `DiffResult` as `table`, `markdown`, or `json`."""
    if fmt == "json":
        return json.dumps(result.to_dict(), indent=2)

    headers = ("Declaration", "Status", "Local NS", "Upstream NS", "Details")
    rows: List[List[str]] = []
    for d in result.declarations:
        details_parts = list(d.reasons)
        if d.added_attributes:
            details_parts.append("+" + ", +".join(d.added_attributes))
        if d.removed_attributes:
            details_parts.append("-" + ", -".join(d.removed_attributes))
        details = "; ".join(details_parts) if details_parts else "-"
        rows.append(
            [
                d.name,
                d.status,
                d.local_namespace or "(root)",
                d.upstream_namespace or "(root)",
                details,
            ]
        )

    if not rows:
        rows.append(["(none)", result.status, "-", "-", "no declarations found"])

    if fmt == "markdown":
        parts = [
            "### `lean-fc-sync diff`",
            "",
            f"- **Overall status**: `{result.status}`",
            f"- **Local**: `{result.local_path}`",
            f"- **Upstream**: `{result.upstream_path}`",
        ]
        if result.registered_url:
            parts.append(f"- **Registered URL**: {result.registered_url}")
        parts.extend(["", _format_markdown_table(headers, rows)])
        if result.extra_local_declarations:
            extras = ", ".join(f"`{x}`" for x in result.extra_local_declarations)
            parts.extend(["", f"Extra local declarations: {extras}"])
        return "\n".join(parts)

    # Default: plain text table
    header_lines = [
        f"Status: {result.status}",
        f"Local:  {result.local_path}",
        f"Upstream: {result.upstream_path}",
    ]
    if result.registered_url:
        header_lines.append(f"Registered URL: {result.registered_url}")
    body = _format_table(headers, rows)
    extra_lines: List[str] = []
    if result.extra_local_declarations:
        extra_lines.append(
            "Extra local declarations: " + ", ".join(result.extra_local_declarations)
        )
    return "\n".join(header_lines + ["", body] + extra_lines)


def render_annotate(result: AnnotateResult, fmt: str = "patch") -> str:
    """Render an `AnnotateResult` as `patch`, `table`, `markdown`, or `json`."""
    if fmt == "json":
        return json.dumps(result.to_dict(), indent=2)
    if fmt == "patch":
        return result.patch

    headers = ("File", "Declaration", "Changed", "Linter Removed", "URL")
    row = [
        result.path,
        result.target_declaration,
        "yes" if result.changed else "no",
        "yes" if result.removed_linter_suppression else "no",
        result.url,
    ]
    if fmt == "markdown":
        lines = [
            "### `lean-fc-sync annotate`",
            "",
            _format_markdown_table(headers, [row]),
        ]
        if result.patch:
            lines.extend(["", "```diff", result.patch.rstrip("\n"), "```"])
        return "\n".join(lines)

    table = _format_table(headers, [row])
    if result.patch:
        return f"{table}\n\n{result.patch.rstrip()}"
    return table


def render_matrix(result: MatrixResult, fmt: str = "table") -> str:
    """Render a `MatrixResult` as `table`, `markdown`, or `json`."""
    if fmt == "json":
        return json.dumps(result.to_dict(), indent=2)

    headers = (
        "Repo",
        "ID",
        "Status",
        "Diff Status",
        "Registered URL",
        "Summary",
    )
    rows: List[List[str]] = []
    for e in result.entries:
        rows.append(
            [
                e.repo_name,
                e.entry_id or "-",
                e.status,
                e.diff_status,
                e.registered_url or "-",
                e.summary,
            ]
        )

    counts = result.counts
    summary_line = (
        f"Total: {counts['total']} | "
        f"Matched: {counts['matched']} | "
        f"Drifted: {counts['drifted']} | "
        f"Missing: {counts['missing']} | "
        f"Registered: {counts['registered']}"
    )

    if fmt == "markdown":
        parts = [
            "### `lean-fc-sync matrix`",
            "",
            summary_line,
            "",
        ]
        if rows:
            parts.append(_format_markdown_table(headers, rows))
        else:
            parts.append("_No standalone Palomar repositories discovered._")
        return "\n".join(parts)

    if not rows:
        return f"{summary_line}\n\n(No standalone Palomar repositories discovered.)"
    return f"{summary_line}\n\n{_format_table(headers, rows)}"


def format_github_annotations(
    result: Union[DiffResult, MatrixResult],
) -> List[str]:
    """Build GitHub Actions `::error` / `::warning` workflow command lines."""
    lines: List[str] = []
    if isinstance(result, DiffResult):
        for d in result.declarations:
            target_file = result.local_path
            line_num = d.local_line or d.upstream_line
            loc_parts = [f"file={_escape_gh_prop(target_file)}"]
            if line_num:
                loc_parts.append(f"line={line_num}")
            if d.status in ("drift", "missing"):
                loc_parts.append("title=lean-fc-sync drift")
                msg = f"{d.name}: {', '.join(d.reasons) or d.status}"
                lines.append(f"::error {','.join(loc_parts)}::{_escape_gh_data(msg)}")
            elif d.status == "attribute_diff":
                loc_parts.append("title=lean-fc-sync attribute diff")
                msg = f"{d.name}: attribute mismatch"
                lines.append(f"::warning {','.join(loc_parts)}::{_escape_gh_data(msg)}")
            elif d.status == "whitespace_match":
                loc_parts.append("title=lean-fc-sync whitespace match")
                msg = f"{d.name}: whitespace-only difference from upstream"
                lines.append(f"::warning {','.join(loc_parts)}::{_escape_gh_data(msg)}")
        return lines

    # MatrixResult
    for e in result.entries:
        if e.status == "drifted":
            target = e.challenge_path or e.repo_path
            line_num = None
            decls = e.details.get("declarations") if isinstance(e.details, dict) else None
            if isinstance(decls, list) and decls:
                line_num = decls[0].get("local_line") or decls[0].get("upstream_line")
            props = [f"file={_escape_gh_prop(target)}"]
            if line_num:
                props.append(f"line={line_num}")
            props.append("title=lean-fc-sync drift")
            msg = f"{e.repo_name}: {e.summary}"
            lines.append(f"::error {','.join(props)}::{_escape_gh_data(msg)}")
        elif e.status == "missing":
            target = e.challenge_path or e.repo_path
            props = [
                f"file={_escape_gh_prop(target)}",
                "title=lean-fc-sync missing",
            ]
            msg = f"{e.repo_name}: {e.summary}"
            lines.append(f"::error {','.join(props)}::{_escape_gh_data(msg)}")
        elif e.status == "matched" and not e.registered_url:
            target = e.upstream_path or e.repo_path
            props = [
                f"file={_escape_gh_prop(target)}",
                "title=lean-fc-sync unregistered",
            ]
            msg = f"{e.repo_name}: matched upstream without @[formal_proof ...] URL"
            lines.append(f"::warning {','.join(props)}::{_escape_gh_data(msg)}")
    return lines


def write_step_summary(
    markdown_text: str,
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    """Append Markdown output to `$GITHUB_STEP_SUMMARY` if configured."""
    environ = env if env is not None else os.environ
    summary_path = environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return False
    target = Path(summary_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(markdown_text.rstrip("\n") + "\n\n")
    return True
