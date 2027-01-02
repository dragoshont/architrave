#!/usr/bin/env python3
"""Real-path lifecycle acceptance, persistence, CLI and rendering regressions."""
from __future__ import annotations

import copy
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from lifecycle import (StateError, StateStore, attempt_applicability, encode, evidence_applicability,
                       inputs, overlaps, parse, reported_machine, seal, snapshot, task_projection)
from architrave_runtime import FileLock, RunStore, RuntimeFailure, sha256_value
import program_board

NOW = "2026-11-11T17:00:00Z"


def writer(root, cid, ready, output):
    ready.wait()
    try:
        receipt = StateStore(root).apply(dict(project_id="project", command_id=cid,
                                             expected_revision=0, operation="set_phase", payload={"phase": "review"}))
        output.put(("ok", receipt["revision"]))
    except StateError as exc:
        output.put((exc.code, None))

def classification_claim_writer(root, revision, cid, ready, output):
    ready.wait()
    try:
        receipt = StateStore(root).apply(dict(project_id="project", command_id=cid, expected_revision=revision,
            operation="claim_task", payload=dict(id=cid, task_id="local", worker=cid, host="fixture:host",
                                                read_only=True, purpose="preflight")))
        output.put(("ok", receipt["revision"]))
    except StateError as exc:
        output.put((exc.code, None))


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = StateStore(self.root)
        self.store.initialize("project")
        self.sequence = 0

    def command(self, op, payload, **kwargs):
        self.sequence += 1
        command = dict(project_id="project", command_id=f"command-{self.sequence}",
                       expected_revision=self.store.read()["revision"], operation=op, payload=payload)
        return self.store.apply(command, **kwargs)

    def source(self, sid="owner", kind="owner"):
        self.command("record_source", dict(id=sid, kind=kind, reference=f"message:{sid}",
                                           excerpt="Do local work; defer deployment. <script>alert(1)</script>", available=True))

    def request(self, tid="local", *, disposition="active", activation="automatic", paths=None):
        if "owner" not in self.store.read()["sources"]:
            self.source()
        goal = dict(id=f"goal-{tid}", outcome=f"Outcome {tid}", source_refs=["owner"], disposition="active")
        task = dict(id=tid, goal_id=goal["id"], title=f"Implement {tid}", source_refs=["owner"],
                    depends_on=[], criteria=[f"criterion-{tid}"], progress="", disposition=disposition,
                    activation=activation, paths=[f"src/{tid}"] if paths is None else paths)
        criterion = dict(id=f"criterion-{tid}", task_id=tid, expected=f"Actual result for {tid}",
                         source_refs=["owner"], kind="implementation")
        self.command("record_request", dict(goal=goal, tasks=[task], criteria=[criterion], constraints=[]))

    def correction(self, target, changes, *, collection="tasks", kind="revise", source="owner"):
        return self.command("apply_correction", dict(collection=collection, target=target, changes=changes,
                                                     source_refs=[source], kind=kind))

    def claim(self, tid="local", aid="attempt", *, read_only=False, consumed=None):
        payload = dict(id=aid, task_id=tid, worker="worker", host="session:1", read_only=read_only)
        if consumed is not None:
            payload["consumed"] = consumed
        self.command("claim_task", payload)

    def observation(self, activity, *, aid="attempt", ack=False):
        self.command("observe_attempt", dict(attempt_id=aid, activity=activity, stop_acknowledged=ack,
                                             reference="host:observation", observed_at=NOW))

    def identity(self, candidate="workspace:tree-sha"):
        return dict(candidate=candidate, source="git:source-sha", base="git:base-sha", check_inputs="checks:input-sha")

    def result(self, aid="attempt", *, identity=None):
        identity = self.identity() if identity is None else identity
        return self.command("record_result", dict(attempt_id=aid, artifact=identity["candidate"],
                                                 summary="Written candidate", identity=identity))

    def evidence(self, eid="proof", cid="criterion-local", *, aid="attempt", identity=None):
        state = self.store.read()
        row = state["attempts"].get(aid)
        payload = dict(id=eid, criterion_id=cid, inputs=inputs(state, state["criteria"][cid]["task_id"], cid),
                       artifact="test:result-sha", method="actual CLI check", result="pass", observed_at=NOW,
                       identity=identity or (row["result"]["identity"] if row and row["result"] else self.identity()),
                       limitations="Source regression, not live-host qualification")
        if row:
            payload["attempt_id"] = aid
        self.command("record_evidence", payload)

    def operation(self, oid="integration", action="source-mutation", *, aid="attempt", target="git:owned-branch",
                  identity=None):
        payload = dict(id=oid, attempt_id=aid, target=target, action=action, artifact="workspace:tree-sha",
                       grant_ref="owner:scoped-source-work")
        if action == "integrate" or identity is not None:
            payload["identity"] = identity or self.store.read()["attempts"][aid]["result"]["identity"]
            payload["artifact"] = payload["identity"]["candidate"]
        return self.command("record_operation", payload)

    def observe_operation(self, outcome, *, reconcile=False, oid="integration", identity=None):
        payload = dict(id=oid, outcome=outcome, reference="target:read-back", observed_at=NOW,
                       reconciliation=reconcile)
        operation = self.store.read()["operations"][oid]
        if outcome == "succeeded" and operation["action"] == "integrate":
            payload["identity"] = identity or operation["identity"]
        return self.command("observe_operation", payload)

    def checked_proof(self, eid, aid, *, result="pass", environment="fixture-local", supersedes=None,
                      name="criterion-check", teardown="completed", reuse=None, cid=None):
        s = self.store.read()
        tid = s["attempts"][aid]["task_id"]
        cid = cid or "criterion-" + tid
        payload = dict(id=eid, criterion_id=cid, inputs=inputs(s, tid, cid), attempt_id=aid,
                       artifact="fixture-result:" + eid, method="asserted fixture outcome",
                       identity=s["attempts"][aid]["result"]["identity"], result=result, observed_at=NOW,
                       limitations="Synthetic API scenario, not production execution",
                       check=dict(name=name, environment=environment,
                                  **(dict(selector="fixture:" + name, scope="focused", relevant_source="digest:fixture",
                                          config="gate-config:fixture", oracle="oracle:fixture")
                                     if reuse is None else reuse)))
        if teardown is not None:
            payload["finalization"] = dict(outcome=teardown, reference="teardown:" + eid, observed_at=NOW)
        if supersedes is not None:
            payload["supersedes"] = supersedes
        return self.command("record_evidence", payload)

    def candidate(self, tid, aid, artifact, *, consumed=None, selected=False, integrate=True, check_inputs=None):
        self.claim(tid, aid, consumed=consumed)
        identity = self.identity(artifact)
        if check_inputs:
            identity["check_inputs"] = check_inputs
        self.result(aid, identity=identity)
        self.observation("completed", aid=aid)
        self.checked_proof("proof-" + aid, aid)
        if integrate:
            self.operation("op-" + aid, "integrate", aid=aid)
            self.observe_operation("succeeded", oid="op-" + aid)
            self.command("integrate_candidate", dict(attempt_id=aid, operation_id="op-" + aid, checks=["proof-" + aid]))
        if selected:
            self.command("select_output", dict(task_id=tid, attempt_id=aid))

    def consumer(self, tid, dep):
        self.request(tid)
        self.correction(tid, {"depends_on": [dep], "consumes": [dep]})

    def test_consumed_replacement_stales_subject_but_retains_observed_integration(self):
        self.request("a")
        self.candidate("a", "a1", "tree:a1", selected=True)
        self.consumer("b", "a")
        self.candidate("b", "b1", "tree:b1", consumed={"a": "a1"}, integrate=False)
        self.operation("op-b1", "integrate", aid="b1")
        self.observe_operation("succeeded", oid="op-b1")
        self.operation("effect-b1", "deploy", aid="b1", target="fixture:never-executed")
        original = self.store.read()["attempts"]["b1"]
        self.candidate("a", "a2", "tree:a2", selected=True)
        s = self.store.read()
        self.assertEqual(inputs(s, "b"), original["inputs"])
        self.assertEqual(attempt_applicability(s, s["attempts"]["b1"]), "stale")
        self.assertEqual(evidence_applicability(s, s["evidence"]["proof-b1"]), "stale")
        self.assertEqual(s["attempts"]["b1"], original)
        self.assertEqual(s["operations"]["op-b1"]["outcome"], "succeeded")
        with self.assertRaisesRegex(StateError, "CONSUMED_OUTPUT"):
            self.command("integrate_candidate", dict(attempt_id="b1", operation_id="op-b1", checks=["proof-b1"]))
        with self.assertRaisesRegex(StateError, "CONSUMED_OUTPUT"):
            self.operation("new-effect", aid="b1")
        with self.assertRaisesRegex(RuntimeFailure, "operation is stale") as blocked:
            RunStore(self.root).create_lifecycle_operation(
                project_id="project", task_id="b", operation_id="effect-b1", policy_allow=[])
        self.assertEqual(blocked.exception.code, "LIFECYCLE_OPERATION_HELD")

    def test_unselected_equivalent_ordering_and_unrelated_changes_preserve_consumers(self):
        self.request("a")
        self.candidate("a", "a1", "tree:a1", selected=True)
        self.consumer("b", "a")
        self.candidate("b", "b1", "tree:b1", consumed={"a": "a1"}, selected=True)
        self.request("ordering")
        self.correction("ordering", {"depends_on": ["a"]})
        self.candidate("ordering", "o1", "tree:o1")
        self.candidate("a", "unselected", "tree:other")
        self.request("unrelated")
        self.correction("b", {"title": "Cosmetic name"})
        self.assertEqual(attempt_applicability(self.store.read(), self.store.read()["attempts"]["b1"]), "current")
        self.candidate("a", "equivalent", "tree:a1", selected=True, check_inputs="checks:equivalent-output-rerun")
        s = self.store.read()
        self.assertEqual(attempt_applicability(s, s["attempts"]["b1"]), "current")
        self.assertEqual(evidence_applicability(s, s["evidence"]["proof-b1"]), "current")
        self.candidate("a", "replacement", "tree:replacement", selected=True)
        s = self.store.read()
        self.assertEqual(attempt_applicability(s, s["attempts"]["o1"]), "current")
        self.assertEqual(snapshot(s, now=NOW, task_ids=["b"])["tasks"][0]["readiness"], "stale")

    def test_transitive_consumption_restart_cli_and_board_agree(self):
        self.request("a")
        self.candidate("a", "a1", "tree:a1", selected=True)
        self.consumer("b", "a")
        self.candidate("b", "b1", "tree:b1", consumed={"a": "a1"}, selected=True)
        self.consumer("c", "b")
        self.candidate("c", "c1", "tree:c1", consumed={"b": "b1"}, selected=True)
        self.candidate("a", "a2", "tree:a2", selected=True)
        s = StateStore(self.root).read()
        expected = snapshot(s, now=NOW, task_ids=["c"])
        self.assertEqual(expected["tasks"][0]["readiness"], "stale")
        self.assertEqual(expected["attempts"][0]["applicability"], "stale")
        output = subprocess.check_output([sys.executable, str(ROOT / "harness/architrave_cli.py"), "state",
                                          "--repo", str(self.root), "context", "--tasks", "c", "--now", NOW], text=True)
        self.assertEqual(json.loads(output), expected)
        board = program_board.build(self.root, "11111111-1111-1111-1111-111111111111", task_ids=["c"])
        self.assertEqual(board["lifecycle"]["tasks"][0]["readiness"], "stale")
        self.assertIn("Consumed selected outputs", program_board.render(board))
        with self.assertRaisesRegex(StateError, "DEPENDENCY_CYCLE"):
            self.correction("a", {"depends_on": ["c"], "consumes": ["c"]})

    def test_consumed_list_reordering_preserves_frozen_bindings(self):
        for tid in ("a", "d"):
            self.request(tid)
            self.candidate(tid, tid + "1", "tree:" + tid, selected=True)
        self.request("b")
        self.correction("b", {"depends_on": ["a", "d"], "consumes": ["a", "d"]})
        self.candidate("b", "b1", "tree:b", consumed={"a": "a1", "d": "d1"})
        self.correction("b", {"depends_on": ["d", "a"], "consumes": ["d", "a"]}, kind="reorder")
        s = self.store.read()
        self.assertEqual(attempt_applicability(s, s["attempts"]["b1"]), "current")
        self.assertEqual(evidence_applicability(s, s["evidence"]["proof-b1"]), "current")

    def test_consumption_requires_selection_actual_binding_and_retains_legacy_unknown(self):
        self.request("a")
        self.candidate("a", "a1", "tree:a1")
        self.consumer("b", "a")
        with self.assertRaisesRegex(StateError, "CONSUMES"):
            self.claim("b", "bad")
        with self.assertRaisesRegex(StateError, "CONSUMES"):
            self.claim("b", "bad", consumed={"a": "a1"})
        self.command("select_output", dict(task_id="a", attempt_id="a1"))
        self.candidate("b", "b1", "tree:b1", consumed={"a": "a1"}, selected=True)
        legacy = self.store.read()
        del legacy["attempts"]["b1"]["consumed"]
        self.store._write(legacy)
        s = self.store.read()
        self.assertEqual(evidence_applicability(s, s["evidence"]["proof-b1"]), "unavailable")
        self.assertEqual(snapshot(s, now=NOW, task_ids=["b"])["tasks"][0]["readiness"], "unavailable")
        self.assertNotIn("consumed", self.store.read()["attempts"]["b1"])

    def test_source_consumers_do_not_require_whole_journey_live_qualification(self):
        self.request("policy")
        self.command("add_criterion", dict(id="live-policy", task_id="policy",
            expected="Installed guidance is actually consumed", source_refs=["owner"], kind="runtime"))
        self.candidate("policy", "policy-source", "tree:policy", selected=True)
        for tid in ("lead-entry", "work-skill", "install"):
            self.consumer(tid, "policy")
        self.command("observe_prerequisite", dict(
            criterion_id="criterion-install", status="denied",
            evidence="Host denied the installation operation", owner="owner:installation",
            release_condition="Host permits that exact installation", reference="host:denial",
            observed_at=NOW))
        view = snapshot(self.store.read(), now=NOW)
        tasks = {task["id"]: task for task in view["tasks"]}
        self.assertEqual(tasks["policy"]["progress"], "Code ready")
        self.assertEqual(tasks["policy"]["acceptance"][1]["qualification"]["status"], "unavailable")
        self.assertEqual(tasks["install"]["classification"], "blocked")
        for tid in ("lead-entry", "work-skill"):
            self.assertEqual(tasks[tid]["holds"], [])
            self.assertTrue(tasks[tid]["dispatch"]["eligible"])
            self.claim(tid, tid + "-source", consumed={"policy": "policy-source"})
        self.assertEqual(len([a for a in self.store.read()["attempts"].values()
                              if a["activity"] not in {"completed", "failed", "cancelled", "stopped"}]), 2)
        with self.assertRaisesRegex(StateError, "HELD: prerequisite criterion-install denied"):
            self.claim("install", "install-denied", consumed={"policy": "policy-source"})

    def test_comparable_conflict_cannot_hide_behind_selected_passing_subset(self):
        self.request()
        self.candidate("local", "first", "tree:first", integrate=False)
        self.checked_proof("failure", "first", result="fail")
        self.operation("op", "integrate", aid="first")
        self.observe_operation("succeeded", oid="op")
        receipt = self.command("integrate_candidate", dict(attempt_id="first", operation_id="op", checks=["proof-first"]))
        self.assertEqual(receipt["result"]["qualification"]["criterion-local"]["status"], "conflict")
        s = self.store.read()
        self.assertTrue(s["attempts"]["first"]["integrated"])
        self.assertEqual(snapshot(s, now=NOW)["tasks"][0]["readiness"], "current")
        board = program_board.build(self.root, "11111111-1111-1111-1111-111111111111")
        counts = board["dashboard"]["evidence_kinds"]["implementation"]
        self.assertEqual((counts["recorded_pass"], counts["conflicts"], counts["unresolved_fail"]), (1, 1, 1))
        self.assertIn("1 unresolved conflicts", program_board.render(board))
        self.assertIn("fixture-local", program_board.render(board))
        untouched = copy.deepcopy(board)
        self.assertEqual(program_board.render(board), program_board.render(board))
        self.assertEqual(board, untouched)

    def test_linked_rerun_resolves_effect_without_erasing_failure_or_prior_pass(self):
        self.request()
        self.candidate("local", "first", "tree:first")
        self.checked_proof("failure", "first", result="fail")
        self.checked_proof("rerun", "first", supersedes=["failure", "proof-first"])
        s = self.store.read()
        c = snapshot(s, now=NOW)["tasks"][0]["acceptance"][0]
        self.assertEqual(c["qualification"]["status"], "pass")
        self.assertEqual(s["evidence"]["failure"]["result"], "fail")
        self.assertEqual(next(p for p in c["evidence"] if p["id"] == "failure")["superseded_by"], ["rerun"])
        payload = dict(s["evidence"]["rerun"], id="unsupported", artifact=s["evidence"]["failure"]["artifact"],
                       supersedes=["failure"])
        before = self.store.read()
        with self.assertRaisesRegex(StateError, "SUPERSESSION"):
            self.command("record_evidence", payload)
        self.assertEqual(self.store.read(), before)
        payload.update(artifact="fixture-result:new", check=dict(name="criterion-check", environment="different"))
        with self.assertRaisesRegex(StateError, "SUPERSESSION"):
            self.command("record_evidence", payload)
        payload.update(check=s["evidence"]["rerun"]["check"], inputs="not-the-checked-criterion-inputs")
        with self.assertRaisesRegex(StateError, "SUPERSESSION"):
            self.command("record_evidence", payload)
        self.checked_proof("omitted-check-failure", "first", result="fail", name="other-check")
        self.assertEqual(snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]["qualification"]["status"], "fail")
        self.checked_proof("later-unlinked-failure", "first", result="fail")
        self.assertEqual(snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]["qualification"]["status"],
                         "conflict")

    def test_late_qualification_selection_preserves_integration_and_replays(self):
        self.request()
        self.claim()
        self.result()
        self.observation("completed")
        self.operation(action="integrate")
        self.observe_operation("succeeded")
        self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=[]))
        self.command("select_output", dict(task_id="local", attempt_id="attempt"))
        original = self.store.read()
        self.checked_proof("late-failure", "attempt", result="fail")
        self.checked_proof("late-pass", "attempt", supersedes=["late-failure"])
        self.command("select_output", dict(task_id="local", attempt_id="attempt"))
        before = snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]
        self.assertEqual(before["qualification"]["status"], "unavailable")
        self.assertEqual(before["subjects"][0]["status"], "pass")
        cmd = dict(project_id="project", command_id="select-late-checks",
                   expected_revision=self.store.read()["revision"], operation="select_output",
                   payload=dict(task_id="local", attempt_id="attempt", checks=["late-pass"]))
        receipt = self.store.apply(cmd)
        self.source("unrelated")
        self.assertEqual(self.store.apply(cmd), receipt)
        changed = copy.deepcopy(cmd)
        changed["payload"]["checks"] = ["late-failure"]
        with self.assertRaisesRegex(StateError, "IDEMPOTENCY_CONFLICT"):
            self.store.apply(changed)
        s = StateStore(self.root).read()
        expected_attempt = dict(original["attempts"]["attempt"], qualification_checks=["late-pass"])
        self.assertEqual(s["attempts"]["attempt"], expected_attempt)
        self.assertEqual(s["operations"], original["operations"])
        self.assertEqual(s["evidence"]["late-failure"]["result"], "fail")
        view = snapshot(s, now=NOW)
        criterion = view["tasks"][0]["acceptance"][0]
        self.assertEqual(criterion["qualification"]["status"], "pass")
        self.assertEqual(next(p for p in criterion["evidence"] if p["id"] == "late-failure")["superseded_by"],
                         ["late-pass"])
        output = subprocess.check_output([sys.executable, str(ROOT / "harness/architrave_cli.py"), "state",
                                          "--repo", str(self.root), "context", "--tasks", "local", "--now", NOW],
                                         text=True)
        self.assertEqual(json.loads(output), view)
        board = program_board.build(self.root, "11111111-1111-1111-1111-111111111111")
        self.assertEqual(board["dashboard"]["evidence_kinds"]["implementation"]["recorded_pass"], 1)
        self.assertEqual(board["lifecycle"]["tasks"][0]["acceptance"][0]["qualification"], criterion["qualification"])
        self.command("select_output", dict(task_id="local", attempt_id="attempt"))
        self.assertEqual(self.store.read()["attempts"]["attempt"]["qualification_checks"], ["late-pass"])
        self.command("select_output", dict(task_id="local", attempt_id="attempt", checks=[]))
        cleared = self.store.read()
        self.assertEqual(cleared["attempts"]["attempt"], dict(expected_attempt, qualification_checks=[]))
        self.assertEqual(snapshot(cleared, now=NOW)["tasks"][0]["acceptance"][0]["qualification"]["status"], "unavailable")
        self.assertEqual(cleared["operations"], original["operations"])
        with self.assertRaisesRegex(StateError, "RESULT"):
            self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=["late-pass"]))

    def test_integration_check_reference_errors_name_flat_ids_and_recovery(self):
        self.request()
        self.candidate("local", "subject", "tree:subject", integrate=False)
        self.operation("op-subject", "integrate", aid="subject")
        self.observe_operation("succeeded", oid="op-subject")
        before = self.store.read()
        for label, checks in (("criterion-map", {"criterion-local": ["proof-subject"]}),
                              ("check-display-name", ["criterion-check"])):
            with self.subTest(case=label):
                command = dict(project_id="project", command_id="invalid-checks-" + label,
                               expected_revision=before["revision"], operation="integrate_candidate",
                               payload=dict(attempt_id="subject", operation_id="op-subject", checks=checks))
                result = subprocess.run(
                    [sys.executable, str(ROOT / "harness/architrave_cli.py"), "state",
                     "--repo", str(self.root), "apply", "--command", "-"],
                    input=json.dumps(command), capture_output=True, text=True,
                )
                self.assertEqual(2, result.returncode, result.stdout)
                self.assertEqual("", result.stdout)
                error = json.loads(result.stderr)["error"]
                self.assertTrue(error.startswith("REFERENCE:"), error)
                self.assertIn("flat list of unique existing evidence IDs", error)
                self.assertIn('["evidence-id"]', error)
                self.assertIn("state context --tasks <task-id>", error)
                self.assertIn("state snapshot", error)
                self.assertNotIn("criterion-local", error)
                self.assertNotIn("criterion-check", error)
                self.assertEqual(before, self.store.read())
        output = subprocess.check_output(
            [sys.executable, str(ROOT / "harness/architrave_cli.py"), "state",
             "--repo", str(self.root), "context", "--tasks", "local"], text=True,
        )
        proofs = json.loads(output)["tasks"][0]["acceptance"][0]["evidence"]
        self.assertIn("proof-subject", {proof["id"] for proof in proofs})

    def test_late_qualification_selection_rejects_wrong_subject_and_stale_proof(self):
        self.request()
        self.candidate("local", "first", "tree:same")
        self.candidate("local", "second", "tree:same")
        self.request("other")
        self.candidate("other", "other", "tree:other")
        s = self.store.read()
        stale = dict(s["evidence"]["proof-first"], id="stale-inputs", inputs="old-criterion-inputs")
        self.command("record_evidence", stale)
        wrong = dict(s["evidence"]["proof-first"], id="wrong-identity", identity=self.identity("tree:wrong"))
        self.command("record_evidence", wrong)
        for eid in ("proof-second", "proof-other", "stale-inputs", "wrong-identity"):
            before = self.store.read()
            with self.assertRaisesRegex(StateError, "CHECKS"):
                self.command("select_output", dict(task_id="local", attempt_id="first", checks=[eid]))
            self.assertEqual(self.store.read(), before)
        with self.assertRaisesRegex(StateError, "OUTPUT"):
            self.command("select_output", dict(task_id="other", attempt_id="first", checks=["proof-first"]))
        self.correction("criterion-local", {"expected": "Changed required behavior"}, collection="criteria")
        with self.assertRaisesRegex(StateError, "OUTPUT"):
            self.command("select_output", dict(task_id="local", attempt_id="first", checks=["proof-first"]))

    def test_late_selection_includes_omitted_checks_criteria_and_legacy_failures(self):
        self.request()
        self.command("add_criterion", dict(id="second-criterion", task_id="local", expected="Second requirement",
                                          source_refs=["owner"], kind="runtime"))
        self.candidate("local", "subject", "tree:subject")
        self.checked_proof("late-pass", "subject", environment="late-target")
        self.checked_proof("omitted-name", "subject", result="fail", environment="late-target", name="other-check")
        self.checked_proof("different-environment", "subject", result="fail", environment="unselected-target")
        self.command("select_output", dict(task_id="local", attempt_id="subject", checks=["late-pass"]))
        s = self.store.read()
        criteria = snapshot(s, now=NOW)["tasks"][0]["acceptance"]
        self.assertEqual(criteria[0]["qualification"]["status"], "fail")
        ids = {eid for c in criteria[0]["qualification"]["checks"] for eid in c["evidence_ids"]}
        self.assertEqual(ids, {"late-pass", "omitted-name"})
        self.checked_proof("name-rerun", "subject", environment="late-target", name="other-check",
                           supersedes=["omitted-name"])
        self.command("select_output", dict(task_id="local", attempt_id="subject", checks=["late-pass"]))
        self.assertEqual(snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]["qualification"]["status"], "pass")
        failure = dict(s["evidence"]["late-pass"], id="omitted-criterion", criterion_id="second-criterion",
                       inputs=inputs(s, "local", "second-criterion"), result="fail", artifact="fixture:second-failure")
        self.command("record_evidence", failure)
        self.command("select_output", dict(task_id="local", attempt_id="subject", checks=["late-pass"]))
        criteria = snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"]
        self.assertEqual([c["qualification"]["status"] for c in criteria], ["pass", "fail"])
        legacy = dict(s["evidence"]["late-pass"], id="unknown-environment", result="fail", artifact="fixture:legacy")
        del legacy["check"], legacy["finalization"]
        self.command("record_evidence", legacy)
        self.command("select_output", dict(task_id="local", attempt_id="subject", checks=["late-pass"]))
        criterion = snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]
        self.assertEqual(criterion["qualification"]["status"], "fail")
        self.assertIn("unknown-environment", {eid for c in criterion["qualification"]["checks"] for eid in c["evidence_ids"]})

    def test_distinct_environment_other_candidate_and_criterion_do_not_poison_selected_check(self):
        self.request()
        self.candidate("local", "old", "tree:old")
        self.checked_proof("old-failure", "old", result="fail")
        self.candidate("local", "current", "tree:current")
        self.checked_proof("other-environment", "current", result="fail", environment="other-target")
        self.command("add_criterion", dict(id="other-criterion", task_id="local", expected="Other diagnostic",
                                          source_refs=["owner"], kind="runtime"))
        s = self.store.read()
        failure = dict(s["evidence"]["proof-current"], id="other-criterion-failure", criterion_id="other-criterion",
                       inputs=inputs(s, "local", "other-criterion"), result="fail", artifact="fixture:other-criterion")
        self.command("record_evidence", failure)
        s = self.store.read()
        selected = snapshot(s, now=NOW)["tasks"][0]["acceptance"][0]
        self.assertEqual(selected["qualification"]["status"], "pass")
        self.assertEqual(snapshot(s, now=NOW)["tasks"][0]["acceptance"][1]["qualification"]["status"], "fail")
        outcomes = [check["status"] for q in selected["subjects"] for check in q["checks"]]
        self.assertIn("fail", outcomes)
        self.assertIn("conflict", outcomes)

    def test_observed_integration_with_failed_or_missing_checks_is_not_acceptance(self):
        for tid, checks in (("failed", ["failing"]), ("missing", [])):
            self.request(tid)
            self.candidate(tid, tid, "tree:" + tid, integrate=False)
            if checks:
                self.checked_proof("failing", tid, result="fail", name="another-required-check")
            self.operation("op-" + tid, "integrate", aid=tid)
            self.observe_operation("succeeded", oid="op-" + tid)
            self.command("integrate_candidate", dict(attempt_id=tid, operation_id="op-" + tid, checks=checks))
            s = self.store.read()
            self.assertTrue(s["attempts"][tid]["integrated"])
            status = snapshot(s, now=NOW, task_ids=[tid])["tasks"][0]["acceptance"][0]["qualification"]["status"]
            self.assertEqual(status, "fail" if checks else "unavailable")

    def test_rerun_command_replay_and_asserted_negative_outcome(self):
        self.request()
        self.candidate("local", "subject", "tree:subject")
        self.checked_proof("failure", "subject", result="fail")
        observed = subprocess.run([sys.executable, "-c", "raise SystemExit(1)"], check=False)
        self.assertEqual(observed.returncode, 1)
        s = self.store.read()
        payload = dict(s["evidence"]["proof-subject"], id="negative-rerun", artifact="fixture:expected-exit1",
                       method="assert process exit1 is the expected negative-test outcome", supersedes=["failure", "proof-subject"])
        cmd = dict(project_id="project", command_id="rerun-stable", expected_revision=s["revision"],
                   operation="record_evidence", payload=payload)
        receipt = self.store.apply(cmd)
        self.assertEqual(self.store.apply(cmd), receipt)
        changed = copy.deepcopy(cmd)
        changed["payload"]["method"] = "changed"
        with self.assertRaisesRegex(StateError, "IDEMPOTENCY_CONFLICT"):
            self.store.apply(changed)
        self.assertEqual(snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]["qualification"]["status"], "pass")

    def qualified(self, aid, cid="criterion-local"):
        return next(q for q in snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"]
                    if q["id"] == cid)["subjects"][[q["attempt_id"] for q in next(
                        c for c in snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"]
                        if c["id"] == cid)["subjects"]].index(aid)]

    def test_body_exit_without_or_with_failed_teardown_never_qualifies(self):
        self.request()
        self.candidate("local", "subject", "tree:subject", integrate=False)
        self.checked_proof("body", "subject", name="module", teardown=None)
        self.operation("op", "integrate", aid="subject")
        self.observe_operation("succeeded", oid="op")
        receipt = self.command("integrate_candidate", dict(attempt_id="subject", operation_id="op",
                                                           checks=["proof-subject"]))
        self.assertEqual(receipt["result"]["qualification"]["criterion-local"]["status"], "unfinalized")
        restarted = StateStore(self.root).read()
        self.assertNotIn("finalization", restarted["evidence"]["body"])
        self.assertEqual(snapshot(restarted, now=NOW)["tasks"][0]["acceptance"][0]["qualification"]["status"],
                         "unfinalized")
        before = self.store.read()
        for bad in (dict(outcome="completed", reference="fixture-result:body", observed_at=NOW),
                    dict(outcome="pending", reference="teardown:late", observed_at=NOW)):
            with self.assertRaisesRegex(StateError, "FINALIZATION"):
                self.command("finalize_evidence", dict(evidence_id="body", **bad), worker="worker")
        with self.assertRaisesRegex(StateError, "ROLE"):
            self.command("finalize_evidence", dict(evidence_id="body", outcome="completed",
                                                   reference="teardown:late", observed_at=NOW), worker="intruder")
        self.assertEqual(self.store.read(), before)
        late = dict(evidence_id="body", outcome="completed", reference="teardown:late", observed_at=NOW)
        self.command("finalize_evidence", late, worker="worker")
        self.command("finalize_evidence", late, worker="worker")
        with self.assertRaisesRegex(StateError, "FINALIZED"):
            self.command("finalize_evidence", dict(late, outcome="failed"), worker="worker")
        self.assertEqual(snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]["qualification"]["status"],
                         "pass")
        self.checked_proof("teardown-error", "subject", name="second-module", teardown="failed")
        s = self.store.read()
        criterion = snapshot(s, now=NOW)["tasks"][0]["acceptance"][0]
        self.assertEqual(criterion["qualification"]["status"], "fail")
        self.assertEqual(s["evidence"]["teardown-error"]["result"], "pass")
        failed = next(c for c in criterion["qualification"]["checks"] if "teardown-error" in c["evidence_ids"])
        self.assertEqual(failed["proof_status"], {"teardown-error": "fail"})
        self.checked_proof("unknown-teardown", "subject", name="third-module", result="unknown", teardown=None)
        self.checked_proof("teardown-rerun", "subject", name="second-module", supersedes=["teardown-error"])
        self.assertEqual(snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]["qualification"]["status"],
                         "unknown")

    def test_legacy_and_platform_unobserved_checks_stay_unfinalized_with_distinct_reasons(self):
        self.request()
        self.candidate("local", "subject", "tree:subject", integrate=False)
        self.checked_proof("legacy", "subject", name="legacy-check", reuse={}, teardown=None)
        self.checked_proof("windows", "subject", name="windows-check", teardown=None)
        self.command("finalize_evidence", dict(evidence_id="windows", outcome="unobserved", reference="teardown:windows",
                                               observed_at=NOW, reason="platform win32: teardown not observable"),
                     worker="worker")
        with self.assertRaisesRegex(StateError, "FINALIZED"):
            self.command("finalize_evidence", dict(evidence_id="windows", outcome="completed",
                                                   reference="teardown:windows", observed_at=NOW), worker="worker")
        with self.assertRaisesRegex(StateError, "FINALIZATION"):
            self.command("finalize_evidence", dict(evidence_id="legacy", outcome="unobserved",
                                                   reference="teardown:legacy", observed_at=NOW), worker="worker")
        subject = self.qualified("subject")
        self.assertEqual(subject["status"], "unfinalized")
        statuses = {e: v for c in subject["checks"] for e, v in c["proof_status"].items()}
        reasons = {e: v for c in subject["checks"] for e, v in c["reasons"].items()}
        self.assertEqual((statuses["legacy"], statuses["windows"], statuses["proof-subject"]),
                         ("unfinalized", "unfinalized", "pass"))
        self.assertIn("legacy check", reasons["legacy"])
        self.assertIn("unobserved", reasons["windows"])
        self.assertIn("platform win32", reasons["windows"])
        self.assertNotIn("proof-subject", reasons)
        self.candidate("local", "second", "tree:second", integrate=False)
        s = self.store.read()
        carry = dict({k: v for k, v in s["evidence"]["windows"].items() if k != "finalization"}, id="carry",
                     attempt_id="second", identity=s["attempts"]["second"]["result"]["identity"], carried_from="windows")
        with self.assertRaisesRegex(StateError, "CARRY"):
            self.command("record_evidence", carry, worker="worker")

    def test_worker_cannot_finalize_evidence_outside_its_own_attempt(self):
        self.request()
        self.claim()
        self.result()
        self.observation("completed")
        self.evidence("unbound", aid="none")
        before = self.store.read()
        with self.assertRaisesRegex(StateError, "ROLE"):
            self.command("finalize_evidence", dict(evidence_id="unbound", outcome="completed",
                                                   reference="teardown:unbound", observed_at=NOW), worker="worker")
        self.assertEqual(self.store.read(), before)

    def test_finalized_unaffected_check_carries_across_restart_but_affected_ones_hold(self):
        reuse = dict(selector="tests/module.py::case", scope="focused", relevant_source="digest:module-a",
                     config="gate-config:1", oracle="oracle:v1")
        self.request()
        self.candidate("local", "first", "tree:first", integrate=False)
        self.checked_proof("focused", "first", name="unit", reuse=reuse)
        self.checked_proof("partial", "first", name="partial-unit", reuse=reuse, teardown=None)
        self.checked_proof("bare", "first", name="bare-unit", reuse={})
        self.candidate("local", "second", "tree:second", integrate=False)
        original = copy.deepcopy(self.store.read()["evidence"])
        s = self.store.read()

        def carry(origin, eid, **changes):
            current = self.store.read()
            payload = {k: v for k, v in current["evidence"][origin].items() if k not in {"finalization", "supersedes"}}
            payload.update(id=eid, attempt_id="second", identity=current["attempts"]["second"]["result"]["identity"],
                           carried_from=origin)
            payload.update(changes)
            return self.command("record_evidence", payload, worker="worker")

        rejected = [("partial", {}), ("bare", {}), ("focused", {"result": "fail"}),
                    ("focused", {"attempt_id": "first", "identity": s["attempts"]["first"]["result"]["identity"]}),
                    ("focused", {"finalization": dict(outcome="completed", reference="teardown:copy", observed_at=NOW)})]
        rejected += [("focused", {"check": dict(s["evidence"]["focused"]["check"], **{key: "changed"})})
                     for key in ("relevant_source", "config", "oracle", "selector", "environment")]
        rejected.append(("focused", {"check": dict(s["evidence"]["focused"]["check"], scope="integrated")}))
        for origin, changes in rejected:
            with self.subTest(origin=origin, changes=changes), self.assertRaisesRegex(StateError, "CARRY|FINALIZATION"):
                carry(origin, "rejected", **changes)
        carry("focused", "carried")
        restarted = StateStore(self.root).read()
        self.assertEqual({k: restarted["evidence"][k] for k in original}, original)
        subject = self.qualified("second")
        self.assertEqual(subject["status"], "pass")
        self.assertIn({"carried": "pass"}, [c["proof_status"] for c in subject["checks"]])
        output = subprocess.check_output([sys.executable, str(ROOT / "harness/architrave_cli.py"), "state",
                                          "--repo", str(self.root), "context", "--tasks", "local", "--now", NOW],
                                         text=True)
        self.assertEqual(json.loads(output), snapshot(restarted, now=NOW, task_ids=["local"]))
        self.checked_proof("later-origin-failure", "first", name="unit", reuse=reuse, result="fail")
        self.assertEqual(self.qualified("second")["status"], "held")
        self.assertEqual(self.store.read()["evidence"]["carried"]["result"], "pass")
        with self.assertRaisesRegex(StateError, "CARRY"):
            carry("focused", "disputed-carry")
        self.checked_proof("origin-rerun", "first", name="unit", reuse=reuse,
                           supersedes=["focused", "later-origin-failure"])
        self.assertEqual(self.qualified("second")["status"], "held")
        with self.assertRaisesRegex(StateError, "CARRY"):
            carry("carried", "carry-of-copy")
        carry("origin-rerun", "carried-rerun", supersedes=["carried"])
        self.assertEqual(self.qualified("second")["status"], "pass")
        self.correction("criterion-local", {"expected": "Materially changed behavior"}, collection="criteria")
        s = self.store.read()
        self.assertEqual(evidence_applicability(s, s["evidence"]["carried-rerun"]), "stale")

    def test_focused_check_never_satisfies_required_integrated_check(self):
        self.request()
        self.command("add_criterion", dict(id="integrated-criterion", task_id="local", expected="Full suite passes",
                                          source_refs=["owner"], kind="integration"))
        self.candidate("local", "subject", "tree:subject", integrate=False)
        reuse = dict(selector="suite:all", relevant_source="digest:tree", config="gate-config:1", oracle="oracle:v1")
        self.checked_proof("focused-only", "subject", cid="integrated-criterion", name="module",
                           reuse=dict(reuse, scope="focused"))
        self.assertEqual(self.qualified("subject", "integrated-criterion")["status"], "unavailable")
        self.checked_proof("integrated", "subject", cid="integrated-criterion", name="suite",
                           reuse=dict(reuse, scope="integrated"))
        self.assertEqual(self.qualified("subject", "integrated-criterion")["status"], "pass")
        self.checked_proof("integrated-late", "subject", cid="integrated-criterion", name="suite-2",
                           reuse=dict(reuse, scope="integrated"), teardown=None)
        self.assertEqual(self.qualified("subject", "integrated-criterion")["status"], "unfinalized")

    def test_partial_check_identity_is_held_not_qualified(self):
        self.request()
        self.candidate("local", "subject", "tree:subject", integrate=False)
        full = dict(selector="tests/module.py::case", scope="focused", relevant_source="digest:module",
                    config="gate-config:1", oracle="oracle:v1")
        self.checked_proof("full", "subject", name="full", reuse=full)
        self.assertEqual(self.qualified("subject")["status"], "pass")
        for missing in sorted(full):
            reuse = {k: v for k, v in full.items() if k != missing}
            self.checked_proof("missing-" + missing, "subject", name="partial-" + missing, reuse=reuse)
        subject = self.qualified("subject")
        self.assertEqual(subject["status"], "held")
        self.assertEqual({e: v for c in subject["checks"] for e, v in c["proof_status"].items()},
                         {"proof-subject": "pass", "full": "pass", **{"missing-" + k: "held" for k in full}})
        self.checked_proof("bare-fail", "subject", name="bare-fail", reuse={}, result="fail")
        self.checked_proof("bare-teardown", "subject", name="bare-teardown", reuse={}, teardown="failed")
        statuses = {e: v for c in self.qualified("subject")["checks"] for e, v in c["proof_status"].items()}
        self.assertEqual((statuses["bare-fail"], statuses["bare-teardown"]), ("fail", "fail"))
        self.assertEqual(self.qualified("subject")["status"], "fail")

    @unittest.skipUnless(os.name == "posix", "gate teardown is observed through POSIX process groups")
    def test_gate_receipts_record_observed_or_failed_teardown(self):
        from platform_launch import configured_recipe
        self.request()
        self.candidate("local", "subject", "tree:subject", integrate=False)
        config, receipts = self.root / "architrave.config.json", self.root / "gate-receipts.json"

        def gate(test, code):
            config.write_text(json.dumps(dict(kind="knowledge", build=configured_recipe([sys.executable, "-c", "pass"]),
                                              test=configured_recipe([sys.executable, "-c", test]))), encoding="utf-8")
            run = subprocess.run([sys.executable, str(ROOT / "gates/gate_runner.py"), "checks", "--repo", str(self.root),
                                  "--evidence", str(receipts)], capture_output=True, text=True)
            self.assertEqual(run.returncode, code, run.stdout + run.stderr)
            return {r["name"]: r for r in json.loads(receipts.read_text(encoding="utf-8"))["checks"]}["test"]

        def record(eid, row):
            s = self.store.read()
            self.command("record_evidence", dict(
                id=eid, criterion_id="criterion-local", inputs=inputs(s, "local", "criterion-local"), attempt_id="subject",
                identity=s["attempts"]["subject"]["result"]["identity"], artifact=row["artifact"], result=row["result"],
                method="gate_runner checks --evidence", observed_at=row["finalization"]["observed_at"],
                limitations="Local fixture recipe", check=row["check"], finalization=row["finalization"]))
            return {e: v for c in self.qualified("subject")["checks"] for e, v in c["proof_status"].items()}[eid]

        git = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "-C", str(self.root)]
        gate("pass", 0)
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "architrave.config.json"], check=True)
        subprocess.run([*git, "commit", "-qm", "fixture"], check=True)
        row = gate("pass", 0)
        self.assertTrue(row["check"]["relevant_source"].startswith(("git-tree:", "git-worktree:")))
        self.assertEqual(record("gate-pass", row), "pass")
        self.assertEqual(self.qualified("subject")["status"], "pass")
        lingering = ("import subprocess, sys; from pathlib import Path; d = subprocess.DEVNULL; "
                     "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], "
                     "stdin=d, stdout=d, stderr=d); Path('child.pid').write_text(str(p.pid))")
        try:
            row = gate(lingering, 1)
        finally:
            os.kill(int((self.root / "child.pid").read_text()), 9)
        self.assertEqual((row["result"], row["teardown"]), ("pass", "failed"))
        self.assertEqual(record("gate-lingering", row), "fail")
        self.assertEqual(self.qualified("subject")["status"], "fail")
        self.assertEqual(self.store.read()["evidence"]["gate-lingering"]["result"], "pass")

    def test_legacy_comparable_conflict_is_explicit_but_unbound_pass_not_qualified(self):
        self.request()
        self.claim()
        self.result()
        self.observation("completed")
        self.evidence()
        fail = dict(self.store.read()["evidence"]["proof"], id="legacy-failure", result="fail")
        self.command("record_evidence", fail)
        self.operation(action="integrate")
        self.observe_operation("succeeded")
        self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=["proof"]))
        c = snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]
        self.assertEqual(c["qualification"]["status"], "conflict")
        self.assertIsNone(c["qualification"]["checks"][0]["check"])

    def test_native_filesystem_case_observation_and_nonexistent_alias_claims(self):
        directory = self.root / "src"
        directory.mkdir()
        (directory / "Service.py").write_text("first physical file")
        sensitive = not (directory / "service.py").exists()
        self.request("upper", paths=["src/Service.py"])
        self.request("lower", paths=["src/service.py"])
        self.claim("upper", "upper")
        policy = self.store.read()["attempts"]["upper"]["scope"]["path_policy"]
        self.assertEqual(policy["src"], "sensitive" if sensitive else "insensitive")
        if sensitive:
            (directory / "service.py").write_text("distinct physical file")
            self.claim("lower", "lower")
        else:
            with self.assertRaisesRegex(StateError, "HELD"):
                self.claim("lower", "lower")
        self.request("future-upper", paths=["src/Future.py"])
        self.request("future-lower", paths=["src/future.py"])
        self.claim("future-upper", "future-upper")
        if sensitive:
            self.claim("future-lower", "future-lower")
        else:
            with self.assertRaisesRegex(StateError, "HELD"):
                self.claim("future-lower", "future-lower")

    def test_sensitive_insensitive_unknown_policies_and_ancestor_overlap(self):
        upper, lower = ["src/Service.py"], ["src/service.py"]
        for mode, expected in (("sensitive", False), ("insensitive", True), ("unknown", True)):
            policy = {"": mode, "src": mode}
            self.assertEqual(overlaps(upper, lower, left_policy=policy, right_policy=policy), expected)
            self.assertTrue(overlaps(["src"], lower, left_policy=policy, right_policy=policy))
        directory = self.root / "empty"
        directory.mkdir()
        self.request("upper", paths=["empty/New.py"])
        self.request("lower", paths=["empty/new.py"])
        self.claim("upper", "upper")
        self.assertEqual(self.store.read()["attempts"]["upper"]["scope"]["path_policy"]["empty"], "unknown")
        with self.assertRaisesRegex(StateError, "HELD"):
            self.claim("lower", "lower")

    def test_linked_mutable_scope_rejected_and_legacy_policy_not_invented(self):
        (self.root / "physical").mkdir()
        try:
            (self.root / "alias").symlink_to(self.root / "physical", target_is_directory=True)
        except OSError:
            self.skipTest("native symlink creation unavailable")
        self.request(paths=["alias/future.py"])
        with self.assertRaisesRegex(StateError, "PATH_IDENTITY"):
            self.claim()
        self.correction("local", {"paths": ["src/Upper.py"]})
        self.claim()
        legacy = self.store.read()
        del legacy["attempts"]["attempt"]["scope"]["path_policy"]
        self.store._write(legacy)
        self.request("other", paths=["src/upper.py"])
        with self.assertRaisesRegex(StateError, "HELD"):
            self.claim("other", "other")
        self.assertNotIn("path_policy", self.store.read()["attempts"]["attempt"]["scope"])

    def test_vertical_owner_update_next_action_and_same_revision_board(self):
        self.request()
        self.request("deploy", disposition="deferred", activation="explicit_owner_direction")
        view = snapshot(self.store.read(), now=NOW)
        self.assertEqual(view["next_action"], {"kind": "work", "task_id": "local"})
        self.correction("local", {"title": "Use the authenticated gateway"})
        self.command("record_progress", dict(task_id="local", progress="Code ready"))
        state = self.store.read()
        self.assertEqual(state["tasks"]["deploy"]["disposition"], "deferred")
        data = program_board.build(self.root, "11111111-1111-1111-1111-111111111111")
        self.assertEqual(data["lifecycle"]["revision"], state["revision"])
        page = program_board.render(data)
        self.assertIn("Use the authenticated gateway", page)
        self.assertIn("explicit_owner_direction", page)
        self.assertIn("unverified", page)
        self.assertNotIn("state completion: pass", page)

    def test_targeted_corrections_preserve_unaffected_work_and_ids(self):
        self.request()
        self.request("unrelated")
        before = self.store.read()
        self.correction("local", {"title": "Renamed", "depends_on": ["unrelated"]}, kind="reorder")
        after = self.store.read()
        self.assertEqual(before["tasks"]["unrelated"], after["tasks"]["unrelated"])
        self.assertEqual(list(before["tasks"]), list(after["tasks"]))
        self.assertEqual(after["corrections"][0]["before"]["title"], "Implement local")
        self.assertEqual(after["corrections"][0]["source_refs"], ["owner"])

    def test_resume_after_stop_and_one_criterion_correction(self):
        self.request()
        goal = self.store.read()["goals"]["goal-local"]
        tasks = [
            dict(id=tid, goal_id=goal["id"], title=tid, source_refs=["owner"], depends_on=[],
                 criteria=[], progress="", disposition=disposition, activation="automatic",
                 paths=[f"src/{tid}"])
            for tid, disposition in (("held", "deferred"), ("next", "active"), ("unselected", "active"))
        ]
        self.command("record_request", dict(goal=goal, tasks=tasks, criteria=[], constraints=[]))
        self.command("add_criterion", dict(id="criterion-changed", task_id="local", kind="implementation",
                                           expected="Original threshold", source_refs=["owner"]))
        self.claim()
        self.observation("running")
        self.result()
        self.checked_proof("kept-proof", "attempt")
        self.checked_proof("changed-proof", "attempt", cid="criterion-changed")
        scope = ["local", "held", "next"]
        before = snapshot(self.store.read(), now=NOW, task_ids=scope)
        self.assertEqual([c["subjects"][0]["status"] for c in before["tasks"][0]["acceptance"]],
                         ["pass", "pass"])

        self.command("request_stop", {"attempt_id": "attempt"})
        self.observation("cancelled", ack=True)
        stopped = self.store.read()
        self.command("record_source", dict(id="owner-threshold", kind="owner", reference="message:owner-threshold",
                                           excerpt="Change only the threshold on the stopped task.", available=True))
        self.correction("criterion-changed", {"expected": "Corrected threshold"},
                        collection="criteria", source="owner-threshold")

        self.store = StateStore(self.root)
        resumed = self.store.read()
        self.assertEqual(resumed["tasks"], stopped["tasks"])
        self.assertEqual(resumed["goals"], stopped["goals"])
        self.assertEqual(set(resumed["criteria"]), set(stopped["criteria"]))
        self.assertEqual(resumed["attempts"], stopped["attempts"])
        self.assertEqual(resumed["evidence"], stopped["evidence"])
        correction, = resumed["corrections"]
        self.assertEqual((correction["target"], correction["source_refs"], correction["before"]["expected"],
                          correction["after"]["expected"]),
                         ("criterion-changed", ["owner-threshold"], "Original threshold", "Corrected threshold"))
        view = snapshot(resumed, now=NOW, task_ids=scope)
        self.assertEqual(view["goals"], [goal])
        self.assertEqual([t["id"] for t in view["tasks"]], scope)
        self.assertEqual([t["goal_id"] for t in view["tasks"]], [goal["id"]] * len(scope))
        local, held, eligible = view["tasks"]
        self.assertEqual(local["owners"], [])
        self.assertEqual((view["attempts"][0]["activity"], view["attempts"][0]["stop"]),
                         ("cancelled", "acknowledged"))
        kept, changed = local["acceptance"]
        self.assertEqual((kept["evidence"][0]["applicability"], kept["subjects"][0]["status"]), ("current", "pass"))
        self.assertEqual((changed["evidence"][0]["applicability"], changed["subjects"][0]["status"]),
                         ("stale", "unavailable"))
        self.assertTrue(held["holds"])
        self.assertEqual(eligible["holds"], [])
        self.assertEqual(view["next_action"], {"kind": "work", "task_id": "next"})
        self.assertIn("no automatic restart", " ".join(local["holds"]))
        with self.assertRaisesRegex(StateError, "TERMINAL"):
            self.observation("running")
        output = subprocess.check_output([sys.executable, str(ROOT / "harness/architrave_cli.py"), "state",
                                          "--repo", str(self.root), "context", "--tasks", ",".join(scope),
                                          "--now", NOW], text=True)
        self.assertEqual(json.loads(output), view)

    def test_proposals_questions_and_deferred_dependencies_do_not_activate(self):
        self.request()
        self.request("proposal", disposition="proposed")
        self.request("later", disposition="deferred", activation="explicit_owner_direction")
        self.correction("later", {"depends_on": ["local"]})
        self.command("record_progress", dict(task_id="local", progress="Code ready"))
        for tid in ("proposal", "later"):
            with self.assertRaisesRegex(StateError, "HELD"):
                self.claim(tid, "attempt-" + tid)
        self.assertEqual(self.store.read()["attempts"], {})

    def test_decisions_partial_answers_and_existing_answers_persist(self):
        self.request()
        self.request("other")
        for did, tid in (("choice", "local"), ("other-choice", "other")):
            self.command("record_question", dict(id=did, question="Choose behavior", alternatives=["A", "B"],
                                                 affected=[tid], source_refs=["owner"],
                                                 resolution=None, resolution_sources=[]))
        self.command("resolve_decision", dict(id="choice", resolution="A", source_refs=["owner"]))
        view = snapshot(self.store.read(), now=NOW)
        self.assertEqual(view["next_action"]["task_id"], "local")
        self.assertTrue(view["tasks"][1]["holds"])
        self.assertEqual(StateStore(self.root).read()["decisions"]["choice"]["resolution"], "A")
        with self.assertRaisesRegex(StateError, "DECISION"):
            self.command("resolve_decision", dict(id="choice", resolution="B", source_refs=["owner"]))

    def test_stop_request_ack_and_terminal_observation_keep_ownership(self):
        self.request()
        self.claim()
        self.command("request_stop", {"attempt_id": "attempt"})
        self.observation("running", ack=True)
        with self.assertRaisesRegex(StateError, "HELD"):
            self.claim(aid="replacement")
        self.observation("cancelled")
        self.claim(aid="replacement")
        self.assertEqual(self.store.read()["attempts"]["attempt"]["stop"], "acknowledged")

    def test_restart_unknown_activity_does_not_release_owner(self):
        self.request()
        self.claim()
        self.store = StateStore(self.root)
        self.assertEqual(self.store.read()["attempts"]["attempt"]["activity"], "unknown")
        with self.assertRaisesRegex(StateError, "HELD"):
            self.claim(aid="replacement")

    def test_overlapping_paths_and_same_task_are_exclusive(self):
        self.request(paths=["src"])
        self.request("other", paths=["src/child.py"])
        self.claim()
        with self.assertRaisesRegex(StateError, "HELD"):
            self.claim("other", "other-attempt")

    def test_attempt_ownership_uses_frozen_assignment_not_corrected_paths(self):
        self.request(paths=["src/original"])
        self.request("overlap", paths=["src/original/child.py"])
        self.request("new-scope", paths=["src/replacement"])
        self.claim()
        frozen = self.store.read()["attempts"]["attempt"]["scope"]
        self.correction("local", {"paths": ["src/replacement"]})
        state = self.store.read()
        self.assertEqual(state["attempts"]["attempt"]["scope"], frozen)
        self.assertEqual(frozen["paths"], ["src/original"])
        with self.assertRaisesRegex(StateError, "HELD.*attempt"):
            self.claim("overlap", "overlap-attempt")
        self.claim("new-scope", "new-attempt")
        self.assertEqual(self.store.read()["attempts"]["attempt"]["scope"]["paths"], ["src/original"])

    def test_empty_mutable_scope_rejected_and_explicit_read_only_review_runs(self):
        self.request("review", paths=[])
        before = self.store.read()
        with self.assertRaisesRegex(StateError, "SCOPE"):
            self.claim("review", "review-attempt")
        self.assertEqual(self.store.read(), before)
        self.claim("review", "review-attempt", read_only=True)
        self.request()
        self.claim()
        self.assertEqual(self.store.read()["attempts"]["review-attempt"]["scope"],
                         {"mode": "read_only", "paths": []})
        with self.assertRaisesRegex(StateError, "READ_ONLY"):
            self.operation(aid="review-attempt")
        self.result("review-attempt")
        self.observation("completed", aid="review-attempt")
        self.assertEqual(self.store.read()["attempts"]["review-attempt"]["activity"], "completed")

    def test_legacy_missing_scope_stays_readable_but_fails_closed(self):
        self.request(paths=["src/one"])
        self.request("two", paths=["src/two"])
        self.request("three", paths=["src/three"])
        self.claim()
        self.claim("two", "two-attempt")
        legacy = self.store.read()
        for row in legacy["attempts"].values():
            del row["scope"]
        seal(legacy)
        self.store.path.write_bytes(encode(legacy))
        self.store = StateStore(self.root)
        self.correction("local", {"paths": []})
        view = snapshot(self.store.read(), now=NOW)
        self.assertTrue(all(a["scope_status"] == "unavailable" and "scope" not in a for a in view["attempts"]))
        with self.assertRaisesRegex(StateError, "HELD.*attempt"):
            self.claim("three", "three-attempt")
        self.observation("cancelled")
        with self.assertRaisesRegex(StateError, "HELD.*two-attempt"):
            self.claim("three", "three-attempt")
        self.observation("cancelled", aid="two-attempt")
        self.claim("three", "three-attempt")

    def test_uncertain_operation_holds_frozen_paths_after_terminal_attempt(self):
        self.request(paths=["src/original"])
        self.request("overlap", paths=["src/original/child.py"])
        self.request("disjoint", paths=["src/replacement"])
        self.claim()
        self.operation()
        self.observe_operation("unknown")
        self.observation("completed")
        self.correction("local", {"paths": ["src/replacement"]})
        with self.assertRaisesRegex(StateError, "HELD.*operation"):
            self.claim("overlap", "overlap-attempt")
        self.claim("disjoint", "disjoint-attempt")
        self.observe_operation("failed", reconcile=True)
        self.claim("overlap", "overlap-attempt")

    def test_legacy_uncertain_operation_with_unknown_scope_holds_disjoint_mutation(self):
        self.request()
        self.request("unrelated")
        self.claim()
        self.operation()
        self.observation("completed")
        legacy = self.store.read()
        del legacy["attempts"]["attempt"]["scope"]
        seal(legacy)
        self.store.path.write_bytes(encode(legacy))
        with self.assertRaisesRegex(StateError, "HELD.*operation"):
            self.claim("unrelated", "new-attempt")
        self.observe_operation("failed", reconcile=True)
        self.claim("unrelated", "new-attempt")

    def test_same_target_different_action_and_disjoint_tasks_require_reconciliation(self):
        for outcome in ("intended", "unknown"):
            with self.subTest(outcome=outcome):
                first, second = "first-" + outcome, "second-" + outcome
                self.request(first)
                self.request(second)
                self.claim(first, first)
                self.claim(second, second)
                self.operation(first, "create", aid=first, target="cloud:" + outcome)
                if outcome == "unknown":
                    self.observe_operation("unknown", oid=first)
                before = self.store.read()
                with self.assertRaisesRegex(StateError, "RECONCILE_FIRST"):
                    self.operation(second, "delete", aid=second, target="cloud:" + outcome)
                self.assertEqual(self.store.read(), before)
                self.observe_operation("failed", reconcile=True, oid=first)
                self.operation(second, "delete", aid=second, target="cloud:" + outcome)

    def test_same_intent_candidates_cannot_reuse_other_attempt_checks(self):
        self.request()
        self.claim(aid="candidate-a")
        self.result("candidate-a", identity=self.identity("workspace:candidate-a"))
        self.observation("completed", aid="candidate-a")
        self.evidence("proof-a", aid="candidate-a")
        original_inputs = self.store.read()["attempts"]["candidate-a"]["inputs"]
        self.claim(aid="candidate-b")
        self.result("candidate-b", identity=self.identity("workspace:candidate-b"))
        self.observation("completed", aid="candidate-b")
        self.operation(action="integrate", aid="candidate-b")
        self.observe_operation("succeeded")
        self.assertEqual(self.store.read()["attempts"]["candidate-b"]["inputs"], original_inputs)
        before = self.store.read()
        with self.assertRaisesRegex(StateError, "CHECKS"):
            self.command("integrate_candidate", dict(attempt_id="candidate-b", operation_id="integration",
                                                      checks=["proof-a"]))
        self.assertEqual(self.store.read(), before)
        self.evidence("proof-b", aid="candidate-b")
        self.command("integrate_candidate", dict(attempt_id="candidate-b", operation_id="integration",
                                                  checks=["proof-b"]))
        view = snapshot(self.store.read(), now=NOW)
        proofs = view["tasks"][0]["acceptance"][0]["evidence"]
        self.assertEqual([e["applicability"] for e in proofs], ["current", "current"])
        self.assertEqual([e["identity"]["candidate"] for e in proofs],
                         ["workspace:candidate-a", "workspace:candidate-b"])

    def test_checks_and_integration_bind_every_reported_identity_component(self):
        self.request()
        self.claim()
        self.result()
        self.observation("completed")
        self.evidence()
        for field in ("candidate", "source", "base", "check_inputs"):
            with self.subTest(field=field):
                wrong = self.identity()
                wrong[field] = "different:" + field
                before = self.store.read()
                with self.assertRaisesRegex(StateError, "RESULT"):
                    self.operation("wrong-operation-" + field, "integrate", identity=wrong)
                self.assertEqual(self.store.read(), before)
                self.evidence("wrong-proof-" + field, identity=wrong)
        self.operation(action="integrate")
        self.observe_operation("succeeded")
        for field in ("candidate", "source", "base", "check_inputs"):
            with self.subTest(check=field), self.assertRaisesRegex(StateError, "CHECKS"):
                self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration",
                                                          checks=["wrong-proof-" + field]))
        self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=["proof"]))

    def test_integration_compares_observed_identity_not_only_intended_identity(self):
        self.request()
        self.claim()
        self.result()
        self.observation("completed")
        self.evidence()
        self.operation(action="integrate")
        before = self.store.read()
        with self.assertRaisesRegex(StateError, "IDENTITY_UNAVAILABLE"):
            self.command("observe_operation", dict(id="integration", outcome="succeeded", reference="target:read-back",
                                                    observed_at=NOW, reconciliation=False))
        self.assertEqual(self.store.read(), before)
        observed = self.identity()
        observed["base"] = "git:different-actual-base"
        self.observe_operation("succeeded", identity=observed)
        with self.assertRaisesRegex(StateError, "OPERATION"):
            self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=["proof"]))
        state = self.store.read()
        self.assertEqual(state["operations"]["integration"]["observation"]["identity"], observed)
        self.assertFalse(state["attempts"]["attempt"]["integrated"])

    def test_checks_for_identical_candidate_still_bind_exact_attempt(self):
        self.request()
        for aid in ("first", "second"):
            self.claim(aid=aid)
            self.result(aid)
            self.observation("completed", aid=aid)
        self.evidence("first-proof", aid="first")
        self.operation(action="integrate", aid="second")
        self.observe_operation("succeeded")
        with self.assertRaisesRegex(StateError, "CHECKS"):
            self.command("integrate_candidate", dict(attempt_id="second", operation_id="integration", checks=["first-proof"]))
        self.assertEqual(snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"][0]["evidence"][0]["applicability"],
                         "current")

    def test_legacy_unbound_proof_and_operation_are_not_blessed(self):
        self.request()
        self.claim()
        self.result()
        self.observation("completed")
        self.evidence()
        self.operation(action="integrate")
        self.observe_operation("succeeded")
        legacy = self.store.read()
        del legacy["evidence"]["proof"]["identity"]
        del legacy["operations"]["integration"]["identity"]
        seal(legacy)
        self.store.path.write_bytes(encode(legacy))
        view = snapshot(self.store.read(), now=NOW)
        self.assertEqual(view["tasks"][0]["acceptance"][0]["evidence"][0]["applicability"], "unavailable")
        with self.assertRaisesRegex(StateError, "CHECKS"):
            self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=["proof"]))
        self.evidence("new-proof")
        with self.assertRaisesRegex(StateError, "OPERATION"):
            self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=["new-proof"]))
        legacy = self.store.read()
        del legacy["attempts"]["attempt"]["result"]["identity"]
        seal(legacy)
        self.store.path.write_bytes(encode(legacy))
        with self.assertRaisesRegex(StateError, "IDENTITY_UNAVAILABLE"):
            self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=["new-proof"]))
        self.assertNotIn("identity", self.store.read()["attempts"]["attempt"]["result"])

    def test_late_result_retained_but_conflicting_integration_rejected(self):
        self.request()
        self.claim()
        self.correction("goal-local", {"outcome": "Changed required behavior"}, collection="goals")
        self.result()
        self.observation("completed")
        self.evidence()
        with self.assertRaisesRegex(StateError, "STALE_INPUTS"):
            self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="none", checks=["proof"]))
        self.assertIsNotNone(self.store.read()["attempts"]["attempt"]["result"])

    def test_unrelated_revision_does_not_invalidate_candidate_and_integration_is_observed(self):
        self.request()
        self.claim()
        self.request("unrelated")
        self.result()
        self.observation("completed")
        self.evidence()
        self.operation(action="integrate")
        self.observe_operation("succeeded")
        self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration", checks=["proof"]))
        self.assertTrue(self.store.read()["attempts"]["attempt"]["integrated"])

    def test_result_idempotence_and_payload_conflict(self):
        self.request()
        self.claim()
        self.result()
        self.result()
        before = self.store.read()
        with self.assertRaisesRegex(StateError, "RESULT_CONFLICT"):
            self.command("record_result", dict(attempt_id="attempt", artifact="other", summary="different",
                                                identity=self.identity("other")))
        self.assertEqual(self.store.read(), before)

    def test_command_retry_returns_original_receipt_after_later_revision(self):
        command = dict(project_id="project", command_id="stable", expected_revision=0,
                       operation="set_phase", payload={"phase": "review"})
        first = self.store.apply(command)
        self.command("set_phase", {"phase": "implementation"})
        self.assertEqual(first, self.store.apply(command))
        before = self.store.read()
        command["payload"]["phase"] = "held"
        with self.assertRaisesRegex(StateError, "IDEMPOTENCY_CONFLICT"):
            self.store.apply(command)
        self.assertEqual(before, self.store.read())

    def test_cli_grows_and_reopens_snapshot_above_former_size_bound(self):
        self.request()
        self.correction("local", {"title": "Keep the original correction"})
        expected = self.store.read()
        for marker in ("a", "b"):
            source = dict(id=f"source-{marker}", kind="document", reference=f"host:{marker}",
                          excerpt=marker * (2 * 1024 * 1024), available=True)
            receipt = self.command("record_source", source)
            expected["sources"][source["id"]] = source
            expected["receipts"][f"command-{self.sequence}"] = receipt
            expected["revision"] += 1
        self.assertGreater(self.store.path.stat().st_size, 4 * 1024 * 1024)
        command = dict(project_id="project", command_id="after-size-bound", expected_revision=expected["revision"],
                       operation="set_phase", payload={"phase": "review"})
        cli = [sys.executable, str(ROOT / "harness/architrave_cli.py"), "state", "--repo", str(self.root)]
        result = subprocess.run(cli + ["apply", "--command", "-"], input=encode(command), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        reopened = StateStore(self.root).read()
        expected["phase"] = "review"
        expected["revision"] += 1
        expected["receipts"][command["command_id"]] = json.loads(result.stdout)
        for key in expected.keys() - {"updated_at", "integrity"}:
            self.assertEqual(reopened[key], expected[key], key)

        valid = self.store.path.read_bytes()
        self.assertIn(b'"phase":"review"', valid)
        for invalid, error in (
            (valid.replace(b'"phase":"review"', b'"phase":"held"', 1), b"UNSUPPORTED_EDIT:"),
            (b'{"schema":"architrave.lifecycle.v1",' + valid[1:], b"DUPLICATE_KEY:"),
        ):
            with self.subTest(error=error):
                self.store.path.write_bytes(invalid)
                result = subprocess.run(cli + ["context"], capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(error, result.stderr)

    def test_cli_grows_receipts_above_former_count_bound_and_replays_after_restart(self):
        original = dict(project_id="project", command_id="original", expected_revision=0,
                        operation="set_phase", payload={"phase": "review"})
        original_receipt = self.store.apply(original)
        self.request()
        self.correction("local", {"title": "Retain this correction"})
        before = self.store.read()
        # Prepare an existing valid history to avoid thousands of whole-snapshot replacements.
        former_limit = 4096
        for revision in range(before["revision"], former_limit):
            prior = dict(original, command_id=f"prior-{revision}", expected_revision=revision)
            before["receipts"][prior["command_id"]] = dict(digest=sha256_value(prior), revision=revision + 1,
                                                          result={"operation": "set_phase"}, worker=None)
        before["revision"] = former_limit
        seal(before)
        self.store.path.write_bytes(encode(before))
        self.assertLess(self.store.path.stat().st_size, 4 * 1024 * 1024)

        command = dict(original, command_id="after-count-bound", expected_revision=former_limit,
                       payload={"phase": "held"})
        cli = [sys.executable, str(ROOT / "harness/architrave_cli.py"), "state", "--repo", str(self.root),
               "apply", "--command", "-"]
        result = subprocess.run(cli, input=encode(command), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        after = StateStore(self.root).read()
        before["phase"] = "held"
        before["revision"] = former_limit + 1
        before["receipts"][command["command_id"]] = receipt
        for key in before.keys() - {"updated_at", "integrity"}:
            self.assertEqual(after[key], before[key], key)

        persisted = self.store.path.read_bytes()
        result = subprocess.run(cli, input=encode(original), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), original_receipt)
        for request, options, error in (
            (dict(original, payload={"phase": "held"}), [], b"IDEMPOTENCY_CONFLICT:"),
            (original, ["--worker", "other"], b"IDEMPOTENCY_CONFLICT:"),
            (dict(original, command_id="stale"), [], b"STALE_REVISION:"),
        ):
            with self.subTest(error=error, options=options):
                result = subprocess.run(cli + options, input=encode(request), capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(error, result.stderr)
        self.assertEqual(self.store.path.read_bytes(), persisted)

    def test_concurrent_expected_revision_has_one_winner(self):
        context = multiprocessing.get_context("spawn")
        ready, output = context.Event(), context.Queue()
        workers = [context.Process(target=writer, args=(self.root, str(n), ready, output)) for n in range(2)]
        for process in workers:
            process.start()
        ready.set()
        for process in workers:
            process.join(20)
            self.assertEqual(process.exitcode, 0)
        outcomes = sorted(output.get(timeout=2)[0] for _ in workers)
        self.assertEqual(outcomes, ["STALE_REVISION", "ok"])
        self.assertEqual(len(self.store.read()["receipts"]), 1)

    def test_crash_before_and_after_replace_keeps_matching_receipt(self):
        for after in (False, True):
            root = self.root / str(after)
            StateStore(root).initialize("project")
            code = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lifecycle import StateStore
original = os.replace
def crash(src, dst):
    if sys.argv[3] == 'True':
        original(src, dst)
    os._exit(37)
os.replace = crash
StateStore(sys.argv[2]).apply(dict(project_id='project', command_id='crash', expected_revision=0,
                                 operation='set_phase', payload={'phase':'review'}))
"""
            result = subprocess.run([sys.executable, "-c", code, str(ROOT / "harness"), str(root), str(after)])
            self.assertEqual(result.returncode, 37)
            state = StateStore(root).read()
            self.assertEqual(state["revision"], 1 if after else 0)
            self.assertEqual("crash" in state["receipts"], after)

    def test_unknown_external_outcome_requires_reconciliation_before_retry(self):
        self.request()
        self.claim()
        self.operation()
        self.observe_operation("unknown")
        with self.assertRaisesRegex(StateError, "RECONCILE_FIRST"):
            self.operation("duplicate")
        with self.assertRaisesRegex(StateError, "RECONCILE_FIRST"):
            self.observe_operation("succeeded")
        self.observe_operation("succeeded", reconcile=True)
        self.assertTrue(self.store.read()["operations"]["integration"]["reconciled"])

    def test_strict_yaml_profile_and_unknown_schema_and_unsupported_edits(self):
        for raw in (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e9999}', b'{"x":-1e9999}', b"x: yes", b'{"x": [}',
                    b'{"x":' + b"[" * 50 + b"0" + b"]" * 50 + b"}"):
            with self.subTest(raw=raw[:30]), self.assertRaises(StateError):
                parse(raw)
        state = self.store.read()
        state["schema"] = "unknown"
        seal(state)
        self.store.path.write_bytes(encode(state))
        with self.assertRaisesRegex(StateError, "SCHEMA"):
            self.store.read()
        state["schema"] = "architrave.lifecycle.v1"
        seal(state)
        state["phase"] = "review"
        self.store.path.write_bytes(encode(state))
        with self.assertRaisesRegex(StateError, "UNSUPPORTED_EDIT"):
            self.store.read()

    def test_cycle_and_invalid_reference_roll_back(self):
        self.request()
        before = self.store.read()
        for changes in ({"depends_on": ["local"]}, {"depends_on": ["missing"]}, {"paths": ["../outside"]}):
            with self.assertRaises(StateError):
                self.correction("local", changes)
            self.assertEqual(before, self.store.read())

    def test_scope_and_claimed_human_role_do_not_grant_authority(self):
        self.request()
        self.claim()
        with self.assertRaisesRegex(StateError, "ROLE"):
            self.command("apply_correction", dict(collection="tasks", target="local", changes={"title": "forged"},
                                                  kind="revise", source_refs=["owner"]), worker="worker")
        with self.assertRaisesRegex(StateError, "SHAPE"):
            self.command("record_source", dict(id="forged", kind="owner", reference="worker:forward",
                                               excerpt="deploy", available=True, actor="human"))
        self.source("document", "document")
        with self.assertRaisesRegex(StateError, "OWNER_SOURCE"):
            self.command("apply_correction", dict(collection="tasks", target="local", changes={"disposition": "cancelled"},
                                                  kind="cancel", source_refs=["document"]))

    def test_criterion_only_changes_preserve_unaffected_evidence(self):
        self.request()
        self.command("add_criterion", dict(id="criterion-runtime", task_id="local", expected="Runtime result",
                                          source_refs=["owner"], kind="runtime"))
        self.evidence()
        self.evidence("runtime-proof", "criterion-runtime")
        self.correction("criterion-runtime", {"expected": "Changed runtime result"}, collection="criteria")
        criteria = snapshot(self.store.read(), now=NOW)["tasks"][0]["acceptance"]
        self.assertEqual(criteria[0]["evidence"][0]["applicability"], "current")
        self.assertEqual(criteria[1]["evidence"][0]["applicability"], "stale")

    def test_material_corrections_stale_readiness_and_reopen_only_affected_work(self):
        self.request("unrelated")
        self.evidence("unrelated-proof", "criterion-unrelated")
        self.command("record_progress", dict(task_id="unrelated", progress="Code ready"))
        for change in ("requirement", "criterion", "constraint", "retirement", "addition"):
            with self.subTest(change=change):
                tid, cid = "task-" + change, "constraint-" + change
                self.request(tid)
                self.request(tid + "-dependent")
                self.correction(tid + "-dependent", {"depends_on": [tid]})
                self.command("record_request", dict(goal=self.store.read()["goals"]["goal-" + tid], tasks=[], criteria=[],
                                                     constraints=[dict(id=cid, statement="Keep monitoring",
                                                                       applies_to=[tid], source_refs=["owner"],
                                                                       disposition="active")]))
                self.command("record_progress", dict(task_id=tid, progress="Code ready"))
                before = self.store.read()
                if change == "requirement":
                    self.correction("goal-" + tid, {"outcome": "Require authenticated execution"}, collection="goals")
                elif change == "criterion":
                    self.correction("criterion-" + tid, {"expected": "Check the actual new result"}, collection="criteria")
                elif change == "constraint":
                    self.correction(cid, {"statement": "Keep monitoring and its alerts"}, collection="constraints")
                elif change == "retirement":
                    self.correction(cid, {"disposition": "retired"}, collection="constraints", kind="retire")
                else:
                    self.command("add_criterion", dict(id="additional", task_id=tid, expected="New required behavior",
                                                       source_refs=["owner"], kind="implementation"))
                state = self.store.read()
                view = snapshot(state, now=NOW, task_ids=[tid, tid + "-dependent", "unrelated"])
                self.assertEqual(view["tasks"][0]["progress"], "Code ready")
                self.assertEqual(view["tasks"][0]["readiness"], "stale")
                self.assertEqual(view["next_action"], {"kind": "reevaluate", "task_id": tid})
                self.assertIn("dependency " + tid, view["tasks"][1]["holds"])
                self.assertEqual(before["tasks"]["unrelated"], state["tasks"]["unrelated"])
                self.assertEqual(view["tasks"][2]["readiness"], "current")
                self.assertEqual(view["tasks"][2]["acceptance"][0]["evidence"][0]["applicability"], "current")
                self.claim(tid, "reevaluate-" + change)
                self.assertEqual(self.store.read()["tasks"][tid]["progress"], "In progress")

    def test_title_and_order_only_corrections_preserve_readiness_candidate_and_checks(self):
        for tid in ("alpha", "beta"):
            self.request(tid)
            self.command("record_progress", dict(task_id=tid, progress="Code ready"))
        self.request(paths=["src/one", "src/two"])
        self.command("add_criterion", dict(id="second", task_id="local", expected="Another actual result",
                                          source_refs=["owner"], kind="implementation"))
        self.correction("local", {"depends_on": ["alpha", "beta"]})
        self.claim()
        self.result()
        self.observation("completed")
        self.checked_proof("proof", "attempt")
        self.checked_proof("second-proof", "attempt", cid="second")
        self.command("record_progress", dict(task_id="local", progress="Code ready"))
        before = self.store.read()
        self.source("rename-direction")
        self.correction("local", {"title": "Readable label only"}, source="rename-direction")
        self.correction("local", {"paths": ["src/two", "src/one"], "depends_on": ["beta", "alpha"],
                                   "criteria": ["second", "criterion-local"]}, kind="reorder")
        self.request("elsewhere")
        self.correction("goal-elsewhere", {"outcome": "An unrelated changed requirement"}, collection="goals")
        state = self.store.read()
        self.assertEqual(inputs(before, "local"), inputs(state, "local"))
        view = snapshot(state, now=NOW, task_ids=["local"])
        self.assertEqual(view["tasks"][0]["readiness"], "current")
        self.assertTrue(all(c["evidence"][0]["applicability"] == "current" for c in view["tasks"][0]["acceptance"]))
        self.assertEqual(view["attempts"][0]["applicability"], "current")
        self.assertEqual(view["next_action"], {"kind": "integrate", "task_id": "local"})
        self.operation(action="integrate")
        self.observe_operation("succeeded")
        self.command("integrate_candidate", dict(attempt_id="attempt", operation_id="integration",
                                                  checks=["proof", "second-proof"]))
        view = snapshot(self.store.read(), now=NOW, task_ids=["local"])
        self.assertTrue(view["attempts"][0]["integrated"])
        self.assertEqual({c["id"]: c["qualification"]["status"] for c in view["tasks"][0]["acceptance"]},
                         {"criterion-local": "pass", "second": "pass"})
        self.assertEqual(view["next_action"]["kind"], "review")

    def test_legacy_code_ready_without_binding_is_explicitly_unavailable(self):
        self.request()
        self.command("record_progress", dict(task_id="local", progress="Code ready"))
        legacy = self.store.read()
        del legacy["tasks"]["local"]["ready_inputs"]
        seal(legacy)
        self.store.path.write_bytes(encode(legacy))
        view = snapshot(StateStore(self.root).read(), now=NOW)
        self.assertEqual(view["tasks"][0]["progress"], "Code ready")
        self.assertEqual(view["tasks"][0]["readiness"], "unavailable")
        self.assertEqual(view["next_action"], {"kind": "reevaluate", "task_id": "local"})

    def test_domain_correction_stales_late_worker_and_proof_not_unrelated_work(self):
        self.request("review")
        self.request("billing")
        self.correction("criterion-review", {
            "expected": "Review: responsible actor and all mandatory evidence; Workflow done is not approval"
        }, collection="criteria")
        self.candidate("review", "review-old", "tree:strict-review", integrate=False)
        self.candidate("billing", "billing-current", "tree:billing", integrate=False)
        self.command("record_source", dict(
            id="waiver-owner", kind="owner", reference="message:waiver",
            excerpt="Permit an authorized safety waiver in Review only; Workflow done still does not approve.",
            available=True,
        ))
        self.correction("criterion-review", {
            "expected": "Review: responsible actor and evidence OR authorized safety waiver; Workflow done is not approval",
            "source_refs": ["owner", "waiver-owner"],
        }, collection="criteria", source="waiver-owner")
        resumed = StateStore(self.root).read()
        self.assertEqual(attempt_applicability(resumed, resumed["attempts"]["review-old"]), "stale")
        self.assertEqual(evidence_applicability(resumed, resumed["evidence"]["proof-review-old"]), "stale")
        self.assertEqual(attempt_applicability(resumed, resumed["attempts"]["billing-current"]), "current")
        with self.assertRaisesRegex(StateError, "STALE_INPUTS"):
            self.operation("late-review", "integrate", aid="review-old")

    def test_domain_resume_keeps_context_exception_and_resolved_source_without_new_store(self):
        self.request("review")
        self.command("record_question", dict(
            id="meaning", question="Does Workflow done approve Review?",
            alternatives=["No", "Yes"], affected=["review"], source_refs=["owner"],
            resolution=None, resolution_sources=[],
        ))
        self.command("resolve_decision", dict(id="meaning", resolution="No", source_refs=["owner"]))
        self.correction("criterion-review", {
            "expected": "Review approval: actor plus evidence or explicitly authorized waiver; Workflow done is execution only"
        }, collection="criteria")
        resumed = snapshot(StateStore(self.root).read(), now=NOW, task_ids=["review"])
        self.assertEqual(resumed["decisions"][0]["resolution"], "No")
        self.assertEqual(resumed["decisions"][0]["resolution_sources"], ["owner"])
        self.assertIn("waiver", resumed["tasks"][0]["acceptance"][0]["expected"])
        self.assertIn("Workflow done is execution only", resumed["tasks"][0]["acceptance"][0]["expected"])
        self.assertNotIn("decision meaning", resumed["tasks"][0]["holds"])

    def test_scoped_context_keeps_constraint_and_decision_correction_meanings_and_sources(self):
        self.request()
        self.request("unrelated")
        for sid in ("initial", "revision", "retirement", "move", "answer-a", "answer-b", "supersession"):
            self.source(sid)
        for tid in ("local", "unrelated"):
            self.command("record_request", dict(goal=self.store.read()["goals"]["goal-" + tid], tasks=[], criteria=[],
                                                 constraints=[dict(id="bounded-" + tid, statement="Keep monitoring",
                                                                   applies_to=[tid], source_refs=["initial"],
                                                                   disposition="active")]))
        self.correction("bounded-local", {"statement": "Keep monitoring and alerts"},
                        collection="constraints", source="revision")
        self.correction("bounded-local", {"disposition": "retired"},
                        collection="constraints", kind="retire", source="retirement")
        self.correction("bounded-local", {"applies_to": ["unrelated"]},
                        collection="constraints", source="move")
        for did, answer, sid in (("old", "A", "answer-a"), ("new", "B", "answer-b")):
            self.command("record_question", dict(id=did, question="Choose behavior", alternatives=["A", "B"],
                                                 affected=["local"], source_refs=["owner"],
                                                 resolution=None, resolution_sources=[]))
            self.command("resolve_decision", dict(id=did, resolution=answer, source_refs=[sid]))
        self.command("supersede_decision", dict(id="old", replacement="new", source_refs=["supersession"]))
        state = self.store.read()
        view = snapshot(state, now=NOW, task_ids=["local"])
        self.assertEqual([c["id"] for c in view["constraints"]], ["bounded-local"])
        self.assertEqual(view["constraints"][0]["disposition"], "retired")
        self.assertEqual(view["tasks"][0]["constraints"], [])
        changes = [c for c in view["corrections"] if c["collection"] == "constraints"]
        self.assertEqual([c["kind"] for c in changes], ["revise", "retire", "revise"])
        self.assertEqual(changes[0]["before"]["statement"], "Keep monitoring")
        self.assertEqual(changes[0]["after"]["statement"], "Keep monitoring and alerts")
        self.assertEqual(changes[1]["before"]["disposition"], "active")
        self.assertEqual(changes[1]["after"]["disposition"], "retired")
        supersession = next(c for c in view["corrections"] if c["kind"] == "supersede")
        self.assertEqual(supersession["before"]["resolution"], "A")
        self.assertEqual(supersession["after"]["resolution"], "B")
        for sid in ("initial", "revision", "retirement", "move", "answer-a", "answer-b", "supersession"):
            self.assertIn(sid, view["sources"])
            self.assertNotIn("excerpt", view["sources"][sid])
        self.assertEqual(view["decisions"][0]["superseded_by"], "new")
        view["constraints"][0]["statement"] = "Changed returned context"
        self.assertEqual(state["constraints"]["bounded-local"]["statement"], "Keep monitoring and alerts")

    def test_renderer_deterministic_escaped_unknown_and_stale(self):
        self.request()
        self.correction("local", {"title": "<script>alert(1)</script>"})
        data = {"lifecycle": snapshot(self.store.read(), now=NOW), "title": "<owner>", "refresh": 30}
        before = copy.deepcopy(data)
        first = program_board.render(data)
        self.assertEqual(first, program_board.render(data))
        self.assertEqual(before, data)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", first)
        self.assertNotIn("<script>alert(1)", first)
        self.assertIn("unknown", first)
        failed = program_board.render(dict(data, refresh_error="<invalid store>"))
        self.assertIn("Refresh failed; STALE", failed)
        self.assertIn("refresh overdue", first)
        self.assertIn("Stopped watcher", program_board.render(dict(data, stopped=True)))

    def test_read_snapshot_does_not_mutate_canonical_inputs(self):
        self.request()
        self.source("extra")
        self.command("record_request", dict(goal=self.store.read()["goals"]["goal-local"], tasks=[], criteria=[],
                                             constraints=[dict(id="bounded", statement="Keep monitoring",
                                                               applies_to=["local"], source_refs=["extra"], disposition="active")]))
        state = self.store.read()
        before = copy.deepcopy(state)
        snapshot(state, now=NOW)
        self.assertEqual(before, state)

    def test_migration_ids_original_sources_dual_write_and_no_spec_fallback(self):
        root = self.root / "migration"
        root.mkdir()
        original = "| Task | Status |\n| --- | --- |\n| First | Code ready |\n| Second | |\n"
        (root / "tasks.md").write_text(original)
        (root / "SPEC.md").write_text("Obsolete")
        store = StateStore(root)
        state = store.initialize("migration", import_tasks=True)
        self.assertEqual(len(state["tasks"]), 2)
        self.assertEqual(state["sources"]["source-tasks-import"]["excerpt"], original)
        self.assertEqual(state["evidence"], {})
        self.assertEqual(state["attempts"], {})
        self.assertEqual(store.read(), state)
        (root / "tasks.md").write_text(task_projection(state))
        self.assertEqual(store.read(), state)
        (root / "tasks.md").write_text(original + "| Hidden write | Code ready |\n")
        with self.assertRaisesRegex(StateError, "DUAL_WRITE"):
            store.read()
        with self.assertRaisesRegex(StateError, "DUAL_WRITE"):
            program_board.build(root, "11111111-1111-1111-1111-111111111111")

    def test_moved_state_requires_reconciliation_not_ownership_release(self):
        self.request()
        self.claim()
        other = self.root / "other"
        (other / ".architrave").mkdir(parents=True)
        (other / ".architrave/state.yaml").write_bytes(self.store.path.read_bytes())
        moved = StateStore(other)
        state = moved.read()
        command = dict(project_id="project", command_id="move", expected_revision=state["revision"],
                       operation="set_phase", payload={"phase": "review"})
        with self.assertRaisesRegex(StateError, "LOCATION_RECONCILIATION"):
            moved.apply(command)
        command.update(operation="reconcile_location", payload={"reference": "host:handoff"})
        with self.assertRaisesRegex(StateError, "OWNERSHIP"):
            moved.apply(command)

    def test_explicit_handoff_can_record_finished_read_only_observations(self):
        self.request()
        self.claim(read_only=True)
        other = self.root / "other"
        (other / ".architrave").mkdir(parents=True)
        (other / ".architrave/state.yaml").write_bytes(self.store.path.read_bytes())
        moved = StateStore(other)
        state = moved.read()
        result = moved.apply(dict(project_id="project", command_id="handoff", expected_revision=state["revision"],
                                  operation="reconcile_location", payload={"reference": "host:verified-handoff",
                                  "read_only_observations": [dict(attempt_id="attempt", activity="completed",
                                                                  reference="host:completed-review", observed_at=NOW)]}))
        self.assertEqual(result["revision"], state["revision"] + 1)
        self.assertEqual(moved.read()["attempts"]["attempt"]["activity"], "completed")
        self.assertEqual(moved.read()["location"]["repository"], str(other.resolve()))

    def test_handoff_cannot_release_mutable_or_unknown_scope_by_observation(self):
        self.request()
        self.claim()
        before = self.store.path.read_bytes()
        payload = {"reference": "host:handoff",
                   "read_only_observations": [dict(attempt_id="attempt", activity="completed",
                                                   reference="host:claimed-terminal", observed_at=NOW)]}
        with self.assertRaisesRegex(StateError, "OWNERSHIP"):
            self.command("reconcile_location", payload)
        self.assertEqual(self.store.path.read_bytes(), before)
        older = self.store.read()
        older["attempts"]["attempt"].pop("scope")
        self.store._write(older)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(StateError, "OWNERSHIP"):
            self.command("reconcile_location", payload)
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_read_only_handoff_does_not_clear_uncertain_external_operations(self):
        self.request()
        self.claim()
        self.operation()
        self.observation("completed")
        self.request("review")
        self.claim("review", "review-attempt", read_only=True)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(StateError, "OWNERSHIP"):
            self.command("reconcile_location", {"reference": "host:handoff",
                "read_only_observations": [dict(attempt_id="review-attempt", activity="completed",
                                                reference="host:completed-review", observed_at=NOW)]})
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_macos_binding_uses_configured_name_not_network_node(self):
        reported_machine.cache_clear()
        self.addCleanup(reported_machine.cache_clear)
        completed = subprocess.CompletedProcess([], 0, stdout="configured-host\n", stderr="")
        with patch("lifecycle.sys.platform", "darwin"), patch("lifecycle.subprocess.run", return_value=completed) as command:
            with patch("lifecycle.platform.node", return_value="network-one"):
                first = reported_machine()
            with patch("lifecycle.platform.node", return_value="network-two"):
                self.assertEqual(reported_machine(), first)
            self.assertEqual(first, "macos:configured-host")
            self.assertEqual(command.call_count, 1)

    def test_macos_missing_host_identity_does_not_silently_fall_back(self):
        reported_machine.cache_clear()
        self.addCleanup(reported_machine.cache_clear)
        with patch("lifecycle.sys.platform", "darwin"), patch("lifecycle.subprocess.run", side_effect=OSError("unavailable")):
            with self.assertRaisesRegex(StateError, "HOST_IDENTITY_UNAVAILABLE"):
                reported_machine()

    def test_unavailable_source_holds_work_without_fabricated_answer(self):
        self.request()
        self.command("observe_source", {"id": "owner", "available": False})
        self.assertIn("source unavailable: owner", snapshot(self.store.read(), now=NOW)["tasks"][0]["holds"])

    def test_classification_dispatches_unrun_qualification_without_verifying_it(self):
        self.request()
        self.candidate("local", "written", "tree:written")
        self.command("select_output", dict(task_id="local", attempt_id="written", checks=[]))
        view = snapshot(self.store.read(), now=NOW)
        self.assertEqual(("Code ready", "ready_to_qualify"), tuple(view["tasks"][0][k]
                         for k in ("progress", "classification")))
        self.assertEqual({"kind": "qualify", "task_id": "local"}, view["next_action"])
        self.command("claim_task", dict(id="qualifier", task_id="local", worker="review-worker",
                                        host="host:qualifier", read_only=True, purpose="qualification"))
        self.assertEqual("Code ready", self.store.read()["tasks"]["local"]["progress"])
        self.assertEqual("running", snapshot(self.store.read(), now=NOW)["tasks"][0]["classification"])
        s = self.store.read()
        proof = copy.deepcopy(s["evidence"]["proof-written"])
        proof.update(id="qualified", artifact="check:qualified")
        proof.pop("finalization")
        self.command("record_evidence", proof, worker="review-worker")
        self.command("finalize_evidence", dict(evidence_id="qualified", outcome="completed",
                     reference="teardown:qualified", observed_at=NOW), worker="review-worker")
        self.observation("completed", aid="qualifier")
        self.command("select_output", dict(task_id="local", attempt_id="written", checks=["qualified"]))
        self.assertEqual("verified_complete", snapshot(self.store.read(), now=NOW)["tasks"][0]["classification"])

    def test_classification_unknown_preflight_reclassifies_only_affected_work(self):
        self.request()
        self.request("independent")
        unknown = dict(criterion_id="criterion-local", status="unknown", evidence="Availability has not been checked",
                       reference="observation:unrun", observed_at=NOW,
                       preflight=dict(action="Read the configured service health only", grant_ref="owner"))
        receipt = self.command("observe_prerequisite", unknown)
        s = self.store.read()
        original_inputs = inputs(s, "local")
        view = snapshot(s, now=NOW)
        self.assertEqual("unknown_prerequisite", view["tasks"][0]["classification"])
        self.assertEqual({"work", "preflight"}, {a["kind"] for a in view["runnable_actions"]})
        with self.assertRaisesRegex(StateError, "prerequisite"):
            self.claim()
        self.command("claim_task", dict(id="inspect", task_id="local", worker="worker",
                                        host="host:read-only", read_only=True, purpose="preflight"))
        with self.assertRaisesRegex(StateError, "read-only"):
            self.operation(aid="inspect")
        self.command("observe_prerequisite", dict(criterion_id="criterion-local", status="available",
                     evidence="Read-only health returned the required endpoint", reference="host:health",
                     observed_at=NOW, attempt_id="inspect"), worker="worker")
        self.observation("completed", aid="inspect")
        s = self.store.read()
        self.assertEqual(original_inputs, inputs(s, "local"))
        self.assertEqual("unknown", receipt["result"]["observation"]["status"])
        self.assertEqual(["work", "work"], [a["kind"] for a in snapshot(s, now=NOW)["runnable_actions"]])
        self.claim()

    def test_classification_real_blockers_require_metadata_and_denial_release(self):
        self.request()
        self.request("spare")
        denied = dict(criterion_id="criterion-local", status="denied", evidence="Host denied the configured action",
                      reference="host:denied", observed_at=NOW)
        with self.assertRaisesRegex(StateError, "responsible owner"):
            self.command("observe_prerequisite", denied)
        denied.update(owner="owner:permission", release_condition="Host grants exactly the configured action")
        self.command("observe_prerequisite", denied)
        view = snapshot(self.store.read(), now=NOW)
        self.assertEqual("blocked", view["tasks"][0]["classification"])
        self.assertEqual("criterion-local", view["tasks"][0]["dispatch"]["blockers"][0]["criterion_id"])
        self.assertEqual([{"kind": "work", "task_id": "spare"}], view["runnable_actions"])
        self.correction("criterion-local", {"expected": "Revised criterion"}, collection="criteria")
        self.assertEqual("blocked", snapshot(self.store.read(), now=NOW)["tasks"][0]["classification"])
        released = dict(criterion_id="criterion-local", status="available", evidence="Host observed exact new grant",
                        reference="host:grant", observed_at=NOW)
        with self.assertRaises(StateError):
            self.command("observe_prerequisite", released)
        self.command("observe_prerequisite", dict(released, release_sources=["owner"]))
        self.assertEqual("implementation_needed", snapshot(self.store.read(), now=NOW)["tasks"][0]["classification"])

    def test_classification_partial_legacy_checks_are_runnable_not_real_blockers(self):
        self.request()
        self.candidate("local", "written", "tree:written")
        self.command("select_output", dict(task_id="local", attempt_id="written", checks=[]))
        s = self.store.read()
        proof = copy.deepcopy(s["evidence"]["proof-written"])
        proof.update(id="legacy", artifact="check:legacy", check={"name": "legacy", "environment": "fixture-local"})
        proof.pop("finalization")
        self.command("record_evidence", proof)
        self.command("select_output", dict(task_id="local", attempt_id="written", checks=["legacy"]))
        task = snapshot(self.store.read(), now=NOW)["tasks"][0]
        self.assertEqual("unfinalized", task["acceptance"][0]["qualification"]["status"])
        self.assertEqual("ready_to_qualify", task["classification"])
        self.assertTrue(task["dispatch"]["eligible"])
        self.assertEqual([], task["dispatch"]["blockers"])

    def test_classification_denied_check_does_not_hold_other_read_only_criteria(self):
        self.request()
        self.command("add_criterion", dict(id="metadata", task_id="local", expected="Read configured metadata",
                                           source_refs=["owner"], kind="runtime"))
        self.candidate("local", "written", "tree:written")
        self.command("observe_prerequisite", dict(criterion_id="criterion-local", status="denied",
                     evidence="Paid comparison prohibited", reference="host:prohibition", observed_at=NOW,
                     owner="owner:paid-comparison", release_condition="Owner authorizes only the paid comparison"))
        task = snapshot(self.store.read(), now=NOW)["tasks"][0]
        self.assertEqual("ready_to_qualify", task["classification"])
        self.assertEqual(["metadata"], task["dispatch"]["criteria"])
        self.command("claim_task", dict(id="metadata-worker", task_id="local", worker="reader", host="host:reader",
                                        read_only=True, purpose="qualification", criteria=["metadata"]))
        s = self.store.read()
        proof = copy.deepcopy(s["evidence"]["proof-written"])
        proof.update(id="forbidden", artifact="check:forbidden")
        with self.assertRaises(StateError):
            self.command("record_evidence", proof, worker="reader")
        proof.update(id="metadata-proof", artifact="check:metadata", criterion_id="metadata",
                     inputs=inputs(s, "local", "metadata"))
        self.command("record_evidence", proof, worker="reader")
        self.observation("completed", aid="metadata-worker")
        self.assertEqual("denied", self.store.read()["criteria"]["criterion-local"]["prerequisite"]["status"])
        self.assertNotEqual("verified_complete", snapshot(self.store.read(), now=NOW)["tasks"][0]["classification"])

    def test_classification_unknown_without_grant_preserves_unaffected_qualification(self):
        self.request()
        self.command("add_criterion", dict(id="metadata", task_id="local", expected="Read configured metadata",
                                           source_refs=["owner"], kind="runtime"))
        self.candidate("local", "written", "tree:written")
        self.command("observe_prerequisite", dict(criterion_id="criterion-local", status="unknown",
                     evidence="Comparison not inspected; no inspection grant", reference="host:unrun", observed_at=NOW))
        view = snapshot(self.store.read(), now=NOW)
        task = view["tasks"][0]
        self.assertEqual("ready_to_qualify", task["classification"])
        self.assertEqual(["metadata"], task["dispatch"]["criteria"])
        self.assertEqual([{"kind": "qualify", "task_id": "local"}], view["runnable_actions"])
        with self.assertRaises(StateError):
            self.command("claim_task", dict(id="comparison-worker", task_id="local", worker="reader", host="host:reader",
                         read_only=True, purpose="qualification", criteria=["criterion-local"]))
        self.command("claim_task", dict(id="metadata-worker", task_id="local", worker="reader", host="host:reader",
                                        read_only=True, purpose="qualification", criteria=["metadata"]))
        with self.assertRaises(StateError):
            self.command("claim_task", dict(id="duplicate-worker", task_id="local", worker="other", host="host:other",
                         read_only=True, purpose="qualification", criteria=["metadata"]))
        self.assertEqual([], snapshot(self.store.read(), now=NOW)["runnable_actions"])
        self.observation("completed", aid="metadata-worker")
        self.assertEqual("unknown", self.store.read()["criteria"]["criterion-local"]["prerequisite"]["status"])
        self.command("observe_source", dict(id="owner", available=False))
        self.assertEqual([], snapshot(self.store.read(), now=NOW)["runnable_actions"])
        with self.assertRaises(StateError):
            self.command("claim_task", dict(id="unavailable-source", task_id="local", worker="reader", host="host:reader",
                         read_only=True, purpose="qualification", criteria=["metadata"]))

    def test_classification_concurrent_and_duplicate_preflight_claims_have_one_owner(self):
        self.request()
        self.command("observe_prerequisite", dict(criterion_id="criterion-local", status="unknown",
                     evidence="Inspection unrun", reference="fixture:unrun", observed_at=NOW,
                     preflight=dict(action="Read configured health only", grant_ref="owner")))
        revision = self.store.read()["revision"]
        ctx = multiprocessing.get_context("spawn")
        ready, output = ctx.Event(), ctx.Queue()
        children = [ctx.Process(target=classification_claim_writer, args=(str(self.root), revision, cid, ready, output))
                    for cid in ("preflight-a", "preflight-b")]
        for child in children:
            child.start()
        ready.set()
        results = [output.get(timeout=10) for _ in children]
        for child in children:
            child.join(10)
            self.assertEqual(0, child.exitcode)
        self.assertEqual(["STALE_REVISION", "ok"], sorted(result[0] for result in results))
        s = self.store.read()
        self.assertEqual(1, len(s["attempts"]))
        winner = next(iter(s["attempts"]))
        replay = dict(project_id="project", command_id=winner, expected_revision=revision, operation="claim_task",
                      payload=dict(id=winner, task_id="local", worker=winner, host="fixture:host",
                                   read_only=True, purpose="preflight"))
        self.assertEqual(s["receipts"][winner], self.store.apply(replay))
        with self.assertRaises(StateError):
            self.command("claim_task", dict(id="third", task_id="local", worker="third", host="fixture:third",
                                            read_only=True, purpose="preflight"))
        self.assertEqual("running", snapshot(self.store.read(), now=NOW)["tasks"][0]["classification"])

    def test_classification_unknown_without_grant_and_stopped_preflight_cannot_release(self):
        self.request()
        unknown = dict(criterion_id="criterion-local", status="unknown", evidence="Inspection unrun",
                       reference="fixture:unrun", observed_at=NOW)
        self.command("observe_prerequisite", unknown)
        self.assertEqual("unknown_prerequisite", snapshot(self.store.read(), now=NOW)["tasks"][0]["classification"])
        self.assertFalse(snapshot(self.store.read(), now=NOW)["tasks"][0]["dispatch"]["eligible"])
        with self.assertRaises(StateError):
            self.command("claim_task", dict(id="no-grant", task_id="local", worker="worker", host="fixture:host",
                                            read_only=True, purpose="preflight"))
        self.command("observe_prerequisite", dict(unknown, preflight=dict(action="Read configured health", grant_ref="owner")))
        self.command("claim_task", dict(id="inspect", task_id="local", worker="worker", host="fixture:host",
                                        read_only=True, purpose="preflight"))
        self.command("request_stop", dict(attempt_id="inspect"))
        with self.assertRaises(StateError):
            self.command("observe_prerequisite", dict(criterion_id="criterion-local", status="available",
                         evidence="Claimed health", reference="fixture:health", observed_at=NOW,
                         attempt_id="inspect"), worker="worker")
        self.assertEqual("unknown", self.store.read()["criteria"]["criterion-local"]["prerequisite"]["status"])

    def test_classification_stop_uncertain_effect_and_no_evidence_never_complete(self):
        self.request()
        self.claim()
        self.operation()
        self.command("request_stop", dict(attempt_id="attempt"))
        self.observation("cancelled", ack=True)
        self.command("record_progress", dict(task_id="local", progress="Code ready"))
        task = snapshot(self.store.read(), now=NOW)["tasks"][0]
        self.assertEqual("held", task["classification"])
        self.assertFalse(task["dispatch"]["eligible"])
        self.assertEqual("unavailable", task["acceptance"][0]["qualification"]["status"])
        self.assertEqual([], task["dispatch"]["blockers"])

    def test_read_does_not_recreate_store_removed_before_lock_acquisition(self):
        directory = self.store.path.parent
        moved = self.root / "moved"
        acquire = FileLock.__enter__

        def move_before_acquire(lock):
            directory.rename(moved)
            return acquire(lock)

        with patch.object(FileLock, "__enter__", move_before_acquire):
            with self.assertRaises(FileNotFoundError):
                self.store.read()
        self.assertTrue(moved.is_dir())
        self.assertFalse(directory.exists())
        moved.rename(directory)
        self.assertEqual("project", self.store.read()["project_id"])

    def test_skill_context_reads_selected_store_without_bootstrapping_missing_store(self):
        root = self.root / "empty"
        root.mkdir()
        skill = (ROOT / "skills/architrave/SKILL.md").read_text()
        example = next(part for part in skill.split("`") if part.startswith("python harness/architrave_cli.py state --repo"))
        command = [sys.executable, *(str(root) if arg == "<target>" else arg for arg in example.split()[1:])]
        missing = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(2, missing.returncode)
        self.assertEqual("error", json.loads(missing.stderr)["status"])
        self.assertEqual([], list(root.iterdir()))
        StateStore(root).initialize("selected")
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual("selected", json.loads(result.stdout)["project_id"])

    def test_cli_round_trip_real_import_context_and_board(self):
        root = self.root / "cli"
        root.mkdir()
        (root / "tasks.md").write_bytes(b"| Task | Status |\r\n| --- | --- |\r\n| CLI behavior | |\r\n")
        command = [sys.executable, str(ROOT / "harness/architrave_cli.py"), "state", "--repo", str(root)]
        result = subprocess.run(command + ["init", "--project", "cli", "--import-tasks"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = subprocess.run(command + ["context", "--now", NOW], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["generated_at"], NOW)
        board = root / "board.html"
        result = subprocess.run([sys.executable, str(ROOT / "harness/program_board.py"), "--ledger", str(root),
                                 "--session", "11111111-1111-1111-1111-111111111111", "--output", str(board)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CLI behavior", board.read_text())
        self.assertIn("revision 0", board.read_text())

    def test_cli_apply_enforces_frozen_scope_and_exposes_stale_readiness(self):
        self.request(paths=["src/original"])
        self.request("overlap", paths=["src/original/child.py"])
        command = [sys.executable, str(ROOT / "harness/architrave_cli.py"), "state", "--repo", str(self.root)]
        def apply(operation, payload):
            self.sequence += 1
            envelope = dict(project_id="project", command_id=f"cli-{self.sequence}",
                            expected_revision=self.store.read()["revision"], operation=operation, payload=payload)
            return subprocess.run(command + ["apply", "--command", "-"], input=encode(envelope).decode(),
                                  capture_output=True, text=True)
        result = apply("claim_task", dict(id="cli-attempt", task_id="local", worker="worker", host="session:cli"))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = apply("apply_correction", dict(collection="tasks", target="local", changes={"paths": ["src/new"]},
                                                source_refs=["owner"], kind="revise"))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = apply("claim_task", dict(id="overlap-attempt", task_id="overlap", worker="other", host="session:other"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("HELD", result.stderr)
        result = apply("observe_attempt", dict(attempt_id="cli-attempt", activity="completed", stop_acknowledged=False,
                                               reference="host:terminal", observed_at=NOW))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = apply("record_progress", dict(task_id="local", progress="Code ready"))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = apply("apply_correction", dict(collection="criteria", target="criterion-local",
                                                changes={"expected": "The corrected actual result"},
                                                source_refs=["owner"], kind="revise"))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = subprocess.run(command + ["context", "--tasks", "local", "--now", NOW], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        view = json.loads(result.stdout)
        self.assertEqual(view["attempts"][0]["scope"]["paths"], ["src/original"])
        self.assertEqual(view["tasks"][0]["readiness"], "stale")
        self.assertEqual(view["next_action"], {"kind": "reevaluate", "task_id": "local"})

    def test_scoped_context_keeps_obligations_without_replaying_originals(self):
        self.request()
        self.request("unrelated")
        self.source("irrelevant", "document")
        state = self.store.read()
        view = snapshot(state, now=NOW, task_ids=["local"])
        self.assertEqual([g["id"] for g in view["goals"]], ["goal-local"])
        self.assertNotIn("irrelevant", view["sources"])
        self.assertNotIn("excerpt", view["sources"]["owner"])
        self.assertIn("inputs", view["tasks"][0]["acceptance"][0])
        self.assertIn("<script>", StateStore(self.root).read()["sources"]["owner"]["excerpt"])
        data = program_board.build(self.root, "11111111-1111-1111-1111-111111111111", task_ids=["local"])
        self.assertNotIn("Implement unrelated", program_board.render(data))

    def test_explicit_decision_supersession_keeps_original_and_current_answer(self):
        self.request()
        for did in ("old", "new"):
            self.command("record_question", dict(id=did, question="Choose behavior", alternatives=["A", "B"],
                                                 affected=["local"], source_refs=["owner"],
                                                 resolution=None, resolution_sources=[]))
        self.command("resolve_decision", dict(id="old", resolution="A", source_refs=["owner"]))
        self.command("resolve_decision", dict(id="new", resolution="B", source_refs=["owner"]))
        self.command("supersede_decision", dict(id="old", replacement="new", source_refs=["owner"]))
        state = self.store.read()
        self.assertEqual(state["decisions"]["old"]["resolution"], "A")
        self.assertEqual(state["decisions"]["old"]["superseded_by"], "new")
        self.assertEqual(snapshot(state, now=NOW)["next_action"]["task_id"], "local")

    def test_read_only_attempt_preserves_current_and_stale_written_readiness(self):
        self.request()
        self.request("dependent")
        self.correction("dependent", {"depends_on": ["local"]})
        self.command("record_progress", dict(task_id="local", progress="Code ready"))
        ready_inputs = self.store.read()["tasks"]["local"]["ready_inputs"]
        self.claim(read_only=True)
        view = snapshot(self.store.read(), now=NOW)
        self.assertEqual(view["tasks"][0]["readiness"], "current")
        self.assertFalse(view["tasks"][1]["holds"])
        self.observation("completed")
        view = snapshot(self.store.read(), now=NOW)
        self.assertEqual(view["tasks"][0]["readiness"], "current")
        self.assertEqual(view["next_action"]["task_id"], "dependent")
        self.correction("criterion-local", {"expected": "Changed required behavior"}, collection="criteria")
        self.claim(aid="stale-review", read_only=True)
        self.observation("completed", aid="stale-review")
        view = snapshot(self.store.read(), now=NOW)
        self.assertEqual(self.store.read()["tasks"]["local"]["ready_inputs"], ready_inputs)
        self.assertEqual(view["tasks"][0]["readiness"], "stale")
        self.assertEqual(view["next_action"], {"kind": "reevaluate", "task_id": "local"})

    def test_generated_compatibility_view_survives_canonical_updates(self):
        root = self.root / "projection"
        root.mkdir()
        (root / "tasks.md").write_text("| Task | Status |\n| --- | --- |\n| First | |\n")
        store = StateStore(root)
        original = store.initialize("projection", import_tasks=True)
        (root / "tasks.md").write_bytes(task_projection(original).replace("\n", "\r\n").encode("utf-8"))
        store.apply(dict(project_id="projection", command_id="progress", expected_revision=0,
                         operation="record_progress", payload={"task_id": next(iter(original["tasks"])),
                                                               "progress": "In progress"}))
        self.assertEqual(store.read()["revision"], 1)

    def test_imported_in_progress_keeps_scoped_unknown_ownership_hold(self):
        root = self.root / "ownership"
        root.mkdir()
        (root / "tasks.md").write_text("| Task | Status |\n| --- | --- |\n| Live? | In progress |\n| New | |\n")
        state = StateStore(root).initialize("ownership", import_tasks=True)
        view = snapshot(state, now=NOW)
        self.assertIn("migration conflict", view["tasks"][0]["holds"][0])
        self.assertFalse(view["tasks"][1]["holds"])

    def test_legacy_import_preserves_conflict_and_rejects_competing_run_mutations(self):
        repo = self.root / "legacy"
        repo.mkdir()
        for args in (("init", "-q"), ("config", "user.email", "test@example.invalid"),
                     ("config", "user.name", "Test"), ("commit", "--allow-empty", "-qm", "baseline")):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
        runtime = RunStore(repo)
        legacy = runtime.create(goal="Legacy", outcome="Legacy outcome", criteria=[])
        store = StateStore(repo)
        state = store.initialize("legacy", legacy_runs=[f".architrave/runs/{legacy['runId']}"])
        self.assertEqual(state["imports"][0]["state"]["runId"], legacy["runId"])
        self.assertIsNone(state["conflicts"][0]["resolution"])
        with self.assertRaisesRegex(RuntimeFailure, "compete"):
            runtime._transaction(legacy["runId"], lambda s: None, event_type="test.no-dual-write")
        with self.assertRaisesRegex(RuntimeFailure, "competing"):
            runtime.create(goal="New competing run", outcome="no", criteria=[])

    def test_malformed_commands_are_explicit_and_never_replace_snapshot(self):
        before = self.store.path.read_bytes()
        for op, payload in (("set_phase", {"phase": []}), ("record_request", {"goal": [],
                            "tasks": [], "criteria": [], "constraints": []}),
                            ("record_progress", {"task_id": [], "progress": "Code ready"})):
            with self.subTest(op=op), self.assertRaises(StateError):
                self.command(op, payload)
            self.assertEqual(before, self.store.path.read_bytes())

    def test_cli_bounds_commands_from_file_and_stdin_without_replacing_snapshot(self):
        cli = [sys.executable, str(ROOT / "harness/architrave_cli.py"), "state", "--repo", str(self.root),
               "apply", "--command"]
        command = dict(project_id="project", command_id="bounded", expected_revision=0,
                       operation="set_phase", payload={"phase": "review"})
        bounded = encode(command).ljust(4 * 1024 * 1024, b" ")
        nested = command["payload"]["phase"]
        for _ in range(41):
            nested = [nested]
        too_deep = encode(dict(command, payload={"phase": nested}))
        before = self.store.path.read_bytes()
        command_file = self.root / "command.json"
        for data, error in ((bounded + b" ", b"SIZE:"), (too_deep, b"DEPTH:")):
            command_file.write_bytes(data)
            for path, input_data in (("-", data), (str(command_file), None)):
                with self.subTest(error=error, path=path):
                    result = subprocess.run(cli + [path], input=input_data, capture_output=True)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(error, result.stderr)
                    self.assertEqual(self.store.path.read_bytes(), before)

        command_file.write_bytes(bounded)
        result = subprocess.run(cli + [str(command_file)], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.store.read()["phase"], "review")

    def test_real_watcher_refresh_failure_preserves_revision_with_error(self):
        self.request()
        output = self.root / "watch.html"
        process = subprocess.Popen([sys.executable, str(ROOT / "harness/program_board.py"), "--ledger", str(self.root),
                                    "--session", "11111111-1111-1111-1111-111111111111",
                                    "--output", str(output), "--watch", "30"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertIn("program-board:", process.stdout.readline())
            self.assertIsNone(process.poll(), "lifecycle watcher must not exit merely because session logs are absent")
            revision = self.store.read()["revision"]
            self.store.path.write_text("invalid YAML")
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline and "Refresh failed; STALE" not in output.read_text(encoding="utf-8"):
                time.sleep(.2)
            page = output.read_text(encoding="utf-8")
            self.assertIn("Refresh failed; STALE", page)
            self.assertIn(f"revision {revision}", page)
        finally:
            process.terminate()
            process.communicate(timeout=10)
        page = output.read_text(encoding="utf-8")
        if os.name == "nt":
            # TerminateProcess does not run Python signal handlers or the graceful final render.
            self.assertIn("Refresh failed; STALE", page)
            self.assertIn(f"revision {revision}", page)
        else:
            self.assertIn("Stopped watcher", page)


if __name__ == "__main__":
    unittest.main()
