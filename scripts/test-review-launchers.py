#!/usr/bin/env python3

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
SPEC = importlib.util.spec_from_file_location("architrave_cli", ROOT / "harness" / "architrave_cli.py")
assert SPEC and SPEC.loader
CLI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLI)
import session_audit


class ReviewLauncherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self.temp.name) / "run"
        self.run_dir.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_semantic_review_is_native_advisory_only(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(0, CLI.semantic_review(self.run_dir, "both", False))
        self.assertNotRegex(buffer.getvalue(), r"--model|--effort|--reasoning-effort")
        self.assertEqual("advisory", json.loads(buffer.getvalue())["status"])
        self.assertEqual(2, CLI.semantic_review(self.run_dir, "both", True))

    def test_semantic_review_fails_closed(self) -> None:
        self.assertEqual(2, CLI.semantic_review(self.run_dir, "copilot", True))

    def test_tournament_review_is_native_advisory_only(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(0, CLI.tournament_review(self.run_dir, False))
        self.assertNotRegex(buffer.getvalue(), r"--model|--effort|--reasoning-effort")
        self.assertEqual("advisory", json.loads(buffer.getvalue())["status"])
        self.assertEqual(2, CLI.tournament_review(self.run_dir, True))

    def test_tournament_result_requires_do_nothing_and_smallest_viable(self) -> None:
        fixture = json.loads((ROOT / "scripts" / "fixtures" / "tournament-result.json").read_text(encoding="utf-8"))
        self.assertEqual([], CLI.validate_tournament_result(fixture))
        missing = {**fixture, "options": [item for item in fixture["options"] if item["kind"] != "DO_NOTHING"],
                   "winnerBeatsDoNothing": ""}
        errors = CLI.validate_tournament_result(missing)
        self.assertIn("options must include kind DO_NOTHING", errors)
        self.assertIn("winnerBeatsDoNothing must explain why the winner beats doing nothing", errors)

    def test_tournament_result_binds_task_source_without_side_effects(self) -> None:
        fixture = json.loads((ROOT / "scripts" / "fixtures" / "tournament-result.json").read_text(encoding="utf-8"))
        bound = {**fixture, "task": "T1", "source": "abc"}
        result, ledger = self.run_dir / "result.json", self.run_dir / "tournaments.jsonl"
        result.write_text(json.dumps(bound), encoding="utf-8")
        quiet = contextlib.redirect_stdout(io.StringIO())
        with quiet:
            self.assertEqual(1, CLI.tournament_review(self.run_dir, False, result, {"task": "T2"}))
            self.assertEqual(1, CLI.tournament_review(self.run_dir, False, result, {"task": "T1", "source": "old"}))
            self.assertEqual(2, CLI.tournament_review(self.run_dir, False, result, None, ledger))
            self.assertFalse(ledger.exists())
            self.assertEqual(0, CLI.tournament_review(self.run_dir, False, result, {"task": "T1", "source": "abc"}))
            self.assertEqual(2, CLI.tournament_review(self.run_dir, False, result, {"task": "T1"}, ledger))
        self.assertFalse(ledger.exists())

    def test_malformed_tournament_results_and_ledger_fail_explicitly(self) -> None:
        fixture = json.loads((ROOT / "scripts" / "fixtures" / "tournament-result.json").read_text(encoding="utf-8"))
        for result in ([], {**fixture, "options": 1}, {**fixture, "options": [{"kind": []}]},
                       {**fixture, "winner": "NOT_AN_OPTION"}, {**fixture, "winnerBeatsDoNothing": True}):
            self.assertTrue(CLI.validate_tournament_result(result))
        result, ledger = self.run_dir / "result.json", self.run_dir / "tournaments.jsonl"
        result.write_text(json.dumps({**fixture, "task": "T1"}), encoding="utf-8")
        for content in ("not json", "null", "[]"):
            ledger.write_text(content, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(2, CLI.tournament_review(self.run_dir, False, result, {"task": "T1"}, ledger))
            self.assertEqual(content, ledger.read_text(encoding="utf-8"))

    def test_tournament_validation_cannot_create_an_authority_ledger(self) -> None:
        fixture = json.loads((ROOT / "scripts" / "fixtures" / "tournament-result.json").read_text(encoding="utf-8"))
        result, ledger = self.run_dir / "result.json", self.run_dir / "tournaments.jsonl"
        result.write_text(json.dumps({**fixture, "task": "T1"}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(2, CLI.tournament_review(self.run_dir, False, result, {"task": "T1"}, ledger))
        self.assertFalse(ledger.exists())
        self.assertTrue(CLI.validate_tournament_result({**fixture, "options": fixture["options"] * 2}))
        self.assertTrue(CLI.validate_tournament_result({**fixture, "options": [
            {"kind": "DO_NOTHING"}, {"kind": "SMALLEST_VIABLE"}]}))

    def test_audit_numbers_do_not_turn_unknown_or_invalid_usage_into_zero(self) -> None:
        for value in (None, True, -1, "12", 1.5):
            self.assertIsNone(session_audit.number(value))
        self.assertEqual(0, session_audit.number(0))
        self.assertEqual(12, session_audit.number(12))
        values = session_audit.usage_values({"inputTokens": 12, "cacheReadTokens": 8, "cacheWriteTokens": 2})
        self.assertEqual(4, values["input"])
        self.assertEqual(8, values["cached"])
        self.assertEqual(2, values["cache_writes"])
        self.assertIsNone(values["output"])
        self.assertIsNone(session_audit.usage_values({"inputTokens": 2, "cacheReadTokens": 3})["input"])
        self.assertIsNone(session_audit.usage_values({
            "inputTokens": 12, "cacheReadTokens": 8, "cacheWriteTokens": 5})["cache_writes"])

    def test_audit_session_paths_reject_traversal_and_sidebar_names(self) -> None:
        for value in ("..", "coordinator", "../events.jsonl", "x" * 36):
            with self.assertRaises(ValueError):
                session_audit.session_path(value)

    def test_audit_excerpts_expose_truncation(self) -> None:
        self.assertFalse(session_audit.excerpt("short")["truncated"])
        result = session_audit.excerpt("x" * 2001)
        self.assertTrue(result["truncated"])
        self.assertEqual(2000, len(result["text"]))

    def test_audit_does_not_accept_an_empty_or_forged_packet(self) -> None:
        with self.assertRaises(ValueError):
            session_audit.validate_packet({})
        with self.assertRaises(ValueError):
            session_audit.validate_packet({"schema": session_audit.PACKET, "packet_sha256": "0" * 64})

    def audit_events(self, events: list[dict]) -> tuple[dict, Path]:
        sid = "00000000-0000-0000-0000-000000000001"
        home = str(Path(self.temp.name) / "copilot")
        previous = os.environ.get("COPILOT_HOME")
        os.environ["COPILOT_HOME"] = home
        def restore() -> None:
            if previous is None:
                os.environ.pop("COPILOT_HOME", None)
            else:
                os.environ["COPILOT_HOME"] = previous
        self.addCleanup(restore)
        path = session_audit.session_path(sid) / "events.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        return session_audit.collect([sid], []), path

    def activity_event(self, eid: str, kind: str, second: int, **data: object) -> dict:
        return {"id": eid, "type": kind, "timestamp": f"2027-01-01T00:00:{second:02d}Z", "data": data}

    def test_audit_activity_unions_permissions_and_separates_child_roles(self) -> None:
        e = self.activity_event
        packet, path = self.audit_events([
            e("p1", "permission.requested", 0, requestId="one"),
            e("p2", "permission.requested", 5, requestId="two"),
            e("t1", "tool.execution_start", 0, toolCallId="review", toolName="task",
              arguments={"agent_type": "code-review"}),
            e("t2", "tool.execution_start", 5, toolCallId="builder", toolName="task", arguments={}),
            e("r1", "subagent.started", 0, toolCallId="review"),
            e("i1", "subagent.started", 5, toolCallId="builder", agentName="general-purpose"),
            e("d1", "permission.completed", 10, requestId="one", result={"kind": "approved"}),
            e("d2", "permission.completed", 15, requestId="two", result={"kind": "cancelled"}),
            e("r2", "subagent.completed", 20, toolCallId="review"),
            e("i2", "subagent.completed", 25, toolCallId="builder"),
            e("pending", "permission.requested", 26, requestId="pending"),
        ])
        activity = packet["sessions"][0]["activity"]
        self.assertEqual(15, activity["permissions"]["union_seconds"])
        self.assertEqual(1, activity["permissions"]["cancelled"])
        self.assertEqual(1, activity["permissions"]["unresolved"])
        self.assertEqual({"approved": 1, "cancelled": 1}, activity["permissions"]["decisions"])
        self.assertEqual(20, activity["children"]["semantic_review"]["union_seconds"])
        self.assertEqual(5, activity["children"]["semantic_review"]["outside_permission_seconds"])
        self.assertEqual(20, activity["children"]["implementation"]["union_seconds"])
        self.assertEqual(10, activity["children"]["implementation"]["outside_permission_seconds"])
        session_audit.validate_analysis(packet, {
            "packet_sha256": packet["packet_sha256"], "reviewer": "test-reviewer",
            "summary": "Recorded interval attribution only; no owner outcome asserted.", "goals": [],
            "findings": [], "strengths": [{"session": packet["sessions"][0]["session"],
                                          "events": ["p1", "d1", "r1", "r2"],
                                          "practice": "Retain observed source interval identities."}]})
        path.write_text(path.read_text(encoding="utf-8") + json.dumps(
            e("later", "permission.completed", 30, requestId="pending", result={"kind": "denied"})) + "\n",
            encoding="utf-8")
        session_audit.validate_packet(packet)
        current = session_audit.collect([packet["sessions"][0]["session"]], [])
        self.assertEqual(19, current["sessions"][0]["activity"]["permissions"]["union_seconds"])
        self.assertEqual(0, current["sessions"][0]["activity"]["permissions"]["unresolved"])

    def test_audit_activity_retains_invalid_and_ambiguous_intervals(self) -> None:
        e = self.activity_event
        packet, _ = self.audit_events([
            e("negative", "permission.requested", 10, requestId="negative"),
            e("negative-end", "permission.completed", 5, requestId="negative", result={"kind": "denied"}),
            {"id": "missing-time", "type": "permission.requested", "data": {"requestId": "missing"}},
            e("missing-end", "permission.completed", 20, requestId="missing", result={"kind": "approved"}),
            e("duplicate1", "permission.requested", 0, requestId="duplicate"),
            e("duplicate2", "permission.requested", 1, requestId="duplicate"),
            e("duplicate-end", "permission.completed", 2, requestId="duplicate", result={"kind": "approved"}),
            e("orphan", "permission.completed", 3, requestId="orphan", result={"kind": "cancelled"}),
            e("no-id", "permission.requested", 4),
            e("cancelled-no-id", "permission.completed", 5, result={"kind": "cancelled"}),
            e("child", "subagent.started", 0, toolCallId="custom", agentName="custom-review-sounding-name"),
            e("child-end", "subagent.completed", 20, toolCallId="custom"),
        ])
        row = packet["sessions"][0]
        permissions, children = row["activity"]["permissions"], row["activity"]["children"]
        self.assertIsNone(permissions["union_seconds"])
        self.assertEqual(0, permissions["observed_union_seconds"])
        self.assertEqual(6, permissions["unknown_intervals"])
        self.assertEqual(2, permissions["cancelled"])
        self.assertEqual("cancelled", next(r["decision"] for r in permissions["records"]
                                         if r.get("completion_event") == "cancelled-no-id"))
        self.assertEqual(1, permissions["unmatched_completions"])
        self.assertEqual(20, children["unclassified"]["union_seconds"])
        self.assertEqual(0, children["semantic_review"]["union_seconds"])
        self.assertIsNone(children["unclassified"]["outside_permission_seconds"])
        self.assertTrue(any("negative" in warning for warning in row["warnings"]))
        session_audit.validate_packet(packet)

    def test_audit_activity_turn_scope_and_old_packets_keep_original_coverage(self) -> None:
        e = self.activity_event
        packet, _ = self.audit_events([
            e("before", "permission.requested", 0, requestId="before"),
            e("turn", "assistant.turn_start", 1),
            e("before-end", "permission.completed", 2, requestId="before", result={"kind": "approved"}),
            e("inside", "permission.requested", 3, requestId="inside"),
            e("inside-end", "permission.completed", 4, requestId="inside", result={"kind": "approved"}),
            e("next", "assistant.turn_start", 5),
        ])
        sid = packet["sessions"][0]["session"]
        turn = session_audit.collect([sid], [], "turn")
        permissions = turn["sessions"][0]["activity"]["permissions"]
        self.assertEqual(1, permissions["observed_union_seconds"])
        self.assertIsNone(permissions["union_seconds"])
        self.assertEqual(1, permissions["unmatched_completions"])
        session_audit.validate_packet(turn)
        for schema in (session_audit.PACKET, session_audit.LEGACY_PACKET):
            old = {**packet, "schema": schema, "sessions": [
                session_audit.collect_session(sid, include_activity=False,
                                              include_compaction=schema == session_audit.PACKET)]}
            old["packet_sha256"] = session_audit.digest(
                {k: v for k, v in old.items() if k != "packet_sha256"})
            session_audit.validate_packet(old)


if __name__ == "__main__":
    unittest.main(verbosity=2)
