"""Core synchronization logic: diff, annotate, and portfolio matrix scanning."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .parser import Declaration, ParsedAttribute, ParsedLeanFile, parse_lean

PALOMAR_ENTRY_URL_TEMPLATE = "https://palomar-registry.org/entry.html?id={entry_id}"

_LINTER_LINE_RE = re.compile(
    r"^[ \t]*set_option\s+linter\.style\.formal_proof_palomar\s+false\s+in[ \t]*(?:--[^\n]*)?(?:\r?\n|$)"
)
_LINTER_INLINE_RE = re.compile(
    r"set_option\s+linter\.style\.formal_proof_palomar\s+false\s+in[ \t]+"
)
_FORMAL_PROOF_BLOCK_RE = re.compile(
    r"@\[\s*formal_proof\b[^\]]*\]"
)


def build_palomar_url(entry_id: str) -> str:
    """Return the canonical Palomar Registry URL for an entry ID."""
    cleaned = entry_id.strip()
    if not cleaned:
        raise ValueError("entry_id must be a non-empty string")
    return PALOMAR_ENTRY_URL_TEMPLATE.format(entry_id=cleaned)


def _norm_ws(value: str) -> str:
    return " ".join(value.split())


def _attr_key(attr: ParsedAttribute) -> Tuple[str, str]:
    return (attr.name, _norm_ws(attr.args))


@dataclass(frozen=True)
class DeclarationDiff:
    """Comparison details for a single declaration pair or missing declaration."""

    name: str
    status: str  # exact_match | whitespace_match | attribute_diff | drift | missing
    local_namespace: str
    upstream_namespace: str
    local_line: Optional[int]
    upstream_line: Optional[int]
    reasons: Tuple[str, ...]
    added_attributes: Tuple[str, ...]
    removed_attributes: Tuple[str, ...]
    local_signature: Optional[str]
    upstream_signature: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "local_namespace": self.local_namespace,
            "upstream_namespace": self.upstream_namespace,
            "local_line": self.local_line,
            "upstream_line": self.upstream_line,
            "reasons": list(self.reasons),
            "added_attributes": list(self.added_attributes),
            "removed_attributes": list(self.removed_attributes),
            "local_signature": self.local_signature,
            "upstream_signature": self.upstream_signature,
        }


@dataclass(frozen=True)
class DiffResult:
    """Result of comparing a standalone `Challenge.lean` against an upstream file."""

    status: str  # exact_match | whitespace_match | attribute_diff | drift
    local_path: str
    upstream_path: str
    declarations: Tuple[DeclarationDiff, ...]
    extra_local_declarations: Tuple[str, ...]
    registered_url: Optional[str]

    @property
    def has_drift(self) -> bool:
        return self.status == "drift"

    @property
    def is_clean(self) -> bool:
        return self.status in ("exact_match", "whitespace_match")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "local_path": self.local_path,
            "upstream_path": self.upstream_path,
            "has_drift": self.has_drift,
            "registered_url": self.registered_url,
            "declarations": [d.to_dict() for d in self.declarations],
            "extra_local_declarations": list(self.extra_local_declarations),
        }


def _compare_pair(
    local_decl: Declaration,
    upstream_decl: Declaration,
    ignore_formal_proof: bool = False,
) -> DeclarationDiff:
    reasons: List[str] = []
    if local_decl.namespace != upstream_decl.namespace:
        reasons.append("namespace_drift")
    if local_decl.kind != upstream_decl.kind:
        reasons.append("kind_drift")
    if local_decl.name != upstream_decl.name:
        reasons.append("name_drift")
    if local_decl.normalized_signature != upstream_decl.normalized_signature:
        reasons.append("signature_drift")

    local_attrs = [
        a
        for a in local_decl.attributes
        if not (ignore_formal_proof and a.name == "formal_proof")
    ]
    upstream_attrs = [
        a
        for a in upstream_decl.attributes
        if not (ignore_formal_proof and a.name == "formal_proof")
    ]
    local_attr_map = {_attr_key(a): a.raw for a in local_attrs}
    upstream_attr_map = {_attr_key(a): a.raw for a in upstream_attrs}

    added_attrs = tuple(
        raw for key, raw in local_attr_map.items() if key not in upstream_attr_map
    )
    removed_attrs = tuple(
        raw for key, raw in upstream_attr_map.items() if key not in local_attr_map
    )

    if reasons:
        pair_status = "drift"
    elif added_attrs or removed_attrs:
        pair_status = "attribute_diff"
        reasons.append("attribute_diff")
    elif local_decl.signature != upstream_decl.signature:
        pair_status = "whitespace_match"
        reasons.append("whitespace_only")
    else:
        pair_status = "exact_match"

    return DeclarationDiff(
        name=upstream_decl.full_name or upstream_decl.name,
        status=pair_status,
        local_namespace=local_decl.namespace,
        upstream_namespace=upstream_decl.namespace,
        local_line=local_decl.decl_line,
        upstream_line=upstream_decl.decl_line,
        reasons=tuple(reasons),
        added_attributes=added_attrs,
        removed_attributes=removed_attrs,
        local_signature=local_decl.signature,
        upstream_signature=upstream_decl.signature,
    )


def _filter_decls(
    parsed: ParsedLeanFile,
    theorem_name: Optional[str],
) -> List[Declaration]:
    if not theorem_name:
        return list(parsed.declarations)
    matches = [
        d
        for d in parsed.declarations
        if d.name == theorem_name or d.full_name == theorem_name
    ]
    return matches


def diff_parsed(
    local_parsed: ParsedLeanFile,
    upstream_parsed: ParsedLeanFile,
    local_label: str = "Challenge.lean",
    upstream_label: str = "upstream.lean",
    theorem_name: Optional[str] = None,
    ignore_formal_proof: bool = False,
) -> DiffResult:
    """Compare parsed local and upstream Lean 4 files."""
    local_decls = _filter_decls(local_parsed, theorem_name)
    upstream_decls = _filter_decls(upstream_parsed, theorem_name)

    registered_url: Optional[str] = None
    for u_decl in upstream_parsed.declarations:
        if u_decl.formal_proof_url:
            registered_url = u_decl.formal_proof_url
            break

    used_local: set[int] = set()
    used_upstream: set[int] = set()
    pairs: List[Tuple[int, int]] = []

    # Pass 1: Exact `(namespace, name)` match.
    for ui, u_decl in enumerate(upstream_decls):
        for li, l_decl in enumerate(local_decls):
            if li in used_local:
                continue
            if (l_decl.namespace, l_decl.name) == (u_decl.namespace, u_decl.name):
                pairs.append((li, ui))
                used_local.add(li)
                used_upstream.add(ui)
                break

    # Pass 2: Same short `name` across differing namespaces (captures namespace drift).
    for ui, u_decl in enumerate(upstream_decls):
        if ui in used_upstream:
            continue
        for li, l_decl in enumerate(local_decls):
            if li in used_local:
                continue
            if l_decl.name == u_decl.name:
                pairs.append((li, ui))
                used_local.add(li)
                used_upstream.add(ui)
                break

    # Pass 3: Single unmatched theorem/lemma in each file -> renamed/drifted conjecture.
    rem_upstream_thms = [
        ui
        for ui, d in enumerate(upstream_decls)
        if ui not in used_upstream and d.kind in ("theorem", "lemma")
    ]
    rem_local_thms = [
        li
        for li, d in enumerate(local_decls)
        if li not in used_local and d.kind in ("theorem", "lemma")
    ]
    if len(rem_upstream_thms) == 1 and len(rem_local_thms) == 1:
        li, ui = rem_local_thms[0], rem_upstream_thms[0]
        pairs.append((li, ui))
        used_local.add(li)
        used_upstream.add(ui)

    decl_diffs: List[DeclarationDiff] = []
    for li, ui in sorted(pairs, key=lambda pair: pair[1]):
        decl_diffs.append(
            _compare_pair(
                local_decls[li],
                upstream_decls[ui],
                ignore_formal_proof=ignore_formal_proof,
            )
        )

    for ui, u_decl in enumerate(upstream_decls):
        if ui not in used_upstream:
            decl_diffs.append(
                DeclarationDiff(
                    name=u_decl.full_name or u_decl.name,
                    status="missing",
                    local_namespace="",
                    upstream_namespace=u_decl.namespace,
                    local_line=None,
                    upstream_line=u_decl.decl_line,
                    reasons=("missing_in_local",),
                    added_attributes=(),
                    removed_attributes=tuple(a.raw for a in u_decl.attributes),
                    local_signature=None,
                    upstream_signature=u_decl.signature,
                )
            )

    extra_local = tuple(
        l_decl.full_name or l_decl.name
        for li, l_decl in enumerate(local_decls)
        if li not in used_local
    )

    if theorem_name and not upstream_decls:
        overall = "drift"
    elif not upstream_decls and not local_decls:
        overall = "exact_match"
    elif upstream_decls and any(d.status in ("drift", "missing") for d in decl_diffs):
        overall = "drift"
    elif not upstream_decls and local_decls:
        overall = "drift"
    elif any(d.status == "attribute_diff" for d in decl_diffs):
        overall = "attribute_diff"
    elif any(d.status == "whitespace_match" for d in decl_diffs):
        overall = "whitespace_match"
    else:
        overall = "exact_match"

    return DiffResult(
        status=overall,
        local_path=local_label,
        upstream_path=upstream_label,
        declarations=tuple(decl_diffs),
        extra_local_declarations=extra_local,
        registered_url=registered_url,
    )


def diff_texts(
    local_text: str,
    upstream_text: str,
    local_label: str = "Challenge.lean",
    upstream_label: str = "upstream.lean",
    theorem_name: Optional[str] = None,
    ignore_formal_proof: bool = False,
) -> DiffResult:
    """Compare local and upstream Lean 4 source texts."""
    local_parsed = parse_lean(local_text, path=local_label)
    upstream_parsed = parse_lean(upstream_text, path=upstream_label)
    return diff_parsed(
        local_parsed,
        upstream_parsed,
        local_label=local_label,
        upstream_label=upstream_label,
        theorem_name=theorem_name,
        ignore_formal_proof=ignore_formal_proof,
    )


def diff_files(
    local_path: Path,
    upstream_path: Path,
    theorem_name: Optional[str] = None,
    ignore_formal_proof: bool = False,
) -> DiffResult:
    """Compare a local `Challenge.lean` file against an upstream `.lean` file."""
    local_text = local_path.read_text(encoding="utf-8")
    upstream_text = upstream_path.read_text(encoding="utf-8")
    return diff_texts(
        local_text,
        upstream_text,
        local_label=str(local_path),
        upstream_label=str(upstream_path),
        theorem_name=theorem_name,
        ignore_formal_proof=ignore_formal_proof,
    )


@dataclass(frozen=True)
class AnnotateResult:
    """Result of annotating an upstream Lean 4 file with `@[formal_proof ...]`."""

    path: str
    url: str
    target_declaration: str
    changed: bool
    removed_linter_suppression: bool
    patch: str
    updated_text: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "url": self.url,
            "target_declaration": self.target_declaration,
            "changed": self.changed,
            "removed_linter_suppression": self.removed_linter_suppression,
            "patch": self.patch,
        }


def _select_target_declaration(
    parsed: ParsedLeanFile,
    theorem_name: Optional[str],
) -> Declaration:
    if not parsed.declarations:
        raise ValueError("No declarations found in upstream Lean file")

    if theorem_name:
        for decl in parsed.declarations:
            if decl.name == theorem_name or decl.full_name == theorem_name:
                return decl
        raise ValueError(f"Declaration '{theorem_name}' not found in upstream Lean file")

    # Prefer declarations marked `@[category research ...]`.
    research_decls = [
        d
        for d in parsed.declarations
        if d.category and d.category.startswith("research")
    ]
    if research_decls:
        for decl in research_decls:
            if decl.kind in ("theorem", "lemma"):
                return decl
        return research_decls[0]

    # Next prefer any declaration with `@[category ...]`.
    categorized = [d for d in parsed.declarations if d.category]
    if categorized:
        for decl in categorized:
            if decl.kind in ("theorem", "lemma"):
                return decl
        return categorized[0]

    # Fallback to first theorem/lemma, else first declaration.
    for decl in parsed.declarations:
        if decl.kind in ("theorem", "lemma"):
            return decl
    return parsed.declarations[0]


def _remove_linter_suppression(text: str, decl: Declaration) -> Tuple[str, bool]:
    """Remove `set_option linter.style.formal_proof_palomar false in` near `decl`."""
    if not decl.has_linter_suppression or decl.linter_suppression_span is None:
        return text, False

    span_start, span_end = decl.linter_suppression_span
    line_start = text.rfind("\n", 0, span_start) + 1
    line_end = text.find("\n", span_end)
    if line_end == -1:
        line_end = len(text)
    else:
        line_end += 1

    line_slice = text[line_start:line_end]
    m_line = _LINTER_LINE_RE.match(line_slice)
    if m_line:
        updated = text[:line_start] + text[line_end:]
        return updated, True

    # Inline suppression before `@[...]` or declaration keyword on the same line.
    prefix_slice = text[span_start:line_end]
    m_inline = _LINTER_INLINE_RE.match(prefix_slice)
    if m_inline:
        updated = text[:span_start] + text[span_start + m_inline.end() :]
        return updated, True

    updated = text[:span_start] + text[span_end:]
    return updated, True


def annotate_text(
    upstream_text: str,
    entry_id: Optional[str] = None,
    url: Optional[str] = None,
    theorem_name: Optional[str] = None,
    display_path: str = "upstream.lean",
) -> AnnotateResult:
    """Generate a unified diff patch adding `@[formal_proof ...]` without touching proof bodies."""
    if url:
        target_url = url.strip()
    elif entry_id:
        target_url = build_palomar_url(entry_id)
    else:
        raise ValueError("Either entry_id or url must be provided")

    attr_line = f'@[formal_proof using lean4 at "{target_url}"]'

    parsed = parse_lean(upstream_text, path=display_path)
    target = _select_target_declaration(parsed, theorem_name)
    target_key = target.full_name or target.name

    # Step 1: Remove `set_option linter.style.formal_proof_palomar false in` if present.
    working_text, removed_suppression = _remove_linter_suppression(upstream_text, target)

    # Step 2: Re-parse cleanly so offsets reflect suppression removal, then insert/update attr.
    reparsed = parse_lean(working_text, path=display_path)
    target2 = _select_target_declaration(reparsed, target.full_name or target.name)

    if target2.formal_proof_url == target_url:
        final_text = working_text
    elif any(a.name == "formal_proof" for a in target2.attributes):
        # Replace the existing `@[formal_proof ...]` block in the declaration's preamble.
        search_start = max(0, target2.attr_insert_offset - 2000)
        preamble = working_text[search_start : target2.decl_start_offset]
        matches = list(_FORMAL_PROOF_BLOCK_RE.finditer(preamble))
        if matches:
            last_m = matches[-1]
            abs_start = search_start + last_m.start()
            abs_end = search_start + last_m.end()
            final_text = (
                working_text[:abs_start] + attr_line + working_text[abs_end:]
            )
        else:
            # Compound `@[..., formal_proof ...]` edge case: add standalone attribute line.
            decl_line_tail = working_text[target2.attr_insert_offset :]
            indent_len = len(decl_line_tail) - len(decl_line_tail.lstrip(" \t"))
            indent = decl_line_tail[:indent_len]
            final_text = (
                working_text[: target2.attr_insert_offset]
                + f"{indent}{attr_line}\n"
                + working_text[target2.attr_insert_offset :]
            )
    else:
        decl_line_tail = working_text[target2.attr_insert_offset :]
        indent_len = len(decl_line_tail) - len(decl_line_tail.lstrip(" \t"))
        indent = decl_line_tail[:indent_len]
        final_text = (
            working_text[: target2.attr_insert_offset]
            + f"{indent}{attr_line}\n"
            + working_text[target2.attr_insert_offset :]
        )

    changed = final_text != upstream_text
    patch = ""
    if changed:
        orig_lines = upstream_text.splitlines(keepends=True)
        new_lines = final_text.splitlines(keepends=True)
        patch = "".join(
            difflib.unified_diff(
                orig_lines,
                new_lines,
                fromfile=f"a/{display_path}",
                tofile=f"b/{display_path}",
            )
        )

    return AnnotateResult(
        path=display_path,
        url=target_url,
        target_declaration=target_key,
        changed=changed,
        removed_linter_suppression=removed_suppression,
        patch=patch,
        updated_text=final_text,
    )


def annotate_file(
    upstream_path: Path,
    entry_id: Optional[str] = None,
    url: Optional[str] = None,
    theorem_name: Optional[str] = None,
    display_path: Optional[str] = None,
) -> AnnotateResult:
    """Generate a unified diff patch for an upstream `.lean` file on disk."""
    text = upstream_path.read_text(encoding="utf-8")
    label = display_path or str(upstream_path)
    return annotate_text(
        text,
        entry_id=entry_id,
        url=url,
        theorem_name=theorem_name,
        display_path=label,
    )


# ---------------------------------------------------------------------------
# Pure-Python stdlib YAML-subset parser for `formalization.yaml`
# ---------------------------------------------------------------------------

def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            if not (i > 0 and line[i - 1] == "\\"):
                in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if i == 0 or line[i - 1].isspace():
                return line[:i]
        i += 1
    return line


def _parse_yaml_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val or val in ("null", "Null", "NULL", "~"):
        return None
    if val in ("true", "True", "TRUE"):
        return True
    if val in ("false", "False", "FALSE"):
        return False
    if (val.startswith('"') and val.endswith('"') and len(val) >= 2):
        inner = val[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    if (val.startswith("'") and val.endswith("'") and len(val) >= 2):
        return val[1:-1].replace("''", "'")
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_scalar(part) for part in inner.split(",")]
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val


def parse_simple_yaml(text: str) -> Dict[str, Any]:
    """Parse a clean subset of YAML (`formalization.yaml` mappings, lists, scalars)."""
    lines: List[Tuple[int, str]] = []
    for raw_line in text.splitlines():
        cleaned = _strip_yaml_comment(raw_line).rstrip()
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.strip()))

    if not lines:
        return {}

    def parse_block(idx: int, base_indent: int) -> Tuple[Any, int]:
        if lines[idx][1].startswith("- "):
            items: List[Any] = []
            while idx < len(lines):
                indent, content = lines[idx]
                if indent < base_indent or not content.startswith("- "):
                    break
                if indent > base_indent:
                    break
                item_body = content[2:].strip()
                if ":" in item_body and not item_body.startswith(('"', "'")):
                    k, _, v = item_body.partition(":")
                    item_dict: Dict[str, Any] = {k.strip(): _parse_yaml_scalar(v)}
                    idx += 1
                    if idx < len(lines) and lines[idx][0] > indent:
                        nested, idx = parse_block(idx, lines[idx][0])
                        if isinstance(nested, dict):
                            item_dict.update(nested)
                    items.append(item_dict)
                else:
                    items.append(_parse_yaml_scalar(item_body))
                    idx += 1
            return items, idx

        mapping: Dict[str, Any] = {}
        while idx < len(lines):
            indent, content = lines[idx]
            if indent < base_indent:
                break
            if indent > base_indent:
                idx += 1
                continue
            if content.startswith("- "):
                break
            key, sep, rest = content.partition(":")
            if not sep:
                idx += 1
                continue
            key_clean = str(_parse_yaml_scalar(key.strip()))
            rest_clean = rest.strip()
            idx += 1
            if rest_clean:
                mapping[key_clean] = _parse_yaml_scalar(rest_clean)
            elif idx < len(lines) and lines[idx][0] > indent:
                nested, idx = parse_block(idx, lines[idx][0])
                mapping[key_clean] = nested
            else:
                mapping[key_clean] = None
        return mapping, idx

    result, _ = parse_block(0, lines[0][0])
    return result if isinstance(result, dict) else {}


@dataclass(frozen=True)
class MatrixEntry:
    """Portfolio synchronization status for a single standalone Palomar repository."""

    repo_name: str
    repo_path: str
    entry_id: Optional[str]
    challenge_path: Optional[str]
    upstream_path: Optional[str]
    status: str  # matched | drifted | missing
    diff_status: str  # exact_match | whitespace_match | attribute_diff | drift | missing_upstream | missing_local
    registered_url: Optional[str]
    expected_url: Optional[str]
    summary: str
    details: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "repo_name": self.repo_name,
            "repo_path": self.repo_path,
            "entry_id": self.entry_id,
            "challenge_path": self.challenge_path,
            "upstream_path": self.upstream_path,
            "status": self.status,
            "diff_status": self.diff_status,
            "registered_url": self.registered_url,
            "expected_url": self.expected_url,
            "summary": self.summary,
            "details": self.details,
        }


@dataclass(frozen=True)
class MatrixResult:
    """Portfolio matrix across a directory of standalone Palomar repos."""

    repos_dir: str
    fc_dir: str
    entries: Tuple[MatrixEntry, ...]

    @property
    def counts(self) -> Dict[str, int]:
        return {
            "total": len(self.entries),
            "matched": sum(1 for e in self.entries if e.status == "matched"),
            "drifted": sum(1 for e in self.entries if e.status == "drifted"),
            "missing": sum(1 for e in self.entries if e.status == "missing"),
            "registered": sum(1 for e in self.entries if e.registered_url),
        }

    @property
    def has_issues(self) -> bool:
        return any(e.status in ("drifted", "missing") for e in self.entries)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "repos_dir": self.repos_dir,
            "fc_dir": self.fc_dir,
            "counts": self.counts,
            "entries": [e.to_dict() for e in self.entries],
        }


def _discover_repos(repos_dir: Path) -> List[Path]:
    """Discover standalone Palomar repositories under `repos_dir`."""
    repos: List[Path] = []
    if not repos_dir.is_dir():
        return repos

    ignore = {".git", ".lake", "build", "__pycache__", ".venv", "node_modules"}

    for child in sorted(repos_dir.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name.startswith(".") or child.name in ignore:
            continue
        has_marker = any(
            (child / fname).exists()
            for fname in ("formalization.yaml", "formalization.yml", "Challenge.lean")
        ) or (child / "src" / "Challenge.lean").exists()
        if has_marker:
            repos.append(child)
            continue

        # Check one level deeper for grouped repo layouts.
        for sub in sorted(child.iterdir(), key=lambda p: p.name):
            if not sub.is_dir() or sub.name.startswith(".") or sub.name in ignore:
                continue
            sub_marker = any(
                (sub / fname).exists()
                for fname in ("formalization.yaml", "formalization.yml", "Challenge.lean")
            ) or (sub / "src" / "Challenge.lean").exists()
            if sub_marker:
                repos.append(sub)
    return repos


def _extract_meta_field(meta: Dict[str, Any], keys: Sequence[str]) -> Optional[str]:
    for key in keys:
        if "." in key:
            head, _, tail = key.partition(".")
            nested = meta.get(head)
            if isinstance(nested, dict) and nested.get(tail) is not None:
                return str(nested[tail]).strip()
        elif meta.get(key) is not None and not isinstance(meta.get(key), (dict, list)):
            return str(meta[key]).strip()
    return None


def _resolve_upstream_path(
    fc_dir: Path,
    upstream_rel: Optional[str],
    repo_name: str,
    entry_id: Optional[str],
) -> Optional[Path]:
    if upstream_rel:
        candidates = [
            fc_dir / upstream_rel,
            fc_dir / "FormalConjectures" / upstream_rel,
        ]
        if upstream_rel.startswith("FormalConjectures/"):
            candidates.append(fc_dir / upstream_rel[len("FormalConjectures/") :])
        for cand in candidates:
            if cand.is_file():
                return cand
        return None

    # Heuristic lookup by entry_id or repo_name when YAML omits upstream path.
    stems = [s for s in (entry_id, repo_name) if s]
    if not stems or not fc_dir.is_dir():
        return None
    matches: List[Path] = []
    for lean_file in sorted(fc_dir.rglob("*.lean")):
        if any(part in (".git", ".lake", "build") for part in lean_file.parts):
            continue
        if lean_file.stem in stems:
            matches.append(lean_file)
    return matches[0] if len(matches) == 1 else None


def scan_matrix(repos_dir: Path, fc_dir: Path) -> MatrixResult:
    """Scan standalone Palomar repos alongside a `formal-conjectures` checkout."""
    repos = _discover_repos(repos_dir)
    entries: List[MatrixEntry] = []

    for repo in repos:
        yaml_path = repo / "formalization.yaml"
        if not yaml_path.is_file():
            yaml_path = repo / "formalization.yml"

        meta: Dict[str, Any] = {}
        if yaml_path.is_file():
            meta = parse_simple_yaml(yaml_path.read_text(encoding="utf-8"))

        entry_id = _extract_meta_field(
            meta, ("id", "entry_id", "palomar_id", "palomar.id")
        )
        expected_url = _extract_meta_field(
            meta,
            ("url", "registry_url", "formal_proof_url", "palomar.url"),
        )
        if not expected_url and entry_id:
            expected_url = build_palomar_url(entry_id)

        challenge_rel = _extract_meta_field(
            meta, ("challenge_file", "lean_file", "file")
        )
        if challenge_rel:
            challenge_path = repo / challenge_rel
        elif (repo / "Challenge.lean").is_file():
            challenge_path = repo / "Challenge.lean"
        elif (repo / "src" / "Challenge.lean").is_file():
            challenge_path = repo / "src" / "Challenge.lean"
        else:
            challenge_path = repo / "Challenge.lean"

        upstream_rel = _extract_meta_field(
            meta,
            (
                "upstream_file",
                "upstream_path",
                "formal_conjectures_file",
                "formal_conjectures_path",
                "source_file",
                "target_file",
                "upstream",
                "upstream.file",
                "upstream.path",
                "formal_conjectures.file",
            ),
        )
        theorem_name = _extract_meta_field(
            meta, ("theorem", "declaration", "upstream_theorem", "upstream.theorem")
        )

        upstream_path = _resolve_upstream_path(
            fc_dir, upstream_rel, repo.name, entry_id
        )

        if not challenge_path.is_file():
            registered_url = None
            if upstream_path and upstream_path.is_file():
                u_parsed = parse_lean(
                    upstream_path.read_text(encoding="utf-8"),
                    path=str(upstream_path),
                )
                for d in u_parsed.declarations:
                    if d.formal_proof_url:
                        registered_url = d.formal_proof_url
                        break
            entries.append(
                MatrixEntry(
                    repo_name=repo.name,
                    repo_path=str(repo),
                    entry_id=entry_id,
                    challenge_path=None,
                    upstream_path=str(upstream_path) if upstream_path else None,
                    status="missing",
                    diff_status="missing_local",
                    registered_url=registered_url,
                    expected_url=expected_url,
                    summary="missing Challenge.lean",
                    details={"upstream_rel": upstream_rel},
                )
            )
            continue

        if not upstream_path or not upstream_path.is_file():
            entries.append(
                MatrixEntry(
                    repo_name=repo.name,
                    repo_path=str(repo),
                    entry_id=entry_id,
                    challenge_path=str(challenge_path),
                    upstream_path=None,
                    status="missing",
                    diff_status="missing_upstream",
                    registered_url=None,
                    expected_url=expected_url,
                    summary="missing upstream file",
                    details={"upstream_rel": upstream_rel},
                )
            )
            continue

        diff_res = diff_files(
            challenge_path,
            upstream_path,
            theorem_name=theorem_name,
            ignore_formal_proof=True,
        )

        if diff_res.status in ("exact_match", "whitespace_match"):
            port_status = "matched"
            summary = "exact match" if diff_res.status == "exact_match" else "whitespace match"
        else:
            port_status = "drifted"
            reasons = sorted(
                {r for d in diff_res.declarations for r in d.reasons}
            )
            summary = ", ".join(reasons) if reasons else diff_res.status

        entries.append(
            MatrixEntry(
                repo_name=repo.name,
                repo_path=str(repo),
                entry_id=entry_id,
                challenge_path=str(challenge_path),
                upstream_path=str(upstream_path),
                status=port_status,
                diff_status=diff_res.status,
                registered_url=diff_res.registered_url,
                expected_url=expected_url,
                summary=summary,
                details=diff_res.to_dict(),
            )
        )

    return MatrixResult(
        repos_dir=str(repos_dir),
        fc_dir=str(fc_dir),
        entries=tuple(entries),
    )
