#!/usr/bin/env python3
"""Real optional-tool qualification for the explicitly requested #88 fixture."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from architecture_adapter import dependency_check, evaluate, run
from architrave_runtime import normalize_work_packet


TOOLS: dict = {}


class ArchitectureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.repo = Path(self.temporary) / "fixture"
        shutil.copytree(ROOT / "benchmarks/fixtures/architecture-python", self.repo,
                        ignore=shutil.ignore_patterns("__pycache__"))

    def artifact(self):
        return json.loads((self.repo / "architecture.json").read_text())

    def save(self, artifact):
        (self.repo / "architecture.json").write_text(json.dumps(artifact))

    def check(self, **kwargs):
        return evaluate(self.repo, "architecture.json", **{**TOOLS, **kwargs})

    def status(self, result, name):
        return result["claims"][name]["status"]

    def test_real_parser_checker_and_integrated_http_failure_retry(self):
        result = self.check(execute_behavior=True)
        self.assertEqual("pass", result["status"], json.dumps(result["claims"], indent=2))
        self.assertEqual(8, len(result["index"]["elements"]))
        relations = result["index"]["relationships"]
        self.assertTrue(any(row["id"] == "published" and row["kind"] == "explicit" for row in relations))
        self.assertTrue(any(row["kind"] == "implied" and row["impliedBy"] for row in relations))
        checks = result["claims"]["integratedBehavior"]["observed"]["checks"]
        self.assertEqual(9, len(checks))
        self.assertTrue(all(row["status"] == "pass" for row in checks))
        packet = result["workPacket"]
        normalized = normalize_work_packet(packet, packet["taskId"], normalized_defaults=packet)
        self.assertEqual(packet, normalized)
        self.assertEqual(["architecture.json", "workspace.dsl", "event.schema.json", "decisions.md"],
                         packet["contextBundle"])
        second = self.check(execute_behavior=True, previous=result)
        self.assertEqual(result["index"], second["index"])
        self.assertEqual(result["identity"], second["identity"])
        self.assertEqual("current", second["previousApplicability"])

    def test_real_forbidden_import_is_a_violation(self):
        with (self.repo / "resource_app/api.py").open("a") as stream:
            stream.write("\nfrom . import notifications\n")
        result = self.check()
        self.assertEqual("violation", self.status(result, "dependencyConformance"))
        self.assertEqual("pass", self.status(result, "modelValidity"))
        self.assertEqual("pass", self.status(result, "contractCompatibility"))

    def test_incompatible_event_field_is_a_separate_violation(self):
        path = self.repo / "resource_app/events.py"
        path.write_text(path.read_text().replace("resource_id: str", "identifier: str"))
        result = self.check()
        self.assertEqual("violation", self.status(result, "contractCompatibility"))
        self.assertEqual("pass", self.status(result, "dependencyConformance"))
        self.assertEqual("not verified", self.status(result, "integratedBehavior"))

    def test_missing_mapped_source_and_empty_required_glob_are_not_verified(self):
        (self.repo / "resource_app/api.py").unlink()
        result = self.check()
        self.assertEqual("not verified", self.status(result, "bindings"))
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))
        artifact = self.artifact()
        artifact["dependencyChecks"][0]["requiredPaths"] = ["missing/**/*.py"]
        self.save(artifact)
        result = self.check()
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))

    def test_empty_glob_with_other_valid_source_does_not_pass(self):
        artifact = self.artifact()
        artifact["dependencyChecks"][0]["requiredPaths"].append("missing/**/*.py")
        self.save(artifact)
        result = self.check()
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))
        detail = result["claims"]["dependencyConformance"]["checks"][0]
        self.assertEqual(["missing/**/*.py"], detail["scope"]["missing"])

    def test_model_contract_checker_and_new_source_invalidate_old_packet(self):
        old = self.check(execute_behavior=True)
        self.assertEqual("pass", old["status"])
        for path, addition in [("workspace.dsl", "\n// changed canonical source\n"),
                               ("decisions.md", "\nA changed governing decision.\n"),
                               (".importlinter", "\n# changed rule input\n")]:
            original = (self.repo / path).read_text()
            (self.repo / path).write_text(original + addition)
            self.assertEqual("stale", self.check(previous=old)["previousApplicability"])
            (self.repo / path).write_text(original)
        original_contract = (self.repo / "event.schema.json").read_text()
        contract = json.loads(original_contract)
        contract["properties"]["name"]["type"] = "integer"
        (self.repo / "event.schema.json").write_text(json.dumps(contract))
        changed = self.check(previous=old)
        self.assertEqual("stale", changed["previousApplicability"])
        self.assertEqual("violation", self.status(changed, "contractCompatibility"))
        (self.repo / "event.schema.json").write_text(original_contract)
        (self.repo / "resource_app/alternate.py").write_text("from .events import ResourceCreated\n")
        self.assertEqual("stale", self.check(previous=old)["previousApplicability"])

    def test_conflict_is_a_proposal_without_rewriting_authority(self):
        before = (self.repo / "workspace.dsl").read_bytes()
        artifact = self.artifact()
        artifact["proposals"] = [{"criterion": "issue-88:failure-retry",
                                  "conflict": "worker wants direct API dispatch",
                                  "proposal": "parent should resolve the boundary; do not alter model"}]
        self.save(artifact)
        result = self.check(action="context")
        self.assertEqual("pass", result["status"])
        self.assertEqual(artifact["proposals"], result["architectureContext"]["conflicts"])
        self.assertIn("only parent", result["architectureContext"]["conflictDisposition"])
        self.assertEqual(before, (self.repo / "workspace.dsl").read_bytes())

    def test_observed_model_does_not_become_governing_after_parse(self):
        artifact = self.artifact()
        artifact["model"]["authority"] = "observed"
        self.save(artifact)
        result = self.check(execute_behavior=True)
        self.assertEqual("pass", self.status(result, "modelValidity"))
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))
        self.assertEqual("not verified", self.status(result, "integratedBehavior"))

    def test_malformed_and_restricted_features_fail_without_execution(self):
        path = self.repo / "workspace.dsl"
        path.write_text("workspace {\n model {\n")
        self.assertEqual("not verified", self.status(self.check(), "modelValidity"))
        marker = self.repo / "executed"
        for text in [
            f'workspace {{\n !script python {{\n  open("{marker}", "w").write("executed")\n }}\n}}\n',
            'workspace {\n !plugin arbitrary.Plugin\n}\n',
            'workspace {\n !include https://127.0.0.1:1/not-allowed\n}\n',
            'workspace {\n !include ../not-allowed\n}\n',
            'workspace {\n !docs ../not-allowed\n}\n',
            'workspace {\n !adrs ../not-allowed\n}\n',
            'workspace extends "../not-allowed" {\n}\n',
            'workspace {\n model {\n s = softwareSystem "S" {\n c = container "C" {\n !components .\n }\n }\n }\n}\n',
            'workspace "${HOME}" {\n}\n',
        ]:
            with self.subTest(text=text):
                path.write_text(text)
                result = self.check()
                self.assertEqual("not verified", self.status(result, "modelValidity"))
                if "${" not in text:
                    self.assertIn("not permitted", result["claims"]["modelValidity"]["output"])
                self.assertFalse(marker.exists())

    def test_compliant_alternate_and_omitted_relationship_are_permitted(self):
        path = self.repo / "workspace.dsl"
        path.write_text(path.read_text().replace('        notifier -> store "Reads pending events and records attempts"\n', ""))
        (self.repo / "resource_app/alternate.py").write_text(
            "def create_resource(store, request_key, name):\n    return store.create(request_key, name)\n"
        )
        api = self.repo / "resource_app/api.py"
        api.write_text("from .alternate import create_resource\n" + api.read_text().replace(
            "self.store.create(request_key, name)", "create_resource(self.store, request_key, name)"
        ))
        result = self.check(execute_behavior=True)
        self.assertEqual("pass", result["status"])
        self.assertTrue(any(row["reason"].startswith("unmapped relationship")
                            for row in result["claims"]["bindings"]["checks"]))

    def test_unavailable_checker_and_unsupported_source_do_not_fall_back(self):
        result = self.check(checker=None)
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))
        with (self.repo / "resource_app/api.py").open("a") as stream:
            stream.write("\nfrom importlib import import_module as load\nload('resource_app.notifications')\n")
        result = self.check()
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))

    def test_ambiguous_and_shared_bindings_are_visible(self):
        artifact = self.artifact()
        artifact["bindings"][0]["shared"] = False
        self.save(artifact)
        result = self.check()
        self.assertEqual("not verified", self.status(result, "bindings"))
        self.assertTrue(any("overlapping" in row["reason"] for row in result["claims"]["bindings"]["checks"]))
        self.assertTrue(any(row["status"] == "not applicable" and row.get("excluded")
                            for row in result["claims"]["bindings"]["checks"]))

    def test_symlink_escape_is_rejected_before_reading(self):
        (self.repo / "escape").symlink_to(self.repo.parent, target_is_directory=True)
        artifact = self.artifact()
        artifact["bindings"][0]["paths"] = ["escape/*.py"]
        self.save(artifact)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.check()

    def test_unsupported_contract_and_parser_identity_do_not_pass(self):
        path = self.repo / ".importlinter"
        path.write_text(path.read_text().replace("type = forbidden", "type = arbitrary.Plugin"))
        result = self.check()
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))
        result = self.check(libraries=Path(self.temporary))
        self.assertEqual("not verified", self.status(result, "modelValidity"))

    def test_missing_configuration_leaves_ordinary_work_usable(self):
        self.assertEqual("not applicable", evaluate(self.repo, None)["status"])
        result = subprocess.run([sys.executable, str(ROOT / "harness/architrave_cli.py"),
                                 "architecture", "context", "--repo", str(self.repo)],
                                capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("not applicable", json.loads(result.stdout)["status"])

    def test_unsupported_schema_shape_is_not_verified_not_a_traceback(self):
        path = self.repo / "event.schema.json"
        contract = json.loads(path.read_text())
        contract["properties"]["resource_id"] = None
        path.write_text(json.dumps(contract))
        result = self.check()
        self.assertEqual("not verified", self.status(result, "contractCompatibility"))

    def test_context_output_cannot_replace_governing_model(self):
        path = self.repo / "workspace.dsl"
        before = path.read_bytes()
        result = subprocess.run([sys.executable, str(ROOT / "harness/architrave_cli.py"),
                                 "architecture", "context", "--repo", str(self.repo),
                                 "--artifact", "architecture.json", "--output", str(path)],
                                capture_output=True, text=True)
        self.assertEqual(2, result.returncode)
        self.assertEqual(before, path.read_bytes())
        self.assertIn("input", result.stderr)

    def test_output_preserves_config_and_all_canonical_store_paths(self):
        for relative in (
            "architrave.config.json", ".architrave/state.yaml",
            ".architrave/runs/r1/run.json", ".architrave/runs/r1/recovery.json",
            ".architrave/runs/r1/policy.json", ".architrave/runs/r1/checkpoints/c1.json",
            ".architrave/runs/r1/events.jsonl", ".architrave/custom-store",
        ):
            with self.subTest(path=relative):
                path = self.repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'{"preserve":"authoritative bytes"}\n')
                before = path.read_bytes()
                result = subprocess.run(
                    [sys.executable, str(ROOT / "harness/architecture_adapter.py"), "index",
                     "--repo", str(self.repo), "--artifact", "architecture.json", "--output", str(path)],
                    capture_output=True, text=True,
                )
                self.assertEqual(2, result.returncode, result.stdout)
                self.assertEqual(before, path.read_bytes())
                self.assertIn("output cannot replace", result.stderr)

    def test_output_aliases_preserve_inputs_and_store(self):
        store = self.repo / ".architrave"
        store.mkdir()
        recovery = store / "recovery.json"
        recovery.write_bytes(b'{"preserve":true}\n')
        (self.repo / "store-alias").symlink_to(store, target_is_directory=True)
        config = self.repo / "architrave.config.json"
        config.write_bytes(b'{"preserve":true}\n')
        (self.repo / "config-alias").symlink_to(config)
        hardlink = self.repo / "hardlink-alias"
        hardlink.hardlink_to(recovery)
        for output, original in (
            (self.repo / "store-alias/recovery.json", recovery),
            (self.repo / "config-alias", config),
            (hardlink, recovery),
        ):
            with self.subTest(output=output):
                before = original.read_bytes()
                result = subprocess.run(
                    [sys.executable, str(ROOT / "harness/architecture_adapter.py"), "index",
                     "--repo", str(self.repo), "--artifact", "architecture.json", "--output", str(output)],
                    capture_output=True, text=True,
                )
                self.assertEqual(2, result.returncode)
                self.assertEqual(before, original.read_bytes())
                self.assertIn("output cannot replace", result.stderr)

    def test_unsafe_output_is_refused_before_behavior_execution(self):
        artifact = self.artifact()
        artifact["behaviorScript"] = "missing-behavior.py"
        self.save(artifact)
        output = self.repo / ".architrave/runs/new/recovery.json"
        result = subprocess.run(
            [sys.executable, str(ROOT / "harness/architecture_adapter.py"), "verify",
             "--repo", str(self.repo), "--artifact", "architecture.json",
             "--java", TOOLS["java"], "--structurizr-lib", str(TOOLS["libraries"]),
             "--execute-behavior", "--output", str(output)],
            capture_output=True, text=True,
        )
        self.assertEqual(2, result.returncode)
        self.assertIn("output cannot replace", result.stderr)
        self.assertNotIn("missing-behavior.py", result.stderr)
        self.assertFalse(output.exists())

    def test_output_allows_separate_evidence_file(self):
        output = self.repo / "architecture-evidence.json"
        result = subprocess.run(
            [sys.executable, str(ROOT / "harness/architecture_adapter.py"), "context",
             "--repo", str(self.repo), "--artifact", "architecture.json", "--output", str(output)],
            capture_output=True, text=True,
        )
        self.assertEqual(2, result.returncode)
        packet = json.loads(output.read_text())
        self.assertEqual("synthetic-resource-behavior", packet["workPacket"]["taskId"])
        self.assertEqual("not verified", packet["status"])
        self.assertEqual("", result.stderr)

    def test_output_preserves_case_aliases_on_insensitive_filesystems(self):
        config = self.repo / "architrave.config.json"
        config.write_bytes(b'{"preserve":true}\n')
        if not (self.repo / "ARCHITRAVE.CONFIG.JSON").exists():
            self.skipTest("case-sensitive filesystem has no case alias")
        for original, alias in (
            (config, self.repo / "ARCHITRAVE.CONFIG.JSON"),
            (self.repo / "workspace.dsl", self.repo / "WORKSPACE.DSL"),
            (self.repo / "architecture.json", self.repo / "ARCHITECTURE.JSON"),
        ):
            with self.subTest(output=alias):
                before = original.read_bytes()
                result = subprocess.run(
                    [sys.executable, str(ROOT / "harness/architecture_adapter.py"), "index",
                     "--repo", str(self.repo), "--artifact", "architecture.json", "--output", str(alias)],
                    capture_output=True, text=True,
                )
                self.assertEqual(2, result.returncode)
                self.assertEqual(before, original.read_bytes())
                self.assertIn("output cannot replace", result.stderr)

    def test_aliased_dynamic_builtin_import_is_not_verified(self):
        with (self.repo / "resource_app/api.py").open("a") as stream:
            stream.write("\nfrom builtins import __import__ as load\nload('resource_app.notifications')\n")
        result = self.check()
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))

    def test_dynamic_facilities_and_aliases_cannot_establish_static_conformance(self):
        source = self.repo / "resource_app/api.py"
        original = source.read_text()
        declaration = self.artifact()["dependencyChecks"][0]
        for snippet in (
            "import runpy as loader\nloader.run_module('resource_app.notifications')",
            "from runpy import run_path as load\nload('resource_app/notifications.py')",
            "from pkgutil import resolve_name as load\nload('resource_app.notifications')",
            "import pkgutil as loader\nloader.get_loader('resource_app.notifications').load_module()",
            "from pkgutil import find_loader as load\nload('resource_app.notifications')",
            "import zipimport as loader\nloader.zipimporter('app.zip').load_module('resource_app.notifications')",
            "from zipimport import zipimporter as load\nload('app.zip')",
            "import imp as loader\nloader.load_source('notifications', 'resource_app/notifications.py')",
            "from imp import load_module as load\nload('notifications', None, 'resource_app/notifications.py', ())",
            "globals()['__builtins__']['__import__']('resource_app.notifications')",
            "__builtins__['__import__']('resource_app.notifications')",
            "load = __import__\nload('resource_app.notifications')",
            "key = '__import__'\nload = vars(__builtins__)[key]\nload('resource_app.notifications')",
            "getattr(__builtins__, '__import__')('resource_app.notifications')",
        ):
            with self.subTest(source=snippet):
                source.write_text(original + "\n" + snippet + "\n")
                result = dependency_check(self.repo, declaration, TOOLS["checker"])
                self.assertEqual("not verified", result["status"], result)
                self.assertIn("dynamic import", result["reason"])
                self.assertEqual(declaration["id"], result["id"])
                self.assertIn("resource_app/api.py", result["scope"]["files"])
                self.assertNotIn("exitCode", result)
        source.write_text(original)
        self.assertEqual("pass", dependency_check(self.repo, declaration, TOOLS["checker"])["status"])
        source.write_text(original + "\nfrom . import notifications\n")
        self.assertEqual("violation", dependency_check(self.repo, declaration, TOOLS["checker"])["status"])

    def test_long_command_has_no_implicit_deadline(self):
        workload = """
