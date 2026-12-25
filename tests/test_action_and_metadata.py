"""Tests validating action.yml and repository packaging metadata."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestActionAndMetadata(unittest.TestCase):
    def test_action_yml_defines_composite_action_and_inputs(self) -> None:
        action_path = ROOT / "action.yml"
        self.assertTrue(action_path.is_file())
        content = action_path.read_text(encoding="utf-8")
        self.assertIn('using: "composite"', content)
        self.assertIn("actions/setup-python@v5", content)
        self.assertIn("python3 -m lean_fc_sync", content)
        for required_key in (
            "command:",
            "local-file:",
            "upstream-file:",
            "repos-dir:",
            "fc-dir:",
            "fail-on-drift:",
            "github-annotations:",
            "step-summary:",
            "outputs:",
        ):
            self.assertIn(required_key, content)

    def test_workflow_and_packaging_files_exist(self) -> None:
        self.assertTrue((ROOT / ".github" / "workflows" / "tests.yml").is_file())
        self.assertTrue((ROOT / "pyproject.toml").is_file())
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertTrue((ROOT / "CHANGELOG.md").is_file())
        self.assertTrue((ROOT / "README.md").is_file())

        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('name = "lean-fc-sync"', pyproject)
        self.assertIn('version = "0.1.0"', pyproject)
        self.assertIn("dependencies = []", pyproject)
        self.assertIn('name = "liuhua"', pyproject)
        self.assertIn("https://github.com/liuhua3251/lean-fc-sync", pyproject)

        wf = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn('"3.9"', wf)
        self.assertIn('"3.12"', wf)

    def test_readme_includes_action_snippet_and_cli_examples(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("liuhua3251/lean-fc-sync@v0.1.0", readme)
        self.assertIn("lean-fc-sync diff", readme)
        self.assertIn("lean-fc-sync annotate", readme)
        self.assertIn("lean-fc-sync matrix", readme)
        self.assertIn("Apache-2.0", readme)


if __name__ == "__main__":
    unittest.main()

