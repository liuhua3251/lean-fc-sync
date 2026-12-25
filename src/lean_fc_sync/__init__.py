"""Pure-Python stdlib synchronization and verification tools for Lean 4 formal-conjectures."""

from __future__ import annotations

__version__ = "0.1.0"

from .parser import (
    Declaration,
    ParsedAttribute,
    ParsedLeanFile,
    mask_comments_and_strings,
    normalize_signature,
    parse_lean,
    strip_comments,
)
from .sync import (
    AnnotateResult,
    DeclarationDiff,
    DiffResult,
    MatrixEntry,
    MatrixResult,
    annotate_file,
    annotate_text,
    diff_files,
    diff_texts,
    parse_simple_yaml,
    scan_matrix,
)

__all__ = [
    "__version__",
    "AnnotateResult",
    "Declaration",
    "DeclarationDiff",
    "DiffResult",
    "MatrixEntry",
    "MatrixResult",
    "ParsedAttribute",
    "ParsedLeanFile",
    "annotate_file",
    "annotate_text",
    "diff_files",
    "diff_texts",
    "mask_comments_and_strings",
    "normalize_signature",
    "parse_lean",
    "parse_simple_yaml",
    "scan_matrix",
    "strip_comments",
]
