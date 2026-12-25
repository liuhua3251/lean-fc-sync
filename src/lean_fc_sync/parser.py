"""Comment- and string-safe Lean 4 declaration and metadata parser."""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

DECL_KEYWORDS = ("theorem", "lemma", "def", "abbrev", "structure")
MODIFIER_KEYWORDS = ("private", "protected", "noncomputable", "unsafe", "partial")

_LINTER_SUPPRESSION_RE = re.compile(
    r"set_option\s+linter\.style\.formal_proof_palomar\s+false\s+in\b"
)
_FORMAL_PROOF_RE = re.compile(
    r'^formal_proof(?:\s+using\s+(?P<system>[A-Za-z0-9_.-]+))?\s+at\s+(?P<quote>r#+"|")(?P<url>.*?)(?P=quote)\s*$'
)
_FORMAL_PROOF_RAW_RE = re.compile(
    r'^formal_proof(?:\s+using\s+(?P<system>[A-Za-z0-9_.-]+))?\s+at\s+r(?P<hashes>#+)"(?P<url>.*?)"(?P=hashes)\s*$'
)
_FORMAL_PROOF_STD_RE = re.compile(
    r'^formal_proof(?:\s+using\s+(?P<system>[A-Za-z0-9_.-]+))?\s+at\s+"(?P<url>(?:\\.|[^"\\])*)"\s*$'
)


@dataclass(frozen=True)
class ParsedAttribute:
    """Single parsed attribute item from a Lean `@[...]` block."""

    raw: str
    name: str
    args: str
    values: Dict[str, Any]
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Declaration:
    """Extracted Lean 4 declaration with metadata and normalized signature."""

    kind: str
    name: str
    namespace: str
    full_name: str
    modifiers: Tuple[str, ...]
    attributes: Tuple[ParsedAttribute, ...]
    raw_attribute_blocks: Tuple[str, ...]
    docstring: Optional[str]
    signature: str
    normalized_signature: str
    has_linter_suppression: bool
    linter_suppression_span: Optional[Tuple[int, int]]
    decl_start_offset: int
    attr_insert_offset: int
    start_line: int
    decl_line: int
    end_line: int
    formal_proof_url: Optional[str]
    category: Optional[str]
    ams: Tuple[str, ...]


@dataclass(frozen=True)
class ParsedLeanFile:
    """Structured parse output for a Lean 4 source file."""

    path: Optional[str]
    namespaces: Tuple[str, ...]
    declarations: Tuple[Declaration, ...]
    raw_text: str


@dataclass(frozen=True)
class _DocComment:
    start: int
    end: int
    content: str


@dataclass(frozen=True)
class _ScanResult:
    no_comments: str
    masked: str
    doc_comments: Tuple[_DocComment, ...]


def _is_ident_char(ch: str) -> bool:
    return ch.isalnum() or ch in ("_", "'")


def _clean_docstring(raw_doc: str) -> str:
    """Strip `/--` and `-/` delimiters and normalize leading whitespace."""
    inner = raw_doc[3:-2]
    lines = inner.splitlines()
    if not lines:
        return ""
    # Trim leading/trailing blank lines while preserving relative content.
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(line.rstrip() for line in lines).strip()


