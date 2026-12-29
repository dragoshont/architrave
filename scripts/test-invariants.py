#!/usr/bin/env python3
"""Focused Python-relative import regressions for accepted whole-main review F1."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
from invariant_engine import evaluate


class ScannerProbes(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.repo = Path(self.temp)
        (self.repo / "pkg").mkdir()

    def probe(self, name, text, target):
        (self.repo / "pkg" / name).write_text(text, encoding="utf-8")
        return evaluate(self.repo, {"invariants": {"forbiddenDependencies": [
            {"from": "pkg/" + name, "to": target}
        ]}})

    def test_direct_python_forbidden_import_positive_control(self):
        result = self.probe("direct.py", "import forbidden\n", "forbidden")
        self.assertEqual("fail", result["status"])

    def test_python_relative_from_import_module(self):
        result = self.probe("relative.py", "from . import secret\n", "pkg/secret")
        self.assertEqual("fail", result["status"])
        self.assertEqual("pkg/secret", result["violations"][0]["resolved"])

    def test_parent_python_relative_module(self):
        (self.repo / "pkg/child").mkdir()
        (self.repo / "pkg/child/source.py").write_text("from .. import secret\n", encoding="utf-8")
        result = evaluate(self.repo, {"invariants": {"forbiddenDependencies": [
            {"from": "pkg/child/*.py", "to": "pkg/secret"}
        ]}})
        self.assertEqual("fail", result["status"])
        self.assertEqual("pkg/secret", result["violations"][0]["resolved"])

    def test_parent_python_package_import_cannot_false_pass(self):
        (self.repo / "pkg/core").mkdir()
        (self.repo / "pkg/core/service.py").write_text(
            "from ..providers import gateway\n", encoding="utf-8"
        )
        result = evaluate(self.repo, {"invariants": {"forbiddenDependencies": [
            {"from": "pkg/core/*.py", "to": "pkg/providers/**"}
        ]}})
        self.assertEqual("fail", result["status"])
        self.assertEqual("FORBIDDEN_DEPENDENCY", result["violations"][0]["code"])
        self.assertEqual("pkg/providers", result["violations"][0]["resolved"])

    def test_allowed_python_relative_module_cannot_false_deny(self):
        (self.repo / "pkg/core").mkdir()
        (self.repo / "pkg/core/service.py").write_text(
            "from .allowed import value\n", encoding="utf-8"
        )
        result = evaluate(self.repo, {"invariants": {"requiredBoundaries": [
            {"path": "pkg/core/*.py", "allowedImports": ["pkg/core/allowed"]}
        ]}})
        self.assertEqual(1, result["checked"]["requiredBoundaries"])
        self.assertEqual("pass", result["status"])
        self.assertEqual([], result["violations"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
