# lean-fc-sync

Pure-Python (stdlib-only, Python 3.9+) CLI and GitHub Action to verify, diff, and annotate standalone Lean 4 Palomar repositories against [`google-deepmind/formal-conjectures`](https://github.com/google-deepmind/formal-conjectures).

## Quick Start

Run directly from source with zero dependencies:

```bash
PYTHONPATH=src python3 -m lean_fc_sync --version
```

Or install in editable/standard mode:

```bash
pip install --no-build-isolation --no-deps .
lean-fc-sync --help
```

## CLI Examples

### 1. Diff a standalone `Challenge.lean` against upstream

```bash
lean-fc-sync diff path/to/Challenge.lean path/to/formal-conjectures/FormalConjectures/ErdosProblems/123.lean \
  --format markdown --fail-on-drift
```

Classifies declarations as `exact_match`, `whitespace_match`, `attribute_diff`, or `drift` (semantic signature, namespace, or type drift), immune to Lean comments (`--`, nested `/- ... -/`) and strings (`"..."`, `r#"..."#`).

### 2. Generate a `@[formal_proof ...]` upstream patch

```bash
lean-fc-sync annotate path/to/formal-conjectures/FormalConjectures/ErdosProblems/123.lean \
  --id 123
```

Produces a clean unified diff adding `@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=123"]` and removing `set_option linter.style.formal_proof_palomar false in` without modifying proof bodies.

### 3. Scan a portfolio of standalone Palomar repos

```bash
lean-fc-sync matrix path/to/palomar-repos path/to/formal-conjectures \
  --format table --github-annotations --step-summary --fail-on-drift
```

Reads `formalization.yaml` + `Challenge.lean` across repositories and reports `matched` / `drifted` / `missing` status plus any upstream registered `@[formal_proof ...]` URL.

## GitHub Action

```yaml
- uses: liuhua3251/lean-fc-sync@v0.1.0
  with:
    command: matrix
    repos-dir: ./repos
    fc-dir: ./formal-conjectures
    fail-on-drift: "true"
```

## License

Apache-2.0 — see [LICENSE](LICENSE).
