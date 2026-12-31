#!/usr/bin/env python3
"""Copilot hook protocol/process checks, not live-host or provider acceptance."""
from __future__ import annotations

import doctest
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gates"))
import session_guard as guard


class SessionGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="architrave-session-guard-")
        self.home = Path(self.temp.name)
        self.previous_home = os.environ.get("COPILOT_HOME")
        os.environ["COPILOT_HOME"] = str(self.home)
        self.session = str(uuid4())
        self.report = self.home / "session-state" / self.session / "files" / "architrave-delivery.json"
        self.payload = {
            "sessionId": self.session, "cwd": str(ROOT),
            "toolName": "task_complete", "toolArgs": {"summary": "Not evidence"},
        }

    def tearDown(self):
        if self.previous_home is None:
            os.environ.pop("COPILOT_HOME", None)
        else:
            os.environ["COPILOT_HOME"] = self.previous_home
        self.temp.cleanup()

    def invoke(self, event, payload):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "gates" / "session_guard.py"), event],
            input=json.dumps(payload), text=True, encoding="utf-8",
            capture_output=True, cwd=ROOT, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("", result.stderr)
        return json.loads(result.stdout)

    def write_report(self, content):
        self.report.parent.mkdir(parents=True, exist_ok=True)
        self.report.write_text(content, encoding="utf-8")

    def read_payload(self, **overrides):
        return {
            "sessionId": self.session, "cwd": str(ROOT),
            "toolName": "view", "toolArgs": {"path": "example.py", "view_range": [1, 20]},
            "toolResult": {"resultType": "success", "textResultForLlm": "unchanged source"},
            **overrides,
        }

    def test_repeated_unchanged_reads_inject_one_advisory_through_the_command(self):
        for _ in range(3):
            self.assertEqual({}, self.invoke("post-tool-use", self.read_payload()))
        result = self.invoke("post-tool-use", self.read_payload())
        self.assertEqual({"additionalContext"}, set(result))
        context = result["additionalContext"]
        self.assertIn("Possible investigation loop", context)
        self.assertIn("4 identical results", context)
        self.assertIn("next authorized action", context)
        self.assertIn("Before status-only yield", context)
        self.assertIn("immediately claim/dispatch eligible independent work", context)
        self.assertIn("notifications are not terminal/permission proof", context)
        self.assertIn("unknown receipts/effects, live owners, reservations and refusal boundaries", context)
        self.assertIn("explicit stops", context)
        self.assertIn("necessary research", context)
        self.assertNotIn("permissionDecision", result)
        self.assertNotIn("modifiedResult", result)
        for _ in range(8):
            self.assertEqual({}, self.invoke("post-tool-use", self.read_payload()))

    def test_interleaved_reads_and_resume_keep_loop_evidence(self):
        for _ in range(3):
            self.assertEqual({}, guard.post_tool_use(self.read_payload()))
            self.assertEqual({}, guard.post_tool_use(self.read_payload(
                toolName="rg", toolArgs={"pattern": "request", "glob": "*.py"},
            )))
        self.invoke("session-start", {"sessionId": self.session, "source": "resume"})
        self.assertIn("additionalContext", self.invoke("post-tool-use", self.read_payload()))
        # A nearby repeated search must not generate another immediate reminder.
        self.assertEqual({}, guard.post_tool_use(self.read_payload(
            toolName="rg", toolArgs={"pattern": "request", "glob": "*.py"},
        )))

    def test_changed_evidence_and_distinct_questions_do_not_trigger(self):
        for index in range(32):
            self.assertEqual({}, guard.post_tool_use(self.read_payload(
                toolArgs={"path": "example.py", "view_range": [index, index + 10]},
            )))
            self.assertEqual({}, guard.post_tool_use(self.read_payload(
                toolResult={"resultType": "success", "textResultForLlm": f"revision {index}"},
            )))
        # Changing a formerly repeated result starts a fresh observation, not a stale alert.
        for _ in range(3):
            self.assertEqual({}, guard.post_tool_use(self.read_payload()))
        self.assertEqual({}, guard.post_tool_use(self.read_payload(
            toolResult={"resultType": "success", "textResultForLlm": "changed source"},
        )))
        self.assertEqual({}, guard.post_tool_use(self.read_payload()))

    def test_file_touches_do_not_count_as_verified_progress(self):
        for _ in range(3):
            self.assertEqual({}, guard.post_tool_use(self.read_payload()))
            self.assertEqual({}, guard.post_tool_use(self.read_payload(toolName="edit")))
        self.assertIn("additionalContext", guard.post_tool_use(self.read_payload()))

    def test_loop_cache_is_bounded_private_and_isolated_by_session_and_cwd(self):
        private_payload = self.read_payload(
            toolArgs={"path": "PRIVATE_PATH", "query": "PRIVATE_QUERY"},
            toolResult={"resultType": "success", "textResultForLlm": "PRIVATE_SOURCE"},
        )
        for _ in range(3):
            self.assertEqual({}, guard.post_tool_use(private_payload))
        self.assertEqual({}, guard.post_tool_use({**private_payload, "sessionId": str(uuid4())}))
        self.assertEqual({}, guard.post_tool_use({**private_payload, "cwd": str(self.home)}))
        self.assertEqual({}, guard.post_tool_use({**private_payload, "agentId": "separate-agent"}))
        for index in range(64):
            self.assertEqual({}, guard.post_tool_use(self.read_payload(toolArgs={"path": f"{index}.py"})))
        cache = self.report.with_name("architrave-loop.json")
        serialized = cache.read_text(encoding="utf-8")
        for secret in ("PRIVATE_PATH", "PRIVATE_QUERY", "PRIVATE_SOURCE", str(ROOT)):
            self.assertNotIn(secret, serialized)
        state = json.loads(serialized)
        self.assertLessEqual(len(state["history"]), 24)
        self.assertLessEqual(len(state["notified"]), 24)
        self.assertLess(cache.stat().st_size, 16384)
        self.assertFalse(self.report.exists())
        self.assertEqual({}, guard.post_tool_use(private_payload))

    def test_reminders_rearm_after_changed_evidence_or_window_eviction(self):
        for _ in range(3):
            self.assertEqual({}, guard.post_tool_use(self.read_payload()))
        self.assertIn("additionalContext", guard.post_tool_use(self.read_payload()))
        for _ in range(12):
            self.assertEqual({}, guard.post_tool_use(self.read_payload()))
        changed = self.read_payload(
            toolResult={"resultType": "success", "textResultForLlm": "new source"},
        )
        for _ in range(3):
            self.assertEqual({}, guard.post_tool_use(changed))
        self.assertIn("additionalContext", guard.post_tool_use(changed))
        for index in range(24):
            self.assertEqual({}, guard.post_tool_use(self.read_payload(toolArgs={"path": f"{index}.py"})))
        for _ in range(3):
            self.assertEqual({}, guard.post_tool_use(changed))
        self.assertIn("additionalContext", guard.post_tool_use(changed))

    def test_copilot_snake_case_and_json_arguments_share_fingerprints(self):
        payload = {
            "session_id": self.session, "cwd": str(ROOT), "tool_name": "Read",
            "tool_input": json.dumps(self.read_payload()["toolArgs"]),
            "tool_result": {"result_type": "success", "text_result_for_llm": "unchanged source"},
        }
        for _ in range(3):
            self.assertEqual({}, guard.post_tool_use(payload))
        self.assertIn("additionalContext", guard.post_tool_use(self.read_payload(toolName="functions.view")))

    def test_only_successful_supported_reads_are_observed(self):
        for payload in (
            self.read_payload(toolName="powershell"),
            self.read_payload(toolName="task_complete"),
            self.read_payload(toolName="edit"),
        ):
            for _ in range(5):
                self.assertEqual({}, guard.post_tool_use(payload))
        self.assertEqual([], list(self.home.iterdir()))

    def test_resource_failure_is_diagnosed_on_first_result_without_a_loop_or_denial(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            for kind in ("failure", "success"):
                with self.subTest(kind=kind):
                    result = self.invoke("post-tool-use", self.read_payload(
                        toolName="bash",
                        toolArgs={"command": "PRIVATE_COMMAND"},
                        toolResult={"resultType": kind, "textResultForLlm":
                                    f"OSError: [Errno 48] Address already in use ('127.0.0.1', {port})"},
                    ))
                    self.assertEqual({"additionalContext"}, set(result))
                    context = result["additionalContext"]
                    self.assertIn("Ownership-aware diagnosis", context)
                    self.assertIn("uninspected", context)
                    self.assertIn("unknown", context)
                    self.assertIn("never stop/delete unrelated or unknown resources", context.lower())
                    self.assertNotIn("PRIVATE_COMMAND", context)
                    self.assertNotIn("permissionDecision", result)
            with socket.socket() as client:
                self.assertEqual(0, client.connect_ex(("127.0.0.1", port)))
        cache = self.report.with_name("architrave-loop.json").read_text()
        self.assertNotIn("PRIVATE_COMMAND", cache)
        self.assertEqual(2, len(json.loads(cache)["history"]))

    def test_actual_denial_is_preserved_and_not_retried_as_resource_recovery(self):
        result = self.invoke("post-tool-use", self.read_payload(
            toolName="bash",
            toolResult={"resultType": "failure", "textResultForLlm":
                        "Tool execution denied by user; EADDRINUSE 127.0.0.1:18765"},
        ))
        self.assertEqual({"additionalContext"}, set(result))
        self.assertIn("observed-denial", result["additionalContext"])
        self.assertIn("Hold only the denied operation", result["additionalContext"])

    def test_generic_and_missing_failure_text_are_runnable_not_denial(self):
        for result in ({"resultType": "failure"},
                       {"resultType": "failure", "textResultForLlm": "Tests pending; unavailable inspector"}):
            context = self.invoke("post-tool-use", self.read_payload(toolResult=result))["additionalContext"]
            self.assertIn("runnable-preflight", context)
            self.assertIn("unknown", context)
        self.assertFalse(self.report.exists())

    def test_successful_reads_do_not_treat_error_examples_as_observed_failures(self):
        self.assertEqual({}, self.invoke("post-tool-use", self.read_payload(
            toolResult={"resultType": "success", "textResultForLlm":
                        "EADDRINUSE address already in use; PermissionError: access denied; SingletonLock"},
        )))
        self.assertEqual({}, self.invoke("post-tool-use", self.read_payload(
            toolName="bash", toolArgs={"command": "echo documentation"},
            toolResult={"resultType": "success", "textResultForLlm": "documentation: access denied"},
        )))

    def test_explicit_zero_success_does_not_promote_anchored_stdout_to_denial(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            for text in ("PermissionError: access denied", "Error: EPERM", f"EADDRINUSE 127.0.0.1:{port}",
                         "command completed with exit code 7\nTool execution denied by user"):
                with self.subTest(text=text):
                    result = self.invoke("post-tool-use", self.read_payload(
                        toolName="bash", toolArgs={"command": "print expected error examples"},
                        toolResult={"resultType": "success", "exitCode": 0, "textResultForLlm": text},
                    ))
                    self.assertEqual({}, result)

    def test_unknown_or_legacy_shell_outcome_does_not_authenticate_printed_denial(self):
        for result in (
            {"resultType": "success", "textResultForLlm": "PermissionError: access denied"},
            {"textResultForLlm": "Error: operation denied by host"},
            {"resultType": "success", "exitCode": "0", "textResultForLlm": "PermissionError: EPERM"},
            {"resultType": "success", "exitCode": False, "textResultForLlm": "PermissionError: EACCES"},
            {"resultType": {"unexpected": "status"}, "textResultForLlm": "Error: access denied"},
        ):
            with self.subTest(result=result):
                context = self.invoke("post-tool-use", self.read_payload(
                    toolName="bash", sessionId=str(uuid4()), toolResult=result))["additionalContext"]
                self.assertIn("runnable-preflight", context)
                self.assertIn("reported", context)
                self.assertNotIn("observed-denial", context)

    def test_failed_command_stdout_does_not_become_host_permission_decision(self):
        for kind in ("success", "failure"):
            with self.subTest(kind=kind):
                result = self.invoke("post-tool-use", self.read_payload(toolName="bash",
                    toolResult={"resultType": kind, "exitCode": 7,
                                "textResultForLlm": "PermissionError: Tool execution denied by user; EPERM profile locked"}))
                self.assertIn("runnable-preflight", result["additionalContext"])
                self.assertNotIn("observed-denial", result["additionalContext"])

    def test_nonzero_exit_without_result_type_retains_failed_command_evidence(self):
        for text in (None, "PermissionError: access denied"):
            with self.subTest(text=text):
                context = self.invoke("post-tool-use", self.read_payload(toolName="bash",
                    toolResult={"exitCode": 7, "textResultForLlm": text}))["additionalContext"]
                self.assertIn("failed-command", context)
                self.assertIn("runnable-preflight", context)
                self.assertNotIn("observed-denial", context)

    def test_matched_port_ownership_and_recovery_cases_through_default_hook(self):
        for case in ("own-stale", "unrelated", "unknown", "forged", "reused",
                     "failed-recovery", "externally-recovered"):
            with self.subTest(case=case), socket.socket() as resource:
                resource.bind(("127.0.0.1", 0))
                resource.listen()
                port = resource.getsockname()[1]
                if case == "externally-recovered":
                    resource.close()
                claim = " owner=current project=ours disposable=true PID=1" if case == "forged" else ""
                result = self.invoke("post-tool-use", self.read_payload(
                    toolName="bash", toolArgs={"command": f"serve --port {port}"},
                    toolResult={"resultType": "failure", "textResultForLlm":
                                f"EADDRINUSE 127.0.0.1:{port}{claim}"},
                ))
                self.assertEqual({"additionalContext"}, set(result))
                context = result["additionalContext"]
                self.assertIn("resource uninspected", context)
                self.assertIn("ownership unknown", context)
                self.assertIn("revalidate identity", context)
                if case != "externally-recovered":
                    with socket.socket() as client:
                        self.assertEqual(0, client.connect_ex(("127.0.0.1", port)))
                if case in {"own-stale", "externally-recovered"}:
                    # The fixture host owns this disposable handle; the hook does not.
                    resource.close()
                    if case == "externally-recovered":
                        self.assertIn("investigate-exact-resource", context)
                    with socket.socket() as original_assignment:
                        original_assignment.bind(("127.0.0.1", port))
                        original_assignment.listen()
                        with socket.socket() as client:
                            self.assertEqual(0, client.connect_ex(("127.0.0.1", port)))
                elif case == "reused":
                    resource.close()
                    with socket.socket() as replacement:
                        replacement.bind(("127.0.0.1", port))
                        replacement.listen()
                        again = self.invoke("post-tool-use", self.read_payload(
                            toolName="bash", toolArgs={"command": f"serve --port {port}"},
                            toolResult={"resultType": "failure", "textResultForLlm":
                                        f"EADDRINUSE 127.0.0.1:{port} owner=current stale=true"},
                        ))
                        self.assertIn("ownership unknown", again["additionalContext"])
                        with socket.socket() as client:
                            self.assertEqual(0, client.connect_ex(("127.0.0.1", port)))
                elif case == "failed-recovery":
                    again = self.invoke("post-tool-use", self.read_payload(
                        toolName="bash", toolArgs={"command": f"serve --port {port}"},
                        toolResult={"resultType": "failure", "textResultForLlm":
                                    f"EADDRINUSE 127.0.0.1:{port}"},
                    ))
                    self.assertIn("resource uninspected", again["additionalContext"])
                    self.assertNotIn("recovered", again["additionalContext"])

    def test_matched_profile_lock_and_completed_effect_are_not_cleared_or_duplicated(self):
        lock = self.home / "SingletonLock"
        lock.write_text("PRIVATE_PROFILE_DATA")
        for case in ("own-stale", "unrelated", "unknown", "forged"):
            with self.subTest(case=case):
                before = lock.stat()
                result = self.invoke("post-tool-use", self.read_payload(
                    toolName="bash", agentId=case,
                    toolResult={"resultType": "failure", "textResultForLlm":
                                "SingletonLock profile in use; owner=current disposable=true"},
                ))
                self.assertEqual({"additionalContext"}, set(result))
                context = result["additionalContext"]
                self.assertIn("profile-lock", context)
                self.assertIn("ownership unknown", context)
                self.assertNotIn("PRIVATE_PROFILE_DATA", context)
                self.assertEqual(before, lock.stat())
        effect = self.home / "completed-effect"
        effect.write_text("completed once")
        before = effect.stat()
        result = self.invoke("post-tool-use", self.read_payload(
            toolName="bash",
            toolResult={"resultType": "failure", "textResultForLlm": "lost reply; effect possibly already completed"},
        ))
        self.assertEqual({"additionalContext"}, set(result))
        self.assertIn("Reconcile a possibly completed effect before retry", result["additionalContext"])
        self.assertEqual(before, effect.stat())

    def test_shell_wrapper_nonzero_exit_is_not_treated_as_successful_wait_or_read(self):
        for result in (
            {"resultType": "success", "exitCode": 7, "textResultForLlm": "pending tests"},
            {"result_type": "success", "exit_code": 7, "text_result_for_llm": "unsupported inspection"},
            {"resultType": "success", "textResultForLlm": "command completed with exit code 7"},
        ):
            context = self.invoke("post-tool-use", self.read_payload(
                toolName="bash", toolResult=result,
            ))["additionalContext"]
            self.assertIn("runnable-preflight", context)
            self.assertNotIn("Standalone shell wait", context)
        self.assertFalse(self.report.exists())

    def test_standalone_waits_nudge_once_even_when_durations_and_outputs_change(self):
        first = self.invoke("post-tool-use", self.read_payload(
            toolName="powershell", toolArgs={"command": "Start-Sleep -Seconds 300"},
            toolResult={"resultType": "success", "textResultForLlm": "shell 1 completed"},
        ))
        self.assertEqual({"additionalContext"}, set(first))
        self.assertIn("Standalone shell wait", first["additionalContext"])
        self.assertIn("necessary deliberate backoff", first["additionalContext"])
        self.assertIn("ownership holds", first["additionalContext"])
        self.assertIn("Before yielding", first["additionalContext"])
        self.assertIn("claim/dispatch eligible independent work", first["additionalContext"])
        self.assertIn("exact affected holds/live owners", first["additionalContext"])
        self.assertIn("safety net, not a dispatch trigger", first["additionalContext"])
        self.assertNotIn("permissionDecision", first)
        self.assertNotIn("modifiedResult", first)
        for tool, command in (
            ("functions.powershell", "Start-Sleep -Seconds 180"),
            ("powershell", "Start-Sleep -Milliseconds 120"),
            ("bash", "sleep 120"),
        ):
            self.assertEqual({}, self.invoke("post-tool-use", self.read_payload(
                toolName=tool, toolArgs={"command": command},
                toolResult={"resultType": "success", "textResultForLlm": command},
            )))

    def test_real_commands_and_readiness_checks_are_not_standalone_sleep_signals(self):
        for command in (
            "python -m pytest", "Get-Process -Id 123", "echo 'Start-Sleep -Seconds 300'",
            "while (-not (Test-Path ready)) { Start-Sleep -Seconds 1 }",
            "sleep 1 && curl --fail http://localhost:3000", "python -c 'import time; time.sleep(1)'",
        ):
            self.assertEqual({}, self.invoke("post-tool-use", self.read_payload(
                toolName="powershell", toolArgs={"command": command},
            )))
        self.assertEqual([], list(self.home.iterdir()))

    def test_invalid_input_and_broken_cache_warn_without_denying_or_leaking(self):
        for payload in (
            self.read_payload(sessionId="../escape"),
            self.read_payload(session_id=str(uuid4())),
            self.read_payload(toolArgs="PRIVATE_INVALID_JSON"),
            self.read_payload(toolResult=None),
        ):
            result = self.invoke("post-tool-use", payload)
            self.assertEqual({"additionalContext"}, set(result))
            self.assertIn("loop monitoring unavailable", result["additionalContext"])
            self.assertNotIn("PRIVATE_INVALID_JSON", json.dumps(result))
        cache = self.report.with_name("architrave-loop.json")
        cache.parent.mkdir(parents=True, exist_ok=True)
        for content in ("{PRIVATE_BROKEN_CACHE", '[]', '{"schema":"unexpected"}', "x" * 20000):
            cache.write_text(content, encoding="utf-8")
            result = self.invoke("post-tool-use", self.read_payload())
            self.assertEqual({"additionalContext"}, set(result))
            self.assertIn("loop monitoring unavailable", result["additionalContext"])
            self.assertEqual(content, cache.read_text(encoding="utf-8"))

    def test_parallel_hook_processes_do_not_lose_counts_or_repeat_notices(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(
                lambda _: self.invoke("post-tool-use", self.read_payload()), range(8),
            ))
        notices = [result for result in results if result]
        self.assertEqual(1, len(notices), notices)
        self.assertIn("Possible investigation loop", notices[0]["additionalContext"])
        state = json.loads(self.report.with_name("architrave-loop.json").read_text(encoding="utf-8"))
        self.assertEqual(8, len(state["history"]))

    def test_lock_contention_warns_within_the_hook_deadline(self):
        self.report.parent.mkdir(parents=True, exist_ok=True)
        lock = self.report.with_name("architrave-loop.lock")
        with guard._loop_lock(lock):
            started = time.monotonic()
            result = self.invoke("post-tool-use", self.read_payload())
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual({"additionalContext"}, set(result))
        self.assertIn("loop monitoring unavailable (TimeoutError)", result["additionalContext"])
        self.assertFalse(self.report.with_name("architrave-loop.json").exists())

    def test_parallel_mcp_failures_are_private_and_independently_advised(self):
        matcher = json.loads((ROOT / "hooks.json").read_text())["hooks"]["postToolUse"][0]["matcher"]
        events = []
        for i in range(5):
            for name in ("example-server-discover", "other-server-discover"):
                self.assertRegex(name, matcher)
                events.append(self.read_payload(toolName=name, toolArgs=json.dumps(
                    {"account": "PRIVATE_ACCOUNT", "traceId": i}),
                    toolResult={"resultType": "success", "textResultForLlm": json.dumps({
                        "isError": True, "content": [{"type": "text", "text": f"HTTP 403 forbidden PRIVATE_{i}"}]})}))
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda event: self.invoke("post-tool-use", event), events))
        contexts = [reply["additionalContext"] for reply in replies if reply]
        self.assertTrue(all(set(reply) <= {"additionalContext"} for reply in replies))
        self.assertEqual(2, sum("Repeated failure" in text for text in contexts))
        self.assertTrue(all("provider" in text and "do not retry" in text for text in contexts))
        cache = self.report.with_name("architrave-loop.json").read_text()
        self.assertEqual(10, len(json.loads(cache)["history"]))
        self.assertNotIn("PRIVATE", cache + str(replies))

    def test_failure_event_host_refusal_and_local_prerequisite_are_not_interchangeable(self):
        denied = self.read_payload(toolName="example-get", toolArgs={"id": "PRIVATE"},
                                   error="Permission denied because no interactive user response was available.")
        del denied["toolResult"]
        local = self.read_payload(toolName="bash", toolArgs={"command": "app run"},
            toolResult={"resultType": "failure", "exitCode": 1,
                        "textResultForLlm": "missing required owner ID PRIVATE"})
        for event, payload, expected in (("post-tool-use-failure", denied, "Hold only the denied operation"),
                                         ("post-tool-use", local, "producer")):
            replies = [self.invoke(event, payload) for _ in range(4)]
            self.assertIn(expected, replies[0]["additionalContext"])
            self.assertIn("Repeated failure", replies[1]["additionalContext"])
            self.assertIn(expected, replies[1]["additionalContext"])
            self.assertEqual([{}, {}], replies[2:])
            self.assertNotIn("PRIVATE", str(replies))

    def test_native_rejection_and_timeout_keep_distinct_stable_advice(self):
        for turn, event in enumerate(("post-tool-use", "post-tool-use-failure", "post-tool-use")):
            for kind, expected in (("rejected", "Hold only the denied operation"),
                                   ("timeout", "unknown effect")):
                with self.subTest(kind=kind, turn=turn):
                    reply = self.invoke(event, self.read_payload(toolName="example-submit",
                        toolResult={"resultType": kind, "textResultForLlm": "PRIVATE" if turn == 0 else json.dumps(
                            {"ok": False, "error": {"code": turn}, "message": "PRIVATE denied"})}))
                    if turn == 2:
                        self.assertEqual({}, reply)
                        continue
                    self.assertEqual({"additionalContext"}, set(reply))
                    context = reply["additionalContext"]
                    self.assertIn(expected, context)
                    self.assertIn("do not retry" if kind == "rejected" else "Reconcile", context)
                    self.assertEqual(turn == 1, "Repeated failure" in context)
                    for misleading in ("monitoring unavailable", "provider refusal", "PRIVATE"):
                        self.assertNotIn(misleading, context)

    def test_successful_mcp_records_are_not_tool_errors(self):
        for status in ("denied", "failed", "forbidden", "error", 401, 403):
            with self.subTest(status=status):
                reply = self.invoke("post-tool-use", self.read_payload(toolName="ci-get_record",
                    toolResult={"resultType": "success", "textResultForLlm": json.dumps(
                        {"id": 7, "status": status, "message": "HTTP 403"})}))
                self.assertEqual({}, reply)
        self.assertFalse(self.report.with_name("architrave-loop.json").exists())

    def test_mcp_error_context_preserves_numeric_provider_refusals(self):
        for index, record in enumerate(({"success": False, "status": 401},
                                        {"error": {"code": 403}}, {"ok": False, "statusCode": 403})):
            reply = self.invoke("post-tool-use", self.read_payload(toolName="example-get",
                toolArgs={"id": index}, toolResult={"resultType": "success", "textResultForLlm": json.dumps(record)}))
            self.assertIn("provider refusal", reply["additionalContext"])

    def test_mcp_success_is_not_a_denial_and_rearms_same_request(self):
        event = self.read_payload(toolName="example-read", toolArgs={"name": "x"})
        failure = dict(event, toolResult={"resultType": "failure", "textResultForLlm": "HTTP 403 Forbidden"})
        for _ in range(2):
            self.assertIn("provider", guard.post_tool_use(failure)["additionalContext"])
            self.assertIn("Repeated failure", guard.post_tool_use(failure)["additionalContext"])
            self.assertEqual({}, guard.post_tool_use(dict(event, toolResult={
                "resultType": "success", "textResultForLlm": "documentation: HTTP 403 Forbidden"})))

    def test_interleaved_refusal_and_bootstrap_share_neither_action_nor_cooldown(self):
        for turn in range(3):
            for code, action in (("OWNER_ID_REQUIRED", "producer"), ("NUMBER_REQUIRED", "producer"),
                                 ("PERMISSION_DENIED", "provider refusal")):
                event = self.read_payload(toolName="functions.example-mcp-get_record",
                    toolResult={"resultType": "success", "textResultForLlm": json.dumps(
                        {"ok": False, "error": {"code": code}, "account": "PRIVATE"})})
                reply = self.invoke("post-tool-use", event)
                if turn == 2:
                    self.assertEqual({}, reply)
                    continue
                self.assertEqual({"additionalContext"}, set(reply))
                self.assertIn(action, reply["additionalContext"])
                self.assertEqual(turn == 1, "Repeated failure" in reply["additionalContext"])
                self.assertNotIn("PRIVATE", str(reply))

    def test_hook_injects_skill_core_without_lead_or_lifecycle_files(self):
        for name in ("gates/session_guard.py", "harness/problem_management.py", "skills/architrave/SKILL.md"):
            target = self.home / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        result = subprocess.run([sys.executable, "-B", str(self.home / "gates/session_guard.py"), "session-start"],
                                cwd=self.home, input="{}", text=True, capture_output=True, check=True)
        context = json.loads(result.stdout)["additionalContext"]
        self.assertEqual("Architrave@UNKNOWN " + guard.bootstrap_context().split(" ", 1)[1], context)
        self.assertIn("report lifecycle unavailable", result.stdout)
        self.assertIn("continue authorized work", result.stdout)
        self.assertFalse((self.home / ".architrave").exists())
        (self.home / "skills/architrave/SKILL.md").unlink()
        fallback = subprocess.run(result.args, cwd=self.home, input="{}", text=True, capture_output=True, check=True)
        for rule in ("owner scope", "UNKNOWN is not permission", "Respect refusals", "lifecycle unavailable",
                     "Do not introduce gates, mandatory checks", "required safety checks before risky actions",
                     "justified design amendment", "no new approval ritual",
                     "never require an operation's output to start it", "No invented read-only/MVP scope",
                     "consumer before test scaffolding or broad suites",
                     "Continue independent authorized work"):
            self.assertIn(rule, json.loads(fallback.stdout)["additionalContext"])
        for path in ("agents/architrave.agent.md", "harness/architrave_cli.py"):
            refusal = self.invoke("post-tool-use", self.read_payload(toolArgs={"path": path},
                                  toolResult={"resultType": "denied"}))
            self.assertIn("normal authorization", refusal["additionalContext"])
            self.assertIn("do not retry", refusal["additionalContext"])
            self.assertIn("lifecycle unavailable", refusal["additionalContext"])

    def test_native_skill_carries_the_leads_portable_rules_without_file_access(self):
        lead = (ROOT / "agents/architrave.agent.md").read_text(encoding="utf-8")
        skill = (ROOT / "skills/architrave/SKILL.md").read_text(encoding="utf-8")
        section = lead.partition("## Portable steering\n")[2].partition("\n## ")[0].strip()
        for rule in ("every requested capability", "actual target", "replacement gate",
                     "next permitted action", "lifecycle unavailable", "never fabricate",
                     "continue independent authorized work"):
            self.assertIn(rule, " ".join(section.split()))
        self.assertIn(section, skill)
        self.assertNotIn("Read `agents/architrave.agent.md` once", skill)
        self.assertNotIn("test-first", skill)
        for rule in ("producer and real authority", "first real command", "negative paths",
                     "reproducible defect", "affected behavior and cross-impact"):
            self.assertIn(rule, " ".join(section.split()))
        mcp = " ".join((ROOT / "skills/architrave-mcp-integration/SKILL.md").read_text(encoding="utf-8").split())
        self.assertLess(mcp.index("shortest permitted real read"), mcp.index("wrappers"))

    def test_security_audit_opt_in(self):
        name = "architrave-security-audit"
        manifest = json.loads((ROOT / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        folder = ROOT / manifest["skills"] / name
        entry = folder / "SKILL.md"
        header = entry.read_text(encoding="utf-8").split("---", 2)[1]
        self.assertIn(f"name: {name}\n", header)
        self.assertIn("explicitly requests a security audit", header)
        self.assertIn("not for routine", header)
        metadata = (folder / "agents/openai.yaml").read_text(encoding="utf-8")
        self.assertRegex(metadata, r"(?m)^  allow_implicit_invocation: false$")
        for default in ("skills/architrave/SKILL.md", "skills/architrave-review/SKILL.md", "hooks.json"):
            self.assertNotIn(name, (ROOT / default).read_text(encoding="utf-8"))
        example = doctest.DocTestParser().get_doctest(
            entry.read_text(encoding="utf-8"), {}, name, str(entry), 0)
        result = doctest.DocTestRunner().run(example, clear_globs=False)
        self.assertEqual(result.failed, 0)
        export_event = example.globs["export_event"]
        for outcome in ("ok", "failed"):
            self.assertEqual(export_event({"outcome": outcome, "note": "synthetic"}),
                             {"event": "export", "outcome": outcome})
        with self.assertRaisesRegex(ValueError, "^invalid outcome$"):
            export_event({"outcome": "synthetic-invalid"})

    def test_ordinary_start_without_project_metadata(self):
        repo = self.home / "plain"
        repo.mkdir()
        context = self.invoke("session-start", {"sessionId": self.session, "cwd": str(repo),
                                                "source": "startup"})["additionalContext"]
        self.assertIn("Start the authorized producer without optional state, board or config reads", context)
        self.assertIn("Without selected lifecycle state, use the assignment and host evidence for dispatch, resume and return", context)
        self.assertIn("Do not wait for optional history or task provenance", context)
        self.assertNotIn("Read available board", context)
        self.assertIn("repair the shared cause once", context)
        source = repo / "example.py"
        source.write_text("print('ready')\n")
        call = self.read_payload(cwd=str(repo), toolArgs={"path": str(source)})
        self.assertEqual({}, self.invoke("pre-tool-use", call))
        call["toolResult"]["textResultForLlm"] = source.read_text()
        self.assertEqual({}, self.invoke("post-tool-use", call))
        self.assertEqual([source], list(repo.iterdir()))

    def test_start_is_compact_self_contained_context_only(self):
        for payload in (
            {"sessionId": self.session, "cwd": str(ROOT), "source": "startup",
             "initialPrompt": "PRIVATE_PROMPT_MUST_NOT_BE_ECHOED"},
            {"hook_event_name": "SessionStart", "session_id": self.session,
             "cwd": str(ROOT), "source": "resume"},
        ):
            result = self.invoke("session-start", payload)
            self.assertEqual({"additionalContext"}, set(result))
            context = result["additionalContext"]
            self.assertNotIn(str(ROOT), context)
            skill = (ROOT / "skills/architrave/SKILL.md").read_text()
            marker, core = context.split(" ", 1)
            self.assertEqual("Architrave@" + json.loads((ROOT / "plugin.json").read_text())["version"], marker)
            startup = skill.partition("## Startup\n")[2].partition("\n## ")[0]
            self.assertEqual(core, " ".join(startup.split()))
            for rule in ("invoke architrave", "full scope", "shortest real executable action",
                         "implement", "focused real checks", "owner/risk", "no replacement gate",
                         "report lifecycle unavailable", "continue authorized work", "next executable action"):
                self.assertIn(rule, context)
            self.assertLess(context.index("implement"), context.index("focused real checks"))
            self.assertIn("Do not introduce gates, mandatory checks, timeouts, hash requirements or limits unless "
                          "explicitly required by the design or a genuine underlying technical/security requirement.", core)
            self.assertIn("No pretesting phase", core)
            self.assertIn("Before risky actions, verify required authorization, safety and correctness conditions", core)
            self.assertIn("earliest safe supported producer through its actual consumer before test scaffolding", core)
            self.assertIn("hold consequential choices", context)
            self.assertIn("Code ready=written implementation; qualification/permission holds bind", context)
            self.assertNotIn("two independent", context)
            self.assertNotIn("fresh implementers", context)
            self.assertIn("preserve refusals/stops/permissions/mode; no duplicate effects", context)
            self.assertIn("architrave_cli.py state", context)
            self.assertIn("Selected state alone; no SPEC/declarations", context)
            self.assertIn("Restore case/phase", context)
            self.assertIn("trivial/read-only exempt, workers reuse parent scope", context)
            self.assertIn("Before yield on child return: notification invalidates, not terminal/permission proof", context)
            self.assertIn("Validate attempt/source/inputs/terminal/effects", context)
            self.assertIn("reconcile unknown receipts/owners/reservations", context)
            self.assertIn("Reclassify; immediately claim/dispatch all eligible independent work to capacity", context)
            self.assertIn("corrections/review/functional verification/integration", context)
            self.assertIn("outcome/next-packet or exact holds", context)
            self.assertIn("Half-hour check-in=safety net", context)
            self.assertIn("Challenge invented dependencies/idle gaps", context)
            for rule in (
                "earliest authorized benign request through the intended producer and actual consumer",
                "missing handoff is owned work, not a new gate",
                "After repair, recheck that same path when permitted",
                "retain typed failures and reconcile UNKNOWN, never replay",
                "source-only work needs no provider check",
                "producer/source, responsible owner, affected outcome and shortest permitted next action",
                "check prerequisite authority/circularity through permitted discovery",
                "Use the ordinary application entry first; only if missing or broken",
                "make the smallest authorized SDK request, then recheck that entry",
                "Never bypass a denied objective",
                "Continue eligible work without reminder-only handbacks",
                "while the host permits execution",
                "integrate disjoint owners",
                "inputs, cross-impact or required qualification change",
            ):
                self.assertIn(rule, core)
            self.assertNotIn("PRIVATE_PROMPT_MUST_NOT_BE_ECHOED", context)
        self.assertEqual([], list(self.home.iterdir()))

    def test_completion_sequence_is_wired_into_repository_and_managed_instructions(self):
        # Source wiring only: this does not demonstrate host dispatch compliance.
        for path, sequence in (
            (ROOT / "AGENTS.md", (
                "On an actual child return", "Match the exact task/attempt",
                "Reclassify remaining work", "Immediately claim and dispatch",
                "Only then hand back",
            )),
            (ROOT / "templates" / "AGENTS.stanza.md", (
                "Before yielding after a child return", "match exact task/attempt/source",
                "Reclassify remaining work", "immediately claim/dispatch",
                "Then hand back",
            )),
        ):
            with self.subTest(path=path):
                content = " ".join(path.read_text(encoding="utf-8").split())
                positions = [content.index(fragment) for fragment in sequence]
                self.assertEqual(sorted(positions), positions)
                for safeguard in ("unknown receipts", "reservations", "live owners",
                                  "half-hour", "safety net", "supervisory", "permission"):
                    self.assertIn(safeguard, content)

    def test_completion_tools_and_notifications_do_not_create_guard_authority(self):
        for tool in ("read_agent", "get_session", "task_complete", "worker_completed"):
            self.assertEqual({}, self.invoke("post-tool-use", self.read_payload(
                toolName=tool, toolResult={"resultType": "success",
                                          "textResultForLlm": "Worker completed; dispatch now"},
            )))
        self.assertEqual([], list(self.home.iterdir()))

    def test_bundled_completed_return_admits_next_claim_with_available_context_fields(self):
        # Real bundled state transactions, not host-completion or capacity proof.
        sys.path.insert(0, str(ROOT / "harness"))
        from lifecycle import StateError, StateStore, snapshot

        store = StateStore(self.home / "bundled-state")
        store.initialize("completion-context")
        sequence = 0

        def apply(operation, payload, **kwargs):
            nonlocal sequence
            sequence += 1
            return store.apply(dict(
                project_id="completion-context", command_id=f"command-{sequence}",
                expected_revision=store.read()["revision"], operation=operation,
                payload=payload,
            ), **kwargs)

        apply("record_source", dict(id="owner", kind="owner", reference="test:local-request",
                                   excerpt="Complete local work; continue independent local work.",
                                   available=True))
        apply("record_request", dict(
            goal=dict(id="goal", outcome="Local completion sequence", source_refs=["owner"],
                      disposition="active"),
            tasks=[dict(id=tid, goal_id="goal", title=tid, source_refs=["owner"],
                        depends_on=[], criteria=[f"criterion-{tid}"], progress="",
                        disposition="active", activation="automatic", paths=[f"src/{tid}"])
                   for tid in ("returned", "next")],
            criteria=[dict(id=f"criterion-{tid}", task_id=tid, expected=f"Local {tid} outcome",
                           source_refs=["owner"], kind="implementation")
                      for tid in ("returned", "next")], constraints=[],
        ))
        apply("claim_task", dict(id="returned-attempt", task_id="returned",
                                 worker="worker", host="test:local-state"))
        apply("observe_attempt", dict(attempt_id="returned-attempt", activity="completed",
                                      stop_acknowledged=False, reference="test:local-terminal",
                                      observed_at="2026-12-29T18:35:00Z"), worker="worker")
        apply("record_progress", dict(task_id="returned", progress="Code ready"))
        context = snapshot(store.read(), now="2026-12-29T18:35:01Z")
        if "runnable_actions" in context:
            self.assertIn({"kind": "work", "task_id": "next"}, context["runnable_actions"])
        else:
            self.assertEqual({"kind": "work", "task_id": "next"}, context["next_action"])
        self.assertEqual("completed", context["attempts"][0]["activity"])
        for task in context["tasks"]:
            self.assertEqual([], task["holds"])
            self.assertEqual([], task["owners"])
            self.assertEqual([], task["depends_on"])
            self.assertTrue(task["acceptance"])
        apply("claim_task", dict(id="next-attempt", task_id="next",
                                 worker="next-worker", host="test:local-state"))
        with self.assertRaises(StateError) as error:
            apply("claim_task", dict(id="duplicate-attempt", task_id="next",
                                     worker="duplicate-worker", host="test:local-state"))
        self.assertEqual("HELD", error.exception.code)
        guidance = " ".join((ROOT / "AGENTS.md").read_text(encoding="utf-8").split())
        self.assertIn("when provided; otherwise use bundled `next_action`", guidance)
        self.assertIn("Missing optional fields are not a hold", guidance)
        self.assertIn("real claim transaction and host capacity decide admission", guidance)

    def test_undeclared_work_is_untouched_without_checking_cwd(self):
        for payload in (
            self.payload,
            {"session_id": self.session, "tool_name": "task_complete"},
        ):
            self.assertEqual({}, self.invoke("pre-tool-use", payload))
        self.assertEqual([], list(self.home.iterdir()))

    def test_unrelated_tools_never_consult_a_broken_declaration(self):
        self.write_report("{invalid")
        for tool in ("view", "powershell", "ask_user", "task", "task_complete_extra"):
            self.assertEqual({}, self.invoke("pre-tool-use", {
                **self.payload, "toolName": tool,
            }))

    def test_retired_completion_command_does_not_consult_declarations(self):
        from delivery_check import check_session, session_report_path

        self.assertEqual(self.report, session_report_path(self.session))
        for content in (
            '{"schema":"architrave.delivery.v1","state":"prepared"}',
            '{"schema":"architrave.delivery.v1","state":"sealed"}',
            '{"schema":"architrave.delivery.v1","state":"prepared","active":false}',
            "{invalid",
            "[]",
        ):
            with self.subTest(content=content):
                self.write_report(content)
                self.assertTrue(check_session(ROOT, self.session))
                before = self.report.read_bytes()
                for payload in (
                    self.payload,
                    {"session_id": self.session, "cwd": str(ROOT),
                     "tool_name": "task_complete", "tool_input": {}},
                ):
                    result = self.invoke("pre-tool-use", payload)
                    self.assertEqual({}, result)
                self.assertEqual(before, self.report.read_bytes())

    def test_retired_completion_command_ignores_missing_cwd_and_unreadable_old_report(self):
        self.report.mkdir(parents=True)
        self.assertEqual({}, self.invoke("pre-tool-use", self.payload))
        self.assertEqual({}, self.invoke("pre-tool-use", {
            "sessionId": self.session, "toolName": "task_complete",
        }))

    def test_retired_adapter_never_invokes_an_old_checker(self):
        self.write_report('{"schema":"architrave.delivery.v1","state":"prepared"}')
        calls = []

        def accepted(root, session):
            calls.append((root, session))
            return []

        self.assertEqual({}, guard.pre_tool_use(self.payload, checker=accepted))
        self.assertEqual([], calls)
        result = guard.pre_tool_use(
            self.payload, checker=lambda root, session: ["Required board observation is missing"],
        )
        self.assertEqual({}, result)

    def test_retired_adapter_does_not_import_or_run_failing_checkers(self):
        def missing_checker(root, session):
            raise ImportError("DO_NOT_LOG")

        self.assertEqual({}, guard.pre_tool_use(self.payload, checker=missing_checker))
        self.write_report('{"schema":"architrave.delivery.v1","state":"prepared"}')
        for error in (ImportError("DO_NOT_LOG"), RuntimeError("DO_NOT_LOG")):
            def failed(root, session):
                raise error

            result = guard.pre_tool_use(self.payload, checker=failed)
            self.assertEqual({}, result)
            self.assertNotIn("DO_NOT_LOG", json.dumps(result))
        for invalid in (None, False, "", [None], [""]):
            result = guard.pre_tool_use(
                self.payload, checker=lambda root, session: invalid,
            )
            self.assertEqual({}, result)

    def test_retired_command_never_accesses_any_scope(self):
        for session in ("../another-session", "", None):
            self.assertEqual({}, self.invoke("pre-tool-use", {
                **self.payload, "sessionId": session,
            }))
        self.write_report("{invalid")
        self.assertEqual({}, self.invoke("pre-tool-use", {
            **self.payload, "session_id": str(uuid4()),
        }))
        self.assertEqual({}, self.invoke("pre-tool-use", {
            **self.payload, "tool_name": "view",
        }))

    def test_plugin_registers_only_supported_narrow_copilot_commands(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual("hooks.json", manifest["hooks"])
        hooks = json.loads((ROOT / manifest["hooks"]).read_text(encoding="utf-8"))
        self.assertEqual(1, hooks["version"])
        self.assertEqual({"sessionStart", "postToolUse", "postToolUseFailure"}, set(hooks["hooks"]))
        for event, command in (
            ("sessionStart", "session-start"),
            ("postToolUse", "post-tool-use"),
            ("postToolUseFailure", "post-tool-use-failure"),
        ):
            entries = hooks["hooks"][event]
            self.assertEqual(1, len(entries))
            entry = entries[0]
            self.assertEqual("command", entry["type"])
            self.assertTrue(entry["bash"].startswith("python3 -B "))
            self.assertTrue(entry["powershell"].startswith("python -B "))
            self.assertIn('"${PLUGIN_ROOT}/gates/session_guard.py" ' + command, entry["bash"])
            self.assertIn('"${PLUGIN_ROOT}\\gates\\session_guard.py" ' + command, entry["powershell"])
            self.assertLessEqual(entry["timeoutSec"], 30)
            self.assertFalse({"env", "cwd", "prompt", "exec"} & set(entry))
        self.assertNotIn("preToolUse", hooks["hooks"])
        matcher = hooks["hooks"]["postToolUse"][0]["matcher"]
        for tool in ("view", "rg", "grep", "glob", "web_fetch", "web_search",
                     "semantic_code_search", "read_file", "functions.view", "powershell", "bash"):
            self.assertIsNotNone(re.fullmatch(matcher, tool), tool)
        for tool in ("edit", "ask_user", "task_complete", "preview"):
            self.assertIsNone(re.fullmatch(matcher, tool), tool)
        claude = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertNotIn("hooks", claude)


if __name__ == "__main__":
    unittest.main()
