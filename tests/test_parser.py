"""Tests for comment- and string-safe Lean 4 parsing."""

from __future__ import annotations

import unittest

from lean_fc_sync.parser import (
    mask_comments_and_strings,
    normalize_signature,
    parse_lean,
    strip_comments,
)


class TestLeanParser(unittest.TestCase):
    def test_strip_comments_preserves_strings_and_handles_nesting(self) -> None:
        src = (
            'def a : String := "-- not a comment /- also not -/"\n'
            'def b : String := r#"-- raw /- not comment -/ "#\n'
            "/- outer /- inner -/ still comment -/\n"
            "-- line comment\n"
            "theorem ok : True := by trivial\n"
        )
        stripped = strip_comments(src)
        self.assertIn('"-- not a comment /- also not -/"', stripped)
        self.assertIn('r#"-- raw /- not comment -/ "#', stripped)
        self.assertNotIn("outer", stripped)
        self.assertNotIn("inner", stripped)
        self.assertNotIn("line comment", stripped)
        self.assertIn("theorem ok : True := by trivial", stripped)

    def test_comment_and_string_immunity_for_declarations(self) -> None:
        src = (
            '-- theorem fake_line : False := by sorry\n'
            '/- namespace FakeNS\n'
            '   /- nested theorem fake_nested : False := by sorry -/\n'
            '   lemma fake_block : False := by sorry\n'
            '-/\n'
            'def str_holder : String := "theorem fake_str : False := by sorry"\n'
            'def raw_holder : String := r##"namespace FakeRaw\n'
            'theorem fake_raw : False := by sorry"##\n'
            'theorem real_thm : 1 + 1 = 2 := by rfl\n'
        )
        parsed = parse_lean(src)
        names = [d.full_name for d in parsed.declarations]
        self.assertEqual(names, ["str_holder", "raw_holder", "real_thm"])
        self.assertEqual(parsed.namespaces, ())

    def test_char_literal_and_primes_safe(self) -> None:
        src = (
            "def quoteChar : Char := '\"'\n"
            "theorem prime_id (x' : Nat) : x' = x' := rfl\n"
        )
        masked = mask_comments_and_strings(src)
        self.assertEqual(len(masked), len(src))
        parsed = parse_lean(src)
        self.assertEqual([d.name for d in parsed.declarations], ["quoteChar", "prime_id"])

    def test_namespaces_sections_and_all_declaration_kinds(self) -> None:
        src = (
            "namespace Foo.Bar\n"
            "noncomputable section Helpers\n"
            "private lemma helper_lem : True := trivial\n"
            "end Helpers\n"
            "structure Point where\n"
            "  x : Nat\n"
            "  y : Nat\n"
            "abbrev MyNat := Nat\n"
            "theorem main_thm (n : Nat := 0) : n = n := rfl\n"
            "end Foo.Bar\n"
            "def root_def : Nat := 42\n"
        )
        parsed = parse_lean(src)
        self.assertEqual(parsed.namespaces, ("Foo.Bar",))
        by_name = {d.full_name: d for d in parsed.declarations}
        self.assertIn("Foo.Bar.helper_lem", by_name)
        self.assertEqual(by_name["Foo.Bar.helper_lem"].kind, "lemma")
        self.assertEqual(by_name["Foo.Bar.helper_lem"].modifiers, ("private",))
        self.assertIn("Foo.Bar.Point", by_name)
        self.assertEqual(by_name["Foo.Bar.Point"].kind, "structure")
        self.assertIn("Foo.Bar.MyNat", by_name)
        self.assertEqual(by_name["Foo.Bar.MyNat"].kind, "abbrev")
        self.assertIn("Foo.Bar.main_thm", by_name)
        self.assertIn("(n : Nat := 0)", by_name["Foo.Bar.main_thm"].signature)
        self.assertIn("root_def", by_name)
        self.assertEqual(by_name["root_def"].namespace, "")

    def test_attributes_docstring_and_linter_suppression(self) -> None:
        src = (
            "namespace Erdos123\n"
            "/--\n"
            "Is there infinitely many?\n"
            "-/\n"
            "set_option linter.style.formal_proof_palomar false in\n"
            "@[category research open, AMS 11 05]\n"
            '@[formal_proof using lean4 at "https://palomar-registry.org/entry.html?id=123"]\n'
            "theorem erdos_123 (n : Nat) : n >= 0 := by\n"
            "  omega\n"
            "end Erdos123\n"
        )
        parsed = parse_lean(src)
        self.assertEqual(len(parsed.declarations), 1)
        decl = parsed.declarations[0]
        self.assertEqual(decl.full_name, "Erdos123.erdos_123")
        self.assertEqual(decl.docstring, "Is there infinitely many?")
        self.assertTrue(decl.has_linter_suppression)
        self.assertEqual(decl.category, "research open")
        self.assertEqual(decl.ams, ("11", "05"))
        self.assertEqual(
            decl.formal_proof_url,
            "https://palomar-registry.org/entry.html?id=123",
        )

    def test_normalize_signature_collapses_ws_and_preserves_strings(self) -> None:
        sig_a = 'theorem  foo  ( n : Nat ) /- c -/ :  "a   b" = "a   b"'
        sig_b = 'theorem foo (n:Nat) : "a   b" = "a   b"'
        self.assertEqual(normalize_signature(sig_a), normalize_signature(sig_b))
        self.assertIn('"a   b"', normalize_signature(sig_a))


if __name__ == "__main__":
    unittest.main()
