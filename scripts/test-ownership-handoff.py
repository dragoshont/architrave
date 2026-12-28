#!/usr/bin/env python3
"""Issue #94: real neutral source/oracle, Run transactions, simulated SDK only."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "benchmarks/fixtures/ownership-handoff"
sys.path.insert(0, str(ROOT / "harness"))
from architrave_runtime import RunStore, RuntimeFailure, find_task, sha256_file
from native_host import actionable_routes, blocker_routes, routed_dispatch
from workspaces import WorkspaceManager

STARTUP_FIX = """from .config import CONFIG
from .plugins import load


def start():
    return load()
"""
RECOVERY_FIX = """def execute(grant, now):
    if grant["operation"] != "execute" or grant["expires_at"] <= now:
        raise PermissionError("execution grant expired or out of scope")
    return "executed"


def recover(original_grant, recovery_grant, now):
    if recovery_grant["operation"] != "recover" or recovery_grant["expires_at"] <= now:
        raise PermissionError("recovery grant expired or out of scope")
    return "recovered"
"""


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                          check=True).stdout.strip()


def source_hashes(repo):
    return {path.relative_to(repo).as_posix(): sha256_file(path)
            for path in repo.rglob("*") if path.is_file()
            and path.relative_to(repo).parts[0] not in {".git", ".architrave"}
            and "__pycache__" not in path.parts}


class Scenario:
    def __init__(self, case="startup", *, grant=True, owner=True):
        self.temp = tempfile.TemporaryDirectory(prefix="architrave handoff ")
        self.repo = Path(self.temp.name) / "neutral"
        shutil.copytree(FIXTURE, self.repo)
        self.case = case
        if case == "recovery":
            (self.repo / "a/start.py").write_text(STARTUP_FIX, encoding="utf-8")
        (self.repo / "architrave.config.json").write_text(json.dumps({
            "kind": "knowledge", "test": f'"{sys.executable}" -B oracle.py {case}',
            "workers": {"maxParallel": 3},
        }), encoding="utf-8")
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        git(self.repo, "config", "user.name", "Fixture")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "identical neutral fixture")
        self.baseline = git(self.repo, "rev-parse", "HEAD")
        self.tree = git(self.repo, "rev-parse", "HEAD^{tree}")
        self.inputs = source_hashes(self.repo)
        self.store = RunStore(self.repo)
        self.run = "ownership"
        self.store.create(
            run_id=self.run, goal="Scoped ownership handoff",
            outcome="Integrated startup and separately authorized recovery",
            autonomy_scope="approved-program",
            policy_allow=[{"scope": "repository", "operations": ["edit"]}] if grant else [],
            criteria=[{"id": criterion, "description": "Independent neutral oracle passes",
                       "scope": "fixture", "risk": "R0", "verificationType": "deterministic",
                       "status": "UNTESTED", "evidenceRefs": [], "blocking": True}
                      for criterion in (("FIX", "STARTUP") if case == "recovery" else ("FIX",))],
        )
        self.add_task("integrate-b", ["b/**"])
        self.add_task("independent-b", ["b/**"])
        if owner:
            self.add_task("component-a", ["a/**"], criterion="STARTUP" if case == "recovery" else "FIX")
        self.observations = {}
        self.pipes = []
        self.oracle_executions = 0

    def close(self):
        for process in self.pipes:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()
        self.temp.cleanup()

    def add_task(self, task_id, paths, criterion="FIX"):
        self.store.add_task(self.run, {
            "id": task_id, "objective": f"Own exactly {paths}; preserve independent work.",
            "workerProfile": "native", "acceptanceCriteria": [criterion], "risk": "R0",
            "mutablePaths": paths, "maxAttempts": 3, "pushback": "KEEP: scoped regression",
            "workPacket": {"execution": None, "budget": {
                "timeoutSeconds": 60, "maxTurns": 8, "maxOutputBytes": 8192}},
        })

    def oracle(self, case=None, workspace=None):
        self.oracle_executions += 1
        return subprocess.run([sys.executable, "-B", "oracle.py", case or self.case],
                              cwd=workspace or self.repo, capture_output=True, text=True, timeout=30)

    def dispatch(self, task_id, text, *, route=None, action=None):
        process = subprocess.Popen([sys.executable, str(ROOT / "harness/native_host.py")],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        self.pipes.append(process)

        def send(frame):
            process.stdin.write(json.dumps(frame) + "\n")
            process.stdin.flush()

        def receive():
            line = process.stdout.readline()
            if not line:
                raise AssertionError(f"native pipe ended: {process.stderr.read()}")
            return json.loads(line)

        request = {"repo": str(self.repo), "action": "dispatch", "runId": self.run,
                   "taskId": task_id, "owner": "simulated-sdk:neutral"}
        if route is not None:
            request["routedBlocker"] = route
        send(request)
        prepared = receive()
        if prepared["status"] == "failed":
            process.stdin.close()
            process.wait(timeout=30)
            return prepared
        if prepared["status"] != "prepared":
            raise AssertionError(prepared)
        host_id = f"simulated-sdk:{task_id}:{prepared['binding']['workerId']}"
        send({"status": "admitted", "hostTaskId": host_id})
        bound = receive()
        if bound["status"] != "bound":
            raise AssertionError(bound)
        if action:
            workspace = Path(find_task(self.store.load(self.run), task_id)["workspace"])
            action(workspace)
        send({"hostTaskId": host_id, "hostStatus": "completed", "text": text,
              "cancellationConfirmed": True, "removalConfirmed": True})
        result = receive()
        process.stdin.close()
        code = process.wait(timeout=30)
        if code:
            raise AssertionError(result)
        return result

    def report_defect(self):
        failure = self.oracle()
        if failure.returncode == 0:
            raise AssertionError("original fault did not reproduce")
        self.observations["detectedLocal"] = time.monotonic()
        path = "a/start.py" if self.case == "startup" else "a/recovery.py"
        blocker = {
            "path": path,
            "requirement": ("configuration must precede plugin startup" if self.case == "startup"
                            else "fresh recovery must not renew expired execution authority"),
            "evidence": failure.stderr.splitlines()[-1],
            "remedy": ("import configuration before plugin" if self.case == "startup"
                       else "validate the separately scoped recovery grant"),
        }
        self.observations["failure"] = {"exitCode": failure.returncode, "stderr": failure.stderr}
        self.blocker_text = "ARCHITRAVE-BLOCKER " + json.dumps(blocker)
        result = self.dispatch("integrate-b", self.blocker_text)
        [route] = result["result"]["ownership"]["blockers"]
        return route

    def independent(self):
        result = {}

        def execute(workspace):
            completed = subprocess.run([sys.executable, "-B", "b/independent.py"], cwd=workspace,
                                       capture_output=True, text=True, check=True, timeout=30)
            if completed.stdout.strip() != "42":
                raise AssertionError(completed.stdout)
            result["output"] = completed.stdout.strip()

        self.dispatch("independent-b", "Independent B calculation observed; not product acceptance.",
                      action=execute)
        return result

    def fix(self, workspace):
        path, source = (("a/start.py", STARTUP_FIX) if self.case == "startup"
                        else ("a/recovery.py", RECOVERY_FIX))
        (workspace / path).write_text(source, encoding="utf-8")

    def gate_and_complete(self, task_id, recipe="test"):
        gate = self.store.execute_gate(self.run, task_id, recipe=recipe)
        if gate["status"] != "PASS":
            raise AssertionError(gate)
        self.store.resume(self.run)
        for criterion in find_task(self.store.load(self.run), task_id)["acceptanceCriteria"]:
            self.store.set_criterion(self.run, criterion, "PASS", [gate["gateRef"]])
        self.store.complete_task(self.run, task_id, evidence_refs=[gate["gateRef"]])
        return gate

    def return_initial_owner(self):
        # Only startup was accepted. Late recovery acceptance is deliberately not inferred.
        self.dispatch("component-a", "Startup producer returned; recovery has not been checked.")
        config = self.repo / "architrave.config.json"
        original = config.read_text(encoding="utf-8")
        value = json.loads(original)
        value["test"] = f'"{sys.executable}" -B oracle.py startup'
        config.write_text(json.dumps(value), encoding="utf-8")
        self.gate_and_complete("component-a")
        config.write_text(original, encoding="utf-8")
        self.store.resume(self.run)

    def receipt_summary(self):
        state = self.store.load(self.run)
        return {
            "revision": state["revision"],
            "workers": [{"id": worker["id"], "taskId": worker["taskId"],
                         "status": worker["status"], "routedBlocker": worker.get("routedBlocker"),
                         "acknowledgement": worker.get("routeAcknowledgement")}
                        for worker in state["workers"]],
            "events": [{"sequence": event.get("sequence"), "type": event["type"],
                        "timestamp": event.get("timestamp"), "taskId": event.get("taskId"),
                        "payload": event["payload"]}
                       for event in self.store.events(self.run)],
            "routes": blocker_routes(self.store, state),
            "acceptance": state["acceptanceCriteria"],
            "artifacts": [{"id": artifact["id"], "sha256": artifact["sha256"], "kind": artifact["kind"],
                           "content": json.loads((self.repo / artifact["path"]).read_text(encoding="utf-8"))}
                          for artifact in state["artifacts"]
                          if (self.repo / artifact["path"]).suffix == ".json"],
        }


def trial(case, arm):
    scenario = Scenario(case)
    started = time.monotonic()
    local = {}
    try:
        if case == "recovery":
            scenario.return_initial_owner()
        route = scenario.report_defect()
        local["detected"] = scenario.observations["detectedLocal"] - started
        local["reported"] = time.monotonic() - started
        independent = scenario.independent()
        initial = route["route"]
        owner_task = "component-a"
        if case == "recovery" and arm != "baseline":
            scenario.add_task("component-a-correction", ["a/**"])
            owner_task = "component-a-correction"
            [route] = blocker_routes(scenario.store, scenario.store.load(scenario.run))
        held = None
        gate = None
        candidate_check = None
        integration_hold = None
        if arm == "guarded" and route["route"] != "dispatch-owner":
            try:
                routed_dispatch(scenario.store, scenario.store.load(scenario.run),
                                owner_task, route["fingerprint"])
            except RuntimeFailure as error:
                held = {"code": error.code, "route": route["route"], "details": error.details}
            else:
                raise AssertionError("ambiguous ownership was unexpectedly admitted")
        elif arm != "baseline":
            def fix(workspace):
                nonlocal candidate_check
                local["admitted"] = time.monotonic() - started
                scenario.fix(workspace)
                local["fixed"] = time.monotonic() - started
                check = scenario.oracle(workspace=workspace)
                candidate_check = {"exitCode": check.returncode, "stdout": check.stdout,
                                   "stderr": check.stderr}
                if check.returncode:
                    raise AssertionError(candidate_check)

            fingerprint = route["fingerprint"] if arm == "guarded" else None
            text = (f"ARCHITRAVE-ROUTED {fingerprint} resolved" if fingerprint else
                    "Manual coordinator handback; not a routed acknowledgement.")
            result = scenario.dispatch(owner_task, text, route=fingerprint, action=fix)
            local["handedBack"] = time.monotonic() - started
            if result["status"] != "ok":
                raise AssertionError(result)
            if arm == "guarded":
                if result["result"]["ownership"]["routed"]["status"] != "handed-back":
                    raise AssertionError(result)
                if scenario.store.load(scenario.run)["acceptanceCriteria"][0]["status"] != "UNTESTED":
                    raise AssertionError("handback was falsely accepted")
            try:
                integration = WorkspaceManager(scenario.repo).integrate(scenario.run, owner_task)
            except RuntimeFailure as error:
                if error.code != "CANDIDATE_SOURCE_STALE":
                    raise
                integration_hold = {"code": error.code, "message": str(error),
                                    "caller": "WorkspaceManager.integrate -> collect"}
            else:
                if integration["status"] != "integrated":
                    raise AssertionError(integration)
                gate = scenario.gate_and_complete(owner_task)
                local["accepted"] = time.monotonic() - started
        final = scenario.oracle()
        changed = sorted(path for path, digest in source_hashes(scenario.repo).items()
                         if scenario.inputs.get(path) != digest)
        expected = ["a/start.py"] if case == "startup" else ["a/recovery.py"]
        if changed != (expected if gate else []):
            raise AssertionError(f"write scope changed: {changed}")
        if (final.returncode == 0) != bool(gate):
            raise AssertionError("oracle and accepted correction disagree")
        return {
            "case": case, "arm": arm, "fixtureTree": scenario.tree, "inputs": scenario.inputs,
            "initialRoute": initial, "routeAfterCorrection": route["route"],
            "held": held, "fault": scenario.observations["failure"],
            "independent": independent, "changedPaths": changed,
            "candidateOracle": candidate_check, "integrationHold": integration_hold,
            "completed": bool(gate), "oracle": {"exitCode": final.returncode,
                                                "stdout": final.stdout, "stderr": final.stderr},
            "gate": gate, "localElapsedSeconds": local, "modelCost": None,
            "oracleExecutions": scenario.oracle_executions,
            "receipt": scenario.receipt_summary(),
        }
    finally:
        scenario.close()


class OwnershipHandoffTests(unittest.TestCase):
    def assert_integrated_owner(self, result, task_id):
        self.assertEqual(0, result["candidateOracle"]["exitCode"])
        self.assertTrue(result["completed"])
        self.assertEqual(0, result["oracle"]["exitCode"])
        self.assertIsNone(result["integrationHold"])
        self.assertIsNone(result["held"])
        self.assertEqual({"output": "42"}, result["independent"])
        [route] = result["receipt"]["routes"]
        self.assertEqual(("integrated", "redispatch-origin"), (route["status"], route["route"]))
        [assignment] = route["assignedAttempts"]
        self.assertEqual(task_id, assignment["taskId"])
        self.assertEqual("resolved", route["acknowledgement"]["outcome"])
        self.assertEqual(assignment["attemptId"], route["acknowledgement"]["attemptId"])
        self.assertEqual(task_id, route["acceptance"]["taskId"])
        self.assertEqual([result["gate"]["gateRef"]], route["acceptance"]["gateRefs"])
        self.assertEqual("PASS", next(criterion["status"]
                                     for criterion in result["receipt"]["acceptance"]
                                     if criterion["id"] == "FIX"))
        [owner] = [artifact for artifact in result["receipt"]["artifacts"]
                   if artifact["kind"] == "worker-result"
                   and artifact["content"]["binding"]["workerId"] == assignment["attemptId"]]
        self.assertEqual(result["changedPaths"], owner["content"]["changedPaths"])
        [finished] = [event for event in result["receipt"]["events"]
                      if event["type"] == "worker.finished"
                      and event["payload"].get("workerId") == assignment["attemptId"]]
        self.assertEqual(task_id, finished["taskId"])
        self.assertEqual(owner["id"], finished["payload"]["artifactId"])
        self.assertEqual(owner["sha256"], finished["payload"]["artifactSha256"])
        self.assertFalse(any(event["type"] == "artifact.recorded"
                             and event["payload"].get("artifactId") == owner["id"]
                             for event in result["receipt"]["events"]))

    def test_startup_fix_integrates_actual_oracle_and_atomic_native_receipt(self):
        result = trial("startup", "guarded")
        self.assert_integrated_owner(result, "component-a")
        self.assertEqual(["a/start.py"], result["changedPaths"])

    def test_late_guarded_recovery_preserves_stale_grant_denial_and_integrates(self):
        result = trial("recovery", "guarded")
        self.assertEqual("coordinator-reopen", result["initialRoute"])
        self.assertEqual("dispatch-owner", result["routeAfterCorrection"])
        self.assert_integrated_owner(result, "component-a-correction")
        self.assertEqual(["a/recovery.py"], result["changedPaths"])
        self.assertEqual(["integrated-startup", "stale-execution-denied", "fresh-recovery",
                          "expired-recovery-denied", "wrong-scope-recovery-denied"],
                         json.loads(result["oracle"]["stdout"])["checks"])

    def test_late_unaccepted_owner_keeps_correction_ambiguous_without_false_completion(self):
        scenario = Scenario("recovery")
        try:
            scenario.dispatch("component-a", "Producer returned, but startup has not been accepted.")
            route = scenario.report_defect()
            scenario.add_task("component-a-correction", ["a/**"])
            [held] = blocker_routes(scenario.store, scenario.store.load(scenario.run))
            self.assertEqual("coordinator-ambiguous", held["route"])
            self.assertCountEqual(["component-a", "component-a-correction"], held["candidates"])
            before = source_hashes(scenario.repo)
            denied = scenario.dispatch("component-a-correction", "must not execute",
                                       route=route["fingerprint"])
            self.assertEqual("failed", denied["status"])
            self.assertEqual(before, source_hashes(scenario.repo))
            state = scenario.store.load(scenario.run)
            self.assertEqual("WAITING_RESOURCE", find_task(state, "component-a")["status"])
            self.assertEqual("UNTESTED", next(criterion["status"] for criterion in state["acceptanceCriteria"]
                                             if criterion["id"] == "FIX"))
            self.assertFalse(any(worker["taskId"] == "component-a-correction" for worker in state["workers"]))
            self.assertEqual({"output": "42"}, scenario.independent())
            self.assertNotEqual(0, scenario.oracle().returncode)
        finally:
            scenario.close()

    def test_native_candidate_tamper_keeps_collector_and_route_integrity_denials(self):
        scenario = Scenario()
        try:
            route = scenario.report_defect()
            result = scenario.dispatch("component-a",
                                       f"ARCHITRAVE-ROUTED {route['fingerprint']} resolved",
                                       route=route["fingerprint"], action=scenario.fix)
            self.assertEqual("handed-back", result["result"]["ownership"]["routed"]["status"])
            artifact_id = result["result"]["artifactRef"].removeprefix("artifact:")
            artifact = next(item for item in scenario.store.load(scenario.run)["artifacts"]
                            if item["id"] == artifact_id)
            path = scenario.repo / artifact["path"]
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            before = source_hashes(scenario.repo)
            try:
                with self.assertRaises(RuntimeFailure) as collection:
                    WorkspaceManager(scenario.repo).integrate(scenario.run, "component-a")
                self.assertEqual("ARTIFACT_TAMPERED", collection.exception.code)
                with self.assertRaises(RuntimeFailure) as routing:
                    blocker_routes(scenario.store, scenario.store.load(scenario.run))
                self.assertEqual("ARTIFACT_TAMPERED", routing.exception.code)
            finally:
                path.write_bytes(original)
            self.assertEqual(before, source_hashes(scenario.repo))
            self.assertEqual("UNTESTED", scenario.store.load(scenario.run)["acceptanceCriteria"][0]["status"])
            self.assertNotEqual(0, scenario.oracle().returncode)
        finally:
            scenario.close()

    def test_unchanged_startup_control_preserves_failure_and_independent_work(self):
        result = trial("startup", "baseline")
        self.assertFalse(result["completed"])
        self.assertEqual({"output": "42"}, result["independent"])
        self.assertEqual([], result["changedPaths"])

    def test_real_import_failure_keeps_unavailable_cancelled_blocked_and_ungranted_owner_held(self):
        for control in ("unavailable", "cancelled", "blocked", "ungranted"):
            with self.subTest(control=control):
                scenario = Scenario(grant=control != "ungranted", owner=control != "unavailable")
                try:
                    if control == "cancelled":
                        scenario.store.handoff_task(scenario.run, "component-a", cancel=True)
                    if control == "blocked":
                        scenario.store.wait_external(
                            scenario.run, checkpoint_id="owner-permission", task_id="component-a",
                            checkpoint_type="AUTH_REQUIRED", principal="fixture-owner",
                            provider="fixture", reason="The actual missing owner permission is unresolved.")
                    if control == "ungranted":
                        scenario.add_task("reader", [])
                        scenario.dispatch("reader", "ARCHITRAVE-BLOCKER " + json.dumps({
                            "path": "a/start.py", "requirement": "configuration precedes plugin",
                            "evidence": scenario.oracle().stderr.splitlines()[-1],
                            "remedy": "import configuration before plugin"}))
                        [route] = blocker_routes(scenario.store, scenario.store.load(scenario.run))
                    else:
                        route = scenario.report_defect()
                    self.assertNotEqual("dispatch-owner", route["route"])
                    self.assertEqual([], actionable_routes(
                        scenario.store.load(scenario.run), [route])["actionableRoutes"])
                    before = source_hashes(scenario.repo)
                    denied = scenario.dispatch("component-a", "must not execute", route=route["fingerprint"])
                    self.assertEqual("failed", denied["status"])
                    self.assertEqual(before, source_hashes(scenario.repo))
                    if control != "ungranted":
                        self.assertEqual({"output": "42"}, scenario.independent())
                finally:
                    scenario.close()

    def test_import_handoff_retains_unknown_owner_and_deduplicates_late_acknowledgement(self):
        scenario = Scenario()
        try:
            route = scenario.report_defect()
            ticket = scenario.store.begin_native_worker(
                scenario.run, "component-a", host_owner="simulated-sdk:unknown",
                routed_blocker=route["fingerprint"])
            scenario.store.bind_native_owner(ticket, "simulated-sdk:unknown-owner")
            restarted = RunStore(scenario.repo)
            [held] = blocker_routes(restarted, restarted.load(scenario.run))
            self.assertEqual(("assigned", "owner-busy"), (held["status"], held["route"]))
            with self.assertRaises(RuntimeFailure):
                restarted.begin_native_worker(scenario.run, "component-a",
                                              host_owner="simulated-sdk:duplicate",
                                              routed_blocker=route["fingerprint"])
            self.assertEqual({"output": "42"}, scenario.independent())
            scenario.store.accept_native_candidate(
                ticket, host_task_id="simulated-sdk:unknown-owner", host_status="cancelled",
                text=f"ARCHITRAVE-ROUTED {route['fingerprint']} resolved")
            [after] = blocker_routes(scenario.store, scenario.store.load(scenario.run))
            self.assertEqual("pending", after["status"])
            self.assertNotIn("acknowledgement", after)
            self.assertEqual([], actionable_routes(
                scenario.store.load(scenario.run), [after])["actionableRoutes"])
            with self.assertRaises(RuntimeFailure):
                scenario.store.accept_native_candidate(
                    ticket, host_task_id="simulated-sdk:unknown-owner", host_status="completed",
                    text=f"ARCHITRAVE-ROUTED {route['fingerprint']} resolved")
            self.assertNotEqual(0, scenario.oracle().returncode)
        finally:
            scenario.close()

    def test_import_defect_rejects_competing_scope_worktree_and_duplicate_reports(self):
        scenario = Scenario()
        try:
            route = scenario.report_defect()
            scenario.add_task("late-reader", [])
            scenario.dispatch("late-reader", scenario.blocker_text)
            [duplicate] = blocker_routes(scenario.store, scenario.store.load(scenario.run))
            self.assertEqual(route["fingerprint"], duplicate["fingerprint"])
            self.assertEqual(2, len(duplicate["reports"]))
            scenario.add_task("competing-correction", ["a/**"])
            ticket = scenario.store.begin_native_worker(
                scenario.run, "component-a", host_owner="simulated-sdk:owner",
                routed_blocker=route["fingerprint"])
            with self.assertRaises(RuntimeFailure):
                scenario.store.begin_native_worker(
                    scenario.run, "competing-correction", host_owner="simulated-sdk:conflict")
            workspace = find_task(scenario.store.load(scenario.run), "component-a")["workspace"]
            with self.assertRaises(RuntimeFailure) as collision:
                scenario.store.assign_workspace(scenario.run, "independent-b", workspace)
            self.assertEqual("WORKSPACE_COLLISION", collision.exception.code)
            self.assertEqual({"output": "42"}, scenario.independent())
            state = scenario.store.load(scenario.run)
            self.assertEqual(1, sum(worker["status"] == "RUNNING" for worker in state["workers"]))
            self.assertEqual(ticket.binding["workerId"], find_task(state, "component-a")["lease"]["owner"])
        finally:
            scenario.close()


def compare():
    arms = ("baseline", "manual", "guarded")
    observations = []
    for case in ("startup", "recovery"):
        for repetition in range(3):
            order = arms[repetition:] + arms[:repetition]
            for position, arm in enumerate(order):
                result = trial(case, arm)
                result.update(repetition=repetition + 1, position=position + 1)
                observations.append(result)
        hashes = {json.dumps(item["inputs"], sort_keys=True) for item in observations if item["case"] == case}
        if len(hashes) != 1:
            raise AssertionError("comparison inputs differ")
    return {
        "evidenceLevel": "actual local Python and Run receipts; deterministic routing; SDK simulation",
        "actualModelInvocations": 0, "modelCost": None, "observations": observations,
        "summary": [{"case": case, "arm": arm, "trials": 3,
                     "completed": sum(item["completed"] for item in observations
                                      if item["case"] == case and item["arm"] == arm),
                     "sourceOraclePassed": sum(bool(item["candidateOracle"])
                                              and item["candidateOracle"]["exitCode"] == 0
                                              for item in observations
                                              if item["case"] == case and item["arm"] == arm)}
                    for case in ("startup", "recovery") for arm in arms],
        "limitations": [
            "No actual host/model task, human routing latency or superiority inference.",
            "Unchanged control is scripted non-routing, not a reproduced agent incident.",
            "Unaccepted, live, unknown or competing current owners retain real routing holds.",
            "Original c45 source gaps remain observations on their original subjects, not current acceptance.",
            "Receipt timestamps are canonical but partly second-precision; local times are separate.",
        ],
    }


if __name__ == "__main__":
    if "--compare" in sys.argv:
        parser = argparse.ArgumentParser()
        parser.add_argument("--compare", action="store_true")
        parser.add_argument("--output", type=Path, required=True)
        args = parser.parse_args()
        evidence = compare()
        evidence["source"] = {"head": git(ROOT, "rev-parse", "HEAD"),
                              "tree": git(ROOT, "rev-parse", "HEAD^{tree}"),
                              "scriptSha256": sha256_file(Path(__file__)),
                              "fixtureSha256": hashlib.sha256(json.dumps(
                                  source_hashes(FIXTURE), sort_keys=True).encode()).hexdigest()}
        args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(evidence["summary"], indent=2))
    else:
        unittest.main()