def _scan_lean(text: str) -> _ScanResult:
    """Single-pass lexical scanner handling Lean 4 comments, strings, and raw strings.

    Produces two index-aligned strings of identical length to `text`:
    - `no_comments`: `--` and nested `/- ... -/` replaced with spaces (preserving `\\n`).
    - `masked`: comments AND string/char literal interiors replaced with spaces.
    """
    n = len(text)
    no_comments = list(text)
    masked = list(text)
    doc_comments: List[_DocComment] = []

    i = 0
    while i < n:
        ch = text[i]

        # 1. Line comment: `-- ...`
        if ch == "-" and i + 1 < n and text[i + 1] == "-":
            while i < n and text[i] != "\n":
                no_comments[i] = " "
                masked[i] = " "
                i += 1
            continue

        # 2. Block comment (nested): `/- ... -/`, including `/-- ... -/` and `/-! ... -/`
        if ch == "/" and i + 1 < n and text[i + 1] == "-":
            start = i
            is_doc = (
                i + 2 < n
                and text[i + 2] == "-"
                and not (i + 3 < n and text[i + 3] == "/")
            )
            depth = 1
            no_comments[i] = " "
            no_comments[i + 1] = " "
            masked[i] = " "
            masked[i + 1] = " "
            i += 2
            while i < n and depth > 0:
                if text[i] == "/" and i + 1 < n and text[i + 1] == "-":
                    depth += 1
                    no_comments[i] = " "
                    no_comments[i + 1] = " "
                    masked[i] = " "
                    masked[i + 1] = " "
                    i += 2
                elif text[i] == "-" and i + 1 < n and text[i + 1] == "/":
                    depth -= 1
                    no_comments[i] = " "
                    no_comments[i + 1] = " "
                    masked[i] = " "
                    masked[i + 1] = " "
                    i += 2
                else:
                    if text[i] != "\n":
                        no_comments[i] = " "
                        masked[i] = " "
                    i += 1
            if is_doc:
                doc_comments.append(
                    _DocComment(
                        start=start,
                        end=i,
                        content=_clean_docstring(text[start:i]),
                    )
                )
            continue

        # 3. Raw string literal: `r#"..."#` (supports 1+ `#` characters)
        if ch == "r" and (i == 0 or not _is_ident_char(text[i - 1])):
            j = i + 1
            while j < n and text[j] == "#":
                j += 1
            hashes = j - (i + 1)
            if hashes >= 1 and j < n and text[j] == '"':
                close_seq = '"' + ("#" * hashes)
                k = j + 1
                while k < n:
                    if text.startswith(close_seq, k):
                        k += len(close_seq)
                        break
                    if text[k] != "\n":
                        masked[k] = " "
                    k += 1
                # Mask the `r#"` prefix and `"#` suffix in `masked` as well so scanners
                # never mistake raw string delimiters for identifiers.
                for idx in range(i, min(j + 1, n)):
                    if text[idx] != "\n":
                        masked[idx] = " "
                for idx in range(max(j + 1, k - len(close_seq)), k):
                    if text[idx] != "\n":
                        masked[idx] = " "
                i = k
                continue

        # 4. Standard string literal: `"..."`
        if ch == '"':
            masked[i] = " "
            i += 1
            while i < n:
                c = text[i]
                if c == "\\":
                    if text[i] != "\n":
                        masked[i] = " "
                    i += 1
                    if i < n:
                        if text[i] != "\n":
                            masked[i] = " "
                        i += 1
                    continue
                if text[i] != "\n":
                    masked[i] = " "
                if c == '"':
                    i += 1
                    break
                i += 1
            continue

        # 5. Character literal: `'x'` or `'\n'` (only when `'` is not an identifier prime)
        if ch == "'" and (i == 0 or not _is_ident_char(text[i - 1])):
            if i + 2 < n and text[i + 1] == "\\" and i + 3 < n and text[i + 3] == "'":
                for idx in range(i, i + 4):
                    if text[idx] != "\n":
                        masked[idx] = " "
                i += 4
                continue
            if (
                i + 2 < n
                and text[i + 1] not in ("'", "\\", "\n")
                and text[i + 2] == "'"
            ):
                for idx in range(i, i + 3):
                    if text[idx] != "\n":
                        masked[idx] = " "
                i += 3
                continue

        i += 1

    return _ScanResult(
        no_comments="".join(no_comments),
        masked="".join(masked),
        doc_comments=tuple(doc_comments),
    )


def strip_comments(text: str) -> str:
    """Strip `--` and nested `/- ... -/` comments while preserving strings and newlines."""
    return _scan_lean(text).no_comments


def mask_comments_and_strings(text: str) -> str:
    """Replace comments and string/char literals with spaces, preserving offsets/newlines."""
    return _scan_lean(text).masked


def _build_line_starts(text: str) -> List[int]:
    starts = [0]
    for idx, ch in enumerate(text):
        if ch == "\n":
            starts.append(idx + 1)
    return starts


def _offset_to_line(line_starts: List[int], offset: int) -> int:
    return bisect.bisect_right(line_starts, offset)