import json
import time
from exercise import exercise
start = time.monotonic()
iterations = 0
while time.monotonic() - start <= 61:
    observed = exercise()
    assert observed["status"] == "pass" and len(observed["checks"]) == 9, observed
    iterations += 1
print(json.dumps({"iterations": iterations, "seconds": time.monotonic() - start, "observed": observed}))
"""
        result = run([sys.executable, "-c", workload], self.repo)
        self.assertEqual(0, result.returncode, result.stderr)
        observed = json.loads(result.stdout)
        self.assertGreater(observed["seconds"], 60)
        self.assertGreater(observed["iterations"], 1)
        self.assertEqual("pass", observed["observed"]["status"])

    def test_checker_command_error_retains_packet_and_independent_claims(self):
        checker = str(self.repo / "missing-lint-imports")
        result = self.check(checker=checker, execute_behavior=True)
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))
        detail = result["claims"]["dependencyConformance"]["checks"][0]
        self.assertEqual(checker, detail["checker"]["executable"])
        self.assertEqual("api-boundary", detail["checker"]["contract"])
        self.assertTrue(detail["checker"]["configDigest"])
        self.assertIn("resource_app/api.py", detail["scope"]["files"])
        self.assertEqual([checker, "--version"], detail["command"])
        self.assertEqual("synthetic-resource-behavior", result["workPacket"]["taskId"])
        self.assertTrue(result["identity"]["manifest"]["workspace.dsl"])
        for name in ("modelValidity", "bindings", "contractCompatibility", "integratedBehavior"):
            self.assertEqual("pass", self.status(result, name), result["claims"][name])

    def test_denied_checker_identity_does_not_discard_packet(self):
        checker = self.repo / "denied-checker"
        checker.write_bytes(b"not an executable")
        checker.chmod(0)
        try:
            if os.access(checker, os.R_OK):
                self.skipTest("filesystem does not enforce the denied-read negative input")
            result = self.check(checker=str(checker), execute_behavior=True)
        finally:
            checker.chmod(0o600)
        self.assertEqual("not verified", result["status"])
        self.assertEqual("not verified", self.status(result, "dependencyConformance"))
        self.assertIsNone(result["toolIdentity"]["checkerDigest"])
        self.assertEqual("not verified", result["toolIdentity"]["checkerDigestObservation"]["status"])
        self.assertTrue(result["identity"]["manifest"])
        self.assertEqual("synthetic-resource-behavior", result["workPacket"]["taskId"])
        for name in ("modelValidity", "bindings", "contractCompatibility", "integratedBehavior"):
            self.assertEqual("pass", self.status(result, name))

    def test_parser_command_error_retains_known_parser_identity(self):
        java = str(self.repo / "missing-java")
        result = self.check(java=java)
        self.assertEqual("not verified", self.status(result, "modelValidity"))
        parser = result["claims"]["modelValidity"]["checker"]
        self.assertEqual(java, parser["java"])
        self.assertTrue(parser["helper"])
        self.assertIn("structurizr-dsl-5.0.2.jar", parser["libraries"])
        self.assertEqual([java, "-version"], result["claims"]["modelValidity"]["command"])
        self.assertTrue(result["identity"]["manifest"]["workspace.dsl"])
        observation = result["claims"]["contractCompatibility"]["observations"]
        self.assertEqual("pass", observation["status"])

    def test_unavailable_git_retains_content_identity_and_check_results(self):
        environment = dict(os.environ, PATH="")
        result = subprocess.run(
            [sys.executable, str(ROOT / "harness/architecture_adapter.py"), "verify",
             "--repo", str(self.repo), "--artifact", "architecture.json",
             "--java", TOOLS["java"], "--structurizr-lib", str(TOOLS["libraries"]),
             "--import-linter", TOOLS["checker"], "--execute-behavior"],
            env=environment, capture_output=True, text=True,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        packet = json.loads(result.stdout)
        self.assertIsNone(packet["identity"]["base"])
        self.assertEqual("not verified", packet["identity"]["baseObservation"]["status"])
        self.assertTrue(packet["identity"]["candidate"])
        self.assertEqual("pass", packet["claims"]["integratedBehavior"]["status"])

    def test_complete_parser_classpath_rejects_extras_changes_and_absence(self):
        libraries = Path(self.temporary) / "structurizr-lib"
        shutil.copytree(TOOLS["libraries"], libraries)
        control = self.check(libraries=libraries, action="index")
        self.assertEqual("pass", control["status"])
        extra = libraries / "000-shadow.jar"
        shutil.copyfile(libraries / "structurizr-core-5.0.2.jar", extra)
        changed = libraries / "jackson-annotations-2.20.jar"
        changed_bytes = changed.read_bytes()
        missing = libraries / "groovy-jsr223-3.0.25.jar"
        missing_bytes = missing.read_bytes()
        for modification in ("extra", "modified", "missing"):
            with self.subTest(modification=modification):
                if modification == "modified":
                    extra.unlink()
                    with zipfile.ZipFile(changed, "a") as archive:
                        archive.comment = b"unqualified distribution identity"
                elif modification == "missing":
                    changed.write_bytes(changed_bytes)
                    missing.unlink()
                result = self.check(libraries=libraries, action="index")
                validity = result["claims"]["modelValidity"]
                self.assertEqual("not verified", validity["status"])
                self.assertIn("classpath", validity["reason"])
                self.assertNotEqual(
                    validity["checker"]["qualifiedLibrariesDigest"], validity["checker"]["librariesDigest"])
                self.assertEqual({}, result["index"])
        missing.write_bytes(missing_bytes)
        restored = self.check(libraries=libraries, action="index")
        self.assertEqual("pass", restored["status"])
        self.assertEqual(control["index"], restored["index"])
        self.assertEqual(control["toolIdentity"], restored["toolIdentity"])

    def test_malformed_artifact_fails_explicitly_before_tools(self):
        artifact = self.artifact()
        artifact["model"] = []
        self.save(artifact)
        with self.assertRaisesRegex(ValueError, "model must be an object"):
            self.check()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--java", required=True)
    parser.add_argument("--structurizr-lib", type=Path, required=True)
    parser.add_argument("--import-linter", required=True)
    args, remainder = parser.parse_known_args()
    TOOLS.update(java=args.java, libraries=args.structurizr_lib, checker=args.import_linter)
    unittest.main(argv=[sys.argv[0], *remainder], verbosity=2)
