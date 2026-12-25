"""Tests for diff, annotate, and portfolio matrix scanning."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from lean_fc_sync.sync import (
    annotate_text,
    diff_texts,
    parse_simple_yaml,
    scan_matrix,
)


class TestSyncDiffAndAnnotate(unittest.TestCase):
    def test_diff_exact_match_ignores_proof_body_differences(self) -> None:
        local = (
            "namespace Erdos1\n"
            "@[category research open, AMS 11]\n"
            "theorem erdos_1 (n : Nat) : n + 0 = n := by\n"
            "  simp\n"
            "end Erdos1\n"
        )
        upstream = (
            "namespace Erdos1\n"
            "@[category research open, AMS 11]\n"
            "theorem erdos_1 (n : Nat) : n + 0 = n := by\n"
            "  sorry\n"
            "end Erdos1\n"
        )
        res = diff_texts(local, upstream)
        self.assertEqual(res.status, "exact_match")
        self.assertFalse(res.has_drift)
        self.assertTrue(res.is_clean)

    def test_diff_whitespace_only_match(self) -> None:
        local = (
            "@[category research open]\n"
            "theorem t1\n"
            "    (n : Nat)\n"
            "    : n = n := rfl\n"
        )
        upstream = (
            "@[category research open]\n"
            "theorem t1 (n: Nat) /- ok -/ : n = n := by sorry\n"
        )
        res = diff_texts(local, upstream)
        self.assertEqual(res.status, "whitespace_match")
        self.assertTrue(res.is_clean)
        self.assertFalse(res.has_drift)

    def test_diff_attribute_only_diff_and_ignore_formal_proof(self) -> None:
        local = (
            "@[category research solved, AMS 11]\n"
            "theorem t1 (n : Nat) : n = n := rfl\n"
        )
        upstream = (
            "@[category research open, AMS 11]\n"
            '@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=1"]\n'
            "theorem t1 (n : Nat) : n = n := by sorry\n"
        )
        res = diff_texts(local, upstream)
        self.assertEqual(res.status, "attribute_diff")
        self.assertFalse(res.has_drift)

        # If only formal_proof differs and ignore_formal_proof=True, it matches.
        upstream_fp = (
            "@[category research solved, AMS 11]\n"
            '@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=1"]\n'
            "theorem t1 (n : Nat) : n = n := by sorry\n"
        )
        res_ignored = diff_texts(local, upstream_fp, ignore_formal_proof=True)
        self.assertEqual(res_ignored.status, "exact_match")
        self.assertEqual(
            res_ignored.registered_url,
            "https://palomar-registry.org/entry.html?id=1",
        )

    def test_diff_semantic_signature_and_namespace_drift(self) -> None:
        local_sig = "theorem t1 (n : Int) : n = n := rfl\n"
        upstream_sig = "theorem t1 (n : Nat) : n = n := by sorry\n"
        res_sig = diff_texts(local_sig, upstream_sig)
        self.assertEqual(res_sig.status, "drift")
        self.assertTrue(res_sig.has_drift)
        self.assertIn("signature_drift", res_sig.declarations[0].reasons)

        local_ns = "namespace LocalNS\ntheorem t1 : True := trivial\nend LocalNS\n"
        upstream_ns = "namespace UpNS\ntheorem t1 : True := by sorry\nend UpNS\n"
        res_ns = diff_texts(local_ns, upstream_ns)
        self.assertEqual(res_ns.status, "drift")
        self.assertIn("namespace_drift", res_ns.declarations[0].reasons)

    def test_diff_missing_declaration_is_drift(self) -> None:
        local = "def helper : Nat := 1\n"
        upstream = "theorem target : True := by sorry\n"
        res = diff_texts(local, upstream)
        self.assertEqual(res.status, "drift")
        self.assertEqual(res.declarations[0].status, "missing")

    def test_annotate_adds_attribute_and_removes_linter_suppression(self) -> None:
        upstream = (
            "namespace Erdos42\n"
            "/-- Main conjecture. -/\n"
            "set_option linter.style.formal_proof_palomar false in\n"
            "@[category research open, AMS 11]\n"
            "theorem erdos_42 (n : Nat) : n = n := by\n"
            "  -- keep this proof body intact\n"
            "  sorry\n"
            "end Erdos42\n"
        )
        res = annotate_text(
            upstream,
            entry_id="42",
            display_path="FormalConjectures/ErdosProblems/42.lean",
        )
        self.assertTrue(res.changed)
        self.assertTrue(res.removed_linter_suppression)
        self.assertIn("--- a/FormalConjectures/ErdosProblems/42.lean", res.patch)
        self.assertIn("+++ b/FormalConjectures/ErdosProblems/42.lean", res.patch)
        self.assertIn(
            '-set_option linter.style.formal_proof_palomar false in', res.patch
        )
        self.assertIn(
            '+@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=42"]',
            res.patch,
        )
        self.assertNotIn("linter.style.formal_proof_palomar", res.updated_text)
        # Proof body untouched.
        self.assertIn("  -- keep this proof body intact\n  sorry\n", res.updated_text)

    def test_annotate_inline_suppression_and_idempotency(self) -> None:
        upstream = (
            "set_option linter.style.formal_proof_palomar false in "
            "theorem p : True := by\n"
            "  trivial\n"
        )
        res1 = annotate_text(upstream, entry_id="99")
        self.assertTrue(res1.changed)
        self.assertTrue(res1.removed_linter_suppression)
        self.assertIn(
            '@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=99"]\n'
            "theorem p : True := by\n  trivial\n",
            res1.updated_text,
        )
        # Second pass is idempotent.
        res2 = annotate_text(res1.updated_text, entry_id="99")
        self.assertFalse(res2.changed)
        self.assertEqual(res2.patch, "")

    def test_annotate_updates_existing_different_url(self) -> None:
        upstream = (
            '@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=old"]\n'
            "theorem p : True := by sorry\n"
        )
        res = annotate_text(upstream, entry_id="new")
        self.assertTrue(res.changed)
        self.assertIn("?id=new", res.updated_text)
        self.assertNotIn("?id=old", res.updated_text)

    def test_annotate_targets_specific_theorem(self) -> None:
        upstream = (
            "def helper : Nat := 1\n\n"
            "theorem first_thm : True := by sorry\n\n"
            "theorem second_thm : True := by sorry\n"
        )
        res = annotate_text(upstream, entry_id="202", theorem_name="second_thm")
        self.assertEqual(res.target_declaration, "second_thm")
        self.assertIn(
            '@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=202"]\n'
            "theorem second_thm",
            res.updated_text,
        )
        self.assertNotIn("?id=202\"]\ntheorem first_thm", res.updated_text)

    def test_parse_simple_yaml(self) -> None:
        yml = (
            "# Palomar metadata\n"
            'id: "erdos-7"\n'
            "upstream:\n"
            "  file: FormalConjectures/ErdosProblems/7.lean\n"
            "  theorem: erdos_7\n"
            "tags:\n"
            "  - number-theory\n"
            "  - solved\n"
            "verified: true\n"
        )
        parsed = parse_simple_yaml(yml)
        self.assertEqual(parsed["id"], "erdos-7")
        self.assertEqual(
            parsed["upstream"]["file"], "FormalConjectures/ErdosProblems/7.lean"
        )
        self.assertEqual(parsed["tags"], ["number-theory", "solved"])
        self.assertTrue(parsed["verified"])

    def test_matrix_scans_matched_drifted_and_missing_repos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repos_dir = root / "repos"
            fc_dir = root / "formal-conjectures"
            (fc_dir / "FormalConjectures" / "ErdosProblems").mkdir(parents=True)

            # Upstream 1: matched & registered
            (fc_dir / "FormalConjectures" / "ErdosProblems" / "1.lean").write_text(
                '@[category research open]\n'
                '@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=1"]\n'
                "theorem erdos_1 (n : Nat) : n = n := by sorry\n",
                encoding="utf-8",
            )
            # Upstream 2: drifted
            (fc_dir / "FormalConjectures" / "ErdosProblems" / "2.lean").write_text(
                "@[category research open]\n"
                "theorem erdos_2 (n : Nat) : n > 0 := by sorry\n",
                encoding="utf-8",
            )

            # Repo 1: matched
            r1 = repos_dir / "palomar-erdos-1"
            r1.mkdir(parents=True)
            (r1 / "formalization.yaml").write_text(
                "id: 1\nupstream_file: FormalConjectures/ErdosProblems/1.lean\n",
                encoding="utf-8",
            )
            (r1 / "Challenge.lean").write_text(
                "@[category research open]\n"
                "theorem erdos_1 (n : Nat) : n = n := rfl\n",
                encoding="utf-8",
            )

            # Repo 2: drifted
            r2 = repos_dir / "palomar-erdos-2"
            r2.mkdir(parents=True)
            (r2 / "formalization.yaml").write_text(
                "id: 2\nupstream:\n  file: ErdosProblems/2.lean\n",
                encoding="utf-8",
            )
            (r2 / "Challenge.lean").write_text(
                "@[category research open]\n"
                "theorem erdos_2 (n : Int) : n > 0 := by sorry\n",
                encoding="utf-8",
            )

            # Repo 3: missing upstream
            r3 = repos_dir / "palomar-erdos-3"
            r3.mkdir(parents=True)
            (r3 / "formalization.yaml").write_text(
                "id: 3\nupstream_file: FormalConjectures/ErdosProblems/999.lean\n",
                encoding="utf-8",
            )
            (r3 / "Challenge.lean").write_text(
                "theorem erdos_3 : True := trivial\n",
                encoding="utf-8",
            )

            mat = scan_matrix(repos_dir, fc_dir)
            self.assertEqual(mat.counts["total"], 3)
            self.assertEqual(mat.counts["matched"], 1)
            self.assertEqual(mat.counts["drifted"], 1)
            self.assertEqual(mat.counts["missing"], 1)
            self.assertEqual(mat.counts["registered"], 1)

            by_repo = {e.repo_name: e for e in mat.entries}
            self.assertEqual(by_repo["palomar-erdos-1"].status, "matched")
            self.assertEqual(
                by_repo["palomar-erdos-1"].registered_url,
                "https://palomar-registry.org/entry.html?id=1",
            )
            self.assertEqual(by_repo["palomar-erdos-2"].status, "drifted")
            self.assertEqual(by_repo["palomar-erdos-3"].status, "missing")


if __name__ == "__main__":
    unittest.main()
