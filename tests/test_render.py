"""Tests for table, markdown, JSON renderers, GitHub annotations, and step summary."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from lean_fc_sync.render import (
    format_github_annotations,
    render_annotate,
    render_diff,
    render_matrix,
    write_step_summary,
)
from lean_fc_sync.sync import (
    MatrixEntry,
    MatrixResult,
    annotate_text,
    diff_texts,
)


class TestRenderAndGitHubIntegration(unittest.TestCase):
    def test_render_diff_formats_and_no_ansi(self) -> None:
        res = diff_texts(
            "theorem t : True := trivial\n",
            "theorem t : False := by sorry\n",
            local_label="Challenge.lean",
            upstream_label="Upstream.lean",
        )
        tbl = render_diff(res, fmt="table")
        md = render_diff(res, fmt="markdown")
        js = render_diff(res, fmt="json")

        self.assertIn("Status: drift", tbl)
        self.assertNotIn("\x1b[", tbl)
        self.assertIn("### `lean-fc-sync diff`", md)
        self.assertIn("| Declaration |", md)
        parsed = json.loads(js)
        self.assertEqual(parsed["status"], "drift")
        self.assertTrue(parsed["has_drift"])

    def test_render_annotate_formats(self) -> None:
        res = annotate_text("theorem t : True := by sorry\n", entry_id="77")
        self.assertIn("?id=77", render_annotate(res, fmt="patch"))
        self.assertIn("| File |", render_annotate(res, fmt="markdown"))
        self.assertIn("Declaration", render_annotate(res, fmt="table"))
        data = json.loads(render_annotate(res, fmt="json"))
        self.assertTrue(data["changed"])
        self.assertEqual(data["url"], "https://palomar-registry.org/entry.html?id=77")

    def test_render_matrix_formats(self) -> None:
        mat = MatrixResult(
            repos_dir="/tmp/repos",
            fc_dir="/tmp/fc",
            entries=(
                MatrixEntry(
                    repo_name="repo-a",
                    repo_path="/tmp/repos/repo-a",
                    entry_id="10",
                    challenge_path="/tmp/repos/repo-a/Challenge.lean",
                    upstream_path="/tmp/fc/10.lean",
                    status="matched",
                    diff_status="exact_match",
                    registered_url="https://palomar-registry.org/entry.html?id=10",
                    expected_url="https://palomar-registry.org/entry.html?id=10",
                    summary="exact match",
                    details={},
                ),
            ),
        )
        tbl = render_matrix(mat, fmt="table")
        md = render_matrix(mat, fmt="markdown")
        js = json.loads(render_matrix(mat, fmt="json"))
        self.assertIn("Matched: 1", tbl)
        self.assertIn("repo-a", md)
        self.assertEqual(js["counts"]["registered"], 1)

    def test_github_annotations_for_diff_and_matrix(self) -> None:
        diff_res = diff_texts(
            "theorem a : Int := 0\ntheorem b (x : Nat) : x = x := rfl\n",
            "theorem a : Nat := 0\ntheorem b (x:Nat) : x = x := by sorry\n",
            local_label="sub/Challenge.lean",
            upstream_label="Up.lean",
        )
        anns = format_github_annotations(diff_res)
        self.assertTrue(any(line.startswith("::error file=sub/Challenge.lean,line=1") for line in anns))
        self.assertTrue(any(line.startswith("::warning file=sub/Challenge.lean,line=2") for line in anns))

        mat = MatrixResult(
            repos_dir="/tmp/repos",
            fc_dir="/tmp/fc",
            entries=(
                MatrixEntry(
                    repo_name="repo-ok",
                    repo_path="/tmp/repos/repo-ok",
                    entry_id="1",
                    challenge_path="/tmp/repos/repo-ok/Challenge.lean",
                    upstream_path="/tmp/fc/1.lean",
                    status="matched",
                    diff_status="exact_match",
                    registered_url=None,
                    expected_url="https://palomar-registry.org/entry.html?id=1",
                    summary="exact match",
                    details={},
                ),
                MatrixEntry(
                    repo_name="repo-bad",
                    repo_path="/tmp/repos/repo-bad",
                    entry_id="2",
                    challenge_path="/tmp/repos/repo-bad/Challenge.lean",
                    upstream_path="/tmp/fc/2.lean",
                    status="drifted",
                    diff_status="drift",
                    registered_url=None,
                    expected_url=None,
                    summary="signature_drift",
                    details={"declarations": [{"local_line": 4}]},
                ),
            ),
        )
        mat_anns = format_github_annotations(mat)
        self.assertTrue(any(a.startswith("::warning ") and "unregistered" in a for a in mat_anns))
        self.assertTrue(any(a.startswith("::error ") and "line=4" in a for a in mat_anns))

    def test_write_step_summary(self) -> None:
        self.assertFalse(write_step_summary("hello", env={}))
        with tempfile.TemporaryDirectory() as tmp:
            summary_file = Path(tmp) / "nested" / "summary.md"
            ok = write_step_summary(
                "### Summary",
                env={"GITHUB_STEP_SUMMARY": str(summary_file)},
            )
            self.assertTrue(ok)
            self.assertIn("### Summary", summary_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
