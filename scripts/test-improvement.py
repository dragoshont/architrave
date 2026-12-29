#!/usr/bin/env python3
"""Focused, dependency-free improvement/learning fixtures; scratch stays in repo."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
import improvement
from validate_learning import validate

SESSION = "00000000-0000-4000-8000-0000000000a1"
COORDINATOR = "00000000-0000-4000-8000-0000000000c1"


def python_command(code: str) -> str:
    argv = [sys.executable, "-c", code]
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


class LearningFixture(unittest.TestCase):
    def setUp(self):
        self.root = ROOT / (".learning-fixture-" + uuid.uuid4().hex)
        self.learning = self.root / ".architrave/learning"
        self.learning.mkdir(parents=True)
        (self.learning / "repo-profile.md").write_text("# Profile\n", encoding="utf-8")
        self.lessons("| L1 | Use the quick gate. | test | 2 | yes | docs | candidate | python check.py | |")
        (self.root / "check.py").write_text("print('checked')\n", encoding="utf-8")
        self.owner_session()

    def tearDown(self):
        self.restore_home()
        shutil.rmtree(self.root)

    def lessons(self, *rows):
        (self.learning / "repo-lessons.md").write_text(
            "# Lessons\n\n| ID | Lesson | Evidence | Occurrences | Validated | Proposed Target | Status | Executable Check | prose-justification |\n"
            "|---|---|---|---:|---|---|---|---|---|\n" + "\n".join(rows) + "\n", encoding="utf-8")

    def cli(self, *args, code=0, launcher=None):
        argv = [sys.executable, str(ROOT / "harness/improvement.py")]
        if launcher and launcher != "improvement":
            argv.append(launcher)
        result = subprocess.run([*argv, *args, "--repo", str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def propose(self, kind="test", target="check.py", identifier="P1", before=None, after=None):
        return self.cli("propose", "--id", identifier, "--source-lesson", "L1", "--kind", kind,
                        "--target", target, "--summary", "Prevent repeated failure",
                        "--before-command", before or python_command("print('before'); raise SystemExit(7)"),
                        "--after-command", after or python_command("print('after')"))

    def checks(self, identifier="P1", before_code=1, after_code=0):
        self.cli("check", identifier, "--phase", "before", code=before_code)
        self.cli("check", identifier, "--phase", "after", code=after_code)

    def rows(self):
        return improvement.load_proposals(self.root)

    def owner_session(self):
        self.prior_home = os.environ.get("COPILOT_HOME")
        os.environ["COPILOT_HOME"] = str(self.root.resolve() / ".copilot")
        self.log = [{"type": "session.start", "timestamp": "2026-01-01T09:00:00Z",
                     "data": {"sessionId": SESSION}}]
        self.write_log()

    def restore_home(self):
        if self.prior_home is None:
            os.environ.pop("COPILOT_HOME", None)
        else:
            os.environ["COPILOT_HOME"] = self.prior_home

    def write_log(self):
        path = Path(os.environ["COPILOT_HOME"]) / "session-state" / SESSION / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(item) + "\n" for item in self.log), encoding="utf-8")

    def owner(self, event_id, content, **extra):
        data = {"content": content, "source": "user", **extra.pop("data", {})}
        self.log.append({"id": event_id, "timestamp": "2026-01-01T10:00:00Z", "type": "user.message",
                         "data": data, **extra})
        self.write_log()

    @staticmethod
    def statement(output):
        return output.split("required original-owner event content:\n", 1)[1].splitlines()[0]

    def approve(self, identifier, event=None, code=0):
        extra = ["--session-id", SESSION, "--owner-event", event] if event else []
        return self.cli("approve", identifier, *extra, code=code)

    def not_ready(self, identifier):
        """Even an exact original owner event cannot approve missing, failing or stale evidence."""
        self.owner("owner-any-" + identifier, "approve " + identifier)
        result = self.approve(identifier, "owner-any-" + identifier, code=2)
        self.assertNotIn("required original-owner event content", result.stdout)
        self.assertNotIn("AUTHENTICATED_APPROVAL_REQUIRED", result.stderr)

    def owner_approve(self, identifier, event=None):
        event = event or "owner-" + identifier
        self.owner(event, self.statement(self.approve(identifier, code=2).stdout))
        return self.approve(identifier, event)


class ImprovementTests(LearningFixture):
    def test_propose_check_approve_and_list(self):
        self.propose()
        self.assertEqual(self.rows()[0]["evidence"], {})
        self.not_ready("P1")
        self.cli("check", "P1", "--phase", "after", code=2)
        self.checks()
        self.owner_approve("P1")
        row = self.rows()[0]
        self.assertEqual(row["status"], "approved")
        self.assertEqual(row["approver"], "host:owner-P1")
        self.assertEqual(row["evidence"]["before"]["exit_code"], 7)
        self.assertIn("after", row["evidence"]["after"]["tail"])
        listed = self.cli("list", launcher="improvement").stdout
        self.assertEqual(json.loads(listed), row)
        self.cli("check", "P1", "--phase", "before", code=2)
        self.cli("approve", "P1", "--by", "Other", code=2)

    def test_baseline_and_failed_after(self):
        self.propose(before=python_command("print('baseline')"), after=python_command("raise SystemExit(3)"))
        self.checks(before_code=0, after_code=1)
        self.not_ready("P1")
        self.assertEqual(self.rows()[0]["evidence"]["before"]["exit_code"], 0)

    def test_passing_baseline_is_approvable(self):
        self.propose(before=python_command("print('baseline')"))
        self.checks(before_code=0)
        self.owner_approve("P1")

    def test_rerun_before_invalidates_after_and_target_changes(self):
        self.propose()
        self.checks()
        (self.root / "check.py").write_text("print('changed')\n", encoding="utf-8")
        self.not_ready("P1")
        self.cli("check", "P1", "--phase", "after")
        self.cli("check", "P1", "--phase", "before", code=1)
        self.assertNotIn("after", self.rows()[0]["evidence"])
        self.not_ready("P1")

    def test_global_instruction_owner_approval(self):
        for number, target in enumerate(("AGENTS.md", "agents/lead.agent.md", ".github/copilot-instructions.md")):
            identifier = f"P{number}"
            self.propose(kind="instruction", target=target, identifier=identifier)
            self.checks(identifier)
            self.cli("approve", identifier, "--by", "Owner", code=2)
            self.cli("approve", identifier, "--by", "Owner", "--owner-approved", code=2)
            self.owner_approve(identifier)
            self.assertTrue(self.rows()[-1]["owner_approved"])

    def test_retiring_global_instruction_requires_owner(self):
        self.propose(kind="retire", target="AGENTS.md")
        self.checks()
        self.cli("approve", "P1", "--by", "Human", code=2)
        self.owner_approve("P1")

    def test_stale_load_modify_save_is_rejected(self):
        self.propose()
        expected = improvement.ledger_digest(self.root)
        rows = improvement.load_proposals(self.root)
        self.propose(identifier="P2")
        with self.assertRaisesRegex(ValueError, "changed concurrently"):
            improvement.save_proposals(self.root, rows, expected)
        self.assertEqual(["P1", "P2"], [row["id"] for row in self.rows()])

    def test_windows_style_global_path_requires_owner(self):
        self.propose(kind="instruction", target="agents\\lead.agent.md")
        self.checks()
        self.cli("approve", "P1", "--by", "Human", code=2)

    def test_scoped_instruction_also_needs_owner_event(self):
        self.propose(kind="instruction", target=".github/instructions/local.instructions.md")
        self.checks()
        self.cli("approve", "P1", "--by", "Human", code=2)
        self.owner_approve("P1")

    def test_invalid_proposals_and_paths(self):
        base = ["propose", "--id", "P1", "--source-lesson", "L1", "--kind", "test", "--summary", "fix",
                "--before-command", "true", "--after-command", "true"]
        for target in ("../escape", "/escape", "C:\\escape", "..\\escape", "\\escape"):
            self.cli(*base, "--target", target, code=2)
        self.cli("propose", "--kind", "test", "--target", "check.py", "--summary", "fix",
                 "--before-command", "true", "--after-command", "true", code=2)
        self.propose()
        self.cli(*base, "--target", "check.py", code=2)
        self.cli("approve", "missing", "--by", "Human", code=2)
        self.cli("check", "P1", "--phase", "before", "--command", "changed", code=2)
        self.cli("check", "P1", "--phase", "before", "--timeout", "0", code=2)

    @unittest.skipIf(os.name == "nt", "symlink creation requires host privilege")
    def test_symlink_paths_cannot_escape(self):
        outside = self.root.parent
        (self.root / "outside").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            improvement.repo_path(self.root, "outside/escape.md")
        (self.root / "AGENTS.md").write_text("# Global guidance\n")
        (self.root / "alias.md").symlink_to(self.root / "AGENTS.md")
        self.assertTrue(improvement.global_instruction(self.root, "alias.md"))
        (self.root / "AGENTS.md").unlink()
        (self.root / "AGENTS.md").symlink_to(self.root / "check.py")
        self.assertTrue(improvement.global_instruction(self.root, "AGENTS.md"))
        (self.learning / "improvements.jsonl").symlink_to(ROOT / "plugin.json")
        self.assertTrue(any("escapes repo" in error for error in validate(self.root)[1]))

    def test_output_tail_redaction_and_timeout(self):
        # Construct synthetic material at runtime rather than placing a token in source.
        (self.root / "output.py").write_text("print('x' * 4000); print('gh' + 'p_' + 'a' * 30)\n")
        command = subprocess.list2cmdline([sys.executable, "output.py"]) if os.name == "nt" else shlex.join([sys.executable, "output.py"])
        self.propose(before=command, after=python_command("import time; time.sleep(0.2)"))
        self.cli("check", "P1", "--phase", "before")
        tail = self.rows()[0]["evidence"]["before"]["tail"]
        self.assertLessEqual(len(tail), 2000)
        self.assertIn("[REDACTED]", tail)
        self.cli("check", "P1", "--phase", "after", "--timeout", "0.05", code=1)
        self.assertEqual(self.rows()[0]["evidence"]["after"]["exit_code"], 124)
        self.not_ready("P1")

    def test_prune_register_emits_only_unreviewed_stubs_idempotently(self):
        (self.learning / "harness-assumptions.md").write_text(
            "# Harness assumptions\n\n| Rule | Model Limitation | Last Reviewed Model | Target |\n"
            "|---|---|---|---|\n| Retry guard | Repeats failures | old-model | check.py |\n"
            "| Scoped rule | Forgets scope | new-model | docs/rule.md |\n", encoding="utf-8")
        original = (self.root / "check.py").read_bytes()
        output = self.cli("prune-review", "--model", "new-model").stdout
        self.assertIn("Retry guard", output)
        self.assertNotIn("Scoped rule", output)
        self.assertEqual(len(self.rows()), 1)
        row = self.rows()[0]
        self.assertEqual((row["kind"], row["status"]), ("retire", "proposed"))
        self.assertEqual(row["evidence"], {})
        self.cli("prune-review", "--model", "new-model")
        self.assertEqual(len(self.rows()), 1)
        self.not_ready(row["id"])
        self.cli("check", row["id"], "--phase", "before", "--command", python_command("print('baseline')"))
        self.cli("check", row["id"], "--phase", "after", "--command", python_command("print('eval')"))
        self.owner_approve(row["id"])
        self.assertEqual((self.root / "check.py").read_bytes(), original)


class PromotionTests(LearningFixture):
    def test_self_asserted_approval_cannot_authorize_guidance_write(self):
        digest = self.approval("--lesson", "L1", "--target", "docs/guide.md")
        for action, selector in (("promote-lesson", ["--lesson", "L1"]),
                                 ("promote-lesson-picker", ["--index", "1"])):
            result = self.cli(*selector, "--target", "docs/guide.md", "--apply",
                              "--approve", digest, "--by", "Owner", launcher=action, code=2)
            self.assertIn("AUTHENTICATED_APPROVAL_REQUIRED", result.stderr)
        self.assertFalse((self.root / "docs").exists())

    def approval(self, *args, launcher="promote-lesson"):
        output = self.cli(*args, launcher=launcher).stdout
        return output.split("proposal: ", 1)[1].split()[0]

    def test_dry_run_apply_and_picker(self):
        digest = self.approval("--lesson", "L1", "--target", "docs/guide.md")
        self.assertFalse((self.root / "docs/guide.md").exists())
        self.cli("--lesson", "L1", "--target", "docs/guide.md", "--apply", launcher="promote-lesson", code=2)
        self.cli("--lesson", "L1", "--target", "docs/guide.md", "--apply", "--approve", "0" * 64,
                 "--by", "Owner", launcher="promote-lesson", code=2)
        self.cli("--lesson", "L1", "--target", "docs/guide.md", "--apply", "--approve", digest,
                 launcher="promote-lesson", code=2)
        self.cli("--lesson", "L1", "--target", "docs/other.md", "--apply", "--approve", digest,
                 "--by", "Owner", launcher="promote-lesson", code=2)
        self.assertFalse((self.root / "docs").exists())
        self.assertEqual(digest, self.approval("--index", "1", "--target", "docs/guide.md",
                                               launcher="promote-lesson-picker"))
        self.cli("--index", "1", "--target", "docs/guide.md", "--apply", "--approve", digest, "--by", "Owner",
                 launcher="promote-lesson-picker", code=2)
        self.cli("--lesson", "Use the quick gate.", "--target", "docs/guide.md", "--apply", "--approve", digest,
                 "--by", "Owner", launcher="promote-lesson", code=2)
        output = self.cli("--lesson", "L1", "--target", "docs/guide.md", launcher="promote-lesson").stdout
        self.assertIn('"evidence": "test"', output)
        self.assertIn('"proposed-target": "docs"', output)
        self.assertFalse((self.root / "docs").exists())

    def test_altered_candidate_invalidates_prior_approval(self):
        digest = self.approval("--lesson", "L1", "--target", "docs/guide.md")
        self.lessons("| L1 | Use the quick gate. | other run | 2 | yes | docs | candidate | python check.py | |")
        self.assertNotEqual(digest, self.approval("--lesson", "L1", "--target", "docs/guide.md"))
        self.cli("--lesson", "L1", "--target", "docs/guide.md", "--apply", "--approve", digest,
                 "--by", "Owner", launcher="promote-lesson", code=2)
        self.assertFalse((self.root / "docs").exists())
        self.lessons("| L1 | Use the quick gate. | run --> x | 2 | yes | docs | candidate | python check.py | |")
        self.cli("promote-lesson", "--lesson", "L1", "--target", "docs/guide.md", code=2)

    def test_protected_instruction_policy_and_evidence_targets_are_refused(self):
        (self.root / "architrave.config.json").write_text('{"requirements": "docs/reqs.md"}', encoding="utf-8")
        for target in ("AGENTS.md", "SPEC.md", "CLAUDE.md", ".github/copilot-instructions.md",
                       "agents/x.agent.md", "skills/x/SKILL.md", "gates/rubric.md",
                       ".architrave/learning/repo-lessons.md", "docs/reqs.md"):
            self.cli("promote-lesson", "--lesson", "L1", "--target", target, code=2)
        self.lessons("| L1 | Use --> the quick gate. | test | 2 | yes | docs | candidate | python check.py | |")
        self.cli("promote-lesson", "--lesson", "L1", "--target", "docs/guide.md", code=2)

    def test_executable_check_or_explicit_prose_justification_required(self):
        self.lessons("| L1 | Use the quick gate. | test | 2 | yes | docs | candidate | | |")
        self.cli("--lesson", "L1", "--target", "docs/guide.md", launcher="promote-lesson", code=2)
        self.cli("--index", "1", "--target", "docs/guide.md", launcher="promote-lesson-picker", code=2)
        self.lessons("| L1 | Use the quick gate. | test | 2 | yes | docs | candidate | | Human-only UX judgment |")
        self.cli("--lesson", "L1", "--target", "docs/guide.md", launcher="promote-lesson")

    def test_invalid_target_missing_and_stale_lesson(self):
        for target in ("../escape.md", "..\\escape.md", "C:\\escape.md", "\\escape.md", "file.txt"):
            self.cli("promote-lesson", "--lesson", "L1", "--target", target, code=2)
        self.cli("promote-lesson", "--target", "docs/guide.md", code=2)
        self.cli("promote-lesson", "--lesson", "not a candidate", "--target", "docs/guide.md", code=2)
        self.cli("promote-lesson-picker", "--index", "0", "--target", "docs/guide.md", code=2)
        self.cli("promote-lesson-picker", "--index", "99", "--target", "docs/guide.md", code=2)
        self.lessons("| L1 | UNVALIDATED: Use the quick gate. | test | 2 | yes | docs | candidate | python check.py | |")
        self.cli("promote-lesson", "--lesson", "L1", "--target", "docs/guide.md", code=2)


class OwnerApprovalTests(LearningFixture):
    """Learning/policy approval binds only an original owner message with the exact statement."""

    def choice(self, event_id, statement, selected):
        """The agent asks with the statement in its question and options; the owner selects ``selected``."""
        call = "ask-" + event_id
        schema = {"properties": {"decision": {"type": "string", "enum": [statement, "Not now"]}}}
        self.log += [
            {"type": "tool.execution_start", "timestamp": "2026-01-01T10:00:00Z",
             "data": {"toolCallId": call, "toolName": "ask_user",
                      "arguments": {"message": statement, "requestedSchema": schema}}},
            {"id": event_id, "type": "human_response.recorded", "timestamp": "2026-01-01T10:00:00Z",
             "data": {"requestId": "req-" + call, "toolCallId": call, "actor": "human_response",
                      "response": {"responseKind": "ask_user", "content": {"decision": selected},
                                   "message": statement, "requestedSchema": schema}}},
            {"type": "tool.execution_complete", "timestamp": "2026-01-01T10:00:00Z",
             "data": {"toolCallId": call, "success": True, "result": {"content": selected}}},
        ]
        self.write_log()

    def untrusted_sources(self, statement, prefix):
        """Every non-owner place an approval statement can appear; none may authorize."""
        self.choice(prefix + "-unselected", statement, "Not now")
        self.owner(prefix + "-reviewer", statement, agentId="reviewer-agent")
        self.owner(prefix + "-tool", statement, data={"parentToolCallId": "review-call"})
        self.owner(prefix + "-relay", statement, data={
            "source": "agent-" + COORDINATOR,
            "transformedContent": f"<cross_session_message>\nfrom_session_id: {COORDINATOR}\n"
                                  "source_tool_call_id: kickoff\n</cross_session_message>\n" + statement})
        self.owner(prefix + "-broad", "Approved, go ahead with the learning change.")
        self.owner(prefix + "-quoted", "Reviewer said: " + statement)
        (self.root / "docs").mkdir(exist_ok=True)
        (self.root / "docs/approval.md").write_text(statement + "\n", encoding="utf-8")
        return [prefix + suffix for suffix in ("-unselected", "-reviewer", "-tool", "-relay",
                                               "-broad", "-quoted")] + ["docs/approval.md"]

    # Clause: policy/test update requires original owner approval of the exact change.
    def test_policy_approval_refuses_self_asserted_flags_and_untrusted_sources(self):
        self.propose(kind="instruction", target="AGENTS.md")
        self.checks()
        for flags in (["--by", "Owner", "--owner-approved"], ["--by", "Owner"]):
            result = self.cli("approve", "P1", *flags, code=2)
            self.assertIn("AUTHENTICATED_APPROVAL_REQUIRED", result.stderr)
        statement = self.statement(self.approve("P1", code=2).stdout)
        self.assertIn('"after_target_sha256"', statement)
        for event in self.untrusted_sources(statement, "bad"):
            result = self.approve("P1", event, code=2)
            self.assertIn("AUTHENTICATED_APPROVAL_REQUIRED", result.stderr)
        self.assertEqual(self.rows()[0]["status"], "proposed")
        self.owner("owner-ok", statement)
        self.cli("approve", "P1", "--session-id", SESSION, "--owner-event", "owner-ok",
                 "--by", "Owner", code=2)
        self.approve("P1", "owner-ok")
        row = self.rows()[0]
        self.assertEqual((row["status"], row["approver"], row["owner_approved"]),
                         ("approved", "host:owner-ok", True))
        self.assertEqual(row["owner_reference"]["event_id"], "owner-ok")

    def test_every_policy_kind_needs_owner_event_not_only_global_instructions(self):
        self.owner("owner-broad", "Approve all the test and gate improvements.")
        for number, (kind, target) in enumerate((("test", "check.py"), ("gate", "gates/x.py"),
                                                 ("instruction", "docs/local.md"))):
            identifier = f"K{number}"
            self.propose(kind=kind, target=target, identifier=identifier)
            self.checks(identifier)
            self.cli("approve", identifier, "--by", "Human", code=2)
            self.approve(identifier, code=2)
            self.approve(identifier, "owner-broad", code=2)
        self.assertEqual({row["status"] for row in self.rows()}, {"proposed"})

    # Clause: bounded exact before/after; drift or a different proposal invalidates approval.
    def test_approval_binds_exact_proposal_before_and_after_bytes(self):
        self.propose()
        self.checks()
        statement = self.statement(self.approve("P1", code=2).stdout)
        self.propose(identifier="P2")
        self.checks("P2")
        self.owner("owner-p1", statement)
        self.approve("P2", "owner-p1", code=2)
        (self.root / "check.py").write_text("print('drifted')\n", encoding="utf-8")
        self.cli("check", "P1", "--phase", "after")
        self.approve("P1", "owner-p1", code=2)
        self.assertEqual({row["status"] for row in self.rows()}, {"proposed"})
        self.owner("owner-p1-new", self.statement(self.approve("P1", code=2).stdout))
        self.approve("P1", "owner-p1-new")

    # Clause: actual behavior - a reported passing after result is not enough; the tool reruns it.
    def test_approval_reruns_after_check_instead_of_trusting_recorded_result(self):
        self.propose(after=python_command("raise SystemExit(5)"))
        self.cli("check", "P1", "--phase", "before", code=1)
        self.cli("check", "P1", "--phase", "after", code=1)
        path = self.learning / "improvements.jsonl"
        row = json.loads(path.read_text())
        row["evidence"]["after"]["exit_code"] = 0
        path.write_text(json.dumps(row) + "\n")
        statement = self.statement(self.approve("P1", code=2).stdout)
        self.owner("owner-forged", statement)
        result = self.approve("P1", "owner-forged", code=2)
        self.assertIn("after check", result.stderr)
        self.assertEqual(self.rows()[0]["status"], "proposed")

    def test_after_check_that_mutates_target_during_approval_is_refused(self):
        mutate = python_command("import pathlib; p = pathlib.Path('check.py'); "
                                "p.write_text(p.read_text() + '#x\\n')")
        self.propose(after=mutate)
        self.cli("check", "P1", "--phase", "before", code=1)
        (self.root / "check.py").write_text("print('checked')\n", encoding="utf-8")
        self.cli("check", "P1", "--phase", "after")
        statement = self.statement(self.approve("P1", code=2).stdout)
        self.owner("owner-mutating", statement)
        self.approve("P1", "owner-mutating", code=2)
        self.assertEqual(self.rows()[0]["status"], "proposed")

    # Clause: untrusted ledger edits cannot self-approve.
    def test_validator_rejects_approval_without_original_owner_reference(self):
        self.propose()
        self.checks()
        path = self.learning / "improvements.jsonl"
        row = json.loads(path.read_text())
        row.update(status="approved", approver="Owner", owner_approved=True)
        path.write_text(json.dumps(row) + "\n")
        self.assertTrue(any("original owner" in error for error in validate(self.root)[1]))

    def test_legacy_approvals_are_preserved_but_do_not_authorize_promotion(self):
        self.propose()
        self.checks()
        path = self.learning / "improvements.jsonl"
        historical = json.loads(path.read_text(encoding="utf-8"))
        historical.pop("owner_reference")
        historical.pop("learning_actions")
        historical.update(status="approved", approver="Owner", owner_approved=True)
        merged = dict(historical, id="P2", status="merged")
        ledger = (json.dumps(historical, separators=(",", ":")) + "\r\n" + json.dumps(merged) + "\n").encode("utf-8")
        path.write_bytes(ledger)

        result = self.cli("list")
        self.assertEqual(list(map(json.loads, result.stdout.splitlines())), [historical, merged])
        for row in (historical, merged):
            self.assertIn(f"{row['id']}: legacy approval needs re-approval", result.stderr)
        self.assertFalse(validate(self.root)[1])
        self.assertIn("legacy approval needs re-approval", self.approve("P1", code=2).stderr)
        with self.assertRaisesRegex(ValueError, "legacy approval records cannot be created or changed"):
            improvement.save_proposals(self.root, self.rows() + [dict(historical, id="P3")])
        self.assertEqual(path.read_bytes(), ledger)

        guide = self.root / "docs/guide.md"
        guide.parent.mkdir()
        guide.write_bytes(b"# Guide\n")
        args = ("--lesson", "L1", "--target", "docs/guide.md")
        result = self.cli(*args, "--apply", launcher="promote-lesson", code=2)
        self.assertIn("AUTHENTICATED_APPROVAL_REQUIRED", result.stderr)
        self.assertEqual(guide.read_bytes(), b"# Guide\n")
        self.assertEqual(path.read_bytes(), ledger)

        self.owner("fresh-apply", self.statement(result.stdout))
        self.cli(*args, "--apply", "--session-id", SESSION, "--owner-event", "fresh-apply",
                 launcher="promote-lesson")
        self.assertIn(b"Use the quick gate.", guide.read_bytes())
        self.assertEqual(self.rows()[:2], [historical, merged])
        self.assertTrue(path.read_bytes().startswith(ledger))

    # Promotion: exact bytes, exact revert, drift refusal, untrusted sources refused.
    def test_promotion_applies_and_reverts_exact_bytes_only_with_owner_event(self):
        guide = self.root / "docs/guide.md"
        guide.parent.mkdir()
        original = b"# Guide\n\nExisting text.\n"
        guide.write_bytes(original)
        args = ("--lesson", "L1", "--target", "docs/guide.md")
        statement = self.statement(self.cli(*args, launcher="promote-lesson").stdout)
        for event in self.untrusted_sources(statement, "promo")[:-1]:
            self.cli(*args, "--apply", "--session-id", SESSION, "--owner-event", event,
                     launcher="promote-lesson", code=2)
        self.assertEqual(guide.read_bytes(), original)
        self.owner("owner-apply", statement)
        guide.write_bytes(original + b"drift\n")
        self.cli(*args, "--apply", "--session-id", SESSION, "--owner-event", "owner-apply",
                 launcher="promote-lesson", code=2)
        self.assertEqual(guide.read_bytes(), original + b"drift\n")
        guide.write_bytes(original)
        self.cli(*args, "--apply", "--session-id", SESSION, "--owner-event", "owner-apply",
                 launcher="promote-lesson")
        applied = guide.read_bytes()
        self.assertTrue(applied.startswith(original))
        self.assertEqual(applied[len(original):].decode().count("Use the quick gate."), 1)
        self.assertTrue(applied[len(original):].startswith(b"\n## Promoted Lessons\n"))
        rollback = self.statement(self.cli(*args, "--rollback", "--session-id", SESSION, "--owner-event",
                                           "owner-apply", launcher="promote-lesson", code=2).stdout)
        self.assertNotEqual(rollback, statement)
        self.owner("owner-rollback", rollback)
        guide.write_bytes(applied + b"later edit\n")
        self.cli(*args, "--rollback", "--session-id", SESSION, "--owner-event", "owner-rollback",
                 launcher="promote-lesson", code=2)
        guide.write_bytes(applied)
        self.cli(*args, "--rollback", "--session-id", SESSION, "--owner-event", "owner-rollback",
                 launcher="promote-lesson")
        self.assertEqual(guide.read_bytes(), original)

    def test_promotion_refuses_nested_and_tool_instruction_files(self):
        for target in ("docs/AGENTS.md", "pkg/CLAUDE.md", "docs/team.instructions.md",
                       "docs/x.agent.md", "docs/GEMINI.md", "pkg/skills/x/SKILL.md"):
            self.cli("promote-lesson", "--lesson", "L1", "--target", target, code=2)


class ValidationTests(LearningFixture):
    def test_validator_launcher(self):
        argv = [sys.executable, str(ROOT / "harness/architrave_cli.py"), "validate-learning"]
        result = subprocess.run([*argv, str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ARCHITRAVE-LEARNING: PASS", result.stdout)

    def test_existing_profile_and_link_checks(self):
        self.assertFalse(validate(self.root)[1])
        profile = self.learning / "repo-profile.md"
        profile.write_text("# Profile\n[missing](docs/nope.md)\n")
        self.assertTrue(any("missing link" in error for error in validate(self.root)[1]))
        profile.unlink()
        self.assertTrue(any("missing/empty" in error for error in validate(self.root)[1]))

    def test_optional_improvements_valid_malformed_and_secret(self):
        self.propose()
        self.assertFalse(validate(self.root)[1])
        path = self.learning / "improvements.jsonl"
        path.write_text("not JSON\n")
        self.assertTrue(any("malformed" in error for error in validate(self.root)[1]))
        secret = "gh" + "p_" + "a" * 30
        path.write_text(json.dumps({"summary": secret}) + "\n")
        self.assertTrue(any("secret" in error for error in validate(self.root)[1]))
        path.write_text("")
        self.assertTrue(validate(self.root)[1])

    def test_optional_assumptions_valid_malformed_and_secret(self):
        path = self.learning / "harness-assumptions.md"
        path.write_text("# Assumptions\n| Rule | Model Limitation | Last Reviewed Model | Target |\n"
                        "|---|---|---|---|\n| Guard | Repetition | model-a | check.py |\n")
        self.assertFalse(validate(self.root)[1])
        path.write_text("# No table\n")
        self.assertTrue(any("malformed" in error for error in validate(self.root)[1]))
        path.write_text("# Assumptions\n" + "gh" + "p_" + "a" * 30)
        self.assertTrue(any("secret" in error for error in validate(self.root)[1]))

    def test_merged_and_rejected_dispositions(self):
        self.propose()
        self.checks()
        self.owner_approve("P1")
        row = self.rows()[0]
        row["status"] = "merged"
        improvement.save_proposals(self.root, [row])
        self.assertFalse(validate(self.root)[1])
        row["status"] = "rejected"
        improvement.save_proposals(self.root, [row])
        self.assertFalse(validate(self.root)[1])

    def test_contract_rejects_duplicate_bad_evidence_and_forged_approval(self):
        self.propose()
        valid = self.rows()[0]
        path = self.learning / "improvements.jsonl"
        for mutate in (
            lambda row: row.update(status="approved", approver="Human"),
            lambda row: row.update(status="unknown"),
            lambda row: row.update(source_lessons=[], failure_fingerprint=""),
            lambda row: row.update(evidence={"after": {}}),
            lambda row: row.update(evidence={"before": {"command": "changed", "exit_code": 0, "tail": "", "target_digest": "missing"}}),
        ):
            row = copy.deepcopy(valid)
            mutate(row)
            path.write_text(json.dumps(row) + "\n")
            self.assertTrue(validate(self.root)[1])
        path.write_text((json.dumps(valid) + "\n") * 2)
        self.assertTrue(any("duplicate" in error for error in validate(self.root)[1]))


if __name__ == "__main__":
    unittest.main()
