"""Exercise the software overlay in a disposable, local-only Git checkout."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
from lifecycle import StateError, StateStore
import software_coordination as software
from software_coordination import binding, preflight, receipt, subject


class Software(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=test@localhost",
             "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgSign=false", *args],
            cwd=self.root, text=True, env={k: v for k, v in os.environ.items()
                                          if not k.startswith("GIT_")}).strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.git("init", "-q", "-b", "owned")
        self.git("commit", "-qm", "base", "--allow-empty")
        self.before = subject(self.root)
        self.intent = dict(id="effect-1", actor="dev", task="fix", generation=1,
                           before=self.before, action="commit", args={"paths": ["src"]})

    def commit(self, path):
        file = self.root / path
        file.parent.mkdir(exist_ok=True)
        file.write_text("assert 2 + 2 == 4\n")
        self.git("add", "--", path)
        self.expected_tree = self.git("write-tree")
        self.git("commit", "-qm", "fixture")
        return subject(self.root)

    def test_reconcile_exact_commit_and_reject_sibling_prefix(self):
        after = self.commit("src/check.py")
        self.intent["args"]["tree"] = self.expected_tree
        self.assertEqual(receipt(self.root, self.intent, None)["status"], "unknown")
        observed = dict(intent=self.intent, after=after, reference="host:commit-1")
        self.assertEqual(receipt(self.root, self.intent, observed)["after"], after)
        self.assertEqual(receipt(self.root, self.intent, observed)["status"], "applied")
        next_intent = dict(self.intent, id="effect-2", before=after)
        outside = self.commit("src2/check.py")
        next_intent["args"] = dict(paths=["src"], tree=self.expected_tree)
        self.assertEqual(receipt(self.root, next_intent, dict(
            intent=next_intent, after=outside, reference="host:commit-2"))["status"], "unknown")
        self.assertEqual(receipt(self.root, self.intent, observed)["status"], "unknown")

    def test_check_and_provider_identity(self):
        head = self.commit("src/check.py")
        argv = [sys.executable, "src/check.py"]
        run = subprocess.run(argv, cwd=self.root)
        test = dict(self.intent, before=head, action="test", args=dict(argv=argv))
        event = dict(intent=test, after=head, reference="host:test-1", exit_code=run.returncode)
        result = receipt(self.root, test, event)
        self.assertEqual(json.loads(result["evidence"])["exit_code"], 0)
        self.assertEqual(receipt(self.root, dict(test, generation=2), event)["status"], "unknown")
        ci = dict(test, id="ci-1", action="ci", args=dict(provider="fixture", workflow="build"))
        event = dict(intent=ci, after=head, reference="fixture:run-5", run_id="5",
                     run_attempt=2, conclusion="failure")
        self.assertEqual(receipt(self.root, ci, None)["status"], "unknown")
        self.assertEqual(receipt(self.root, ci, dict(event, conclusion="pending"))["status"], "unknown")
        proof = receipt(self.root, ci, event)
        self.assertEqual(json.loads(proof["evidence"])["conclusion"], "failure")
        self.assertEqual(proof["status"], "applied")  # execution, not qualification

    def test_uncommitted_fix_cannot_qualify_failing_commit(self):
        check = self.root / "check.py"
        check.write_text("raise SystemExit(1)\n")
        self.git("add", "check.py")
        self.git("commit", "-qm", "failing check")
        argv = [sys.executable, "check.py"]
        intent = dict(self.intent, before=subject(self.root), action="test",
                      args=dict(argv=argv, attempt="a", binding=None))
        (self.root / ".architrave").mkdir()
        (self.root / ".architrave" / "board.html").write_text("generated")
        preflight(self.root, intent)
        self.assertEqual(subprocess.run(argv, cwd=self.root).returncode, 1)
        check.write_text("raise SystemExit(0)\n")
        self.assertEqual(subprocess.run(argv, cwd=self.root).returncode, 0)
        with self.assertRaisesRegex(ValueError, "dirty"):
            preflight(self.root, intent)
        self.git("add", "check.py")
        with self.assertRaisesRegex(ValueError, "dirty"):
            preflight(self.root, intent)

    def test_untracked_and_dirty_submodule(self):
        self.git("config", "status.showUntrackedFiles", "no")
        self.git("config", "diff.ignoreSubmodules", "all")
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(self.root), "lib")
        self.git("commit", "-qm", "local submodule")
        intent = dict(self.intent, before=subject(self.root), action="test",
                      args=dict(argv=["check"], attempt="a", binding=None))
        preflight(self.root, intent)
        for directory in (self.root, self.root / "lib"):
            with self.subTest(directory=directory):
                extra = directory / "unexpected.py"
                extra.write_text("pass\n")
                try:
                    with self.assertRaisesRegex(ValueError, "dirty"):
                        preflight(self.root, intent)
                finally:
                    extra.unlink()

    def test_contract_rejects_changed_skill_or_commit(self):
        skill = self.root / "skills/portable-coordination/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_bytes(b"v1\n")
        self.git("add", "skills")
        self.git("commit", "-qm", "frozen")
        with patch.object(software, "CORE_COMMIT", self.git("rev-parse", "HEAD")), \
                patch.object(software, "SKILL_SHA256", hashlib.sha256(skill.read_bytes()).hexdigest()):
            software.contract(self.root)
            skill.write_bytes(b"v1\nchanged\n")
            with self.assertRaisesRegex(ValueError, "skill"):
                software.contract(self.root)
            skill.write_bytes(b"v1\n")
            self.git("commit", "--allow-empty", "-qm", "different core")
            with self.assertRaisesRegex(ValueError, "commit"):
                software.contract(self.root)

    def test_preflight_rejects_ignored_staged_gitlink(self):
        self.git("config", "diff.ignoreSubmodules", "all")
        (self.root / "src").write_text("owned")
        self.git("add", "src")
        self.intent["args"].update(attempt="a", binding=None, tree=self.git("write-tree"))
        preflight(self.root, self.intent)
        self.git("update-index", "--add", "--cacheinfo", "160000", self.git("rev-parse", "HEAD"), "peer")
        with self.assertRaisesRegex(ValueError, "expected exact staged tree"):
            preflight(self.root, self.intent)

    def test_optional_state_and_owner(self):
        self.assertIsNone(binding(self.root, "fix", "a", "dev"))
        store = StateStore(self.root)
        store.initialize("fixture")

        def apply(op, **payload):
            store.apply(dict(project_id="fixture", command_id=op, operation=op,
                             expected_revision=store.read()["revision"], payload=payload))

        apply("record_source", id="s", kind="owner", reference="fixture:owner",
              excerpt="Local only", available=True)
        apply("record_request", goal=dict(id="g", outcome="fix", source_refs=["s"], disposition="active"),
              tasks=[dict(id="fix", goal_id="g", title="fix", source_refs=["s"], depends_on=[],
                          criteria=[], progress="", disposition="active", activation="automatic", paths=["src"])],
              criteria=[], constraints=[])
        apply("claim_task", id="a", task_id="fix", worker="dev", host="fixture:host")
        with self.assertRaises(ValueError):
            binding(self.root, "fix", "a", "dev")
        apply("observe_attempt", attempt_id="a", activity="running", stop_acknowledged=False,
              reference="fixture:start", observed_at="2026-12-31T12:00:00Z")
        self.assertEqual(binding(self.root, "fix", "a", "dev")["paths"], ["src"])
        (self.root / "src").write_text("owned")
        self.git("add", "src")
        args = self.intent["args"]
        args.update(attempt="a", binding=binding(self.root, "fix", "a", "dev"), tree=self.git("write-tree"))
        preflight(self.root, self.intent)
        with self.assertRaises(ValueError):
            preflight(self.root, dict(self.intent, args=dict(args, paths=["src2"])))
        (self.root / "src2").write_text("peer")
        self.git("add", "src2")
        with self.assertRaises(ValueError):
            preflight(self.root, dict(self.intent, args=dict(args, tree=self.git("write-tree"))))
        with self.assertRaises(ValueError):
            binding(self.root, "fix", "a", "peer")
        apply("record_operation", id="one", attempt_id="a", target="git:owned", action="commit",
              grant_ref="fixture:grant", artifact="fixture:tree")
        with self.assertRaises(ValueError):
            binding(self.root, "fix", "a", "dev")
        store.path.write_bytes(b"invalid")
        with self.assertRaises(StateError):
            binding(self.root, "fix", "a", "dev")


if __name__ == "__main__":
    unittest.main()
