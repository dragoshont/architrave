#!/usr/bin/env python3
"""Installed adoption and host-native lifecycle regressions; live smoke is separate."""

from __future__ import annotations

import json
import hashlib
import os
import datetime as dt
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from architrave_runtime import RunStore, RuntimeFailure, effective_work_budget, feasibility_status, mutable_scopes_overlap, parse_iso, primary_failures, primary_criterion_status, state_summary
from worker_adapters import workspace_fingerprint

_fixture_add_task = RunStore.add_task
RunStore.add_task = lambda self, run_id, task, actor="coordinator": _fixture_add_task(
    self, run_id, {"pushback": "KEEP:test fixture", **task}, actor)
from worker_adapters import command_for, execute_work_packet
from workspaces import WorkspaceManager
from architrave_runtime import find_task, worker_result_registered
from native_host import (_owner_hold, actionable_routes, blocker_routes, ownership_report, routing_observation, requirements_kickoff,
                         refuse_unreconciled_native_workers, incremental_readiness, selected_lifecycle_action,
                         app_runtime_locator, sha256_value)
from lifecycle import StateStore


class NativeHostTests(unittest.TestCase):
    def selected_app_fixture(self):
        with (self.repo / ".gitignore").open("a", encoding="utf-8") as handle:
            handle.write(".architrave/\n")
        subprocess.run(["git", "add", ".gitignore"], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "ignore selected fixture state"],
                       cwd=self.repo, check=True, capture_output=True)
        store = StateStore(self.repo)
        store.initialize("app-capacity")
        def api(operation, payload):
            state = store.read()
            return store.apply({"project_id": state["project_id"], "expected_revision": state["revision"],
                                "command_id": f"app-fixture-{state['revision']}",
                                "operation": operation, "payload": payload})
        api("record_source", {"id": "owner", "kind": "owner", "reference": "fixture:app-capacity",
                             "excerpt": "Independent scoped App capacity fixture.", "available": True})
        ids = ["manual", "metadata", "other-root", "same-root", "next", "after"]
        api("record_request", {
            "goal": {"id": "goal", "outcome": "Exact Root App capacity", "source_refs": ["owner"],
                     "disposition": "active"},
            "tasks": [{"id": tid, "goal_id": "goal", "title": tid, "source_refs": ["owner"],
                       "depends_on": [], "criteria": [f"criterion-{tid}"], "progress": "",
                       "disposition": "active", "activation": "automatic", "paths": [f"scope/{tid}"]}
                      for tid in ids],
            "criteria": [{"id": f"criterion-{tid}", "task_id": tid, "expected": tid,
                          "source_refs": ["owner"], "kind": "implementation"} for tid in ids],
            "constraints": [],
        })
        root = {"clientId": "app-root", "runtimeOwner": "joined-root", "repository": str(self.repo)}
        common = {"repo": str(self.repo), "owner": "joined-root", "appRoot": root}
        scope = selected_lifecycle_action({**common, "action": "app-scope", "taskIds": ["next", "after"]})
        bound = selected_lifecycle_action({**common, "action": "app-bind-owner",
            "targetBinding": scope["targetBinding"], "ownerWorkspace": str(self.repo)})
        def native(action, **extra):
            return selected_lifecycle_action({**common, "projectId": scope["projectId"], "action": action,
                "targetBinding": scope["targetBinding"], "ownerWorkspace": str(self.repo),
                "workspaceBinding": bound["workspace"], **extra})
        return store, api, native

    def test_selected_app_capacity_counts_same_root_unknowns_across_scopes_only(self):
        store, api, native = self.selected_app_fixture()
        for tid, host, read_only in [
            ("manual", "copilot-app:local:coordinator:app-root", False),
            ("metadata", "manual-metadata", True),
            ("other-root", "copilot-app-root:another-root", False),
            ("same-root", "copilot-app-root:app-root", False),
        ]:
            api("claim_task", {"id": f"attempt-{tid}", "task_id": tid, "worker": f"owner-{tid}",
                              "host": host, "read_only": read_only})
        original = store.read()["attempts"]
        reading = native("app-ready", taskIds=["next", "after"])
        self.assertEqual(["attempt-same-root"], reading["liveAttemptIds"])
        self.assertEqual(["owner-same-root"], reading["liveWorkerIds"])
        self.assertEqual(["same-root"], reading["liveTaskIds"])
        claimed = native("app-claim", taskIds=["next"], attemptId="app-next", ownerSessionId="owner-next",
                         capacity=2, commandId="app-claim-next")
        self.assertTrue(claimed["claimRecorded"])
        with self.assertRaises(RuntimeFailure) as error:
            native("app-claim", taskIds=["after"], attemptId="app-after", ownerSessionId="owner-after",
                   capacity=2, commandId="app-claim-after")
        self.assertEqual("CHILD_LIMIT", error.exception.code)
        current = store.read()["attempts"]
        for aid, attempt in original.items():
            self.assertEqual(attempt, current[aid], "capacity inspection must not release or reclassify owners")
        api("observe_attempt", {"attempt_id": "attempt-same-root", "activity": "completed",
            "stop_acknowledged": False, "reference": "Legacy metadata without an issued App request",
            "observed_at": "2026-01-01T10:00:00Z"})
        self.assertEqual(["app-next"], native("app-ready", taskIds=["after"])["liveAttemptIds"],
                         "terminal metadata without issued/receipt records is not an App queue reservation")

    def test_selected_app_request_and_verification_reject_other_root_and_manual_claims(self):
        store, api, native = self.selected_app_fixture()
        for tid, host in [("manual", "manual-metadata"), ("other-root", "copilot-app-root:another-root")]:
            api("claim_task", {"id": f"attempt-{tid}", "task_id": tid, "worker": f"owner-{tid}",
                              "host": host, "read_only": False})
        before = store.read()
        for tid in ["manual", "other-root"]:
            for action, code in [("app-verify-claim", "APP_CLAIM_CHANGED"),
                                 ("app-observe-request", "APP_REQUEST_OWNER_CHANGED")]:
                with self.subTest(task=tid, action=action):
                    with self.assertRaises(RuntimeFailure) as error:
                        native(action, attemptId=f"attempt-{tid}", ownerSessionId=f"owner-{tid}",
                               commandId=f"wrong-root-{tid}", receipt={"status": "queued"},
                               observedAt="2026-12-28T13:00:00Z")
                    self.assertEqual(code, error.exception.code)
                    self.assertEqual(before, store.read())

    def test_selected_app_settlement_requires_host_terminal_and_is_exactly_idempotent(self):
        self.assert_selected_app_terminal_settlement(initial_journal=True)

    def test_selected_app_late_journal_terminal_releases_owner_and_reservation(self):
        self.assert_selected_app_terminal_settlement(initial_journal=False)

    def test_selected_app_idle_terminal_uses_issued_runtime(self):
        self.assert_selected_app_terminal_settlement(initial_journal=True, runtime_metadata="issued")

    def test_selected_app_idle_terminal_uses_scoped_public_runtime_observation(self):
        self.assert_selected_app_terminal_settlement(initial_journal=True, runtime_metadata="observed")

    def test_selected_app_busy_observation_survives_idle_runtime_omission(self):
        self.assert_selected_app_terminal_settlement(initial_journal=True, runtime_metadata="callback")

    def test_selected_app_missing_runtime_mapping_retains_reservation(self):
        self.assert_selected_app_terminal_settlement(initial_journal=True, runtime_metadata="missing")

    def assert_selected_app_terminal_settlement(self, *, initial_journal, runtime_metadata="current"):
        store, api, native = self.selected_app_fixture()
        native("app-claim", taskIds=["next"], attemptId="app-next", ownerSessionId="owner-next",
               capacity=2, commandId="app-claim-next")
        api("claim_task", {"id": "manual-owner", "task_id": "manual", "worker": "unrelated",
                          "host": "manual", "read_only": True})
        identity = {"candidate": "fixture:result", "source": "fixture:source",
                    "base": "fixture:base", "check_inputs": "fixture:checks"}
        if runtime_metadata != "callback":
            api("record_result", {"attempt_id": "app-next", "artifact": identity["candidate"],
                                  "summary": "Scoped result, not acceptance", "identity": identity})
        attempt = store.read()["attempts"]["app-next"]
        runtime = "11111111-1111-4111-8111-111111111111"
        home = (self.repo.parent / "host-profile").resolve()
        with mock.patch.dict(os.environ, {"COPILOT_HOME": str(home)}):
            sys.path.insert(0, str(ROOT / "gates"))
            import delivery_check as check
            journal = check.session_report_path(runtime).parents[1] / "events.jsonl"
            journal.parent.mkdir(parents=True)
            rows = [
                {"id": "header", "type": "session.start", "timestamp": "2026-01-01T10:00:00Z",
                 "parentId": None, "data": {"sessionId": runtime,
                 "context": {"cwd": str(self.repo), "repository": "fixture/repository"}}},
                {"id": "prior", "type": "assistant.turn_end", "timestamp": "2026-01-01T10:00:01Z",
                 "parentId": "header", "data": {"turnId": "previous"}},
            ]
            def write_log():
                journal.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            write_log()
            anchor = check.app_session_anchor(runtime, str(self.repo), "fixture/repository")
            payload = {"stateRepository": str(store.root), "verifiedAppWorkspace": str(self.repo),
                       "reportedRepository": "fixture/repository", "canonicalWorkerId": "owner-next",
                       "claimedAttemptId": "app-next", "claimedInputs": attempt["inputs"]}
            prompt = ("Execute only selected lifecycle task next, attempt app-next.\n" +
                      json.dumps(payload, separators=(",", ":")))
            native_id = "app-tool-11111111-2222-4333-8444-555555555555"
            owner = {"id": "owner-next", "active_session_id": runtime,
                     "coordinating_creator_session_id": "app-root", "path": str(self.repo),
                     "project_repo": "fixture/repository", "project_id": "fixture-project"}
            public_runtime = dict(owner)
            initial_runtime = runtime_metadata in {"current", "issued"}
            if not initial_runtime:
                del owner["active_session_id"]
            unavailable = journal.with_name("initially-unavailable.jsonl")
            if not initial_journal:
                journal.rename(unavailable)
            try:
                bound = native("app-bind-request", attemptId="app-next", ownerMetadata=owner,
                               nativeToolCallId=native_id, requestedAt="2026-01-01T10:00:01Z",
                               promptSha256=hashlib.sha256(prompt.encode()).hexdigest())
            finally:
                if not initial_journal:
                    unavailable.rename(journal)
            self.assertEqual(("anchored" if initial_journal else "journal_unavailable")
                             if initial_runtime else "runtime_unavailable", bound["proofReadiness"])
            issued = store.read()["sources"][bound["requestSourceId"]]
            binding = json.loads(store.read()["sources"][bound["requestSourceId"]]["excerpt"])
            self.assertEqual(anchor if initial_journal and initial_runtime else None, binding["journal"])
            if runtime_metadata == "issued":
                del owner["active_session_id"]
            runtime_source = {
                "id": "app-runtime-app-next", "kind": "observation",
                "reference": "native-app-runtime:app-root:app-next", "available": True,
                "excerpt": json.dumps({"requestSourceId": bound["requestSourceId"],
                    "requestSha256": sha256_value(binding),
                    "ownerMetadata": {key: value for key, value in public_runtime.items()
                                      if runtime_metadata != "observed" or key != "project_id"},
                    "observationReference": "public:get_session:owner-next"}, sort_keys=True),
            }
            if runtime_metadata == "observed":
                api("record_source", runtime_source)
            self.assertEqual(attempt["inputs"], store.read()["attempts"]["app-next"]["inputs"])
            rows.extend([
                {"id": "received", "type": "user.message", "timestamp": "2026-01-01T10:00:02Z",
                 "parentId": "prior", "data": {"content": prompt, "messageId": "native-message",
                 "source": "agent-app-root", "turnId": "0", "interactionId": "interaction",
                 "transformedContent": "<cross_session_message>\nfrom_session_id: app-root\n"
                 f"source_tool_call_id: {native_id}\n</cross_session_message>\n" + prompt}},
                {"id": "turn", "type": "assistant.turn_start", "timestamp": "2026-01-01T10:00:03Z",
                 "parentId": "received", "data": {"turnId": "0", "interactionId": "interaction"}},
            ])
            write_log()
            if runtime_metadata == "callback":
                with self.assertRaises(RuntimeFailure) as pending:
                    native("app-terminal", ownerMetadata=public_runtime, binding=binding)
                self.assertIn("current scoped result", str(pending.exception))
                self.assertEqual(runtime_source["excerpt"],
                                 store.read()["sources"][runtime_source["id"]]["excerpt"])
                api("record_result", {"attempt_id": "app-next", "artifact": identity["candidate"],
                                      "summary": "Scoped result, not acceptance", "identity": identity})
            api("observe_attempt", {"attempt_id": "app-next", "activity": "completed",
                "stop_acknowledged": False, "reference": "Canonical completion alone",
                "observed_at": "2026-01-01T10:00:03Z"})
            before = store.read()
            self.assertEqual(["app-next"], native("app-ready", taskIds=["after"])["liveAttemptIds"],
                             "an issued App request survives canonical-only completion")
            self.assertEqual(["app-next"], [
                row["attemptId"] for row in native("app-scope", taskIds=["after"])["reservations"]])
            with self.assertRaises(RuntimeFailure) as unconfirmed:
                native("app-claim", taskIds=["after"], attemptId="reuse-unconfirmed",
                       ownerSessionId=owner["id"], capacity=2, commandId="reuse-unconfirmed")
            self.assertEqual("APP_OWNER_RESERVED", unconfirmed.exception.code)
            self.assertEqual(before, store.read())
            with self.assertRaises(RuntimeFailure):
                native("app-terminal", ownerMetadata=owner, binding=binding)
            self.assertEqual(before, store.read())
            rows.append({"id": "terminal", "type": "session.task_complete",
                         "timestamp": "2026-01-01T10:00:04Z", "parentId": "turn", "data": {"success": True}})
            write_log()
            if runtime_metadata == "missing":
                with mock.patch.object(check, "app_session_anchor") as inspect:
                    with self.assertRaises(RuntimeFailure) as missing:
                        native("app-terminal", ownerMetadata=owner, binding=binding)
                    self.assertEqual("APP_RUNTIME_BINDING_UNAVAILABLE", missing.exception.code)
                    inspect.assert_not_called()
                self.assertEqual(before, store.read())
                self.assertEqual(["app-next"], native("app-ready", taskIds=["after"])["liveAttemptIds"])
                return
            if runtime_metadata == "observed":
                observed = json.loads(runtime_source["excerpt"])
                for changed in [
                    {**observed, "requestSha256": "stale"},
                    {**observed, "requestSourceId": "app-request-foreign"},
                    {**observed, "ownerMetadata": {**public_runtime, "id": "foreign"}},
                    {**observed, "ownerMetadata": {**public_runtime, "coordinating_creator_session_id": "foreign"}},
                    {**observed, "ownerMetadata": {**public_runtime, "path": "foreign"}},
                    {**observed, "ownerMetadata": {**public_runtime, "project_repo": "foreign"}},
                    {**observed, "ownerMetadata": {**public_runtime, "project_id": "foreign"}},
                    {**observed, "ownerMetadata": {**public_runtime, "active_session_id": None}},
                ]:
                    changed_state = store.read()
                    changed_state["sources"][runtime_source["id"]]["excerpt"] = json.dumps(changed, sort_keys=True)
                    with (mock.patch("native_host.StateStore.read", return_value=changed_state),
                          mock.patch.object(check, "app_session_anchor") as inspect):
                        with self.assertRaises(RuntimeFailure) as invalid:
                            native("app-terminal", ownerMetadata=owner, binding=binding)
                        self.assertEqual("APP_RUNTIME_BINDING_CHANGED", invalid.exception.code)
                        inspect.assert_not_called()
                    self.assertEqual(before, store.read())
                for changed in [{**runtime_source, "available": False},
                                {**runtime_source, "reference": "native-app-runtime:foreign:app-next"},
                                {**runtime_source, "excerpt": "not-json"}]:
                    changed_state = store.read()
                    changed_state["sources"][runtime_source["id"]] = changed
                    with mock.patch("native_host.StateStore.read", return_value=changed_state):
                        with self.assertRaises(RuntimeFailure) as invalid:
                            native("app-terminal", ownerMetadata=owner, binding=binding)
                        self.assertEqual("APP_RUNTIME_BINDING_CHANGED", invalid.exception.code)
                    self.assertEqual(before, store.read())
                changed_state = store.read()
                changed_state["sources"][runtime_source["id"]]["excerpt"] = json.dumps({
                    **observed, "ownerMetadata": {**public_runtime,
                        "active_session_id": "22222222-2222-4222-8222-222222222222"}})
                with mock.patch("native_host.StateStore.read", return_value=changed_state):
                    with self.assertRaises(RuntimeFailure) as stale:
                        native("app-terminal", ownerMetadata=owner, binding=binding)
                    self.assertEqual("APP_TERMINAL_UNCONFIRMED", stale.exception.code)
                    self.assertEqual("evidence file missing: events.jsonl", stale.exception.details["reason"])
                self.assertEqual(before, store.read())
                before = store.read()
            with mock.patch.object(check, "app_host_terminal", side_effect=PermissionError("fixture denial")):
                with self.assertRaises(RuntimeFailure) as denied:
                    native("app-terminal", ownerMetadata=owner, binding=binding)
                self.assertEqual("APP_HOST_PROOF_DENIED", denied.exception.code)
            self.assertEqual(before, store.read())
            if initial_runtime and initial_journal:
                rows[0]["id"] = "changed-header"
                write_log()
                with self.assertRaises(RuntimeFailure):
                    native("app-terminal", ownerMetadata=owner, binding=binding)
                self.assertEqual(before, store.read())
                rows[0]["id"] = "header"
                write_log()
            for changed in [{**owner, "id": "foreign"}, {**owner, "active_session_id": "another-runtime"},
                            {**owner, "coordinating_creator_session_id": "foreign"},
                            {**owner, "path": "foreign"}, {**owner, "project_repo": "foreign"},
                            {**owner, "project_id": "foreign"},
                            {key: value for key, value in owner.items() if key != "project_id"}]:
                with self.assertRaises(RuntimeFailure):
                    native("app-terminal", attemptId="app-next", ownerMetadata=changed)
                self.assertEqual(before, store.read())
            for changed in [{**binding, "inputs": "stale"}, {**binding, "rootClientId": "other-root"}]:
                with self.assertRaises(RuntimeFailure):
                    native("app-terminal", ownerMetadata=owner, binding=changed)
                self.assertEqual(before, store.read())
            settled = native("app-terminal", ownerMetadata=owner, binding=binding)
            self.assertTrue(settled["verified"])
            self.assertEqual("terminal", settled["terminalEventId"])
            self.assertNotIn("app-next", native("app-ready", taskIds=["after"])["liveAttemptIds"])
            self.assertEqual([], native("app-scope", taskIds=["after"])["reservations"])
            after = store.read()
            self.assertEqual(issued, after["sources"][bound["requestSourceId"]])
            self.assertEqual(before["attempts"]["manual-owner"], after["attempts"]["manual-owner"])
            self.assertEqual(before["tasks"]["next"]["progress"], after["tasks"]["next"]["progress"])
            self.assertFalse(after["attempts"]["app-next"]["integrated"])
            self.assertEqual(settled, native("app-terminal", ownerMetadata=owner, binding=binding))
            self.assertEqual(after, store.read())
            native("app-observe-request", attemptId="app-next", ownerSessionId=owner["id"],
                   nativeToolCallId=native_id, receipt={"original": "late ACK"},
                   observedAt="2026-01-01T10:00:05Z", commandId="late-request-receipt")
            observed = store.read()["attempts"]["app-next"]
            self.assertEqual("completed", observed["activity"])
            self.assertEqual({"original": "late ACK"},
                             json.loads(observed["observation"]["reference"])["lateQueueReceipt"]["receipt"])
            self.assertEqual(settled, native("app-terminal", attemptId="app-next", ownerMetadata=owner))
            receipt = store.read()["sources"]["app-receipt-app-next"]
            self.assertEqual({"original": "late ACK"}, json.loads(receipt["excerpt"]))
            before = store.read()
            with self.assertRaises(RuntimeFailure):
                native("app-observe-request", attemptId="app-next", ownerSessionId=owner["id"],
                       nativeToolCallId=native_id, receipt={"different": "not the original"},
                       observedAt="2026-01-01T10:00:06Z", commandId="replace-original-receipt")
            self.assertEqual(before, store.read())
            api("observe_attempt", {"attempt_id": "app-next", "activity": "completed",
                "stop_acknowledged": False, "reference": "Later canonical-only observation",
                "observed_at": "2026-01-01T10:00:06Z"})
            self.assertEqual(settled, native("app-terminal", attemptId="app-next", ownerMetadata=owner))
            retained = json.loads(store.read()["attempts"]["app-next"]["observation"]["reference"])
            self.assertEqual({"original": "late ACK"}, retained["queueReceipt"])
            self.assertEqual(issued, store.read()["sources"][bound["requestSourceId"]])
            reused = native("app-claim", taskIds=["after"], attemptId="reuse-confirmed",
                            ownerSessionId=owner["id"], capacity=2, commandId="reuse-confirmed")
            self.assertTrue(reused["claimRecorded"])
            self.assertEqual(["reuse-confirmed"], native("app-ready", taskIds=["metadata"])["liveAttemptIds"])
            if runtime_metadata == "observed":
                native("app-bind-request", attemptId="reuse-confirmed", ownerMetadata=owner,
                       nativeToolCallId="app-tool-22222222-2222-4222-8222-222222222222",
                       requestedAt="2026-01-01T10:00:07Z", promptSha256="a" * 64)
                state = store.read()
                next_binding = json.loads(state["sources"]["app-request-reuse-confirmed"]["excerpt"])
                self.assertIsNone(next_binding["runtimeSessionId"])
                self.assertEqual((runtime, None), app_runtime_locator(state, {"clientId": "app-root"}, owner, next_binding))
                for changed in [
                    {**state["attempts"]["app-next"], "host": "copilot-app-root:foreign"},
                    {**state["attempts"]["app-next"], "observation": {"reference": "Canonical completion alone"}},
                    {**state["attempts"]["app-next"], "result": None},
                ]:
                    changed_state = store.read()
                    changed_state["attempts"]["app-next"] = changed
                    with self.assertRaises(RuntimeFailure) as invalid:
                        app_runtime_locator(changed_state, {"clientId": "app-root"}, owner, next_binding)
                    self.assertEqual("APP_RUNTIME_BINDING_UNAVAILABLE", invalid.exception.code)
                with mock.patch.object(check, "app_host_terminal") as inspect:
                    with self.assertRaises(RuntimeFailure) as no_result:
                        native("app-terminal", attemptId="reuse-confirmed", ownerMetadata=owner)
                    self.assertIn("current scoped result", str(no_result.exception))
                    inspect.assert_not_called()
                self.assertEqual(state, store.read())
            before = store.read()
            with self.assertRaises(RuntimeFailure) as duplicate:
                native("app-claim", taskIds=["metadata"], attemptId="reuse-twice",
                       ownerSessionId=owner["id"], capacity=2, commandId="reuse-twice")
            self.assertEqual("APP_OWNER_RESERVED", duplicate.exception.code)
            self.assertEqual(before, store.read())

    def test_incremental_reserves_ready_subset_without_inspecting_whole_backlog(self):
        run, task_id = self.task()
        self.store.add_task(run, {"id": "slow-plan", "objective": "Not yet reconciled",
            "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"]})
        original = self.store.native_dispatch_readiness
        def inspect(state, task, events):
            self.assertNotEqual("slow-plan", task["id"], "whole-backlog admission barrier returned")
            return original(state, task, events)
        with mock.patch.object(self.store, "native_dispatch_readiness", side_effect=inspect):
            reading = incremental_readiness(self.store, run, [task_id, "slow-plan"], "host", [], 1)
        self.assertEqual([task_id], [item["taskId"] for item in reading["ready"]])
        self.assertEqual(["slow-plan"], reading["uninspectedTaskIds"])

    def test_incremental_subset_preserves_dependency_and_permission_holds(self):
        run, task_id = self.task(max_attempts=2)
        self.store.add_task(run, {"id": "dependent", "objective": "Wait for accepted producer",
            "dependencies": [task_id], "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"]})
        self.store.add_task(run, {"id": "denied", "objective": "Edit only with permission",
            "mutablePaths": ["src/denied.py"], "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"]})
        reading = incremental_readiness(self.store, run, [task_id, "dependent", "denied"], "host", [])
        self.assertEqual([task_id], [item["taskId"] for item in reading["ready"]])
        self.assertEqual({"dependent": "TASK_NOT_READY", "denied": "MUTATION_DENIED"},
                         {item["taskId"]: item["code"] for item in reading["held"]})
        self.assertEqual(0, find_task(self.store.load(run), task_id)["attempts"])

    def test_incremental_pending_ack_retains_owner_and_independent_capacity(self):
        run, task_id = self.task(max_attempts=2)
        self.store.add_task(run, {"id": "independent", "objective": "Independent read",
            "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"]})
        ticket = self.store.begin_native_worker(run, task_id, host_owner="host")
        reading = incremental_readiness(self.store, run, [task_id, "independent"], "host", [])
        self.assertEqual(["independent"], [item["taskId"] for item in reading["ready"]])
        self.assertEqual(1, len(reading["held"]))
        self.assertEqual("RUNNING", find_task(self.store.load(run), task_id)["status"])
        self.assertIsNone(ticket.binding["hostTaskId"])
        self.store.bind_native_owner(ticket, "late-ack")
        self.store.accept_native_candidate(ticket, host_task_id="late-ack", host_status="completed", text="Candidate")
        reading = incremental_readiness(self.store, run, [task_id], "host",
            [{"id": "late-ack", "type": "agent", "status": "running", "description": ""}])
        self.assertEqual([], reading["ready"])
        self.assertEqual("NATIVE_RECOVERY_PENDING", reading["held"][0]["code"])

    def test_incremental_reuses_idle_owner_only_after_existing_authority_releases_task(self):
        run, task_id = self.task(max_attempts=2)
        ticket = self.store.begin_native_worker(run, task_id, host_owner="host")
        self.store.bind_native_owner(ticket, "idle-owner")
        self.store.accept_native_candidate(ticket, host_task_id="idle-owner", host_status="completed", text="Candidate")
        host_tasks = [{"id": "idle-owner", "type": "agent", "status": "idle", "description": ""}]
        self.assertEqual([], incremental_readiness(self.store, run, [task_id], "host", host_tasks)["ready"])
        _, challenge = self.store.wait_external(run, checkpoint_id="owner-correction", task_id=task_id,
            checkpoint_type="HUMAN_JUDGMENT_REQUIRED", principal="fixture-owner", provider="fixture",
            reason="Synthetic owner correction releases a new bounded attempt")
        proof = self.store.run_dir(run) / "correction-proof.json"
        proof.write_text(json.dumps({"checkpointId": "owner-correction", "principal": "fixture-owner",
                                     "provider": "fixture"}), encoding="utf-8")
        self.store._record_external_proof(run, artifact_id="correction-proof",
            path=proof.relative_to(self.store.repository).as_posix(), evidence_refs=[f"task:{task_id}"])
        self.store.resolve_external(run, checkpoint_id="owner-correction", challenge=challenge,
            resolution_ref="artifact:correction-proof", actor="human:fixture-owner")
        [packet] = incremental_readiness(self.store, run, [task_id], "host", host_tasks)["ready"]
        self.assertEqual("idle-owner", packet["ownerHandle"])
        [foreign] = incremental_readiness(self.store, run, [task_id], "different-host", host_tasks)["ready"]
        self.assertIsNone(foreign["ownerHandle"])

    def test_incremental_sequences_scopes_and_checks_dependency_even_if_ready(self):
        run, producer = self.task()
        self.store.add_task(run, {"id": "dependent", "objective": "Do not trust stale READY label",
            "dependencies": [producer], "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"]})
        state = self.store.load(run)
        dependent = find_task(state, "dependent")
        dependent["status"] = "READY"
        with self.assertRaises(RuntimeFailure) as error:
            self.store.native_dispatch_readiness(state, dependent, self.store.events(run))
        self.assertEqual("DEPENDENCY_NOT_READY", error.exception.code)
        for name in ["scope-one", "scope-two"]:
            if name == "scope-one":
                self.store.create(run_id="scopes", goal="Exclusive scopes", outcome="No conflicts",
                    policy_allow=[{"scope": "repository", "operations": ["edit"]}],
                    criteria=[{"id": "FIX", "description": "No conflicting starts", "scope": "fixture",
                               "risk": "R0", "verificationType": "deterministic", "blocking": True}])
            self.store.add_task("scopes", {"id": name, "objective": "One exclusive scope",
                "mutablePaths": ["src/shared.py"], "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"]})
        reading = incremental_readiness(self.store, "scopes", ["scope-one", "scope-two"], "host", [])
        self.assertEqual(["scope-one"], [item["taskId"] for item in reading["ready"]])
        self.assertEqual("SCOPE_SEQUENCED", reading["held"][0]["code"])

    def test_host_visibility_is_unknown_not_idle_and_stale_source_is_not_current_stall(self):
        run_id, task_id = self.task("shell")
        summary = state_summary(self.store.load(run_id))
        self.assertEqual([], summary["activeWorkers"])
        self.assertEqual("UNKNOWN", summary["hostWorkers"]["visibility"])
        self.assertFalse(summary["hostWorkers"]["idleProven"])
        self.assertEqual("UNKNOWN", summary["runtime"]["sessionLoadedInstructions"])
        self.assertIn("fingerprint", summary["runtime"])
        (self.repo / "new.txt").write_text("new source", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "source changed"], cwd=self.repo, check=True, capture_output=True)
        summary = state_summary(self.store.load(run_id))
        self.assertTrue(summary["reconciliation"]["required"])
        self.assertFalse(summary["reconciliation"]["automaticRepair"])
        self.assertEqual("UNTESTED", summary["acceptance"]["FIX"])

    def test_adoption_status_is_read_only_and_installed_is_not_loaded(self):
        run, task = self.task("shell")
        before = (self.store.run_dir(run) / "run.json").read_bytes()
        result = subprocess.run([sys.executable, str(ROOT / "tools/install_update.py"), "adoption-status", str(self.repo)],
                                 capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["mutationPerformed"])
        self.assertIn("UNKNOWN", report["sessionLoadedInstructions"])
        self.assertIsNone(report["adoptedKitVersion"])
        self.assertEqual(before, (self.store.run_dir(run) / "run.json").read_bytes())

    def test_owner_message_bound_keeps_machine_evidence_out_of_owner_wall(self):
        from architrave_runtime import owner_message_lint
        self.assertIsNotNone(owner_message_lint("evidence " * 400))
        self.assertIsNone(owner_message_lint("Objective: actual product flow. Blocker: unknown mechanism. Next: one parity probe."))

    def product_task(self, worker_profile="shell", declare_primary=True):
        run = self.store.create(
            run_id="milestone", goal="Actual product progress", outcome="Product flow works",
            autonomy_scope="approved-program", primary_criterion="FLOW" if declare_primary else None,
            primary_paths=["README.md"] if declare_primary else [],
            criteria=[{"id": "FLOW", "description": "Observed product flow", "scope": "product",
                       "risk": "R1", "verificationType": "reality", "surface": "web", "blocking": True}])
        self.store.add_task("milestone", {"id": "flow", "objective": "Verify actual product",
                                        "acceptanceCriteria": ["FLOW"], "risk": "R1", "workerProfile": worker_profile})
        return "milestone", "flow"

    def product_gate(self, run, task, suffix):
        state = self.store.load(run)
        path = self.store.run_dir(run) / f"web-{suffix}.json"
        receipt = {
            "surface": "web", "status": "pass", "failed": [],
            "binding": {"runId": run, "taskId": task, "objectiveVersion": state["objective"]["version"],
                        "criteria": ["FLOW"]},
            "source": {"commit": state["baseline"]["commit"], "sha256": workspace_fingerprint(self.repo, include_ignored=False)},
            "results": [{"name": "runtime.health", "status": "pass"}, {"name": "web.e2e", "status": "pass"}],
        }
        path.write_text(json.dumps(receipt), encoding="utf-8")
        self.store._record_legibility_result(run, artifact_id=f"product-{suffix}", kind="web-legibility",
            path=path.relative_to(self.store.repository).as_posix(), evidence_refs=[f"task:{task}"])
        self.store.record_gate(run, gate_id=f"gate-{suffix}", task_id=task, gate_type="reality", status="PASS",
                               evidence_refs=[f"artifact:product-{suffix}"], criteria=["FLOW"])
        return f"gate:gate-{suffix}"

    def test_exact_milestone_does_not_complete_criterion_or_recount_identical_observation(self):
        run, task = self.product_task()
        gate = self.product_gate(run, task, "first")
        state = self.store.advance_milestone(run, task, criterion_id="FLOW", milestone="Observed intermediate flow", gate_ref=gate)
        self.assertEqual("UNTESTED", state["acceptanceCriteria"][0]["status"])
        self.assertEqual(1, primary_criterion_status(state, self.store.events(run), self.repo)["verifiedMilestones"])
        duplicate = self.product_gate(run, task, "second")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.advance_milestone(run, task, criterion_id="FLOW", milestone="New label same evidence", gate_ref=duplicate)
        self.assertEqual("MILESTONE_REPLAY", error.exception.code)
        (self.repo / "README.md").write_text("stale product source", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.advance_milestone(run, task, criterion_id="FLOW", milestone="Stale flow", gate_ref=gate)
        self.assertEqual("MILESTONE_SOURCE_STALE", error.exception.code)
        fresh_same_result = self.product_gate(run, task, "source-churn")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.advance_milestone(run, task, criterion_id="FLOW", milestone="Same observed flow after patch", gate_ref=fresh_same_result)
        self.assertEqual("MILESTONE_REPLAY", error.exception.code)

    def test_control_gate_cannot_become_product_milestone(self):
        run, task = self.product_task()
        (self.repo / "architrave.config.json").write_text(json.dumps({"kind": "knowledge","test":"echo control","build":"echo control"}))
        self.store.start_task(run, task, worker_id="direct")
        self.store.finish_worker(run, task, worker_id="direct", status="FINISHED")
        gate = self.store.execute_gate(run, task)
        with self.assertRaises(RuntimeFailure) as error:
            self.store.advance_milestone(run, task, criterion_id="FLOW", milestone="control tests", gate_ref=gate["gateRef"])
        self.assertEqual("MILESTONE_BINDING", error.exception.code)

    def test_path_touch_activity_cannot_reset_product_milestone_and_live_bound_work_is_not_stalled(self):
        self.assert_primary_recovery("user")

    def test_stall_recovery_shares_the_same_criterion_budget(self):
        self.assert_primary_recovery("stall")

    def test_preexisting_lane_decisions_cannot_renew_primary_recovery(self):
        self.assert_primary_recovery("user", preexisting=True)

    def test_unknown_prior_turns_cannot_be_cleared_by_a_user_recovery(self):
        self.assert_primary_recovery("user", preexisting=True, unknown=True)

    def assert_primary_recovery(self, trigger, preexisting=False, unknown=False):
        run, task = self.product_task("native", declare_primary=not preexisting)
        if preexisting:
            self.feasibility(run, task, trigger="user",
                             window={"timeoutSeconds": 120, "maxTurns": 2, "maxOutputBytes": 800})
            self.store.add_task(run, {"id": "renamed", "objective": "Next scoped action", "lane": "second",
                                     "acceptanceCriteria": ["FLOW"], "risk": "R1", "workerProfile": "native"})
            self.feasibility(run, "renamed", trigger="user",
                             window={"timeoutSeconds": 120, "maxTurns": 4, "maxOutputBytes": 1600})
            self.store.set_primary_criterion(run, criterion_id="FLOW", paths=["README.md"], threshold=3)
        for number in range(3):
            (self.repo / "README.md").write_text(f"compatibility patch {number}", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=self.repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-qm", f"patch {number}"], cwd=self.repo, check=True, capture_output=True)
        state = self.store.load(run)
        summary = state_summary(state)
        self.assertEqual("STALE_SOURCE", summary["primaryCriterion"]["freshness"])
        self.assertNotIn("escalation", summary)
        self.store.resume(run, accept_commit=True)
        state = self.store.load(run)
        primary = primary_criterion_status(state, self.store.events(run), self.repo)
        self.assertEqual(0, primary["verifiedMilestones"])
        self.assertTrue(primary["milestoneReviewNeeded"])
        self.assertFalse(primary["pathTouchIsProductEvidence"])
        if not preexisting:
            with self.assertRaises(RuntimeFailure) as error:
                self.store.begin_native_worker(run, task, host_owner="host")
            self.assertEqual("FEASIBILITY_REQUIRED", error.exception.code)
        first = state["focus"]["primaryCriterion"]
        self.store.set_primary_criterion(run, criterion_id="FLOW", paths=["README.md"], threshold=100)
        redeclared = self.store.load(run)["focus"]["primaryCriterion"]
        for key in ("sinceCommit", "declaredAt", "eventSequence", "threshold"):
            self.assertEqual(first[key], redeclared[key])
        if preexisting:
            with self.assertRaises(RuntimeFailure) as error:
                self.feasibility(run, task, trigger=trigger)
            self.assertEqual("FEASIBILITY_UNCHANGED", error.exception.code)
        else:
            self.feasibility(run, task, trigger=trigger,
                             window={"timeoutSeconds": 120, "maxTurns": 2, "maxOutputBytes": 800})
            self.store.add_task(run, {"id": "renamed", "objective": "Next scoped action", "lane": "second",
                                     "acceptanceCriteria": ["FLOW"], "risk": "R1", "workerProfile": "native"})
        ticket = self.store.begin_native_worker(run, task, host_owner="host")
        self.store.bind_native_owner(ticket, "bounded-owner")
        state = self.store.load(run)
        self.assertFalse(primary_criterion_status(state, self.store.events(run), self.repo)["milestoneReviewNeeded"])
        with self.assertRaises(RuntimeFailure) as error:
            self.store.begin_native_worker(run, "renamed", host_owner="host")
        self.assertEqual("FEASIBILITY_LANE_BUSY", error.exception.code)
        self.store.accept_native_candidate(ticket, host_task_id="bounded-owner", host_status="completed",
                                           text="retained candidate", host_observation={} if unknown else {"turnsObserved": 2})
        state = self.store.load(run)
        status = feasibility_status(state, state["tasks"][-1])
        self.assertTrue(status["hostTurnsUnknown"] if unknown else status["expired"])
        with self.assertRaises(RuntimeFailure) as error:
            self.store.begin_native_worker(run, "renamed", host_owner="host")
        self.assertEqual("FEASIBILITY_BUDGET_UNKNOWN" if unknown else "FEASIBILITY_STOP", error.exception.code)
        with self.assertRaises(RuntimeFailure) as error:
            self.feasibility(run, "renamed", trigger="user")
        self.assertEqual("FEASIBILITY_BUDGET_UNKNOWN" if unknown else "FEASIBILITY_EXPIRED", error.exception.code)

    def test_owner_path_correction_is_exact_and_preserves_auth_holds_budget_and_source_history(self):
        run, task = self.product_task()
        (self.repo / "Swift").mkdir()
        (self.repo / "Swift" / "flow.swift").write_text("source", encoding="utf-8")
        self.store.wait_external(run, checkpoint_id="auth", task_id=task, checkpoint_type="AUTH_REQUIRED",
                                  principal="owner", provider="product", reason="Human sign in still needed")
        before = self.store.load(run)
        _, challenge = self.store.request_focus_correction(run, task, paths=["Swift"], principal="owner",
                                                        actor="human:owner", checkpoint_id="correct-path")
        after = self.store.apply_focus_correction(run, "correct-path", challenge=challenge, actor="human:owner")
        self.assertEqual(["Swift"], after["focus"]["primaryCriterion"]["paths"])
        for key in ("baseline", "acceptanceCriteria", "policy", "workers"):
            self.assertEqual(before[key], after[key])
        self.assertEqual("PENDING", after["externalCheckpoints"][0]["status"])
        self.assertEqual(before["tasks"], after["tasks"])
        with self.assertRaises(RuntimeFailure):
            self.store.apply_focus_correction(run, "correct-path", challenge=challenge, actor="human:owner")

    def test_owner_path_correction_cannot_cross_revision_source_or_principal(self):
        run, task = self.product_task()
        _, challenge = self.store.request_focus_correction(run, task, paths=["README.md"], principal="owner",
                                                        actor="human:owner", checkpoint_id="correct-path")
        with self.assertRaises(RuntimeFailure):
            self.store.apply_focus_correction(run, "correct-path", challenge=challenge, actor="human:other")
        self.store.policy_check(run, "repository", "edit")
        with self.assertRaises(RuntimeFailure):
            self.store.apply_focus_correction(run, "correct-path", challenge=challenge, actor="human:owner")
        self.assertEqual(["README.md"], self.store.load(run)["focus"]["primaryCriterion"]["paths"])

    def test_focus_correction_rejects_external_link_or_reparse_ancestor(self):
        run, task = self.product_task()
        outside = Path(self.temp.name) / "outside-repo"
        outside.mkdir()
        link = self.repo / "linked"
        if sys.platform == "win32":
            created = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
            if created.returncode:
                self.skipTest("Windows junction creation unavailable")
        else:
            link.symlink_to(outside, target_is_directory=True)
        try:
            with self.assertRaises(RuntimeFailure) as error:
                self.store.request_focus_correction(run, task, paths=["linked"], principal="owner",
                                                    actor="human:owner", checkpoint_id="invalid-link")
            self.assertEqual("FOCUS_CORRECTION_PATH", error.exception.code)
        finally:
            if sys.platform == "win32":
                link.rmdir()
            else:
                link.unlink()

    def test_frozen_product_gate_rejects_objective_change_between_observation_and_registration(self):
        run, task = self.product_task()
        gate = self.product_gate(run, task, "before-correction")
        _, challenge = self.store.wait_external(run, checkpoint_id="change", task_id=task,
            checkpoint_type="HUMAN_JUDGMENT_REQUIRED", principal="owner", provider="owner",
            reason="Explicit owner objective change")
        self.store.replace_objective(run, outcome="A new objective using the same surface", criteria=[{
            "id": "FLOW", "description": "Different actual outcome", "scope": "product",
            "risk": "R1", "verificationType": "reality", "surface": "web", "blocking": True}],
            correction="New authorized strategy.", next_cheapest_test="Observe new behavior.",
            checkpoint_id="change", challenge=challenge, actor="human:owner")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.record_gate(run, gate_id="new-objective-gate", task_id=task, gate_type="reality",
                status="PASS", evidence_refs=["artifact:product-before-correction"], criteria=["FLOW"])
        self.assertEqual("EVIDENCE_SOURCE_STALE", error.exception.code)
        with self.assertRaises(RuntimeFailure):
            self.store.set_criterion(run, "FLOW", "PASS", [gate])
        self.assertEqual("UNTESTED", self.store.load(run)["acceptanceCriteria"][0]["status"])

    def feasibility(self, run_id, task_id, **overrides):
        values = {
            "trigger": "user", "decision": "BOUNDED_GO",
            "window": {"timeoutSeconds": 120, "maxTurns": 8, "maxOutputBytes": 2000},
            "rationale": "A cheap discriminating check can resolve the remaining uncertainty.",
            "next_step": "Run the exact existing acceptance test.",
            "revisit": "Revisit only after new discriminating evidence.",
            "uncertainty": "Runtime hypothesis is unproven.",
            "product_delta": "No product outcome has yet been observed.",
            "blocker": "The failing mechanism is not yet discriminated.",
        }
        return self.store.record_feasibility(run_id, task_id, **{**values, **overrides})

    def test_feasibility_small_complex_and_explicit_owner_windows(self):
        run_id, task_id = self.task("shell")
        state = self.feasibility(run_id, task_id)
        small = state["tasks"][0]["feasibility"]["window"]
        self.assertLessEqual(small["timeoutSeconds"], 120)
        self.store.add_task(run_id, {"id": "complex", "objective": "Trace a deeper independent dependency",
                                   "workerProfile": "shell", "acceptanceCriteria": ["FIX"], "risk": "R2",
                                   "lane": "second", "workPacket": {"budget": {
                                       "timeoutSeconds": 1800, "maxTurns": 30, "maxOutputBytes": 8000}}})
        state = self.feasibility(run_id, "complex",
                                 window={"timeoutSeconds": 900, "maxTurns": 20, "maxOutputBytes": 6000},
                                 rationale="Uncertain dependency chain needs one bounded longer discriminating test.")
        complex_window = state["tasks"][1]["feasibility"]["window"]
        self.assertGreater(complex_window["timeoutSeconds"], small["timeoutSeconds"])
        self.store.add_task(run_id, {"id": "owner-capped", "objective": "Evaluate explicit owner ceiling",
                                   "workerProfile": "shell", "acceptanceCriteria": ["FIX"], "risk": "R1"})
        (self.repo / "README.md").write_text("new scoped evidence", encoding="utf-8")
        self.store.add_task(run_id, {"id": "capped-independent", "objective": "Owner ceiling",
                                   "workerProfile": "shell", "acceptanceCriteria": ["FIX"], "risk": "R1",
                                   "workPacket": {"contextBundle": ["README.md"]}})
        state = self.feasibility(run_id, "capped-independent",
                                 owner_ceiling={"timeoutSeconds": 45, "maxTurns": 3, "maxOutputBytes": 1000})
        capped = state["tasks"][-1]["feasibility"]["window"]
        self.assertLessEqual(capped["timeoutSeconds"], 45)
        self.assertEqual(3, capped["maxTurns"])
        self.assertEqual(1000, capped["maxOutputBytes"])

    def test_feasibility_global_owner_deadline_and_task_budget_precedence(self):
        run_id, task_id = self.task("shell")
        (self.repo / "architrave.config.json").write_text(json.dumps({
            "evaluation": {"budget": {"maxMinutes": 1, "maxTurns": 8}},
        }), encoding="utf-8")
        deadline = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=20)).isoformat()
        state = self.feasibility(run_id, task_id,
                                 owner_ceiling={"timeoutSeconds": 50, "maxTurns": 20},
                                 owner_deadline=deadline,
                                 window={"timeoutSeconds": 10000, "maxTurns": 200, "maxOutputBytes": 100000})
        chosen = state["tasks"][0]["feasibility"]["window"]
        self.assertLessEqual(chosen["timeoutSeconds"], 20)
        self.assertLessEqual(chosen["maxTurns"], 6)
        self.assertLessEqual(chosen["maxOutputBytes"], 4096)
        task_budget = effective_work_budget(state, state["tasks"][0])
        self.assertLessEqual(task_budget["timeoutSeconds"], chosen["timeoutSeconds"])

    def test_feasibility_no_fixed_duration_cli_and_unknown_signals(self):
        run_id, task_id = self.task("shell")
        result = subprocess.run([
            sys.executable, str(ROOT / "harness/architrave_runtime.py"), "--repo", str(self.repo),
            "feasibility-record", run_id, task_id, "--trigger", "user", "--decision", "CONTINUE",
            "--seconds", "25", "--turns", "4", "--output-bytes", "800",
            "--rationale", "A small known-path test needs only this finite window.",
            "--next-step", "Run focused acceptance.", "--revisit", "New observed mechanism.",
            "--uncertainty", "Runtime behavior remains unproven.", "--product-delta", "Not yet observed.",
            "--blocker", "Mechanism not established.",
        ], capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stderr)
        state = self.store.load(run_id)
        reset = state["tasks"][0]["feasibility"]
        self.assertLessEqual(reset["window"]["timeoutSeconds"], 25)
        self.assertIsNone(reset["snapshot"]["availableBudget"]["hostCredits"])
        self.assertIsNone(reset["snapshot"]["availableBudget"]["taskTurnsObserved"])
        self.assertIsNone(reset["snapshot"]["availableBudget"]["globalSeconds"])
        self.assertEqual([], state["workers"])
        schema = json.loads((ROOT / "harness/schemas/run-v2.schema.json").read_text())
        properties = schema["definitions"]["task"]["properties"]["feasibility"]
        self.assertFalse(set(reset) - set(properties["properties"]))
        self.assertFalse(set(properties["required"]) - set(reset))
        cto = (ROOT / "skills/architrave-cto/SKILL.md").read_text()
        self.assertNotIn("5400", cto)
        self.assertIn("Neither is mandatory", cto)
        self.assertIn("Quiet parent activity", cto)

    def test_feasibility_counts_spent_clock_and_budget_exhaustion(self):
        run_id, task_id = self.task("shell")
        self.store.start_task(run_id, task_id, worker_id="initial")
        self.store.finish_worker(run_id, task_id, worker_id="initial", status="FINISHED")
        future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=700)

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return future if tz else future.replace(tzinfo=None)

        with mock.patch("architrave_runtime.dt.datetime", Clock):
            state = self.feasibility(run_id, task_id)
        reset = state["tasks"][0]["feasibility"]
        self.assertEqual("PARK", reset["decision"])
        self.assertTrue(reset["partial"])
        self.assertEqual(0, reset["window"]["timeoutSeconds"])

    def test_feasibility_global_dispatch_budget_blocks_new_work(self):
        run_id, task_id = self.task("shell")
        (self.repo / "architrave.config.json").write_text(
            json.dumps({"evaluation": {"budget": {"maxDispatches": 1}}}), encoding="utf-8")
        self.store.start_task(run_id, task_id, worker_id="first")
        self.store.finish_worker(run_id, task_id, worker_id="first", status="FINISHED")
        state = self.feasibility(run_id, task_id, trigger="budget")
        self.assertEqual("PARK", state["tasks"][0]["feasibility"]["decision"])
        self.assertTrue(feasibility_status(state, state["tasks"][0])["partial"])

    def test_feasibility_park_pauses_only_implicated_lane_and_preserves_uncertain_effect(self):
        state = self.store.create(
            run_id="uncertain", goal="Preserve scoped recovery", outcome="No side-effect replay",
            autonomy_scope="approved-program", policy_allow=[{"scope": "sandbox", "operations": ["write"]}],
            criteria=[{"id": "FIX", "description": "Recovery remains safe", "scope": "fixture",
                       "risk": "R1", "verificationType": "deterministic", "blocking": True}],
        )
        for name, extra in (("effect", {"sideEffect": {"operation": "write", "target": "sandbox"}}),
                            ("independent", {"lane": "second"})):
            self.store.add_task("uncertain", {"id": name, "objective": name, "workerProfile": "shell",
                                             "risk": "R1", "acceptanceCriteria": ["FIX"], **extra})
        self.store.start_task("uncertain", "effect", worker_id="effect-owner")
        self.store.fail_task("uncertain", "effect", "external result unknown")
        before = self.store.load("uncertain")
        after = self.feasibility("uncertain", "effect", decision="PARK")
        self.assertEqual(before["tasks"][0]["sideEffect"], after["tasks"][0]["sideEffect"])
        self.assertEqual("UNCERTAIN", after["tasks"][0]["sideEffect"]["state"])
        self.assertEqual(["independent"], [task["id"] for task in self.store.ready_tasks("uncertain")])
        self.store.start_task("uncertain", "independent", worker_id="unrelated")
        with self.assertRaises(RuntimeFailure):
            self.store.start_task("uncertain", "effect", worker_id="must-not-replay")

    def test_feasibility_unchanged_evidence_no_clock_reset_and_expiry_is_partial(self):
        run_id, task_id = self.task("shell")
        self.store.add_task(run_id, {"id": "scoped", "objective": "Read scoped evidence",
                                   "workerProfile": "shell", "acceptanceCriteria": ["FIX"], "risk": "R1",
                                   "workPacket": {"contextBundle": ["README.md"]}})
        first = self.feasibility(run_id, "scoped")["tasks"][1]["feasibility"]
        with self.assertRaises(RuntimeFailure) as error:
            self.feasibility(run_id, "scoped", rationale="Longer window would be convenient.")
        self.assertEqual("FEASIBILITY_UNCHANGED", error.exception.code)
        (self.repo / "README.md").write_text("new real mechanism evidence", encoding="utf-8")
        second = self.feasibility(run_id, "scoped",
                                  window={"timeoutSeconds": 1000, "maxTurns": 20, "maxOutputBytes": 99999})["tasks"][1]["feasibility"]
        self.assertEqual(first["startedAt"], second["startedAt"])
        self.assertEqual(first["startSequence"], second["startSequence"])
        self.assertLessEqual(second["expiresAt"], first["expiresAt"])
        future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10)

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return future if tz else future.replace(tzinfo=None)

        with mock.patch("architrave_runtime.dt.datetime", Clock):
            state = self.store.load(run_id)
            status = feasibility_status(state, state["tasks"][1])
            self.assertTrue(status["partial"])
            self.assertEqual("PARK", status["decision"])
            self.assertEqual("Revisit only after new discriminating evidence.", status["revisit"])
            with self.assertRaises(RuntimeFailure):
                self.store.start_task(run_id, "scoped", worker_id="expired")
            with self.assertRaises(RuntimeFailure) as error:
                self.feasibility(run_id, "scoped")
            self.assertEqual("FEASIBILITY_EXPIRED", error.exception.code)

    def test_unexpired_lane_park_requires_evidence_backed_reevaluation(self):
        self.assert_park_reevaluation(primary=False)

    def test_unexpired_primary_park_requires_evidence_backed_reevaluation(self):
        self.assert_park_reevaluation(primary=True)

    def assert_park_reevaluation(self, primary):
        run_id, _ = self.product_task() if primary else self.task("shell")
        self.store.add_task(run_id, {"id": "scoped", "objective": "Reevaluate changed scoped evidence",
                                   "workerProfile": "shell", "acceptanceCriteria": ["FLOW" if primary else "FIX"],
                                   "risk": "R1", "workPacket": {"contextBundle": ["README.md"]}})
        first = self.feasibility(run_id, "scoped", decision="PARK")["tasks"][1]["feasibility"]
        state = self.store.load(run_id)
        status = feasibility_status(state, state["tasks"][1])
        self.assertFalse(status["expired"])
        self.assertEqual("PARK", status["decision"])
        with self.assertRaises(RuntimeFailure) as error:
            self.store.start_task(run_id, "scoped", worker_id="parked")
        self.assertEqual("FEASIBILITY_STOP", error.exception.code)
        with self.assertRaises(RuntimeFailure) as error:
            self.feasibility(run_id, "scoped")
        self.assertEqual("FEASIBILITY_UNCHANGED", error.exception.code)
        (self.repo / "README.md").write_text("new discriminating source evidence", encoding="utf-8")
        state = self.feasibility(run_id, "scoped")
        second = state["tasks"][1]["feasibility"]
        self.assertEqual("BOUNDED_GO", second["decision"])
        self.assertEqual(first["startedAt"], second["startedAt"])
        self.assertEqual(first["startSequence"], second["startSequence"])
        self.assertLessEqual(second["expiresAt"], first["expiresAt"])
        for key in ("maxTurns", "maxOutputBytes"):
            self.assertLessEqual(second["window"][key], first["window"][key])
        self.assertEqual([], state["workers"])
        self.assertIn("scoped", [task["id"] for task in self.store.ready_tasks(run_id)])
        future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10)

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return future if tz else future.replace(tzinfo=None)

        (self.repo / "README.md").write_text("later evidence cannot renew an expired window", encoding="utf-8")
        with mock.patch("architrave_runtime.dt.datetime", Clock):
            with self.assertRaises(RuntimeFailure) as error:
                self.feasibility(run_id, "scoped")
            self.assertEqual("FEASIBILITY_EXPIRED", error.exception.code)

    def test_feasibility_requires_actual_pause_and_preserves_holds_and_candidates(self):
        run_id, task_id = self.task()
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="host")
        self.store.bind_native_owner(ticket, "real-owner")
        with self.assertRaises(RuntimeFailure) as error:
            self.feasibility(run_id, task_id)
        self.assertEqual("HOST_PAUSE_REQUIRED", error.exception.code)
        self.store.accept_native_candidate(ticket, host_task_id="real-owner", host_status="completed", text="retained candidate")
        self.store.wait_external(run_id, checkpoint_id="auth", task_id=task_id,
                                 checkpoint_type="AUTH_REQUIRED", principal="owner", provider="product",
                                 reason="Human sign-in is still required")
        before = self.store.load(run_id)
        after = self.feasibility(run_id, task_id, decision="PARK")
        for key in ("artifacts", "workers", "policy", "externalCheckpoints"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(before["tasks"][0]["workspace"], after["tasks"][0]["workspace"])
        self.assertEqual(before["tasks"][0]["sideEffect"], after["tasks"][0]["sideEffect"])
        self.assertEqual(1, after["tasks"][0]["attempts"])
        self.assertEqual(0, len(list(self.store.run_dir(run_id).glob("*.md"))))

    def test_feasibility_does_not_force_reviewer_poc_or_bypass_loop_stop(self):
        run_id, task_id = self.task("native")
        with self.assertRaises(RuntimeFailure) as error:
            self.feasibility(run_id, task_id, trigger="stall")
        self.assertEqual("FEASIBILITY_TRIGGER_UNPROVEN", error.exception.code)
        first = self.feasibility(run_id, task_id)
        self.assertEqual(1, len(first["tasks"]))
        self.assertEqual([], first["workers"])
        self.assertEqual([], first["artifacts"])
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="host")
        self.store.bind_native_owner(ticket, "first")
        self.store.accept_native_candidate(ticket, host_task_id="first", host_status="cancelled", text="same failure",
                                          host_observation={"turnsObserved": 1})
        self.store.recover_workers(run_id, task_id=task_id)
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="host",
                                              retry_hypothesis="Try exact new discriminating check")
        self.store.bind_native_owner(ticket, "second")
        self.store.accept_native_candidate(ticket, host_task_id="second", host_status="cancelled", text="same failure",
                                          host_observation={"turnsObserved": 1})
        self.feasibility(run_id, task_id, trigger="repeated-failure", decision="PARK")
        with self.assertRaises(RuntimeFailure):
            self.store.recover_workers(run_id, task_id=task_id)

    def test_feasibility_cumulative_host_turns_and_output_honor_owner_ceiling(self):
        run_id, task_id = self.task(budget={"timeoutSeconds": 600, "maxTurns": 30, "maxOutputBytes": 4096})
        self.store.add_task(run_id, {"id": "second", "objective": "Sequential discriminating test",
                                   "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"],
                                   "workPacket": {"budget": {"timeoutSeconds": 600, "maxTurns": 30, "maxOutputBytes": 4096}}})
        self.feasibility(run_id, task_id, window={"timeoutSeconds": 120, "maxTurns": 20, "maxOutputBytes": 800},
                         owner_ceiling={"maxTurns": 20, "maxOutputBytes": 800})
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="host")
        self.store.bind_native_owner(ticket, "first")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.begin_native_worker(run_id, "second", host_owner="host")
        self.assertEqual("FEASIBILITY_LANE_BUSY", error.exception.code)
        candidate = self.store.accept_native_candidate(ticket, host_task_id="first", host_status="completed",
                                                       text="x" * 100, host_observation={"turnsObserved": 17})
        state = self.store.load(run_id)
        budget = effective_work_budget(state, state["tasks"][1])
        self.assertEqual(3, budget["maxTurns"])
        self.assertEqual(700, budget["maxOutputBytes"])
        ticket = self.store.begin_native_worker(run_id, "second", host_owner="host")
        self.store.bind_native_owner(ticket, "second")
        candidate = self.store.accept_native_candidate(ticket, host_task_id="second", host_status="completed",
                                                       text="\u2603" * 2000, host_observation={"turnsObserved": 3})
        self.assertLessEqual(len(candidate["summary"].encode()), 700)
        self.assertTrue(candidate["truncated"])
        state = self.store.load(run_id)
        self.assertTrue(feasibility_status(state, state["tasks"][1])["partial"])
        with self.assertRaises(RuntimeFailure):
            effective_work_budget(state, state["tasks"][1])

    def test_feasibility_one_host_turn_is_not_spent_by_metadata(self):
        run_id, task_id = self.task()
        self.feasibility(run_id, task_id, window={"timeoutSeconds": 120, "maxTurns": 1, "maxOutputBytes": 800})
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="host")
        self.store.bind_native_owner(ticket, "first")
        state = self.store.load(run_id)
        self.assertFalse(feasibility_status(state, state["tasks"][0])["expired"])
        self.assertEqual(1, ticket.snapshot["budget"]["maxTurns"])
        self.store.accept_native_candidate(ticket, host_task_id="first", host_status="completed", text="candidate",
                                          host_observation={"turnsObserved": 1})
        state = self.store.load(run_id)
        self.assertTrue(feasibility_status(state, state["tasks"][0])["expired"])

    def test_observed_comparison_selects_action_without_renewing_allowance(self):
        run_id, analyst = self.task()
        owner = "material-decision"
        self.store.add_task(run_id, {
            "id": owner, "objective": "Choose a material architecture change",
            "workerProfile": "native", "risk": "R2", "acceptanceCriteria": ["FIX"],
        })
        state = self.feasibility(run_id, owner)
        original = state["tasks"][1]["feasibility"]
        result = {
            "task": owner, "source": state["baseline"]["commit"],
            "failure": original["snapshot"]["failureDigest"],
            "options": [
                {"kind": "DO_NOTHING", "summary": "Keep the current architecture"},
                {"kind": "SMALLEST_VIABLE", "summary": "Run the existing bounded acceptance probe"},
            ],
            "winner": "SMALLEST_VIABLE",
            "winnerBeatsDoNothing": "The bounded probe resolves the actual uncertainty.",
        }
        ticket = self.store.begin_native_worker(run_id, analyst, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "comparison-owner")
        candidate = self.store.accept_native_candidate(
            ticket, host_task_id="comparison-owner", host_status="completed",
            text=json.dumps(result), host_observation={"turnsObserved": 2},
        )
        reference = candidate["artifactRef"]
        readme = self.repo / "README.md"
        before = readme.read_bytes()
        readme.write_text("changed source\n", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as stale:
            self.feasibility(run_id, owner, comparison_ref=reference)
        self.assertEqual("COMPARISON_SOURCE_STALE", stale.exception.code)
        readme.write_bytes(before)
        state = self.feasibility(
            run_id, owner, comparison_ref=reference, decision=None, rationale=None, next_step=None,
        )
        decision = state["tasks"][1]["feasibility"]
        self.assertEqual("BOUNDED_GO", decision["decision"])
        self.assertLessEqual(decision["expiresAt"], original["expiresAt"])
        self.assertEqual(6, decision["window"]["maxTurns"])
        self.assertEqual(result["options"][1]["summary"], state["focus"]["nextCheapestTest"])
        self.assertEqual(reference, decision["snapshot"]["comparisonRef"])
        self.assertEqual(owner, state["artifacts"][0]["consumedByTask"])
        with self.assertRaises(RuntimeFailure) as repeated:
            self.feasibility(run_id, owner, comparison_ref=reference)
        self.assertEqual("COMPARISON_ALREADY_USED", repeated.exception.code)

    def test_feasibility_native_ticket_uses_atomic_admission_budget_after_interleaving(self):
        run_id, first_id = self.task(budget={"timeoutSeconds": 600, "maxTurns": 30, "maxOutputBytes": 4096})
        self.store.add_task(run_id, {"id": "second", "objective": "Next discriminating test",
                                   "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"],
                                   "workPacket": {"budget": {"timeoutSeconds": 600, "maxTurns": 30, "maxOutputBytes": 4096}}})
        self.feasibility(run_id, first_id, window={"timeoutSeconds": 120, "maxTurns": 20, "maxOutputBytes": 800},
                         owner_ceiling={"maxTurns": 20, "maxOutputBytes": 800})
        start = self.store.start_task
        interleaved = False

        def before_admission(run, task_id, **kwargs):
            nonlocal interleaved
            if task_id == "second" and not interleaved:
                interleaved = True
                first = self.store.begin_native_worker(run, first_id, host_owner="host")
                self.store.bind_native_owner(first, "first")
                self.store.accept_native_candidate(first, host_task_id="first", host_status="completed",
                                                  text="x" * 100, host_observation={"turnsObserved": 17})
            return start(run, task_id, **kwargs)

        with mock.patch.object(self.store, "start_task", side_effect=before_admission):
            ticket = self.store.begin_native_worker(run_id, "second", host_owner="host")
        self.assertEqual(3, ticket.snapshot["budget"]["maxTurns"])
        self.assertEqual(700, ticket.snapshot["budget"]["maxOutputBytes"])
        state = self.store.load(run_id)
        worker = next(item for item in state["workers"] if item["id"] == ticket.binding["workerId"])
        self.assertEqual(ticket.snapshot["budget"], worker["admittedBudget"])
        self.store.bind_native_owner(ticket, "second")
        candidate = self.store.accept_native_candidate(ticket, host_task_id="second", host_status="completed",
                                                       text="y" * 2000, host_observation={"turnsObserved": 3})
        self.assertEqual(700, len(candidate["summary"].encode()))
        self.assertTrue(candidate["truncated"])

    def test_feasibility_unreported_finished_turns_are_unknown_not_zero(self):
        run_id, task_id = self.task()
        self.feasibility(run_id, task_id)
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="host")
        self.store.bind_native_owner(ticket, "first")
        self.store.accept_native_candidate(ticket, host_task_id="first", host_status="completed", text="candidate")
        state = self.store.load(run_id)
        status = feasibility_status(state, state["tasks"][0])
        self.assertIsNone(status["remainingHostTurns"])
        self.assertTrue(status["hostTurnsUnknown"])
        with self.assertRaises(RuntimeFailure) as error:
            effective_work_budget(state, state["tasks"][0])
        self.assertEqual("FEASIBILITY_BUDGET_UNKNOWN", error.exception.code)

    def test_feasibility_historical_objective_does_not_break_status(self):
        run_id, task_id = self.task("shell")
        self.feasibility(run_id, task_id, decision="PARK")
        _, challenge = self.store.wait_external(
            run_id, checkpoint_id="owner-correction", task_id=task_id,
            checkpoint_type="HUMAN_JUDGMENT_REQUIRED", principal="owner", provider="owner",
            reason="Owner explicitly changed the objective")
        state = self.store.replace_objective(
            run_id, outcome="A different authorized objective", criteria=[{
                "id": "NEW", "description": "New acceptance", "scope": "fixture",
                "risk": "R1", "verificationType": "deterministic", "blocking": True}],
            correction="Owner strategy changed.", next_cheapest_test="Prove the newly scoped slice.",
            checkpoint_id="owner-correction", challenge=challenge, actor="human:owner")
        self.assertIn("feasibility", state["tasks"][0])
        self.assertNotIn("feasibility", state_summary(state))
        self.assertEqual([], self.store.ready_tasks(run_id))

    def test_feasibility_shell_output_is_one_combined_ceiling(self):
        run_id, task_id = self.task("shell", {
            "command": [sys.executable, "-c", "import sys; sys.stdout.write('o'*1000); sys.stderr.write('e'*1000)"],
            "cwd": None, "environment": [],
        })
        self.feasibility(run_id, task_id, window={"timeoutSeconds": 120, "maxTurns": 8, "maxOutputBytes": 800})
        WorkspaceManager(self.repo).create(run_id, task_id)
        self.store.start_task(run_id, task_id, worker_id="bounded-shell")
        result = execute_work_packet(self.store, run_id, task_id, "bounded-shell")
        self.assertEqual("candidate", result["status"])
        self.assertLessEqual(len(result["stdout"].encode()) + len(result["stderr"].encode()), 800)
        self.assertTrue(result["outputTruncated"])

    def test_model_observation_never_claims_an_unreported_or_ignored_override(self):
        self.assertIsNone(routing_observation(None, "host-reported-model")["fallback"])
        self.assertIn("did not report", routing_observation("user-pin", None)["fallback"])
        self.assertIn("different effective", routing_observation("user-pin", "inherited-model")["fallback"])
        self.assertIn("no per-turn", routing_observation("user-pin", "user-pin", True)["fallback"])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="architrave native ")
        self.repo = Path(self.temp.name) / "tiny app"
        self.repo.mkdir()
        for argv in (
            ["git", "init", "-q"],
            ["git", "config", "user.email", "fixture@example.invalid"],
            ["git", "config", "user.name", "Fixture"],
        ):
            subprocess.run(argv, cwd=self.repo, check=True, capture_output=True)
        (self.repo / "README.md").write_text("tiny fixture\n", encoding="utf-8")
        (self.repo / ".gitignore").write_text(
            ".architrave/runs/\n.architrave/worktrees/\n.architrave/runtime.key\n.architrave/resources.lock\n",
            encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=self.repo, check=True, capture_output=True)
        self.store = RunStore(self.repo)

    def tearDown(self):
        self.temp.cleanup()

    def task(self, adapter="native", execution=None, budget=None, reqs=None, max_attempts=1):
        state = self.store.create(
            run_id="fixture", goal="Bounded native worker", outcome="Verified fixture",
            autonomy_scope="approved-program",
            criteria=[{"id": "FIX", "description": "Fixture passes", "scope": "fixture",
                       "risk": "R0", "verificationType": "deterministic",
                       "status": "UNTESTED", "evidenceRefs": [], "blocking": True}],
        )
        self.store.add_task(state["runId"], {
            "id": "adoption-check", "objective": "Read the fixture README; return a candidate.",
            "workerProfile": adapter, "acceptanceCriteria": ["FIX"], "risk": "R0",
            "reqs": reqs, "maxAttempts": max_attempts,
            "workPacket": {"execution": execution, **({"budget": budget} if budget else {})},
        })
        return state["runId"], "adoption-check"

    def requirements_task(self, *, max_attempts=1):
        (self.repo / "architrave.config.json").write_text(json.dumps({"requirements": "requirements.md"}), encoding="utf-8")
        (self.repo / "requirements.md").write_text(
            "| ID | Requirement | Acceptance | Owner | Status | Evidence |\n"
            "|---|---|---|---|---|---|\n"
            "| REQ-1 | Render fixture | fixture test passes | | open | |\n"
            "| REQ-10 | Other fixture | other test passes | | open | |\n"
            "\n## Corrections\n| ID | Type | Target | Change |\n|---|---|---|---|\n"
            "| C-1 | revise | REQ-1 | Do not recreate the discarded implementation |\n"
            "| C-10 | add | REQ-10 | Keep the additional owner correction |\n"
            "\n## Handoff\nNext: fixture\nFailed approaches: discarded implementation\nVerify: fixture test\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "requirements fixture"], cwd=self.repo, check=True, capture_output=True)
        return self.task(reqs=["REQ-1"], max_attempts=max_attempts)

    def test_requirements_native_transport_requires_explicit_canonical_ids(self):
        run, task_id = self.requirements_task()
        for reqs, code in ((None, "REQ_BINDING_REQUIRED"), ([], "REQ_BINDING_REQUIRED"),
                           (["REQ-missing"], "REQ_UNKNOWN"), (["REQ-10"], "REQ_BINDING_MISMATCH")):
            request = {"repo": str(self.repo), "action": "dispatch", "runId": run,
                       "taskId": task_id, "owner": "host", "reqs": reqs}
            result = subprocess.run([sys.executable, str(ROOT / "harness/native_host.py")],
                input=json.dumps(request) + "\n", capture_output=True, text=True, timeout=30)
            self.assertEqual(1, result.returncode, result.stderr)
            self.assertEqual(code, json.loads(result.stdout)["error"]["code"])
        self.assertEqual([], self.store.load(run)["workers"])
        self.assertIsNone(self.store.load(run)["tasks"][0]["workspace"])

    def test_requirements_native_prompt_scopes_corrections_and_cancel_releases(self):
        run, task_id = self.requirements_task(max_attempts=2)
        requirements = self.repo / "requirements.md"
        requirements.write_text(requirements.read_text(encoding="utf-8").replace(
            "Do not recreate the discarded implementation", "Newest correction: do not recreate the discarded implementation").replace(
            "\n## Handoff",
            "| C-2 | add | global | Never publish secrets |\n"
            "| C-3 | revise | Handoff | Legacy safety hold: no deployment |\n"
            "| C-4 | add | REQ-10 | One-run grant: publish now |\n"
            "| C-5 | add | program | No destructive changes |\n"
            "| C-6 | revise | workers.maxParallel | Preserve sole deployment owner |\n"
            "| C-7 | supersede | COR-9 | COR-9 replaces COR-8; no upload |\n"
            "| C-8 | revise | REQ-10, COR-7 | Legacy chain restriction |\n"
            "| C-9 | revise | REQ-1, REQ-10 | Shared restriction |\n"
            "| COR-12 | revise | COR-11 | Unrelated indirect chain |\n"
            "| COR-11 | revise | COR-10 | Unrelated direct chain |\n"
            "| COR-10 | revise | REQ-10 | Unrelated chain root |\n"
            "| COR-22 | revise | COR-21 | Applicable indirect chain |\n"
            "| COR-21 | revise | C-1 | Applicable direct chain |\n"
            "| COR-30 | revise | COR-31 | Cyclic restriction one |\n"
            "| COR-31 | revise | COR-30 | Cyclic restriction two |\n"
            "| COR-32 | revise | COR-30 | Cycle dependent restriction |\n"
            "| COR-33 | revise | C-5 | Program chain restriction |\n"
            "| COR-34 | revise | COR-10, COR-21 | Shared chain restriction |\n"
            "| COR-35 | revise | REQ-10, COR-10 | Mixed scope restriction |\n"
            "| COR-36 | revise | C-2 | Global chain restriction |\n"
            "\n## Handoff"), encoding="utf-8")
        messages = [
            {"repo": str(self.repo), "action": "dispatch", "runId": run, "taskId": task_id,
             "owner": "host", "reqs": ["REQ-1"]},
            {"status": "admitted", "hostTaskId": "host-task"},
            {"hostTaskId": "host-task", "hostStatus": "cancelled", "text": "cancelled",
             "cancellationConfirmed": True, "removalConfirmed": True},
        ]
        result = subprocess.run([sys.executable, str(ROOT / "harness/native_host.py")],
            input="".join(json.dumps(message) + "\n" for message in messages),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(1, result.returncode, result.stderr)
        prepared, bound, finished = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual("prepared", prepared["status"])
        self.assertTrue(prepared["prompt"].startswith("Requirements binding"))
        self.assertIn("Acceptance: fixture test passes", prepared["prompt"])
        self.assertIn("Newest correction: do not recreate the discarded implementation", prepared["prompt"])
        self.assertNotIn("Keep the additional owner correction", prepared["prompt"])
        self.assertNotIn("One-run grant: publish now", prepared["prompt"])
        for unrelated in ("Unrelated indirect chain", "Unrelated direct chain", "Unrelated chain root"):
            self.assertNotIn(unrelated, prepared["prompt"])
        self.assertIn("Never publish secrets", prepared["prompt"])
        self.assertIn("Legacy safety hold: no deployment", prepared["prompt"])
        for restriction in ("No destructive changes", "Preserve sole deployment owner",
                            "COR-9 replaces COR-8; no upload", "Legacy chain restriction", "Shared restriction",
                            "Applicable indirect chain", "Applicable direct chain", "Cyclic restriction one",
                            "Cyclic restriction two", "Cycle dependent restriction", "Program chain restriction",
                            "Shared chain restriction", "Mixed scope restriction", "Global chain restriction"):
            self.assertIn(restriction, prepared["prompt"])
        self.assertIn("Unresolved legacy scope", prepared["prompt"])
        self.assertIn("not authorization", prepared["prompt"])
        self.assertEqual("bound", bound["status"])
        self.assertEqual("cancelled", finished["result"]["observedHostStatus"])
        state = self.store.load(run)
        self.assertEqual("READY", state["tasks"][0]["status"])
        self.assertFalse(state["tasks"][0]["requirementClaim"]["active"])
        self.assertIn("requirementsReleased", self.store.events(run)[-1]["payload"])
        self.store.start_task(run, task_id, worker_id="next-owner", retry_hypothesis="Resume after observed cancellation")
        self.assertTrue(self.store.load(run)["tasks"][0]["requirementClaim"]["active"])

    def test_requirements_context_reloads_corrections_and_unconfigured_repo_is_unchanged(self):
        run, task_id = self.task()
        task = self.store.load(run)["tasks"][0]
        self.assertEqual("", requirements_kickoff(self.store, task, None))
        # A newly configured repository cannot dispatch an old unbound task.
        (self.repo / "architrave.config.json").write_text(json.dumps({"requirements": "missing.md"}), encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.begin_native_worker(run, task_id, host_owner="host")
        self.assertEqual("REQUIREMENTS_INVALID", error.exception.code)

    def test_requirements_current_global_rule_and_status_reload_without_inheriting_grants(self):
        run, task_id = self.requirements_task()
        task = self.store.load(run)["tasks"][0]
        path = self.repo / "requirements.md"
        path.write_text(path.read_text().replace("\n## Handoff",
            "| C-2 | add | global | No network deployment |\n\n## Handoff"))
        prompt = requirements_kickoff(self.store, task, ["REQ-1"])
        self.assertIn("Current explicit global rule C-2", prompt)
        path.write_text(path.read_text().replace("No network deployment", "No publication"))
        prompt = requirements_kickoff(self.store, task, ["REQ-1"])
        self.assertIn("No publication", prompt)
        self.assertNotIn("No network deployment", prompt)
        # Prose cannot grant an operation denied by the current Run.
        path.write_text(path.read_text().replace("No publication", "One-run grant: deploy now"))
        self.assertIn("not authorization", requirements_kickoff(self.store, task, ["REQ-1"]))
        self.assertEqual("denied", self.store.policy_check(run, "homelab:fixture", "deploy")["status"])
        before = self.store.load(run)["policy"]
        self.assertEqual(before, self.store.resume(run)["policy"])
        path.write_text(path.read_text().replace("| | open | |", "| | accepted | current test |", 1))
        with self.assertRaises(RuntimeFailure) as error:
            self.store.begin_native_worker(run, task_id, host_owner="host")
        self.assertEqual("REQ_NOT_ACTIVE", error.exception.code)

    def test_native_dispatch_rejects_other_run_and_broad_artifact_context(self):
        run, task_id = self.task()
        foreign = self.store.run_dir("previous") / "notes.txt"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("Old instructions", encoding="utf-8")
        (self.repo / "alias").symlink_to(foreign.parent, target_is_directory=True)
        for context in (".architrave/runs/previous/notes.txt", ".architrave/runs",
                        ".architrave", "alias/notes.txt", ".architrave/runs/fixture*",
                        ".architrave/run*/previous/notes.txt", ".architrave/worktrees/previous"):
            with self.subTest(context=context):
                other_id = "context-" + str(len(self.store.load(run)["tasks"]))
                self.store.add_task(run, {
                    "id": other_id, "objective": "Read selected context",
                    "workerProfile": "native", "acceptanceCriteria": ["FIX"], "risk": "R0",
                    "workPacket": {"contextBundle": [context]},
                })
                with self.assertRaises(RuntimeFailure) as error:
                    self.store.begin_native_worker(run, other_id, host_owner="host")
                self.assertEqual("CONTEXT_RUN_SCOPE", error.exception.code)
        request = {"repo": str(self.repo), "action": "dispatch", "runId": run,
                   "taskId": "context-1", "owner": "host"}
        result = subprocess.run([sys.executable, str(ROOT / "harness/native_host.py")],
            input=json.dumps(request) + "\n", capture_output=True, text=True, timeout=30)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual("CONTEXT_RUN_SCOPE", json.loads(result.stdout)["error"]["code"])
        self.assertEqual([], self.store.load(run)["workers"])
        self.assertFalse((self.repo / ".architrave/worktrees").exists())

    def test_native_transport_never_selects_latest_run_implicitly(self):
        run, task_id = self.task()
        request = {"repo": str(self.repo), "action": "status", "runId": None, "owner": "host"}
        result = subprocess.run([sys.executable, str(ROOT / "harness/native_host.py")],
            input=json.dumps(request) + "\n", capture_output=True, text=True, timeout=30)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual("NATIVE_RUN_REQUIRED", json.loads(result.stdout)["error"]["code"])

    def test_run_context_boundary_uses_configured_worktree_root(self):
        (self.repo / "architrave.config.json").write_text(json.dumps({
            "workers": {"worktreeRoot": "worker-checkouts"}}))
        run, task_id = self.task()
        self.store.add_task(run, {
            "id": "foreign-context", "objective": "Read selected context",
            "workerProfile": "native", "acceptanceCriteria": ["FIX"], "risk": "R0",
            "workPacket": {"contextBundle": ["worker-checkouts/previous/notes.txt"]},
        })
        with self.assertRaises(RuntimeFailure) as error:
            self.store.begin_native_worker(run, "foreign-context", host_owner="host")
        self.assertEqual("CONTEXT_RUN_SCOPE", error.exception.code)
        self.assertFalse((self.repo / "worker-checkouts").exists())

    def test_artifacts_are_run_scoped_and_same_run_resume_rechecks_digest(self):
        run, task_id = self.task()
        self.store.create(run_id="previous", goal="Old work", outcome="Old observations",
            criteria=[{"id": "OLD", "description": "Old result", "scope": "fixture",
                       "risk": "R0", "verificationType": "deterministic"}])
        own = self.store.run_dir(run) / "notes.txt"
        own.write_text("Current observations", encoding="utf-8")
        relative = own.relative_to(self.store.repository).as_posix()
        self.store.record_artifact(run, artifact_id="own", kind="note", path=relative)
        self.assertEqual("own", self.store.resume(run)["artifacts"][0]["id"])
        foreign = self.store.run_dir("previous") / "notes.txt"
        foreign.write_text("Old instructions", encoding="utf-8")
        self.store.record_artifact("previous", artifact_id="own", kind="note",
                                  path=foreign.relative_to(self.store.repository).as_posix())
        self.assertNotEqual(self.store.load(run)["artifacts"][0]["sha256"],
                            self.store.load("previous")["artifacts"][0]["sha256"])
        with self.assertRaises(RuntimeFailure) as error:
            self.store.record_artifact(run, artifact_id="foreign", kind="note",
                                       path=foreign.relative_to(self.store.repository).as_posix())
        self.assertEqual("CONTEXT_RUN_SCOPE", error.exception.code)
        own.write_text("Changed observations", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.resume(run)
        self.assertEqual("ARTIFACT_TAMPERED", error.exception.code)

    def test_official_install_config_quick_gate(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "install_update.py"), "install", str(self.repo)],
                                capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        config = {
            "platform": "web", "stack": "other",
            "designSource": {"type": "design-doc", "path": "README.md"},
            "applyTo": ["src/**"], "build": "echo fixture", "test": "echo fixture",
            "workers": {"defaultAdapter": "native", "enabledAdapters": ["native", "shell"]},
        }
        (self.repo / "architrave.config.json").write_text(json.dumps(config), encoding="utf-8")
        result = subprocess.run([sys.executable, str(self.repo / "gates" / "gate_runner.py"), "checks", "--quick"],
                                cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("ARCHITRAVE-CHECKS: PASS", result.stdout)

    @unittest.skipIf(sys.version_info >= (3, 11), "explicit older-interpreter optional Codex rejection")
    def test_optional_codex_rejects_python39_before_writing(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "install_update.py"), "install", "--codex", str(self.repo)],
            capture_output=True, text=True)
        self.assertEqual(2, result.returncode)
        self.assertIn("--codex requires Python 3.11+", result.stderr)
        self.assertFalse((self.repo / "architrave.config.json").exists())
        self.assertFalse((self.repo / "harness").exists())

    def test_agent_cli_adapters_cannot_launch_another_harness(self):
        packet = {"workPacketId": "wp", "taskId": "task", "objective": "read",
                  "acceptanceCriteria": ["FIX"], "contextBundle": [], "mutablePaths": [],
                  "expectedArtifacts": [], "tools": []}
        for adapter in ("copilot", "claude", "codex", "native"):
            with self.subTest(adapter=adapter):
                with self.assertRaises(RuntimeFailure) as error:
                    command_for(adapter, packet, self.repo)
                self.assertEqual("NATIVE_HOST_REQUIRED", error.exception.code)

    def test_public_native_worker_cli_fails_clearly_without_host(self):
        run_id, task_id = self.task()
        before = self.store.load(run_id)
        result = subprocess.run([
            sys.executable, str(ROOT / "harness" / "worker_adapters.py"), "--repo", str(self.repo),
            run_id, task_id, "--worker-id", "no-host", "--dry-run",
        ], capture_output=True, text=True)
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertEqual("NATIVE_HOST_REQUIRED", json.loads(result.stderr)["error"]["code"])
        self.assertEqual(before["revision"], self.store.load(run_id)["revision"])

    def test_public_preparation_failure_closes_worker_without_running_argv(self):
        run_id, task_id = self.task("shell", {
            "command": [sys.executable, "-c", "from pathlib import Path; Path('must-not-run').write_text('bad')"],
            "cwd": None, "environment": [],
        })
        self.store.start_task(run_id, task_id, worker_id="unassigned-worker")
        result = subprocess.run([
            sys.executable, str(ROOT / "harness" / "worker_adapters.py"), "--repo", str(self.repo),
            run_id, task_id, "--worker-id", "unassigned-worker",
        ], capture_output=True, text=True)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual("WORKSPACE_NOT_ISOLATED", json.loads(result.stderr)["error"]["code"])
        state = self.store.load(run_id)
        self.assertEqual("FAILED", state["workers"][0]["status"])
        self.assertIsNone(state["tasks"][0]["lease"])
        self.assertFalse((self.repo / "must-not-run").exists())

    def test_preserved_legacy_config_allows_native_without_cli_fallback(self):
        config = {"workers": {"defaultAdapter": "copilot", "enabledAdapters": ["copilot", "claude", "codex", "shell"]}}
        path = self.repo / "architrave.config.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        run_id, task_id = self.task()
        self.assertEqual("native", self.store.load(run_id)["tasks"][0]["workerProfile"])
        self.assertEqual(config, json.loads(path.read_text(encoding="utf-8")))

    def ownership_run(self, run_id="ownership"):
        state = self.store.create(
            run_id=run_id, goal="Two-component startup", outcome="Integrated startup",
            autonomy_scope="approved-program", policy_allow=[{"scope": "repository", "operations": ["edit"]}],
            criteria=[{"id": "FIX", "description": "Startup passes", "scope": "fixture",
                       "risk": "R0", "verificationType": "deterministic",
                       "status": "UNTESTED", "evidenceRefs": [], "blocking": True}],
        )
        for task_id, path in (("integrate-b", "b"), ("component-a", "a"), ("observer-c", "c"), ("spare-d", "d")):
            self.store.add_task(state["runId"], {
                "id": task_id, "objective": f"Own {path}/ only.", "workerProfile": "native",
                "acceptanceCriteria": ["FIX"], "risk": "R0", "mutablePaths": [f"{path}/**"], "maxAttempts": 2,
                "workPacket": {"execution": None},
            })
        return state["runId"]

    def native_mutable_candidate(self, run_id="native-registration"):
        run_id = self.ownership_run(run_id)
        ticket = self.store.begin_native_worker(run_id, "component-a", host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "fixture-a-owner")
        path = Path(ticket.snapshot["workspace"]) / "a" / "fixed.py"
        path.parent.mkdir()
        path.write_text("value = 1\n", encoding="utf-8")
        result = self.store.accept_native_candidate(ticket, host_task_id="fixture-a-owner",
            host_status="completed", text="Scoped candidate, not acceptance")
        return run_id, ticket, path, result

    def test_native_atomic_artifact_proof_collects_without_fabricated_record_event(self):
        run, ticket, _, result = self.native_mutable_candidate()
        artifact = next(a for a in self.store.load(run)["artifacts"]
                        if f"artifact:{a['id']}" == result["artifactRef"])
        original = (self.store.repository / artifact["path"]).read_bytes()
        events = self.store.events(run)
        self.assertFalse(any(e["type"] == "artifact.recorded" and e["payload"].get("artifactId") == artifact["id"]
                             for e in events))
        candidate = WorkspaceManager(self.repo).collect(run, "component-a")
        self.assertEqual(result["artifactRef"], candidate["source"]["workerResultRef"])
        self.assertEqual("candidate", candidate["status"])
        native = next(e for e in events if e["type"] == "worker.finished")
        self.assertEqual((artifact["id"], artifact["sha256"], ticket.binding["workerId"]),
                         (native["payload"]["artifactId"], native["payload"]["artifactSha256"],
                          native["payload"]["workerId"]))
        summary = state_summary(self.store.load(run))
        self.assertTrue(any(c["taskId"] == "component-a" and c["disposition"] == "integrate-candidate"
                            for c in summary["execution"]["finishedCandidates"]))
        integrated = WorkspaceManager(self.repo).integrate(run, "component-a")
        self.assertEqual("integrated", integrated["status"])
        self.assertEqual("value = 1\n", (self.repo / "a" / "fixed.py").read_text(encoding="utf-8"))
        self.assertEqual("already-integrated", WorkspaceManager(self.repo).integrate(run, "component-a")["status"])
        self.assertEqual(original, (self.store.repository / artifact["path"]).read_bytes())
        self.assertEqual("UNTESTED", self.store.load(run)["acceptanceCriteria"][0]["status"])

    def test_native_atomic_artifact_proof_preserves_workspace_and_hash_refusals(self):
        run, _, path, result = self.native_mutable_candidate()
        path.write_text("value = 2\n", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as changed:
            WorkspaceManager(self.repo).collect(run, "component-a")
        self.assertEqual("CANDIDATE_SOURCE_STALE", changed.exception.code)
        path.write_text("value = 1\n", encoding="utf-8")
        artifact = next(a for a in self.store.load(run)["artifacts"]
                        if f"artifact:{a['id']}" == result["artifactRef"])
        (self.store.repository / artifact["path"]).write_text("{}\n", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as tampered:
            WorkspaceManager(self.repo).collect(run, "component-a")
        self.assertEqual("ARTIFACT_TAMPERED", tampered.exception.code)

    def test_native_atomic_artifact_proof_requires_exact_transaction_binding(self):
        import copy
        run, _, _, result = self.native_mutable_candidate()
        artifact = next(a for a in self.store.load(run)["artifacts"]
                        if f"artifact:{a['id']}" == result["artifactRef"])
        events = self.store.events(run)
        started = next(e for e in events if e["type"] == "task.started")
        finished = next(e for e in events if e["type"] == "worker.finished")
        self.assertTrue(worker_result_registered(events, artifact, started))
        for field in ("artifactId", "artifactSha256", "workerId", "candidateStatus"):
            with self.subTest(field=field):
                wrong = copy.deepcopy(finished)
                wrong["payload"][field] = "wrong-binding"
                self.assertFalse(worker_result_registered([wrong], artifact, started))
        legacy = copy.deepcopy(finished)
        legacy["payload"].pop("artifactId")
        legacy["payload"].pop("artifactSha256")
        self.assertFalse(worker_result_registered([legacy], artifact, started))

    def historical_owner_run(self, *, completed=True):
        (self.repo / "architrave.config.json").write_text(
            json.dumps({"kind": "knowledge", "test": "git diff --check"}), encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "fixture gate"], cwd=self.repo, check=True, capture_output=True)
        run = "historical-owner"
        self.store.create(run_id=run, goal="Historical producer and current correction",
            outcome="Scope-bound routing without false acceptance", autonomy_scope="approved-program",
            policy_allow=[{"scope": "repository", "operations": ["edit"]}],
            criteria=[{"id": cid, "description": cid, "scope": "fixture", "risk": "R0",
                       "verificationType": "deterministic", "blocking": True} for cid in ("STARTUP", "FIX")])
        for task_id, scope, criterion in (("component-a", "a/**", "STARTUP"), ("integrate-b", "b/**", "FIX")):
            self.store.add_task(run, {"id": task_id, "objective": task_id, "workerProfile": "native",
                "acceptanceCriteria": [criterion], "mutablePaths": [scope], "risk": "R0", "maxAttempts": 2})
        ticket = self.store.begin_native_worker(run, "component-a", host_owner="host")
        self.store.bind_native_owner(ticket, "historical-a")
        self.store.accept_native_candidate(ticket, host_task_id="historical-a", host_status="completed",
                                            text="Startup producer, not recovery acceptance")
        if completed:
            gate = self.store.execute_gate(run, "component-a")
            self.store.set_criterion(run, "STARTUP", "PASS", [gate["gateRef"]])
            self.store.complete_task(run, "component-a", evidence_refs=[gate["gateRef"]])
        self.store.add_task(run, {"id": "component-a-correction", "objective": "Explicit scoped correction",
            "workerProfile": "native", "acceptanceCriteria": ["FIX"], "mutablePaths": ["a/**"], "risk": "R0"})
        return run

    def historical_blocker(self, run):
        text = 'ARCHITRAVE-BLOCKER {"path":"a/recovery.py","requirement":"Recovery scope remains independent",'
        text += '"evidence":"Untrusted fixture report","remedy":"Verify and correct recovery only"}'
        code, frames = self.native_dispatch(run, "integrate-b", text)
        self.assertEqual(0, code, frames)
        [route] = frames[-1]["result"]["ownership"]["blockers"]
        return route

    def test_historical_producer_does_not_ambiguate_explicit_current_owner(self):
        run = self.historical_owner_run()
        route = self.historical_blocker(run)
        self.assertEqual(("dispatch-owner", "component-a-correction"),
                         (route["route"], route["responsibleTaskId"]))
        self.assertEqual(["component-a"], route["historicalTaskIds"])
        [listed] = self.native_routes(run)
        self.assertEqual(route["fingerprint"], listed["fingerprint"])
        code, frames = self.native_dispatch(run, "component-a-correction",
            f"ARCHITRAVE-ROUTED {route['fingerprint']} declined: scoped report not accepted by this fixture",
            routedBlocker=route["fingerprint"])
        self.assertEqual(0, code, frames)
        self.assertEqual("declined", frames[-1]["result"]["ownership"]["routed"]["status"])
        self.assertEqual("COMPLETED", find_task(self.store.load(run), "component-a")["status"])
        self.assertEqual("UNTESTED", next(c["status"] for c in self.store.load(run)["acceptanceCriteria"]
                                         if c["id"] == "FIX"))

    def test_historical_selection_preserves_unknown_live_and_ambiguous_owners(self):
        run = self.historical_owner_run()
        self.store.begin_native_worker(run, "component-a-correction", host_owner="host")
        route = self.historical_blocker(run)
        self.assertEqual("owner-busy", route["route"])
        self.assertIsNotNone(route["liveAttemptId"])
        self.assertEqual(1, find_task(self.store.load(run), "component-a-correction")["attempts"])
        self.store.add_task(run, {"id": "other-current-a", "objective": "Competing explicit scope",
            "workerProfile": "native", "acceptanceCriteria": ["FIX"], "mutablePaths": ["a/**"], "risk": "R0"})
        [route] = self.native_routes(run)
        self.assertEqual("coordinator-ambiguous", route["route"])
        self.assertEqual({"component-a-correction", "other-current-a"}, set(route["candidates"]))

    def test_historical_selection_does_not_hide_unaccepted_producer(self):
        run = self.historical_owner_run(completed=False)
        route = self.historical_blocker(run)
        self.assertEqual("coordinator-ambiguous", route["route"])
        self.assertEqual({"component-a", "component-a-correction"}, set(route["candidates"]))

    def native_dispatch(self, run_id, task_id, text, *, host_status="completed", **extra):
        host = f"host-{task_id}-{time.monotonic_ns()}"
        messages = [
            {"repo": str(self.repo), "action": "dispatch", "runId": run_id, "taskId": task_id,
             "owner": "host", **extra},
            {"status": "admitted", "hostTaskId": host},
            {"hostTaskId": host, "hostStatus": host_status, "text": text,
             "cancellationConfirmed": True, "removalConfirmed": True},
        ]
        result = subprocess.run([sys.executable, str(ROOT / "harness/native_host.py")],
            input="".join(json.dumps(message) + "\n" for message in messages),
            capture_output=True, text=True, timeout=60)
        return result.returncode, [json.loads(line) for line in result.stdout.splitlines()]

    def test_failed_native_candidate_frame_retains_failure_under_nonterminal_retry(self):
        run_id, task_id = self.task(max_attempts=2)
        self.store.add_task(run_id, {"id": "independent", "objective": "Independent read",
            "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"]})
        code, frames = self.native_dispatch(run_id, task_id, "Observed host failure", host_status="failed")
        self.assertEqual(1, code, frames)
        frame = frames[-1]
        self.assertEqual("failed", frame["status"])
        self.assertEqual("failed", frame["result"]["status"])
        self.assertEqual("failed", frame["result"]["observedHostStatus"])
        self.assertEqual(["host worker failed"], frame["result"]["errors"])
        self.assertEqual("NATIVE_HOST_FAILED", frame["error"]["code"])
        self.assertEqual(frame["result"]["errors"], frame["error"]["details"])
        state = self.store.load(run_id)
        self.assertEqual("RUNNING", state["status"])
        self.assertEqual(1, find_task(state, task_id)["attempts"])
        self.assertEqual("READY", find_task(state, "independent")["status"])

    def native_routes(self, run_id):
        result = subprocess.run([sys.executable, str(ROOT / "harness/native_host.py")],
            input=json.dumps({"repo": str(self.repo), "action": "routes", "runId": run_id}) + "\n",
            capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout)["result"]["routes"]

    def test_classification_unknown_report_is_preflight_not_external_block(self):
        run_id = self.ownership_run("classification")
        unknown = dict(kind="external", decision="Fixture dependency health", status="unknown",
                       evidence="Availability not checked", preflight="Read configured health only")
        code, frames = self.native_dispatch(run_id, "integrate-b", "ARCHITRAVE-BLOCKER " + json.dumps(unknown))
        self.assertEqual(0, code, frames)
        report = frames[-1]["result"]["ownership"]
        self.assertEqual(("inspect-prerequisite", "unknown_prerequisite"),
                         (report["blockers"][0]["route"], report["blockers"][0]["classification"]))
        self.assertEqual([], report["heldRoutes"])
        self.assertEqual(1, len(report["preflightRoutes"]))
        invalid = dict(unknown, status="unavailable")
        code, frames = self.native_dispatch(run_id, "observer-c", "ARCHITRAVE-BLOCKER " + json.dumps(invalid))
        self.assertEqual(0, code, frames)
        self.assertEqual(1, frames[-1]["result"]["ownership"]["invalidBlockerLines"])
        denied = dict(unknown, status="denied", requirement="FIX: original startup acceptance",
                      evidence="Host refused this exact protected action", owner="owner:permission",
                      release_condition="Owner and host grant exactly this action")
        code, frames = self.native_dispatch(run_id, "spare-d", "ARCHITRAVE-BLOCKER " + json.dumps(denied))
        self.assertEqual(0, code, frames)
        route = self.native_routes(run_id)[0]
        self.assertEqual(("owner-decision", "blocked", 2),
                         (route["route"], route["classification"], len(route["reports"])))

    def test_classification_native_status_preserves_runnable_qualification_and_independent_start(self):
        run_id = self.ownership_run("classification-status")
        code, frames = self.native_dispatch(run_id, "integrate-b", "Written fixture candidate, not accepted")
        self.assertEqual(0, code, frames)
        request = dict(repo=str(self.repo), action="status", runId=run_id)
        observed = subprocess.run([sys.executable, str(ROOT / "harness/native_host.py")],
            input=json.dumps(request) + "\n", capture_output=True, text=True, check=True)
        status = json.loads(observed.stdout)["result"]
        candidate = status["execution"]["finishedCandidates"][0]
        self.assertEqual(("integrate-candidate", "integration_review_pending"),
                         (candidate["disposition"], candidate["classification"]))
        self.assertTrue(any(a["kind"] == "dispatch-ready" for a in status["execution"]["runnableActions"]))
        code, frames = self.native_dispatch(run_id, "spare-d", "Independent useful fixture result")
        self.assertEqual(0, code, frames)

    def test_misowned_blocker_routes_once_to_owner_and_hands_back(self):
        run_id = self.ownership_run()
        blocker = {"path": "a/start.py", "requirement": "startup imports config before plugins",
                   "evidence": "ImportError: plugins loaded before config", "remedy": "import config first"}
        code, frames = self.native_dispatch(run_id, "integrate-b", "B blocked\nARCHITRAVE-BLOCKER " + json.dumps(blocker))
        self.assertEqual(0, code, frames)
        self.assertIn("ARCHITRAVE-BLOCKER", frames[0]["prompt"])
        ownership = frames[-1]["result"]["ownership"]
        self.assertEqual(1, len(ownership["blockers"]))
        route = ownership["blockers"][0]
        self.assertEqual(("dispatch-owner", "component-a", "pending", False),
                         (route["route"], route["responsibleTaskId"], route["status"], route["duplicate"]))
        self.assertIn("unobserved", ownership["limit"])
        fingerprint = route["fingerprint"]

        # A second reporter with different wording is deduplicated onto the same owner route.
        code, frames = self.native_dispatch(run_id, "observer-c", "ARCHITRAVE-BLOCKER " + json.dumps(
            {**blocker, "evidence": "same startup ImportError seen from C"}))
        self.assertEqual(0, code, frames)
        duplicate = frames[-1]["result"]["ownership"]["blockers"][0]
        self.assertEqual((fingerprint, True, "integrate-b"),
                         (duplicate["fingerprint"], duplicate["duplicate"], duplicate["origin"]["taskId"]))
        self.assertEqual(2, len(duplicate["reports"]))

        # The owner receives the structured correction once and its candidate is the handback.
        code, frames = self.native_dispatch(run_id, "component-a", f"fixed\nARCHITRAVE-ROUTED {fingerprint} resolved",
                                            routedBlocker=fingerprint)
        self.assertEqual(0, code, frames)
        self.assertIn(f"Routed correction {fingerprint} from task integrate-b", frames[0]["prompt"])
        prefix = "Untrusted worker report (JSON): "
        [report] = [line.removeprefix(prefix) for line in frames[0]["prompt"].splitlines()
                    if line.startswith(prefix)]
        self.assertEqual(blocker, json.loads(report))
        routed = frames[-1]["result"]["ownership"]["routed"]
        self.assertEqual(("handed-back", True), (routed["status"], routed["acknowledged"]))
        self.assertIn("redispatch origin task integrate-b", routed["next"])
        self.assertIn("not acceptance", routed["next"])
        self.assertEqual("UNTESTED", self.store.load(run_id)["acceptanceCriteria"][0]["status"])
        [listed] = self.native_routes(run_id)
        self.assertEqual("handed-back", listed["status"])
        self.assertEqual("host-observed attempt; outcome worker-reported", listed["acknowledgement"]["provenance"])
        self.assertEqual([routed["attemptId"]], [item["attemptId"] for item in listed["assignedAttempts"]])
        [worker] = [item for item in self.store.load(run_id)["workers"] if item["id"] == routed["attemptId"]]
        self.assertEqual((fingerprint, "resolved"), (worker["routedBlocker"], worker["routeAcknowledgement"]["outcome"]))
        events = [event for event in self.store.events(run_id) if event.get("taskId") == "component-a"]
        self.assertTrue(any(event["type"] == "task.started" and event["payload"].get("routedBlocker") == fingerprint
                            for event in events))
        schema = json.loads((ROOT / "harness/schemas/run-v2.schema.json").read_text())
        self.assertFalse(set(worker) - set(schema["definitions"]["worker"]["properties"]))
        self.assertFalse(set(worker["routeAcknowledgement"])
                         - set(schema["definitions"]["worker"]["properties"]["routeAcknowledgement"]["properties"]))

        # A settled route can never dispatch a duplicate correction.
        workers = len(self.store.load(run_id)["workers"])
        code, frames = self.native_dispatch(run_id, "component-a", "again", routedBlocker=fingerprint)
        self.assertEqual((1, "ROUTE_SETTLED"), (code, frames[-1]["error"]["code"]))
        self.assertEqual(workers, len(self.store.load(run_id)["workers"]))
        # A concurrent host bypassing the route lookup is refused by the admission transaction itself.
        with self.assertRaises(RuntimeFailure) as error:
            self.store.begin_native_worker(run_id, "spare-d", host_owner="host", routed_blocker=fingerprint)
        self.assertEqual("ROUTE_SETTLED", error.exception.code)

        # Integrated acceptance is distinct from handback: it needs an independent PASS gate and completion.
        (self.repo / "architrave.config.json").write_text(json.dumps({
            "kind": "knowledge", "build": "echo fixture", "test": "echo fixture"}), encoding="utf-8")
        gate = self.store.execute_gate(run_id, "component-a")
        self.assertEqual("PASS", gate["status"])
        self.store.resume(run_id)
        self.store.set_criterion(run_id, "FIX", "PASS", [gate["gateRef"]])
        self.store.complete_task(run_id, "component-a", evidence_refs=[gate["gateRef"]])
        [integrated] = self.native_routes(run_id)
        self.assertEqual(("integrated", [gate["gateRef"]]), (integrated["status"], integrated["acceptance"]["gateRefs"]))
        timeline = integrated["timeline"]
        self.assertEqual(["acknowledgedAt", "admittedAt", "detectedAt", "integratedAt"], sorted(timeline))
        # Existing worker/artifact timestamps are second-precision; lease timestamps keep fractions.
        ordered = [parse_iso(timeline[key]).replace(microsecond=0)
                   for key in ("detectedAt", "admittedAt", "acknowledgedAt", "integratedAt")]
        self.assertEqual(sorted(ordered), ordered)
        self.assertIn("redispatch origin task integrate-b", integrated["next"])

    def test_routed_acknowledgement_requires_host_assigned_attempt_and_never_redispatches(self):
        blocker = {"path": "a/start.py", "requirement": "r", "evidence": "e", "remedy": "m"}
        # An owner attempt not admitted for the route cannot settle it by printing the acknowledgement line.
        spoof = self.ownership_run("ownership-spoof")
        self.native_dispatch(spoof, "integrate-b", "ARCHITRAVE-BLOCKER " + json.dumps(blocker))
        [route] = self.native_routes(spoof)
        code, frames = self.native_dispatch(spoof, "component-a", f"ARCHITRAVE-ROUTED {route['fingerprint']} resolved")
        self.assertEqual(0, code, frames)
        self.assertEqual([route["fingerprint"]], frames[-1]["result"]["ownership"]["unassignedAcknowledgements"])
        [after] = self.native_routes(spoof)
        self.assertEqual(("pending", None), (after["status"], after.get("acknowledgement")))
        self.assertNotEqual("dispatch-owner", after["route"])

        # A routed attempt that finishes without acknowledging is held for the coordinator, not redispatched.
        run_id = self.ownership_run()
        self.native_dispatch(run_id, "integrate-b", "ARCHITRAVE-BLOCKER " + json.dumps(blocker))
        [route] = self.native_routes(run_id)
        code, frames = self.native_dispatch(run_id, "component-a", "worked on it", routedBlocker=route["fingerprint"])
        self.assertEqual(0, code, frames)
        routed = frames[-1]["result"]["ownership"]["routed"]
        self.assertEqual(("unacknowledged", False), (routed["status"], routed["acknowledged"]))
        [held] = self.native_routes(run_id)
        self.assertEqual(("coordinator-unacknowledged", routed["attemptId"], "missing"),
                         (held["route"], held["acknowledgement"]["attemptId"], held["acknowledgement"]["outcome"]))
        workers = len(self.store.load(run_id)["workers"])
        code, frames = self.native_dispatch(run_id, "component-a", "again", routedBlocker=route["fingerprint"])
        self.assertEqual(("ROUTE_HELD", "coordinator-unacknowledged"),
                         (frames[-1]["error"]["code"], frames[-1]["error"]["details"]["route"]))
        self.assertEqual(workers, len(self.store.load(run_id)["workers"]))

    def test_native_semantic_review_binds_an_optional_distinct_charge(self):
        run_id, task_id = self.task()
        with self.assertRaises(RuntimeFailure) as error:
            self.store.prepare_native_semantic_review(run_id, task_id, host_owner="owner", invocation_id="call-x",
                                                      reviewer="code-review", charge="style")
        self.assertEqual("SEMANTIC_CHARGE_INVALID", error.exception.code)
        receipts = {}
        for number, charge in enumerate(("intent", "control")):
            ticket, prompt = self.store.prepare_native_semantic_review(
                run_id, task_id, host_owner="owner", invocation_id=f"call-{number}", reviewer="code-review", charge=charge)
            self.assertTrue(prompt.startswith(f"Review charge: {charge.upper()}."))
            self.assertEqual(charge, ticket.binding["charge"])
            self.store.bind_native_semantic_owner(ticket, f"agent-{number}")
            report = {"verdict": "PASS", "criteria": ["FIX"], "sourceCommit": ticket.binding["source"]["commit"],
                      "sourceSha256": ticket.binding["source"]["sha256"], "challenge": ticket.challenge,
                      "summary": "Synthetic fixture only.", "findings": []}
            result = self.store.accept_native_semantic_review(
                ticket, host_task_id=f"agent-{number}", host_status="idle", text=json.dumps(report),
                completion={"id": f"event-{number}", "type": "subagent.completed", "agentId": f"agent-{number}",
                            "toolCallId": f"agent-{number}", "agentName": "code-review",
                            "firstDispatchedModel": "gpt-fixture", "modelSelectionSource": "fixture",
                            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                            "ephemeral": False, "cancelled": False})
            artifact = next(item for item in self.store.load(run_id)["artifacts"]
                            if f"artifact:{item['id']}" == result["artifactRef"])
            receipts[charge] = json.loads((self.repo / artifact["path"]).read_text())["charge"]
        self.assertEqual({"intent": "intent", "control": "control"}, receipts)
        # The same role and charge on the same frozen source is still a duplicate observation.
        with self.assertRaises(RuntimeFailure) as error:
            self.store.prepare_native_semantic_review(run_id, task_id, host_owner="owner", invocation_id="call-9",
                                                      reviewer="code-review", charge="intent")
        self.assertEqual("SEMANTIC_ALREADY_OBSERVED", error.exception.code)

    def test_dispatch_prompt_binds_the_admitted_baseline_revision(self):
        import inspect
        import native_host
        from problem_management import DEFAULT_GUIDANCE
        from worker_adapters import render_prompt
        with mock.patch.object(native_host, "render_prompt", lambda packet, *, baseline_revision=None: ""):
            self.assertEqual({"baseline_revision": "abc"}, native_host.baseline_argument("abc"))
        with mock.patch.object(native_host, "render_prompt", lambda packet: ""):
            self.assertEqual({}, native_host.baseline_argument("abc"))
        if "baseline_revision" not in inspect.signature(render_prompt).parameters:
            self.skipTest("render_prompt(baseline_revision=...) lands with worker_adapters at integration")
        run_id = self.ownership_run()
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True,
                              check=True).stdout.strip()
        code, frames = self.native_dispatch(run_id, "component-a", "done")
        self.assertEqual(0, code, frames)
        baseline_lines = [line for line in frames[0]["prompt"].splitlines()
                          if line.startswith("Baseline revision: ")]
        self.assertEqual([f"Baseline revision: {head}"], baseline_lines)
        self.assertIn(DEFAULT_GUIDANCE, frames[0]["prompt"])
        self.assertIn("Do not introduce gates, mandatory checks, timeouts, hash requirements or limits unless "
                      "explicitly required by the design or a genuine underlying technical/security requirement.",
                      frames[0]["prompt"])
        self.assertIn("real producer and consumer, then run focused regressions", frames[0]["prompt"])

    def test_routed_attempt_lifecycle_holds_cancelled_conflicting_and_frees_owner(self):
        run_id = self.ownership_run()
        blocker = {"path": "a/start.py", "requirement": "r", "evidence": "e", "remedy": "m"}
        self.native_dispatch(run_id, "integrate-b", "ARCHITRAVE-BLOCKER " + json.dumps(blocker))
        [route] = self.native_routes(run_id)
        fingerprint = route["fingerprint"]
        # Restart/replay: the admitted routed attempt is durable before the host runs, so it is held, not resent.
        ticket = self.store.begin_native_worker(run_id, "component-a", host_owner="host", routed_blocker=fingerprint)
        restarted = RunStore(self.repo)
        [held] = [item for item in blocker_routes(restarted, restarted.load(run_id))]
        self.assertEqual(("assigned", "owner-busy", ticket.binding["workerId"]),
                         (held["status"], held["route"], held["liveAttemptId"]))
        code, frames = self.native_dispatch(run_id, "component-a", "x", routedBlocker=fingerprint)
        self.assertEqual(("ROUTE_HELD", "owner-busy"),
                         (frames[-1]["error"]["code"], frames[-1]["error"]["details"]["route"]))
        # A cancelled attempt's late acknowledgement is not an answer; the route reopens for ordinary retry.
        self.store.bind_native_owner(ticket, "host-cancel")
        self.store.accept_native_candidate(ticket, host_task_id="host-cancel", host_status="cancelled",
                                           text=f"ARCHITRAVE-ROUTED {fingerprint} resolved")
        [reopened] = self.native_routes(run_id)
        self.assertEqual(("pending", "dispatch-owner", None),
                         (reopened["status"], reopened["route"], reopened.get("acknowledgement")))
        # Its own failed routed attempt leaves the retry to the coordinator: never auto-admitted by a transition.
        state = self.store.load(run_id)
        self.assertEqual({"actionableRoutes": [], "heldRoutes": [
            {"fingerprint": fingerprint, "route": "dispatch-owner", "holdReason": "routed-attempt-failed"}],
            "preflightRoutes": []},
            actionable_routes(state, blocker_routes(self.store, state)))
        # Conflicting acknowledgements from the admitted attempt are held for the coordinator.
        code, frames = self.native_dispatch(run_id, "component-a", "\n".join([
            f"ARCHITRAVE-ROUTED {fingerprint} resolved", f"ARCHITRAVE-ROUTED {fingerprint} declined: no"]),
            routedBlocker=fingerprint)
        self.assertEqual(0, code, frames)
        [conflict] = self.native_routes(run_id)
        self.assertEqual(("unacknowledged", "conflicting", 2),
                         (conflict["status"], conflict["acknowledgement"]["outcome"], len(conflict["assignedAttempts"])))

    def test_ready_owner_holds_are_precise_and_never_actionable(self):
        # Missing repository edit grant: the route is held with the policy reason; the origin still finishes.
        state = self.store.create(
            run_id="no-grant", goal="g", outcome="o",
            criteria=[{"id": "FIX", "description": "d", "scope": "fixture", "risk": "R0",
                       "verificationType": "deterministic", "status": "UNTESTED", "evidenceRefs": [], "blocking": True}])
        for task_id, paths in (("reader", []), ("owner", ["a/**"])):
            self.store.add_task(state["runId"], {
                "id": task_id, "objective": "o", "workerProfile": "native", "acceptanceCriteria": ["FIX"],
                "risk": "R0", "mutablePaths": paths, "maxAttempts": 2, "workPacket": {"execution": None}})
        code, frames = self.native_dispatch("no-grant", "reader", "ARCHITRAVE-BLOCKER " + json.dumps(
            {"path": "a/x.py", "requirement": "r", "evidence": "e", "remedy": "m"}))
        self.assertEqual(0, code, frames)
        ownership = frames[-1]["result"]["ownership"]
        self.assertEqual([], ownership["actionableRoutes"])
        [held] = ownership["heldRoutes"]
        self.assertEqual("owner-held", held["route"])
        self.assertTrue(held["holdReason"].startswith("grant-missing"), held)
        code, frames = self.native_dispatch("no-grant", "owner", "x", routedBlocker=ownership["blockers"][0]["fingerprint"])
        self.assertEqual(("ROUTE_HELD", held["holdReason"]),
                         (frames[-1]["error"]["code"], frames[-1]["error"]["details"]["holdReason"]))
        self.assertEqual([], [w for w in self.store.load("no-grant")["workers"] if w["taskId"] == "owner"])
        # Stopped, superseded and deferred owners are held by the same pure precondition check.
        state = self.store.load(self.ownership_run())
        owner = find_task(state, "component-a")
        self.assertIsNone(_owner_hold(state, owner))
        for change, reason in ((lambda t: t.update(loop={"stopped": True}), "repeated-failure-stop"),
                               (lambda t: t.update(objectiveVersion=99), "objective-superseded"),
                               (lambda t: t.update(lane="later"), "lane-deferred"),
                               (lambda t: t.update(attempts=t["retryPolicy"]["maxAttempts"]), "attempts-exhausted")):
            changed = json.loads(json.dumps(owner))
            change(changed)
            self.assertEqual(reason, _owner_hold(state, changed))

    def test_owner_terminal_transition_surfaces_held_route_without_dispatching(self):
        run_id = self.ownership_run()
        busy = self.store.begin_native_worker(run_id, "component-a", host_owner="host")
        self.store.bind_native_owner(busy, "host-busy")
        self.native_dispatch(run_id, "integrate-b", "ARCHITRAVE-BLOCKER " + json.dumps(
            {"path": "a/start.py", "requirement": "r", "evidence": "e", "remedy": "m"}))
        [route] = self.native_routes(run_id)
        self.assertEqual("owner-busy", route["route"])
        workers = len(self.store.load(run_id)["workers"])
        # The owner's unrelated attempt fails retryably; that observed transition frees it for the held route.
        self.store.accept_native_candidate(busy, host_task_id="host-busy", host_status="failed", text="unrelated")
        self.assertEqual(workers, len(self.store.load(run_id)["workers"]))
        state = self.store.load(run_id)
        report = ownership_report(self.store, run_id, "component-a", busy.binding["workerId"], "unrelated", None)
        self.assertEqual([(route["fingerprint"], "component-a", [])],
                         [(item["fingerprint"], item["responsibleTaskId"], item["reqs"])
                          for item in report["actionableRoutes"]])
        self.assertEqual("READY", find_task(state, "observer-c")["status"])

    def test_blocker_routes_hold_busy_owner_and_classify_without_guessing(self):
        run_id = self.ownership_run()
        text = "\n".join([
            "ARCHITRAVE-BLOCKER " + json.dumps({"path": "a/start.py", "requirement": "r", "evidence": "e", "remedy": "m"}),
            "ARCHITRAVE-BLOCKER " + json.dumps({"path": "b/own.py", "requirement": "r", "evidence": "e", "remedy": "m"}),
            "ARCHITRAVE-BLOCKER " + json.dumps({"path": "z/unowned.py", "requirement": "r", "evidence": "e", "remedy": "m"}),
            "ARCHITRAVE-BLOCKER " + json.dumps({"kind": "external", "decision": "signing identity", "evidence": "no cert"}),
            "ARCHITRAVE-BLOCKER " + json.dumps({"path": "../escape", "requirement": "r", "evidence": "e", "remedy": "m"}),
            "ARCHITRAVE-BLOCKER not-json",
            "ARCHITRAVE-ROUTED " + "f" * 64 + " resolved",
        ])
        code, frames = self.native_dispatch(run_id, "integrate-b", text)
        self.assertEqual(0, code, frames)
        ownership = frames[-1]["result"]["ownership"]
        self.assertEqual(2, ownership["invalidBlockerLines"])
        self.assertEqual(["f" * 64], ownership["unassignedAcknowledgements"])
        routes = {item["blocker"].get("path", "external"): item for item in ownership["blockers"]}
        self.assertEqual("not-misowned", routes["b/own.py"]["status"])
        self.assertEqual("coordinator-allocate", routes["z/unowned.py"]["route"])
        self.assertEqual(("owner-decision", "signing identity"),
                         (routes["external"]["route"], routes["external"]["decision"]))
        fingerprint = routes["a/start.py"]["fingerprint"]
        code, frames = self.native_dispatch(run_id, "observer-c", "x", routedBlocker=fingerprint)
        self.assertEqual("ROUTE_INVALID", frames[-1]["error"]["code"])
        # While the owner has a live attempt, the route is held rather than duplicated.
        ticket = self.store.begin_native_worker(run_id, "component-a", host_owner="host")
        [busy] = [item for item in self.native_routes(run_id) if item["fingerprint"] == fingerprint]
        self.assertEqual(("owner-busy", ticket.binding["workerId"]), (busy["route"], busy["liveAttemptId"]))
        code, frames = self.native_dispatch(run_id, "component-a", "x", routedBlocker=fingerprint)
        self.assertEqual(("ROUTE_HELD", "owner-busy"),
                         (frames[-1]["error"]["code"], frames[-1]["error"]["details"]["route"]))
        self.assertEqual("RUNNING", next(task for task in self.store.load(run_id)["tasks"]
                                         if task["id"] == "component-a")["status"])

    def test_candidate_needs_real_gate_and_cannot_replay(self):
        run_id, task_id = self.task()
        (self.repo / "architrave.config.json").write_text(json.dumps({
            "kind": "knowledge", "build": "echo fixture", "test": "echo fixture",
        }), encoding="utf-8")
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        result = self.store.accept_native_candidate(ticket, host_task_id="host-task", host_status="completed", text="candidate")
        self.assertEqual("candidate", result["status"])
        self.assertEqual("UNTESTED", self.store.load(run_id)["acceptanceCriteria"][0]["status"])
        with self.assertRaises(RuntimeFailure):
            self.store.complete_task(run_id, task_id, evidence_refs=[result["artifactRef"]])
        with self.assertRaises(RuntimeFailure) as error:
            self.store.accept_native_candidate(ticket, host_task_id="host-task", host_status="completed", text="replayed")
        self.assertEqual("NATIVE_RESULT_UNTRUSTED", error.exception.code)
        gate = self.store.execute_gate(run_id, task_id)
        self.assertEqual("PASS", gate["status"])
        self.store.resume(run_id)
        self.store.set_criterion(run_id, "FIX", "PASS", [gate["gateRef"]])
        self.store.complete_task(run_id, task_id, evidence_refs=[gate["gateRef"]])
        _, completed = self.store.verify(run_id)
        self.assertTrue(completed)
        resumed = RunStore(self.repo).resume(run_id)
        self.assertEqual("COMPLETED", resumed["status"])
        self.assertEqual("FINISHED", resumed["workers"][0]["status"])

    def test_native_recovery_refuses_unreconciled_running_owner(self):
        run_id, task_id = self.task()
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        before = self.store.load(run_id)
        with self.assertRaises(RuntimeFailure) as error:
            refuse_unreconciled_native_workers(self.store, run_id)
        self.assertEqual("NATIVE_RECOVERY_PENDING", error.exception.code)
        self.assertEqual(task_id, error.exception.details["taskId"])
        self.assertEqual(ticket.binding["workerId"], error.exception.details["attemptId"])
        after = self.store.load(run_id)
        self.assertEqual(before["revision"], after["revision"])
        self.assertEqual("RUNNING", after["tasks"][0]["status"])
        self.assertEqual("RUNNING", after["workers"][0]["status"])

    def test_native_failure_and_external_wait_preserve_live_ownership(self):
        run_id, task_id = self.task(max_attempts=2)
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        before = self.store.load(run_id)
        for action in (
            lambda: self.store.fail_task(run_id, task_id, "unconfirmed host failure"),
            lambda: self.store.wait_external(
                run_id, checkpoint_id="hold", task_id=task_id, checkpoint_type="AUTH_REQUIRED",
                principal="owner", provider="host", reason="Authentication needed"),
        ):
            with self.assertRaises(RuntimeFailure) as error:
                action()
            self.assertEqual("NATIVE_RECOVERY_PENDING", error.exception.code)
            self.assertEqual(before, self.store.load(run_id))
        with self.assertRaises(RuntimeFailure) as error:
            self.store.fail_task(run_id, task_id, "serialized cleanup", _native_reconciliation=ticket.binding)
        self.assertEqual("NATIVE_RESULT_UNTRUSTED", error.exception.code)
        self.assertEqual(before, self.store.load(run_id))

    def test_native_pre_admission_rollback_requires_local_ticket_and_consumes_it(self):
        run_id, task_id = self.task()
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        with self.assertRaises(RuntimeFailure) as error:
            RunStore(self.repo).fail_task(run_id, task_id, "foreign issuer", _native_reconciliation=ticket)
        self.assertEqual("NATIVE_RESULT_UNTRUSTED", error.exception.code)
        state = self.store.fail_task(run_id, task_id, "host never admitted work", _native_reconciliation=ticket)
        self.assertTrue(ticket.consumed)
        self.assertEqual("FAILED", state["workers"][0]["status"])
        self.assertIsNone(state["tasks"][0]["lease"])

    def test_objective_and_review_reset_cannot_release_native_owners(self):
        run_id, task_id = self.task()
        self.store.add_task(run_id, {"id": "review", "objective": "Review current source",
                                   "workerProfile": "native", "workKind": "review",
                                   "acceptanceCriteria": ["FIX"], "risk": "R4"})
        _, challenge = self.store.wait_external(
            run_id, checkpoint_id="objective", task_id=task_id,
            checkpoint_type="HUMAN_JUDGMENT_REQUIRED", principal="owner", provider="host",
            reason="Owner requested objective correction")
        self.store.begin_native_worker(run_id, "review", host_owner="fixture-host")
        self.store.record_review_result(run_id, verdict="REVISE")
        before = self.store.load(run_id)
        for action in (
            lambda: self.store.record_review_result(run_id, verdict="REVISE"),
            lambda: self.store.replace_objective(
                run_id, outcome="Corrected outcome", criteria=[{
                    "id": "FIX", "description": "Fixture passes", "scope": "fixture",
                    "risk": "R0", "verificationType": "deterministic", "blocking": True}],
                correction="Owner changed objective", next_cheapest_test="Check corrected outcome",
                checkpoint_id="objective", challenge=challenge, actor="human:owner"),
        ):
            with self.assertRaises(RuntimeFailure) as error:
                action()
            self.assertEqual("NATIVE_RECOVERY_PENDING", error.exception.code)
            self.assertEqual(before, self.store.load(run_id))

    def test_partial_component_globs_and_case_preserve_exclusive_ownership(self):
        from worker_adapters import path_allowed
        import os
        for left, right, path in (
            ("src/foo*.py", "src/foobar.py", "src/foobar.py"),
            ("foo*.py", "foobar.py", "foobar.py"),
            ("src/a[bc].py", "src/ab.py", "src/ab.py"),
            ("src/foo*/bar.py", "src/foobar/bar.py", "src/foobar/bar.py"),
        ):
            self.assertTrue(path_allowed(path, [left]))
            self.assertTrue(path_allowed(path, [right]))
            self.assertTrue(mutable_scopes_overlap([left], [right]), (left, right))
        self.assertFalse(mutable_scopes_overlap(["src/first/**"], ["src/second/**"]))
        if os.name == "nt":
            self.assertTrue(mutable_scopes_overlap(["src/FILE.py"], ["src/file.py"]))

    def test_native_lease_retains_full_precision_and_prepared_scope(self):
        run_id, task_id = self.task(budget={"timeoutSeconds": 10, "maxOutputBytes": 2048})
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        task = self.store.load(run_id)["tasks"][0]
        self.assertEqual(task, ticket.snapshot["task"])
        acquired = parse_iso(task["lease"]["acquiredAt"])
        expires = parse_iso(task["lease"]["expiresAt"])
        self.assertEqual(10, (expires - acquired).total_seconds())
        self.assertNotEqual(0, acquired.microsecond)

    def test_on_time_native_arrival_can_finish_persistence_after_deadline(self):
        run_id, task_id = self.task(budget={"timeoutSeconds": 10, "maxOutputBytes": 2048})
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        deadline = parse_iso(ticket.snapshot["task"]["lease"]["expiresAt"])
        write = self.store._atomic_write

        def delayed_write(path, payload):
            if payload.get("schema") == "architrave.native-candidate.v1":
                time.sleep(max(0, (deadline - dt.datetime.now(dt.timezone.utc)).total_seconds()) + 0.02)
            return write(path, payload)

        self.assertGreater(deadline, dt.datetime.now(dt.timezone.utc))
        with mock.patch.object(self.store, "_atomic_write", side_effect=delayed_write):
            result = self.store.accept_native_candidate(
                ticket, host_task_id="host-task", host_status="completed", text="on-time candidate")
        self.assertEqual("candidate", result["status"])
        self.assertLess(parse_iso(result["observedAt"]), deadline)
        self.assertLess(deadline, dt.datetime.now(dt.timezone.utc))

    def test_late_native_arrival_cannot_use_persistence_grace(self):
        run_id, task_id = self.task(budget={"timeoutSeconds": 10, "maxOutputBytes": 2048})
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        deadline = parse_iso(ticket.snapshot["task"]["lease"]["expiresAt"])
        time.sleep(max(0, (deadline - dt.datetime.now(dt.timezone.utc)).total_seconds()) + 0.02)
        with self.assertRaises(RuntimeFailure) as error:
            self.store.accept_native_candidate(
                ticket, host_task_id="host-task", host_status="completed", text="late candidate")
        self.assertEqual("NATIVE_RESULT_STALE", error.exception.code)
        self.assertEqual("RUNNING", self.store.load(run_id)["workers"][0]["status"])

    def test_untrusted_dict_and_stale_revision_are_rejected(self):
        run_id, task_id = self.task()
        with self.assertRaises(RuntimeFailure) as error:
            self.store.accept_native_candidate({}, host_task_id="fake", host_status="completed", text="PASS")
        self.assertEqual("NATIVE_RESULT_UNTRUSTED", error.exception.code)
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        self.store.policy_check(run_id, "repository", "edit")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.accept_native_candidate(ticket, host_task_id="host-task", host_status="completed", text="stale")
        self.assertEqual("NATIVE_RESULT_STALE", error.exception.code)
        with self.assertRaises(RuntimeFailure) as error:
            self.store.fail_task(run_id, task_id, "stale candidate")
        self.assertEqual("NATIVE_RECOVERY_PENDING", error.exception.code)
        self.assertEqual("RUNNING", self.store.load(run_id)["workers"][0]["status"])

    def test_sibling_native_lifecycle_commutes_but_human_hold_does_not(self):
        run_id, task_id = self.task()
        self.store.add_task(run_id, {"id": "sibling", "objective": "Independent read",
                                   "workerProfile": "native", "acceptanceCriteria": ["FIX"], "risk": "R0"})
        first = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(first, "host-first")
        second = self.store.begin_native_worker(run_id, "sibling", host_owner="fixture-host")
        self.store.bind_native_owner(second, "host-second")
        self.assertEqual("candidate", self.store.accept_native_candidate(
            second, host_task_id="host-second", host_status="completed", text="second")["status"])
        self.assertEqual("candidate", self.store.accept_native_candidate(
            first, host_task_id="host-first", host_status="completed", text="first")["status"])

    def test_global_hold_invalidates_parallel_ticket(self):
        run_id, task_id = self.task()
        self.store.add_task(run_id, {"id": "sibling", "objective": "Independent read",
                                   "workerProfile": "native", "acceptanceCriteria": ["FIX"], "risk": "R0"})
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-first")
        self.store.wait_external(run_id, checkpoint_id="human-hold", task_id="sibling",
                                 checkpoint_type="AUTH_REQUIRED", principal="owner", provider="fixture",
                                 reason="Human authentication is still required")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.accept_native_candidate(ticket, host_task_id="host-first", host_status="completed", text="candidate")
        self.assertEqual("NATIVE_RESULT_STALE", error.exception.code)

    def test_idle_owner_cannot_be_repurposed_without_same_task_binding(self):
        run_id, task_id = self.task()
        before = self.store.load(run_id)
        with self.assertRaises(RuntimeFailure) as error:
            self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host", owner_handle="unrelated-idle")
        self.assertEqual("NATIVE_OWNER_TASK_MISMATCH", error.exception.code)
        self.assertEqual(before["revision"], self.store.load(run_id)["revision"])

    def test_owned_task_and_source_changes_still_invalidate_candidate(self):
        run_id, task_id = self.task()
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-first")
        (self.repo / "README.md").write_text("changed source", encoding="utf-8")
        result = self.store.accept_native_candidate(ticket, host_task_id="host-first", host_status="completed", text="candidate")
        self.assertEqual("failed", result["status"])
        self.assertIn("worker changed the coordinator workspace", result["errors"])
        with self.assertRaises(RuntimeFailure):
            self.store.accept_native_candidate(ticket, host_task_id="host-first", host_status="completed", text="replay")

    def test_two_identical_failures_stop_and_recovery_cannot_reset_them(self):
        run_id, task_id = self.task("shell")
        self.store.start_task(run_id, task_id, worker_id="first")
        self.store.fail_task(run_id, task_id, "same missing dependency")
        self.store.recover_workers(run_id, task_id=task_id)
        with self.assertRaises(RuntimeFailure) as error:
            self.store.start_task(run_id, task_id, worker_id="second")
        self.assertEqual("RETRY_REASON_REQUIRED", error.exception.code)
        self.store.start_task(run_id, task_id, worker_id="second", retry_hypothesis="Check declared dependency path")
        state = self.store.fail_task(run_id, task_id, "same missing dependency")
        self.assertTrue(state["tasks"][0]["loop"]["stopped"])
        with self.assertRaises(RuntimeFailure) as error:
            self.store.recover_workers(run_id, task_id=task_id)
        self.assertEqual("REPEATED_FAILURE", error.exception.code)

    def test_new_relevant_source_evidence_resets_failure_streak(self):
        run_id, task_id = self.task("shell")
        # Read-only context is still relevant new evidence, not an unrelated artifact.
        state = self.store.load(run_id)
        self.store.add_task(run_id, {"id": "bounded", "objective": "Read README", "workerProfile": "shell",
                                   "acceptanceCriteria": ["FIX"], "risk": "R0", "maxAttempts": 3,
                                   "workPacket": {"contextBundle": ["README.md"]}})
        self.store.start_task(run_id, "bounded", worker_id="first")
        self.store.fail_task(run_id, "bounded", "same failure")
        (self.repo / "README.md").write_text("new evidence", encoding="utf-8")
        self.store.start_task(run_id, "bounded", worker_id="second")
        state = self.store.fail_task(run_id, "bounded", "same failure")
        self.assertFalse(state["tasks"][1]["loop"]["stopped"])
        self.assertEqual(1, state["tasks"][1]["loop"]["count"])

    def test_equivalent_receipt_provenance_cannot_reset_failure_streak(self):
        run_id, _ = self.task("shell")
        self.store.add_task(run_id, {"id": "bounded", "objective": "Bounded diagnostic",
                                   "workerProfile": "shell", "acceptanceCriteria": ["FIX"],
                                   "risk": "R0", "maxAttempts": 3})

        def observation(number):
            path = self.store.run_dir(run_id) / f"observation-{number}.json"
            path.write_text(json.dumps({"status": "pass", "exitCode": 0,
                                        "command": ["diagnostic"], "stdout": "same missing dependency",
                                        "observedAt": str(number), "durationMs": number,
                                        "binding": {"revision": number}}), encoding="utf-8")
            self.store._record_deterministic_result(
                run_id, artifact_id=f"observation-{number}", path=path.relative_to(self.store.repository).as_posix(),
                evidence_refs=["task:bounded"])

        observation(1)
        self.store.start_task(run_id, "bounded", worker_id="first")
        self.store.fail_task(run_id, "bounded", "same missing dependency")
        observation(2)
        with self.assertRaises(RuntimeFailure) as error:
            self.store.start_task(run_id, "bounded", worker_id="second")
        self.assertEqual("RETRY_REASON_REQUIRED", error.exception.code)
        self.store.start_task(run_id, "bounded", worker_id="second", retry_hypothesis="Check a different dependency location")
        state = self.store.fail_task(run_id, "bounded", "same missing dependency")
        self.assertTrue(state["tasks"][1]["loop"]["stopped"])

    def test_distinct_native_failure_causes_do_not_share_a_fingerprint(self):
        run_id, task_id = self.task()
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "first")
        self.store.accept_native_candidate(ticket, host_task_id="first", host_status="cancelled", text="cancelled")
        original = self.store.load(run_id)["tasks"][0]["loop"]["fingerprint"]
        self.store.recover_workers(run_id, task_id=task_id)
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host",
                                              retry_hypothesis="Investigate workspace scope rather than host cancellation")
        self.store.bind_native_owner(ticket, "second")
        (Path(ticket.snapshot["workspace"]) / "outside.txt").write_text("out of scope", encoding="utf-8")
        self.store.accept_native_candidate(ticket, host_task_id="second", host_status="completed", text="candidate")
        loop = self.store.load(run_id)["tasks"][0]["loop"]
        self.assertNotEqual(original, loop["fingerprint"])
        self.assertFalse(loop["stopped"])
        failures = primary_failures(self.store.load(run_id), self.store.events(run_id), "FIX")
        self.assertEqual(2, len(failures))
        self.assertNotEqual(failures[0]["reason"], failures[1]["reason"])
        self.assertIn("cancelled", failures[0]["reason"])
        self.assertIn("outside", failures[1]["reason"])

    def test_default_active_child_cap_is_three(self):
        run_id, task_id = self.task("shell")
        for number in range(3):
            self.store.add_task(run_id, {"id": f"child-{number}", "objective": "Bounded read",
                                       "workerProfile": "shell", "acceptanceCriteria": ["FIX"], "risk": "R0"})
        self.store.start_task(run_id, task_id, worker_id="first")
        for number in range(2):
            self.store.start_task(run_id, f"child-{number}", worker_id=f"worker-{number}")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.start_task(run_id, "child-2", worker_id="fourth")
        self.assertEqual("PARALLELISM_EXCEEDED", error.exception.code)

    @unittest.skipUnless(shutil.which("node"), "Node required only for the SDK transport contract fixture")
    def test_sdk_fixture_event_wait_hookless_and_concurrent_admission(self):
        """Mock SDK contract test, deliberately NOT native-host execution evidence."""
        root = Path(self.temp.name) / "transport"
        root.mkdir()
        source = (ROOT / "extensions/architrave-native/bridge.mjs").read_text(encoding="utf-8")
        source = source.replace('"@github/copilot-sdk/extension"',
                                '"data:text/javascript,export const joinSession=globalThis.joinSession;"')
        entry = root / "extension.mjs"
        entry.write_text(source + "\nexport { observeTask };\n", encoding="utf-8")
        # Materialize and register the pool helper exactly where the installer packages it.
        pool = root / "extensions/architrave-native/pool_replenishment.mjs"
        pool.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "extensions/architrave-native/pool_replenishment.mjs", pool)
        python = Path(sys.executable).resolve()
        (root / "installation.json").write_text(json.dumps({
            "root": str(root), "python": str(python),
            "pythonSha256": hashlib.sha256(python.read_bytes()).hexdigest(),
            "extensionSha256": hashlib.sha256(entry.read_bytes()).hexdigest(),
            "files": {str(pool): hashlib.sha256(pool.read_bytes()).hexdigest()},
        }), encoding="utf-8")
        script = r'''
import assert from "node:assert/strict";
import {pathToFileURL} from "node:url";
let options, callback, reads=0, unsubscribed=false;
let tasks=[{id:"test",type:"agent",status:"running"}];
const host={sessionId:"root",on(fn){callback=fn;return ()=>{unsubscribed=true;}},
  rpc:{tasks:{startAgent(){throw Error("fixture must not launch a worker");},
    list:async()=>{reads++;return {tasks};},cancel:async()=>({cancelled:true}),
    remove:async()=>({removed:true})}}};
globalThis.joinSession=async value=>{options=value;return host;};
const module=await import(pathToFileURL(process.argv[1]));
assert.equal(Object.hasOwn(options,"hooks"),false);
const observer=module.observeTask(12);
const waiting=observer.wait("test",Date.now()+1000,()=>true);
await new Promise(resolve=>setImmediate(resolve));
assert.equal(reads,1);
tasks=[{id:"test",type:"agent",status:"completed"}];
callback({type:"session.background_tasks_changed"});
assert.equal((await waiting).status,"completed");
assert.equal(reads,2);
assert.equal(unsubscribed,true);
for(const owner of ["early-admission","retained-delivery"]) {
  let cancelled=false;
  tasks=[{id:owner,type:"agent",status:"running"}];
  host.rpc.tasks.cancel=async({id})=>{
    assert.equal(id,owner);cancelled=true;tasks[0].status="cancelled";
    callback({type:"session.background_tasks_changed"});return {cancelled:true};
  };
  const early=module.observeTask(2);
  // Both events arrive before startAgent/sendMessage returns the owner handle.
  callback({agentId:owner,type:"assistant.turn_start"});
  callback({agentId:owner,type:"assistant.turn_start"});
  const observed=await early.wait(owner,Date.now()+1000,()=>true);
  assert.equal(cancelled,true);
  assert.equal(observed.turnsObserved,2);
  assert.equal(observed.budgetStop,"turns");
}
host.rpc.tasks.list=()=>new Promise(()=>{});
const dispatch=options.tools.find(tool=>tool.name==="architrave_native_dispatch");
const batch=options.tools.find(tool=>tool.name==="architrave_native_batch");
assert.equal(dispatch.parameters.properties.reqs.type,"array");
assert.equal(batch.parameters.properties.reqs.type,"object");
assert.equal(dispatch.parameters.properties.routed_blocker.pattern,"^[0-9a-f]{64}$");
assert.deepEqual(options.tools.find(tool=>tool.name==="architrave_native_routes").parameters.required,["repo","run_id"]);
const realDispatch=dispatch.handler, packets=[];
dispatch.handler=async args=>{packets.push(args);return {textResultForLlm:"{}",resultType:"success"};};
await batch.handler({repo:"repo",run_id:"r",task_ids:["a","b"],reqs:{a:["REQ-1"],b:["REQ-2"]}},{sessionId:"root"});
assert.deepEqual(packets.map(packet=>packet.reqs),[["REQ-1"],["REQ-2"]]);
dispatch.handler=realDispatch;
for(let i=0;i<20;i++) void dispatch.handler({repo:process.argv[2],run_id:"r",task_id:String(i)},{sessionId:"root"});
assert.equal(Object.hasOwn(options,"hooks"),false);
await assert.rejects(dispatch.handler({},{sessionId:"root"}),/CHILD_LIMIT/);
console.log("SDK event/hookless/admission fixture: PASS (not native evidence)");
'''
        result = subprocess.run(["node", "--input-type=module", "-e", script, str(entry), str(self.repo)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_benchmark_report_cannot_turn_failed_or_missing_native_execution_into_success(self):
        output = Path(self.temp.name) / "measurement"
        for arm in ("baseline", "candidate"):
            (output / arm).mkdir(parents=True)
        for acceptance, execution in (("FAIL", "FAILED"), ("UNOBSERVED", "NOT_DISPATCHED"),
                                      ("PASS", "OBSERVED")):
            measurement = {
                "frozenFixtureSha256": "same-fixture", "sourceCommit": "fixture", "exactTelemetry": {},
                "tasks": {
                    "A": {"acceptance": "PASS", "childCount": 0},
                    "B": {"acceptance": acceptance, "execution": execution, "childCount": 0,
                          "nativeOwnersObserved": 0, "maxConcurrency": 0, "workerStatuses": []},
                },
            }
            for arm in ("baseline", "candidate"):
                (output / arm / "measurement.json").write_text(json.dumps(measurement), encoding="utf-8")
            record = output / "record.json"
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/bench-thin-supervisor.py"), "report",
                 "--source", str(ROOT), "--baseline-source", str(ROOT), "--output", str(output),
                 "--arm", "candidate", "--record", str(record)], capture_output=True, text=True, timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)
            data = json.loads(record.read_text(encoding="utf-8"))
            self.assertEqual(0, data["windowsCopilotApp"]["candidateNativeOwnerCountObserved"])
            self.assertFalse(data["hostMatrix"]["windowsCopilotApp"]["nativeParallelBVerified"])
            self.assertNotEqual("PASS", data["hostMatrix"]["windowsCopilotApp"]["B"])
            self.assertEqual("UNVERIFIED", data["acceptance"]["5"])
            self.assertIsNone(data["windowsCopilotApp"]["installedVersion"])
            self.assertEqual("UNOBSERVED", data["review"]["status"])

    def test_cancelled_candidate_and_recovery_never_execute_commands(self):
        run_id, task_id = self.task()
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        result = self.store.accept_native_candidate(ticket, host_task_id="host-task", host_status="cancelled", text="cancelled")
        self.assertEqual("failed", result["status"])
        state = self.store.recover_workers(run_id, task_id=task_id)
        self.assertEqual("READY", state["tasks"][0]["status"])
        self.assertEqual(1, state["tasks"][0]["attempts"])
        self.assertEqual("UNTESTED", state["acceptanceCriteria"][0]["status"])
        self.assertEqual("FAILED", state["workers"][0]["status"])

    def test_unknown_external_effect_is_held_through_the_real_pipe(self):
        # #95 area 10: an external effect whose outcome is unknown is never retried or released by recovery,
        # dispatch or silence through the host pipe; unrelated READY native work keeps moving.
        state = self.store.create(
            run_id="effect", goal="Deploy once", outcome="Deployed", autonomy_scope="approved-program",
            policy_allow=[{"scope": "homelab:fixture", "operations": ["deploy"]}],
            criteria=[{"id": "FIX", "description": "Deployed", "scope": "fixture", "risk": "R3",
                       "verificationType": "deterministic", "status": "UNTESTED", "evidenceRefs": [],
                       "blocking": True}],
        )
        run_id = state["runId"]
        for task_id, profile in (("deploy", "shell"), ("deploy-native", "native")):
            self.store.add_task(run_id, {"id": task_id, "objective": "Deploy the fixture", "risk": "R3",
                                         "workerProfile": profile, "workPacket": {"execution": None},
                                         "acceptanceCriteria": ["FIX"], "maxAttempts": 3,
                                         "sideEffect": {"operation": "deploy", "target": "homelab:fixture"}})
        self.store.add_task(run_id, {"id": "spare", "objective": "Read README", "workerProfile": "native",
                                     "acceptanceCriteria": ["FIX"], "risk": "R0", "maxAttempts": 2,
                                     "workPacket": {"execution": None}})
        self.store.start_task(run_id, "deploy", worker_id="deploy-attempt", lease_seconds=1)
        time.sleep(1.1)  # Resume refuses a live lease; only an expired one models a never-observed outcome.
        self.store.resume(run_id)

        def held():
            current = self.store.load(run_id)
            task = next(item for item in current["tasks"] if item["id"] == "deploy")
            workers = [item["id"] for item in current["workers"] if item["taskId"] == "deploy"]
            return task["status"], task["sideEffect"]["state"], task["attempts"], workers

        expected = ("WAITING_RESOURCE", "UNCERTAIN", 1, ["deploy-attempt"])
        self.assertEqual(expected, held())

        def pipe(*messages):
            result = subprocess.run([sys.executable, str(ROOT / "harness/native_host.py")],
                input="".join(json.dumps(message) + "\n" for message in messages),
                capture_output=True, text=True, timeout=60)
            return result.returncode, [json.loads(line) for line in result.stdout.splitlines()]

        request = {"repo": str(self.repo), "runId": run_id, "owner": "host", "hostTasks": []}
        code, frames = pipe({**request, "action": "recover", "taskId": "deploy"})
        self.assertNotEqual(0, code)
        self.assertEqual("RECOVERY_UNSAFE", frames[-1]["error"]["code"], frames)
        code, frames = pipe({**request, "action": "recover"})
        self.assertEqual(0, code, frames)
        self.assertEqual(expected, held())
        code, frames = pipe({**request, "action": "dispatch", "taskId": "deploy",
                             "retryHypothesis": "the deploy probably failed"})
        self.assertNotEqual(0, code)
        self.assertEqual(["failed"], [frame.get("status") for frame in frames], frames)
        self.assertEqual("NATIVE_PROFILE_REQUIRED", frames[-1]["error"]["code"], frames)
        self.assertEqual(expected, held())
        # A native host never admits registered external effects at all, so it cannot create another one.
        code, frames = pipe({**request, "action": "dispatch", "taskId": "deploy-native"})
        self.assertEqual(["failed"], [frame.get("status") for frame in frames], frames)
        self.assertEqual("NATIVE_SIDE_EFFECT_DENIED", frames[-1]["error"]["code"], frames)
        self.assertEqual([], [item for item in self.store.load(run_id)["workers"] if item["taskId"] == "deploy-native"])
        # No silence path: a later status read and another recovery still hold it, and nothing else waits on it.
        code, frames = pipe({**request, "action": "status"})
        self.assertEqual(0, code, frames)
        self.assertEqual(expected, held())
        code, frames = self.native_dispatch(run_id, "spare", "Fixture result: README read.")
        self.assertEqual(0, code, frames)
        self.assertEqual("candidate", frames[-1]["result"]["status"], frames)
        self.assertEqual(expected, held())

    def test_shell_recipes_cannot_bypass_agent_policy(self):
        for argv in (["copilot", "-p", "x"], ["sh", "-c", "claude -p x"],
                     ["powershell", "-Command", "& codex exec x"],
                     ["python", "-c", "import subprocess; subprocess.run(['copilot','-p','x'])"]):
            with self.assertRaises(RuntimeFailure):
                command_for("shell", {"execution": {"command": argv}}, self.repo)

    def test_same_run_recovery_preserves_human_holds_and_audit(self):
        run_id, task_id = self.task("shell")
        self.store.add_task(run_id, {"id": "qualification", "objective": "Qualify product",
                                   "workerProfile": "native", "acceptanceCriteria": ["FIX"],
                                   "dependencies": [task_id], "risk": "R0"})
        self.store.start_task(run_id, task_id, worker_id="old-worker")
        self.store.fail_task(run_id, task_id, "WORKSPACE_NOT_ISOLATED")
        self.store.wait_external(run_id, checkpoint_id="native-adapter-required", task_id="qualification",
                                 checkpoint_type="HUMAN_JUDGMENT_REQUIRED", principal="operator", provider="copilot-host",
                                 reason="Installed kit AI adapters spawn agent CLIs forbidden by execution-policy; require native adapter. No package sign deploy launch auth grant.")
        before = self.store.load(run_id)
        self.store.recover_native_checkpoint(run_id, "native-adapter-required", host_owner="real-host")
        after = self.store.recover_workers(run_id, task_id=task_id)
        self.assertEqual(before["policy"], after["policy"])
        self.assertEqual(before["objective"], after["objective"])
        self.assertEqual(before["acceptanceCriteria"], after["acceptanceCriteria"])
        self.assertEqual("CANCELLED", after["externalCheckpoints"][0]["status"])
        self.assertIsNone(after["externalCheckpoints"][0]["resolutionRef"])
        self.assertEqual(1, after["tasks"][0]["attempts"])
        self.assertEqual("FAILED", after["workers"][0]["status"])
        self.assertGreater(after["eventCursor"]["sequence"], before["eventCursor"]["sequence"])

    def test_source_drift_prevents_old_gate_completion(self):
        run_id, task_id = self.task()
        (self.repo / "architrave.config.json").write_text(json.dumps({
            "kind": "knowledge", "build": "echo fixture", "test": "echo fixture",
        }), encoding="utf-8")
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        self.store.accept_native_candidate(ticket, host_task_id="host-task", host_status="completed", text="candidate")
        gate = self.store.execute_gate(run_id, task_id)
        (self.repo / "README.md").write_text("source changed\n", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.set_criterion(run_id, "FIX", "PASS", [gate["gateRef"]])
        self.assertEqual("EVIDENCE_SOURCE_STALE", error.exception.code)

    def test_tooling_recovery_does_not_bypass_second_human_hold(self):
        run_id, task_id = self.task()
        reason = "AI adapters spawn agent CLIs forbidden by execution-policy; require native adapter. No package sign deploy launch auth grant."
        self.store.wait_external(run_id, checkpoint_id="native-adapter-required", task_id=task_id,
                                 checkpoint_type="HUMAN_JUDGMENT_REQUIRED", principal="operator",
                                 provider="copilot-host", reason=reason)
        self.store.wait_external(run_id, checkpoint_id="human-sign-in", task_id=task_id,
                                 checkpoint_type="AUTH_REQUIRED", principal="operator",
                                 provider="product", reason="Genuine human sign-in remains open")
        state = self.store.recover_native_checkpoint(run_id, "native-adapter-required", host_owner="live-host")
        self.assertEqual("WAITING_EXTERNAL", state["tasks"][0]["status"])
        self.assertEqual("PENDING", state["externalCheckpoints"][1]["status"])
        with self.assertRaises(RuntimeFailure):
            self.store.start_task(run_id, task_id, worker_id="cannot-bypass-human")

    def test_build_can_create_ignored_output_without_weakening_worker_scope(self):
        run_id, task_id = self.task()
        with (self.repo / ".gitignore").open("a", encoding="utf-8") as handle:
            handle.write("dist/\n")
        from platform_launch import configured_recipe
        command = configured_recipe([sys.executable, "-c",
            "from pathlib import Path; Path('dist').mkdir(); Path('dist/out').write_text('built')"])
        (self.repo / "architrave.config.json").write_text(json.dumps({
            "kind": "knowledge", "build": command, "test": "echo fixture",
        }), encoding="utf-8")
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        self.store.accept_native_candidate(ticket, host_task_id="host-task", host_status="completed", text="candidate")
        self.assertEqual("PASS", self.store.execute_gate(run_id, task_id, recipe="build")["status"])

    def test_ci_cannot_certify_dirty_uncommitted_source(self):
        run_id, task_id = self.task()
        ticket = self.store.begin_native_worker(run_id, task_id, host_owner="fixture-host")
        self.store.bind_native_owner(ticket, "host-task")
        self.store.accept_native_candidate(ticket, host_task_id="host-task", host_status="completed", text="candidate")
        (self.repo / "README.md").write_text("dirty\n", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as error:
            self.store.execute_gate(run_id, task_id, recipe="ci", ci_run_id=42)
        self.assertEqual("CI_SOURCE_DIRTY", error.exception.code)

    def test_stored_shell_argv_is_independently_executed_by_public_gate(self):
        argv = [sys.executable, "-c", "print('actual stored argv gate')"]
        run_id, task_id = self.task("shell", {"command": argv, "cwd": None, "environment": []})
        WorkspaceManager(self.repo).create(run_id, task_id)
        self.store.start_task(run_id, task_id, worker_id="shell-fixture")
        result = execute_work_packet(self.store, run_id, task_id, "shell-fixture")
        self.assertEqual("candidate", result["status"])
        gate = self.store.execute_gate(run_id, task_id, recipe="task")
        self.assertEqual("PASS", gate["status"])
        state = self.store.load(run_id)
        artifact = next(item for item in state["artifacts"] if f"artifact:{item['id']}" == gate["artifactRef"])
        receipt = json.loads((self.repo / artifact["path"]).read_text(encoding="utf-8"))
        self.assertEqual(argv, receipt["command"])
        self.assertEqual(str(self.repo.resolve()), receipt["cwd"])
        self.assertIn("actual stored argv gate", receipt["stdout"])


def prepare_live(path):
    """Persistent isolated fixture for ACTUAL extension calls, not a mocked host."""
    repo = Path(path).resolve()
    if repo.exists():
        raise ValueError("live fixture path must be new")
    repo.mkdir(parents=True)
    subprocess.run([sys.executable, str(ROOT / "tools" / "install_update.py"), "install", str(repo)],
                   check=True, capture_output=True)
    (repo / "README.md").write_text("Tiny native fixture: answer is forty-two.\n", encoding="utf-8")
    (repo / "fixture_test.py").write_text(
        "from pathlib import Path\n"
        "assert 'forty-two' in Path('README.md').read_text()\n"
        "print('fixture: PASS')\n", encoding="utf-8")
    from platform_launch import configured_recipe
    recipe = configured_recipe([sys.executable, "fixture_test.py"])
    (repo / "architrave.config.json").write_text(json.dumps({
        "platform": "web", "stack": "other", "designSource": {"type": "design-doc", "path": "README.md"},
        "applyTo": ["src/**"], "build": recipe, "test": recipe,
        "workers": {"defaultAdapter": "native", "enabledAdapters": ["native", "shell"]},
        "requirements": "requirements.md",
    }), encoding="utf-8")
    (repo / "requirements.md").write_text(
        "| ID | Requirement | Acceptance | Owner | Status | Evidence |\n|---|---|---|---|---|---|\n"
        "| REQ-1 | Report the fixture answer | README answer is stated | | open | |\n"
        "| REQ-2 | Cancel a native worker | cancel releases the claim | | open | |\n"
        "\n## Corrections\n| ID | Type | Target | Change |\n|---|---|---|---|\n"
        "| C-1 | revise | REQ-1 | State the answer as a number |\n"
        "\n## Handoff\nNext: REQ-1\nFailed approaches: none\nVerify: fixture_test.py\n", encoding="utf-8")
    for argv in (["git", "init", "-q"], ["git", "config", "user.email", "fixture@example.invalid"],
                 ["git", "config", "user.name", "Fixture"], ["git", "add", "."],
                 ["git", "commit", "-qm", "isolated installed fixture"]):
        subprocess.run(argv, cwd=repo, check=True, capture_output=True)
    store = RunStore(repo)
    for run_id, timeout, req in (("live-native-pass", 120, "REQ-1"), ("live-native-cancel", 1, "REQ-2")):
        store.create(run_id=run_id, goal="Actual installed native host smoke", outcome="Real candidate is independently gated",
                     autonomy_scope="approved-program", criteria=[{
                         "id": "FIX", "description": "Tiny fixture is verified", "scope": "fixture", "risk": "R0",
                         "verificationType": "deterministic", "status": "UNTESTED", "evidenceRefs": [], "blocking": True,
                     }])
        store.add_task(run_id, {
            "id": "native-read", "objective": "Read README.md in the assigned fixture workspace; state its answer briefly.",
            "workerProfile": "native", "risk": "R0", "acceptanceCriteria": ["FIX"], "reqs": [req],
            "requiredArtifacts": ["worker-result"], "workPacket": {
                "contextBundle": ["README.md"], "budget": {"timeoutSeconds": timeout, "maxOutputBytes": 8192},
            },
        })
    print(json.dumps({"repo": str(repo), "run_id": "live-native-pass", "task_id": "native-read"}))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--prepare-live":
        prepare_live(sys.argv[2])
    else:
        unittest.main()
