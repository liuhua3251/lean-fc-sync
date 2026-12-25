# Changelog

All notable changes to `lean-fc-sync` are documented in this file.

## [0.1.0] - 2026-12-25

### Added
- Comment- and string-safe Lean 4 parser (`lean_fc_sync.parser`) handling `--`, nested `/- ... -/`, `r#"..."#`, `"..."`, namespaces, sections, declarations (`theorem`, `lemma`, `def`, `abbrev`, `structure`), `@[category ...]`, `@[AMS ...]`, `@[formal_proof ...]`, docstrings, and normalized signatures.
- `diff` engine (`lean_fc_sync.sync.diff_files`) classifying `exact_match`, `whitespace_match`, `attribute_diff`, and `drift`.
- `annotate` engine (`lean_fc_sync.sync.annotate_file`) generating clean unified diff patches to add `@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=<ID>"]` and remove `set_option linter.style.formal_proof_palomar false in` without modifying proof bodies.
- `matrix` scanner (`lean_fc_sync.sync.scan_matrix`) reading `formalization.yaml` + `Challenge.lean` alongside a `formal-conjectures` checkout.
- CLI (`lean-fc-sync` / `python3 -m lean_fc_sync`) with `--format table|markdown|json`, `--json`, `--github-annotations`, `--step-summary`, `--fail-on-drift`, `--version`, and `--help`.
- Composite GitHub Action (`action.yml`) and CI test matrix (Python 3.9 & 3.12).
