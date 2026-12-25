"""Tests for the lean-fc-sync CLI subcommands, flags, and exit codes."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lean_fc_sync import __version__
from lean_fc_sync.cli import main


class TestCLI(unittest.TestCase):
    def _run_cli(self, argv: list[str], env: dict[str, str] | None = None) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        ctx = mock.patch.dict(os.environ, env, clear=False) if env else contextlib.nullcontext()
        with ctx, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = main(argv)
            except SystemExit as exc:
                rc = int(exc.code) if exc.code is not None else 0
        return rc, out.getvalue(), err.getvalue()

    def test_version_and_help(self) -> None:
        rc, out, _ = self._run_cli(["--version"])
        self.assertEqual(rc, 0)
        self.assertIn(__version__, out)

        rc_h, out_h, _ = self._run_cli(["--help"])
        self.assertEqual(rc_h, 0)
        self.assertIn("diff", out_h)
        self.assertIn("annotate", out_h)
        self.assertIn("matrix", out_h)

    def test_cli_diff_exit_codes_and_github_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local = root / "Challenge.lean"
            upstream = root / "Upstream.lean"
            summary = root / "step_summary.md"

            local.write_text("theorem p : True := trivial\n", encoding="utf-8")
            upstream.write_text("theorem p : True := by sorry\n", encoding="utf-8")

            rc_ok, out_ok, _ = self._run_cli(
                ["diff", str(local), str(upstream), "--fail-on-drift", "--json"]
            )
            self.assertEqual(rc_ok, 0)
            self.assertEqual(json.loads(out_ok)["status"], "exact_match")

            # Introduce drift
            local.write_text("theorem p : False := by sorry\n", encoding="utf-8")
            rc_drift, out_drift, err_drift = self._run_cli(
                [
                    "diff",
                    str(local),
                    str(upstream),
                    "--fail-on-drift",
                    "--github-annotations",
                    "--step-summary",
                ],
                env={"GITHUB_STEP_SUMMARY": str(summary)},
            )
            self.assertEqual(rc_drift, 1)
            self.assertEqual(err_drift, "")
            self.assertIn("::error ", out_drift)
            self.assertTrue(summary.is_file())
            self.assertIn("`drift`", summary.read_text(encoding="utf-8"))

    def test_cli_diff_missing_file_returns_2(self) -> None:
        rc, _, err = self._run_cli(["diff", "/nonexistent/a.lean", "/nonexistent/b.lean"])
        self.assertEqual(rc, 2)
        self.assertIn("not found", err)

    def test_cli_annotate_patch_json_and_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            upstream = Path(tmp) / "Conjecture.lean"
            upstream.write_text(
                "set_option linter.style.formal_proof_palomar false in\n"
                "@[category research open]\n"
                "theorem c : True := by sorry\n",
                encoding="utf-8",
            )
            rc, out, _ = self._run_cli(["annotate", str(upstream), "--id", "555"])
            self.assertEqual(rc, 0)
            self.assertIn(
                '+@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=555"]',
                out,
            )

            rc_j, out_j, _ = self._run_cli(
                ["annotate", str(upstream), "--id", "555", "--json", "--apply"]
            )
            self.assertEqual(rc_j, 0)
            self.assertTrue(json.loads(out_j)["changed"])
            updated = upstream.read_text(encoding="utf-8")
            self.assertIn("?id=555", updated)
            self.assertNotIn("linter.style.formal_proof_palomar", updated)

    def test_cli_matrix_fail_on_drift_and_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repos_dir = root / "repos"
            fc_dir = root / "fc"
            (fc_dir / "FormalConjectures").mkdir(parents=True)
            (fc_dir / "FormalConjectures" / "A.lean").write_text(
                "theorem a : True := by sorry\n", encoding="utf-8"
            )
            repo_a = repos_dir / "repo-a"
            repo_a.mkdir(parents=True)
            (repo_a / "formalization.yaml").write_text(
                "id: 10\nupstream_file: FormalConjectures/A.lean\n",
                encoding="utf-8",
            )
            (repo_a / "Challenge.lean").write_text(
                "theorem a : True := trivial\n", encoding="utf-8"
            )

            rc_ok, out_ok, _ = self._run_cli(
                ["matrix", str(repos_dir), str(fc_dir), "--fail-on-drift", "--json"]
            )
            self.assertEqual(rc_ok, 0)
            self.assertEqual(json.loads(out_ok)["counts"]["matched"], 1)

            # Break Challenge.lean to cause drift
            (repo_a / "Challenge.lean").write_text(
                "theorem a : False := by sorry\n", encoding="utf-8"
            )
            rc_bad, out_bad, _ = self._run_cli(
                [
                    "matrix",
                    str(repos_dir),
                    str(fc_dir),
                    "--fail-on-drift",
                    "--github-annotations",
                ]
            )
            self.assertEqual(rc_bad, 1)
            self.assertIn("::error ", out_bad)


if __name__ == "__main__":
    unittest.main()
