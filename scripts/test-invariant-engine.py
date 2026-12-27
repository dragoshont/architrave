#!/usr/bin/env python3

from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))

from architrave_runtime import RunStore, RuntimeFailure

_fixture_add_task = RunStore.add_task
RunStore.add_task = lambda self, run_id, task, actor="coordinator": _fixture_add_task(
    self, run_id, {"pushback": "KEEP:test fixture", **task}, actor)
from invariant_engine import cli, evaluate, load_config


class InvariantEngineTests(unittest.TestCase):
    def adopted_coverage_case(self, kind="gap", engine_source=None):
        self.config = {"invariants": {"forbiddenDependencies": [
            {"from": "src/core/**/*.py", "to": "forbidden"}]}}
        if kind in {"clean", "violation", "mixed", "unreadable"}:
            source = self.repo / "src/core/scope.py"
            source.write_bytes(b"\x00" if kind == "unreadable" else
                b"import forbidden\n" if kind in {"violation", "mixed"} else b"import safe\n")
        if kind == "mixed":
            self.config["invariants"]["forbiddenDependencies"].append(
                {"from": "src/missing/**/*.py", "to": "forbidden"})
        self.write_config()
        (self.repo / ".gitignore").write_text(".architrave/\n", encoding="utf-8")
        for argv in [["git", "init", "-q"], ["git", "config", "user.email", "fixture@example.invalid"],
                     ["git", "config", "user.name", "Invariant Fixture"], ["git", "add", "."],
                     ["git", "commit", "-qm", "coverage fixture"]]:
            subprocess.run(argv, cwd=self.repo, check=True, capture_output=True)
        self.store = RunStore(self.repo)
        state = self.store.create(run_id="coverage", goal="Preserve required invariant coverage",
            outcome="Required coverage is verified without blocking independent work",
            autonomy_scope="approved-program",
            policy_allow=[{"scope": "tracker:fixture", "operations": ["update"]}],
            criteria=[{"id": "INV", "description": "Required scope is checked", "scope": "repository",
                       "risk": "R0", "verificationType": "deterministic", "blocking": True}])
        for task_id, dependencies in [("invariants-check", []), ("independent", []),
                                      ("dependent", ["invariants-check"])]:
            self.store.add_task(state["runId"], {"id": task_id, "objective": task_id,
                "workerProfile": "shell", "risk": "R0", "acceptanceCriteria": ["INV"],
                "dependencies": dependencies})
        self.store.start_task("coverage", "invariants-check", worker_id="check-owner")
        self.store.finish_worker("coverage", "invariants-check", worker_id="check-owner", status="FINISHED")
        engine = ROOT / "harness/invariant_engine.py"
        if engine_source is not None:
            engine = self.store.run_dir("coverage") / "invariant_engine.py"
            engine.write_text(engine_source, encoding="utf-8")
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(ROOT / "harness")
        observed = subprocess.run([sys.executable, str(engine), "--repo", str(self.repo),
            "--run-id", "coverage", "--task-id", "invariants-check"],
            capture_output=True, text=True, env=environment, check=False)
        self.assertIn(observed.returncode, {0, 1, 2}, observed.stderr)
        self.assertTrue(observed.stdout, observed.stderr)
        result = json.loads(observed.stdout)
        state = self.store.load("coverage")
        [gate] = state["gateResults"]
        [artifact] = [a for a in state["artifacts"] if a["producer"] == "invariant"]
        receipt = self.store.repository / artifact["path"]
        persisted = json.loads(receipt.read_text(encoding="utf-8"))
        for key, value in result.items():
            self.assertEqual(value, persisted[key])
        original_receipt = receipt.read_bytes()
        admission = "admitted"
        try:
            self.store.start_task("coverage", "independent", worker_id="independent-owner")
        except RuntimeFailure as error:
            admission = error.code
        self.assertEqual(original_receipt, receipt.read_bytes())
        return {"case": kind, "engineStatus": result["status"], "exitCode": observed.returncode,
            "violations": [item["code"] for item in result["violations"]],
            "coverageGaps": [item["code"] for item in result.get("coverageGaps", [])],
            "gateStatus": gate["status"], "runStatus": state["status"],
            "independentAdmission": admission, "criterionStatus": state["acceptanceCriteria"][0]["status"],
            "receiptSha256": hashlib.sha256(original_receipt).hexdigest()}

    def test_coverage_gap_is_blocked_without_terminal_failure(self):
        row = self.adopted_coverage_case()
        self.assertEqual(("not_verified", 2, "BLOCKED", "RUNNING", "admitted", "UNTESTED"),
            (row["engineStatus"], row["exitCode"], row["gateStatus"], row["runStatus"],
             row["independentAdmission"], row["criterionStatus"]))
        self.assertEqual([], row["violations"])
        self.assertEqual(["REQUIRED_SCOPE_EMPTY"], row["coverageGaps"])
        with self.assertRaises(RuntimeFailure):
            self.store.complete_task("coverage", "invariants-check", evidence_refs=["gate:invariants-coverage"])

    def test_unreadable_required_scope_remains_blocked(self):
        row = self.adopted_coverage_case("unreadable")
        self.assertEqual(("not_verified", 2, "BLOCKED", "admitted"),
            (row["engineStatus"], row["exitCode"], row["gateStatus"], row["independentAdmission"]))
        self.assertEqual(["SOURCE_NOT_CHECKED"], row["coverageGaps"])

    def test_known_violation_with_coverage_gap_still_fails(self):
        row = self.adopted_coverage_case("mixed")
        self.assertEqual(("fail", 1, "FAIL", "FAILED", "RUN_TERMINAL"),
            (row["engineStatus"], row["exitCode"], row["gateStatus"], row["runStatus"],
             row["independentAdmission"]))
        self.assertEqual(["FORBIDDEN_DEPENDENCY"], row["violations"])
        self.assertEqual(["REQUIRED_SCOPE_EMPTY"], row["coverageGaps"])

    def test_coverage_gap_preserves_permission_dependency_and_uncertainty_holds(self):
        row = self.adopted_coverage_case()
        self.assertEqual("BLOCKED", row["gateStatus"])
        with self.assertRaises(RuntimeFailure) as dependent:
            self.store.start_task("coverage", "dependent", worker_id="dependent-owner")
        self.assertEqual("TASK_NOT_READY", dependent.exception.code)
        self.store.add_task("coverage", {"id": "denied", "objective": "No edit grant",
            "workerProfile": "shell", "mutablePaths": ["README.md"], "risk": "R0", "acceptanceCriteria": ["INV"]})
        with self.assertRaises(RuntimeFailure) as denied:
            self.store.start_task("coverage", "denied", worker_id="denied-owner")
        self.assertEqual("MUTATION_DENIED", denied.exception.code)
        self.store.add_task("coverage", {"id": "uncertain", "objective": "Unknown external outcome",
            "workerProfile": "shell", "risk": "R0", "acceptanceCriteria": ["INV"],
            "sideEffect": {"operation": "update", "target": "tracker:fixture"}})
        self.store.start_task("coverage", "uncertain", worker_id="uncertain-owner")
        self.store.finish_worker("coverage", "uncertain", worker_id="uncertain-owner", status="FAILED")
        self.store.recover_workers("coverage")
        with self.assertRaises(RuntimeFailure):
            self.store.start_task("coverage", "uncertain", worker_id="duplicate-owner",
                                  retry_hypothesis="Missing evidence is not reconciliation")
        uncertain = next(t for t in self.store.load("coverage")["tasks"] if t["id"] == "uncertain")
        self.assertEqual("UNCERTAIN", uncertain["sideEffect"]["state"])
        self.assertEqual("WAITING_RESOURCE", uncertain["status"])

    def test_coverage_scope_escape_is_still_rejected(self):
        self.config = {"invariants": {"forbiddenDependencies": [{"from": "../outside/*.py", "to": "forbidden"}]}}
        self.write_config()
        observed = subprocess.run([sys.executable, str(ROOT / "harness/invariant_engine.py"),
            "--repo", str(self.repo)], capture_output=True, text=True)
        self.assertEqual(1, observed.returncode)
        self.assertEqual("PATH_ESCAPE", json.loads(observed.stderr)["error"]["code"])

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name)
        (self.repo / "src/core").mkdir(parents=True)
        (self.repo / "src/providers").mkdir(parents=True)
        (self.repo / "README.md").write_text("# Fixture\n", encoding="utf-8")
        self.config = {
            "invariants": {
                "requiredFiles": ["README.md"],
                "forbiddenPatterns": [{"pattern": "FORBIDDEN", "paths": ["src/**/*.ts"]}],
                "forbiddenDependencies": [{"from": "src/core/**/*.ts", "to": "src/providers/**"}],
            },
            "evaluation": {"controlAudit": True},
            "applyTo": ["src/**/*.tsx"],
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_config(self) -> None:
        (self.repo / "architrave.config.json").write_text(json.dumps(self.config), encoding="utf-8")

    def codes(self) -> list[str]:
        return [item["code"] for item in evaluate(self.repo, self.config)["violations"]]

    def test_clean_repository_passes(self) -> None:
        (self.repo / "src/core/clean.ts").write_text("export const value = 1;\n", encoding="utf-8")
        self.assertEqual("pass", evaluate(self.repo, self.config)["status"])

    def test_required_file_and_forbidden_pattern_fail(self) -> None:
        (self.repo / "README.md").unlink()
        (self.repo / "src/core/bad.ts").write_text("const value = 'FORBIDDEN';\n", encoding="utf-8")
        codes = self.codes()
        self.assertIn("REQUIRED_FILE_MISSING", codes)
        self.assertIn("FORBIDDEN_PATTERN", codes)

    def test_relative_dependency_is_resolved_against_source(self) -> None:
        (self.repo / "src/core/dependency.ts").write_text("import { x } from '../providers/x';\n", encoding="utf-8")
        result = evaluate(self.repo, self.config)
        violation = next(item for item in result["violations"] if item["code"] == "FORBIDDEN_DEPENDENCY")
        self.assertEqual("src/providers/x", violation["resolved"])

    def test_python_import_forms_are_attributed_to_imported_module(self) -> None:
        self.config["invariants"]["forbiddenDependencies"] = [
            {"from": "src/core/**/*.py", "to": "forbidden.module"}
        ]
        (self.repo / "src/core/import_module.py").write_text(
            "import forbidden.module\n", encoding="utf-8"
        )
        (self.repo / "src/core/import_value.py").write_text(
            "from forbidden.module import value\n", encoding="utf-8"
        )

        violations = [
            item
            for item in evaluate(self.repo, self.config)["violations"]
            if item["code"] == "FORBIDDEN_DEPENDENCY"
        ]
        self.assertEqual(2, len(violations))
        self.assertEqual(
            {"forbidden.module"},
            {item["dependency"] for item in violations},
        )

    def test_required_boundary_denies_unknown_import(self) -> None:
        self.config["invariants"]["requiredBoundaries"] = [
            {"path": "src/core/**/*.ts", "allowedImports": ["src/core/**", "safe-package"]}
        ]
        (self.repo / "src/core/boundary.ts").write_text("import value from 'unsafe-package';\n", encoding="utf-8")
        self.assertIn("BOUNDARY_IMPORT_DENIED", self.codes())

    def test_control_audit_detects_dead_controls(self) -> None:
        (self.repo / "src/view.tsx").write_text("export const View = () => <a href=\"#\">Open</a>;\n", encoding="utf-8")
        result = evaluate(self.repo, self.config)
        violation = next(item for item in result["violations"] if item["code"] == "DEAD_CONTROL")
        self.assertEqual("placeholder-link", violation["kind"])

    def test_invalid_regex_fails_explicitly(self) -> None:
        self.config["invariants"]["forbiddenPatterns"] = [{"pattern": "[", "paths": ["src/**"]}]
        with self.assertRaisesRegex(RuntimeFailure, "invalid forbidden regex"):
            evaluate(self.repo, self.config)

    def test_config_loader_rejects_non_object(self) -> None:
        (self.repo / "architrave.config.json").write_text("[]\n", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeFailure, "JSON object"):
            load_config(self.repo)

    def test_declared_invariants_block_run_until_recorded_pass(self) -> None:
        (self.repo / "src/core/clean.ts").write_text("export const value = 1;\n", encoding="utf-8")
        self.write_config()
        (self.repo / ".gitignore").write_text(".architrave/\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "architrave@example.invalid"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "Architrave Test"], cwd=self.repo, check=True)
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=self.repo, check=True)
        store = RunStore(self.repo)
        state = store.create(
            goal="Enforce declared invariants.",
            outcome="The invariant gate passes.",
            criteria=[
                {
                    "id": "INV-001",
                    "description": "Declared invariants pass.",
                    "scope": "repository",
                    "risk": "R0",
                    "verificationType": "deterministic",
                    "status": "UNTESTED",
                    "evidenceRefs": [],
                    "blocking": True,
                }
            ],
        )
        verifying, completed = store.verify(state["runId"])
        self.assertFalse(completed)
        self.assertEqual("VERIFYING", verifying["status"])
        self.assertEqual(0, cli(["--repo", str(self.repo), "--run-id", state["runId"]]))
        store.set_criterion(state["runId"], "INV-001", "PASS", [f"gate:invariants-{state['runId']}"])
        completed_state, completed = store.verify(state["runId"])
        self.assertTrue(completed)
        self.assertEqual("COMPLETED", completed_state["status"])

    def test_invariant_gate_name_without_invariant_provenance_cannot_pass(self) -> None:
        (self.repo / "src/core/clean.ts").write_text("export const value = 1;\n", encoding="utf-8")
        self.write_config()
        (self.repo / ".gitignore").write_text(".architrave/\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "architrave@example.invalid"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "Architrave Test"], cwd=self.repo, check=True)
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=self.repo, check=True)
        store = RunStore(self.repo)
        state = store.create(
            goal="Reject spoofed invariant gates.",
            outcome="Only invariant-engine evidence satisfies policy.",
            criteria=[
                {
                    "id": "INV-001",
                    "description": "Invariant engine passes.",
                    "scope": "repository",
                    "risk": "R0",
                    "verificationType": "deterministic",
                    "status": "UNTESTED",
                    "evidenceRefs": [],
                    "blocking": True,
                }
            ],
        )
        note = store.run_dir(state["runId"]) / "spoof.json"
        note.write_text('{"status":"pass","exitCode":0,"command":"spoof"}\n', encoding="utf-8")
        store._record_deterministic_result(
            state["runId"],
            artifact_id="spoofed-deterministic",
            path=note.relative_to(store.repository).as_posix(),
            evidence_refs=[],
        )
        store.record_gate(
            state["runId"],
            gate_id=f"invariants-{state['runId']}",
            task_id=None,
            gate_type="deterministic",
            status="PASS",
            evidence_refs=["artifact:spoofed-deterministic"],
        )
        store.set_criterion(state["runId"], "INV-001", "PASS", [f"gate:invariants-{state['runId']}"])
        verifying, completed = store.verify(state["runId"])
        self.assertFalse(completed)
        self.assertEqual("VERIFYING", verifying["status"])


def coverage_replay(output: Path) -> None:
    refs = {
        "8867-control": "8867b0781ff081e588ab323f6709d474a74f8672",
        "frozen95": "1bc4359d0134281c282c958f856fdad154cf485e",
        "parent": "d4225be8f868dcc65015b71c63bbd7fd12f1cbac",
    }
    sources = {arm: subprocess.check_output(["git", "show", f"{ref}:harness/invariant_engine.py"],
                                            cwd=ROOT, text=True) for arm, ref in refs.items()}
    assert sources["frozen95"] == sources["parent"]
    rows = []
    for arm, source in [*sources.items(), ("corrected", None)]:
        for kind in ["gap", "clean", "violation", "mixed", "unreadable"]:
            case = InvariantEngineTests()
            case.setUp()
            try:
                row = case.adopted_coverage_case(kind, source)
                if kind in {"violation", "mixed"}:
                    assert (row["engineStatus"], row["gateStatus"], row["exitCode"],
                            row["runStatus"], row["independentAdmission"]) == (
                        "fail", "FAIL", 1, "FAILED", "RUN_TERMINAL")
                elif kind == "clean" or arm == "8867-control":
                    assert (row["engineStatus"], row["gateStatus"], row["exitCode"],
                            row["independentAdmission"]) == ("pass", "PASS", 0, "admitted")
                elif arm == "corrected":
                    assert (row["engineStatus"], row["gateStatus"], row["exitCode"],
                            row["runStatus"], row["independentAdmission"]) == (
                        "not_verified", "BLOCKED", 2, "RUNNING", "admitted")
                else:
                    assert (row["engineStatus"], row["gateStatus"], row["exitCode"],
                            row["runStatus"], row["independentAdmission"]) == (
                        "not_verified", "FAIL", 2, "FAILED", "RUN_TERMINAL")
                rows.append({"arm": arm, **row})
            finally:
                case.tearDown()
    output.write_text(json.dumps({
        "refs": refs, "sourceSha256": {arm: hashlib.sha256(source.encode()).hexdigest()
                                       for arm, source in sources.items()},
        "method": "Exact pinned producer/consumer CLI modules with shared unchanged Run APIs and matched scoped graph",
        "environment": {"python": sys.version.split()[0], "platform": sys.platform},
        "limitations": "Source/CLI admission evidence, not installed host or full frozen-binary qualification; no effects replayed",
        "cases": rows,
    }, indent=2) + "\n", encoding="utf-8")
    print("PASS 20 matched Run/CLI coverage cases across original, frozen, parent and corrected source")


if __name__ == "__main__":
    if "--coverage-replay" in sys.argv:
        import argparse
        parser = argparse.ArgumentParser(description="Matched invariant coverage producer/consumer regression")
        parser.add_argument("--coverage-replay", action="store_true")
        parser.add_argument("--output", type=Path, required=True)
        coverage_replay(parser.parse_args().output)
    else:
        unittest.main(verbosity=2)