def _split_top_level_commas(raw_body: str) -> List[str]:
    """Split `@[...]` contents on top-level commas, respecting quotes and brackets."""
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    in_str = False
    raw_hashes = 0
    i = 0
    n = len(raw_body)

    while i < n:
        ch = raw_body[i]
        if raw_hashes > 0:
            buf.append(ch)
            close_seq = '"' + ("#" * raw_hashes)
            if ch == '"' and raw_body.startswith(close_seq, i):
                buf.extend(raw_body[i + 1 : i + len(close_seq)])
                i += len(close_seq)
                raw_hashes = 0
                continue
            i += 1
            continue

        if in_str:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(raw_body[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue

        if ch == "r" and (i == 0 or not _is_ident_char(raw_body[i - 1])):
            j = i + 1
            while j < n and raw_body[j] == "#":
                j += 1
            if j > i + 1 and j < n and raw_body[j] == '"':
                raw_hashes = j - (i + 1)
                buf.append(raw_body[i : j + 1])
                i = j + 1
                continue

        if ch == '"':
            in_str = True
            buf.append(ch)
            i += 1
            continue

        if ch in "([{":
            depth += 1
        elif ch in ")]}" and depth > 0:
            depth -= 1
        elif ch == "," and depth == 0:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf.clear()
            i += 1
            continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_attribute_item(item: str, start_line: int, end_line: int) -> ParsedAttribute:
    tokens = item.strip().split(None, 1)
    name = tokens[0] if tokens else ""
    args = tokens[1].strip() if len(tokens) > 1 else ""
    values: Dict[str, Any] = {}

    if name == "category":
        values["category"] = " ".join(args.split())
    elif name == "AMS":
        values["codes"] = args.split()
    elif name == "formal_proof":
        m_raw = _FORMAL_PROOF_RAW_RE.match(item.strip())
        m_std = _FORMAL_PROOF_STD_RE.match(item.strip())
        if m_raw:
            values["system"] = m_raw.group("system") or ""
            values["url"] = m_raw.group("url")
        elif m_std:
            values["system"] = m_std.group("system") or ""
            values["url"] = bytes(m_std.group("url"), "utf-8").decode("unicode_escape") if "\\" in m_std.group("url") else m_std.group("url")

    return ParsedAttribute(
        raw=item.strip(),
        name=name,
        args=args,
        values=values,
        start_line=start_line,
        end_line=end_line,
    )


def normalize_signature(signature: str) -> str:
    """Normalize whitespace and punctuation spacing in a comment-free Lean signature.

    String literals and raw string literals are preserved verbatim.
    """
    sig = strip_comments(signature).strip()
    if not sig:
        return ""

    # Tokenize into string literals vs code segments so strings stay untouched.
    segments: List[Tuple[bool, str]] = []
    n = len(sig)
    i = 0
    last = 0
    while i < n:
        ch = sig[i]
        if ch == "r" and (i == 0 or not _is_ident_char(sig[i - 1])):
            j = i + 1
            while j < n and sig[j] == "#":
                j += 1
            hashes = j - (i + 1)
            if hashes >= 1 and j < n and sig[j] == '"':
                if i > last:
                    segments.append((False, sig[last:i]))
                close_seq = '"' + ("#" * hashes)
                end = sig.find(close_seq, j + 1)
                end = (end + len(close_seq)) if end != -1 else n
                segments.append((True, sig[i:end]))
                i = end
                last = end
                continue
        if ch == '"':
            if i > last:
                segments.append((False, sig[last:i]))
            k = i + 1
            while k < n:
                if sig[k] == "\\":
                    k += 2
                    continue
                if sig[k] == '"':
                    k += 1
                    break
                k += 1
            segments.append((True, sig[i:k]))
            i = k
            last = k
            continue
        i += 1
    if last < n:
        segments.append((False, sig[last:]))

    normalized_parts: List[str] = []
    for is_str, seg in segments:
        if is_str:
            normalized_parts.append(seg)
            continue
        s = re.sub(r"\s+", " ", seg)
        # Remove whitespace immediately inside brackets/parens/braces.
        s = re.sub(r"([(\[{⟨])\s+", r"\1", s)
        s = re.sub(r"\s+([)\]}⟩,])", r"\1", s)
        # Normalize space around standalone `:` (avoiding `:=`, `::`, `:.`).
        s = re.sub(r"\s*(?<![:=])\s*:(?![:=.])\s*", " : ", s)
        # Collapse any repeated spaces introduced above.
        s = re.sub(r"\s+", " ", s)
        normalized_parts.append(s)

    joined = "".join(normalized_parts).strip()
    joined = re.sub(r"\s+([)\]}⟩,])", r"\1", joined)
    joined = re.sub(r"([(\[{⟨])\s+", r"\1", joined)
    return joined.strip()


def _find_matching_bracket(masked: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    depth = 1
    i = open_idx + 1
    n = len(masked)
    while i < n:
        ch = masked[i]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n - 1


def _find_signature_end(masked: str, start_idx: int) -> int:
    """Find the end offset of a declaration signature before `:=` or `where` at depth 0."""
    n = len(masked)
    i = start_idx
    depth = 0
    while i < n:
        ch = masked[i]
        if ch in "([{⟨":
            depth += 1
            i += 1
            continue
        if ch in ")]}⟩":
            if depth > 0:
                depth -= 1
            i += 1
            continue
        if depth == 0:
            if ch == ":" and i + 1 < n and masked[i + 1] == "=":
                return i
            if (
                masked.startswith("where", i)
                and (i == 0 or not _is_ident_char(masked[i - 1]))
                and (i + 5 == n or not _is_ident_char(masked[i + 5]))
            ):
                return i
        i += 1
    return n


def _is_line_prefix_only(masked: str, idx: int) -> bool:
    """Return True if everything before `idx` on its line is whitespace or modifiers."""
    line_start = masked.rfind("\n", 0, idx) + 1
    prefix = masked[line_start:idx].strip()
    if not prefix:
        return True
    # Allow modifiers or `set_option ... in` before the keyword on the same line.
    cleaned = _LINTER_SUPPRESSION_RE.sub("", prefix).strip()
    if not cleaned:
        return True
    tokens = cleaned.split()
    return all(tok in MODIFIER_KEYWORDS for tok in tokens)


def _extract_decl_name(masked: str, after_kw_idx: int) -> Tuple[str, int]:
    """Read identifier (possibly dotted) after declaration keyword."""
    n = len(masked)
    i = after_kw_idx
    while i < n and masked[i].isspace():
        i += 1
    start = i
    while i < n and (_is_ident_char(masked[i]) or masked[i] == "."):
        i += 1
    return masked[start:i], i


def parse_lean(text: str, path: Optional[str] = None) -> ParsedLeanFile:
    """Parse a Lean 4 file safely across comments, nested block comments, and strings."""
    scan = _scan_lean(text)
    masked = scan.masked
    no_comments = scan.no_comments
    line_starts = _build_line_starts(text)

    doc_by_end: Dict[int, _DocComment] = {doc.end: doc for doc in scan.doc_comments}
    doc_starts: Dict[int, _DocComment] = {doc.start: doc for doc in scan.doc_comments}

    scope_stack: List[Tuple[str, str]] = []
    seen_namespaces: List[str] = []
    declarations: List[Declaration] = []

    pending_attrs: List[ParsedAttribute] = []
    pending_attr_blocks: List[str] = []
    pending_doc: Optional[str] = None
    pending_linter_span: Optional[Tuple[int, int]] = None
    pending_preamble_start: Optional[int] = None

    def reset_preamble() -> None:
        nonlocal pending_attrs, pending_attr_blocks, pending_doc
        nonlocal pending_linter_span, pending_preamble_start
        pending_attrs = []
        pending_attr_blocks = []
        pending_doc = None
        pending_linter_span = None
        pending_preamble_start = None

    def current_namespace() -> str:
        parts = [name for kind, name in scope_stack if kind == "namespace" and name]
        return ".".join(parts)

    n = len(masked)
    i = 0
    while i < n:
        # Check if a doc comment starts right here in original `text`.
        if i in doc_starts:
            doc = doc_starts[i]
            if pending_preamble_start is None:
                pending_preamble_start = doc.start
            pending_doc = doc.content
            i = doc.end
            continue

        ch = masked[i]
        if ch.isspace():
            i += 1
            continue

        # Attribute block `@[ ... ]`
        if ch == "@" and i + 1 < n and masked[i + 1] == "[":
            close_idx = _find_matching_bracket(masked, i + 1, "[", "]")
            raw_block = no_comments[i : close_idx + 1].strip()
            inner = no_comments[i + 2 : close_idx]
            if pending_preamble_start is None:
                pending_preamble_start = i
            pending_attr_blocks.append(raw_block)
            s_line = _offset_to_line(line_starts, i)
            e_line = _offset_to_line(line_starts, close_idx)
            for item in _split_top_level_commas(inner):
                pending_attrs.append(_parse_attribute_item(item, s_line, e_line))
            i = close_idx + 1
            continue

        # `set_option linter.style.formal_proof_palomar false in`
        if masked.startswith("set_option", i) and (i == 0 or not _is_ident_char(masked[i - 1])):
            m_opt = _LINTER_SUPPRESSION_RE.match(masked, i)
            if m_opt:
                if pending_preamble_start is None:
                    pending_preamble_start = i
                pending_linter_span = (m_opt.start(), m_opt.end())
                i = m_opt.end()
                continue

        # Word token
        if _is_ident_char(ch) and not ch.isdigit():
            prev_ch = masked[i - 1] if i > 0 else " "
            j = i + 1
            while j < n and _is_ident_char(masked[j]):
                j += 1
            word = masked[i:j]

            if prev_ch == ".":
                i = j
                continue

            # `namespace Foo.Bar`
            if word == "namespace" and _is_line_prefix_only(masked, i):
                reset_preamble()
                ns_name, next_i = _extract_decl_name(masked, j)
                if ns_name:
                    for part in ns_name.split("."):
                        scope_stack.append(("namespace", part))
                    full_ns = current_namespace()
                    if full_ns and full_ns not in seen_namespaces:
                        seen_namespaces.append(full_ns)
                i = next_i
                continue

            # `section [Foo]`
            if word == "section" and _is_line_prefix_only(masked, i):
                reset_preamble()
                sec_name, next_i = _extract_decl_name(masked, j)
                scope_stack.append(("section", sec_name))
                i = next_i
                continue

            # `end [Foo.Bar]`
            if word == "end" and _is_line_prefix_only(masked, i):
                reset_preamble()
                end_name, next_i = _extract_decl_name(masked, j)
                if end_name:
                    parts = end_name.split(".")
                    for part in reversed(parts):
                        for k in range(len(scope_stack) - 1, -1, -1):
                            if scope_stack[k][1] == part:
                                del scope_stack[k:]
                                break
                elif scope_stack:
                    scope_stack.pop()
                i = next_i
                continue

            # Modifiers (`private`, `protected`, `noncomputable`, `unsafe`, `partial`)
            if word in MODIFIER_KEYWORDS and _is_line_prefix_only(masked, i):
                if pending_preamble_start is None:
                    pending_preamble_start = i
                i = j
                continue

            # Declaration keyword
            if word in DECL_KEYWORDS and _is_line_prefix_only(masked, i):
                # Capture any modifiers on the declaration line immediately before `i`.
                line_start = masked.rfind("\n", 0, i) + 1
                line_prefix = masked[line_start:i]
                line_prefix_clean = _LINTER_SUPPRESSION_RE.sub("", line_prefix).strip()
                modifiers = tuple(
                    tok for tok in line_prefix_clean.split() if tok in MODIFIER_KEYWORDS
                )

                decl_name, name_end = _extract_decl_name(masked, j)
                sig_end = _find_signature_end(masked, name_end)

                sig_start = i
                if modifiers:
                    first_mod = modifiers[0]
                    mod_idx = masked.find(first_mod, line_start, i)
                    if mod_idx != -1:
                        sig_start = mod_idx

                raw_sig = no_comments[sig_start:sig_end].strip()
                norm_sig = normalize_signature(raw_sig)
                ns = current_namespace()
                full_name = f"{ns}.{decl_name}" if ns and decl_name else decl_name

                # `attr_insert_offset` is the start of the declaration line (or after any
                # preceding `@[...]` / docstrings), right where `@[formal_proof ...]` goes.
                attr_insert_offset = line_start
                start_off = (
                    pending_preamble_start
                    if pending_preamble_start is not None
                    else line_start
                )
                decl_line = _offset_to_line(line_starts, i)
                start_line = _offset_to_line(line_starts, start_off)
                end_line = _offset_to_line(line_starts, max(sig_end - 1, i))

                formal_url: Optional[str] = None
                category: Optional[str] = None
                ams_codes: List[str] = []
                for attr in pending_attrs:
                    if attr.name == "formal_proof" and "url" in attr.values:
                        formal_url = attr.values["url"]
                    elif attr.name == "category" and "category" in attr.values:
                        category = attr.values["category"]
                    elif attr.name == "AMS" and "codes" in attr.values:
                        ams_codes.extend(attr.values["codes"])

                declarations.append(
                    Declaration(
                        kind=word,
                        name=decl_name,
                        namespace=ns,
                        full_name=full_name,
                        modifiers=modifiers,
                        attributes=tuple(pending_attrs),
                        raw_attribute_blocks=tuple(pending_attr_blocks),
                        docstring=pending_doc,
                        signature=raw_sig,
                        normalized_signature=norm_sig,
                        has_linter_suppression=pending_linter_span is not None,
                        linter_suppression_span=pending_linter_span,
                        decl_start_offset=sig_start,
                        attr_insert_offset=attr_insert_offset,
                        start_line=start_line,
                        decl_line=decl_line,
                        end_line=end_line,
                        formal_proof_url=formal_url,
                        category=category,
                        ams=tuple(ams_codes),
                    )
                )
                reset_preamble()
                i = sig_end
                continue

            # Other top-level statements (`import`, `open`, `variable`, `universe`, etc.)
            # clear unrelated preamble state if at line start.
            if word in ("import", "open", "variable", "universe", "axiom", "inductive", "class", "instance") and _is_line_prefix_only(masked, i):
                reset_preamble()
            i = j
            continue

        i += 1

    return ParsedLeanFile(
        path=path,
        namespaces=tuple(seen_namespaces),
        declarations=tuple(declarations),
        raw_text=text,
    )
