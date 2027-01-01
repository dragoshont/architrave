#!/usr/bin/env python3

from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))

from architrave_runtime import FileLock, RunStore, RuntimeFailure, state_summary

_fixture_add_task = RunStore.add_task
RunStore.add_task = lambda self, run_id, task, actor="coordinator": _fixture_add_task(
    self, run_id, {"pushback": "KEEP:test fixture", **task}, actor)
from workspaces import WorkspaceManager
import workspaces
from worker_adapters import execute_work_packet


class WorkspaceManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.email", "architrave@example.invalid")
        self.git("config", "user.name", "Architrave Test")
        (self.repo / ".gitignore").write_text(
            ".architrave/runs/\n.architrave/worktrees/\n.architrave/runtime.key\n.architrave/resources.lock\n",
            encoding="utf-8",
        )
        (self.repo / "architrave.config.json").write_text(
            json.dumps({"workers": {"worktreeRoot": ".architrave/worktrees"}}),
            encoding="utf-8",
        )
        (self.repo / "README.md").write_text("before\n", encoding="utf-8")
        (self.repo / "allowed").mkdir()
        (self.repo / "allowed/value.txt").write_text("before\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        self.store = RunStore(self.repo)
        self.manager = WorkspaceManager(self.repo)

    def tearDown(self) -> None:
        subprocess.run(["git", "worktree", "prune"], cwd=self.repo, capture_output=True)
        self.temp.cleanup()

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def create_run(self) -> str:
        state = self.store.create(
            goal="Exercise isolated workspaces.",
            outcome="Candidate changes remain scoped and coordinator-integrated.",
            criteria=[
                {
                    "id": "WORKSPACE-001",
                    "description": "Workspace isolation is enforced.",
                    "scope": "workspace",
                    "risk": "R3",
                    "verificationType": "deterministic",
                    "status": "UNTESTED",
                    "evidenceRefs": [],
                    "blocking": True,
                }
            ],
            autonomy_scope="approved-program",
            policy_allow=[{"scope": "repository", "operations": ["edit"]}],
        )
        return state["runId"]

    def add_task(self, run_id: str, task_id: str, mutable_paths: list[str],
                 command: list[str] | None = None, *, max_attempts: int = 1) -> None:
        self.store.add_task(
            run_id,
            {
                "id": task_id,
                "title": task_id,
                "objective": f"Complete {task_id}.",
                "workerProfile": "shell",
                "mutablePaths": mutable_paths,
                "tools": [],
                "risk": "R3" if mutable_paths else "R0",
                "acceptanceCriteria": ["WORKSPACE-001"],
                "requiredArtifacts": [],
                "gate": "workspace fixture",
                "maxAttempts": max_attempts,
                **({"workPacket": {"execution": {"command": command, "cwd": None, "environment": []}}}
                   if command else {}),
            },
        )

    def observed_candidate(self, run_id: str, task_id: str, *, staged: bool = False,
                           max_attempts: int = 1) -> dict:
        command = "from pathlib import Path; Path('README.md').write_text('after\\n')"
        if staged:
            command += "; import subprocess; subprocess.run(['git', 'add', 'README.md'], check=True)"
        self.add_task(run_id, task_id, ["README.md"], [sys.executable, "-c", command], max_attempts=max_attempts)
        created = self.manager.create(run_id, task_id)
        worker = f"worker-{task_id}"
        self.store.start_task(run_id, task_id, worker_id=worker)
        result = execute_work_packet(self.store, run_id, task_id, worker)
        self.assertEqual("candidate", result["status"], result)
        return created

    def test_mutating_tasks_receive_unique_detached_worktrees(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "one", ["README.md"])
        self.add_task(run_id, "two", ["allowed/**"])
        one = self.manager.create(run_id, "one")
        two = self.manager.create(run_id, "two")
        self.assertNotEqual(one["workspace"], two["workspace"])
        self.assertEqual(self.git("rev-parse", "HEAD"), one["commit"])
        self.assertTrue((Path(one["workspace"]) / ".git").is_file())
        state = self.store.load(run_id)
        self.assertEqual(2, len({task["workspace"] for task in state["tasks"]}))

    def test_read_only_tasks_receive_isolated_disposable_worktrees(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "one", [])
        self.add_task(run_id, "two", [])
        one = self.manager.create(run_id, "one")
        two = self.manager.create(run_id, "two")
        self.assertEqual("created-disposable", one["status"])
        self.assertEqual("created-disposable", two["status"])
        self.assertNotEqual(one["workspace"], two["workspace"])
        self.assertNotEqual(str(self.repo), one["workspace"])
        self.assertTrue((Path(one["workspace"]) / ".git").is_file())
        state = self.store.load(run_id)
        self.assertEqual(2, len({task["workspace"] for task in state["tasks"]}))

    def test_interrupted_assignment_recovers_exact_created_worktree(self) -> None:
        for failure in (InterruptedError("interrupted"), OSError("lock contention")):
            with self.subTest(failure=type(failure).__name__):
                run_id = self.create_run()
                self.add_task(run_id, "recover", ["README.md"], [
                    sys.executable, "-c", "from pathlib import Path; Path('README.md').write_text('after\\n')",
                ])
                with patch("workspaces.git", wraps=workspaces.git) as commands:
                    with patch.object(self.manager.store, "assign_workspace", side_effect=failure):
                        with self.assertRaises(type(failure)):
                            self.manager.create(run_id, "recover")
                    target = self.manager.worktree_root / run_id / "recover"
                    self.assertTrue(target.is_dir())
                    self.assertFalse(self.store.load(run_id)["tasks"][0]["workspace"])
                    recovered = WorkspaceManager(self.repo).create(run_id, "recover")
                    self.assertEqual(str(target), recovered["workspace"])
                    self.assertEqual(1, sum(call.args[1][:2] == ["worktree", "add"]
                                            for call in commands.call_args_list))
                self.store.start_task(run_id, "recover", worker_id="recovered-worker")
                result = execute_work_packet(self.store, run_id, "recover", "recovered-worker")
                self.assertEqual("candidate", result["status"], result)

    def test_existing_unproven_workspace_is_not_adopted(self) -> None:
        for linked in (False, True):
            with self.subTest(linked=linked):
                run_id = self.create_run()
                self.add_task(run_id, "unrelated", ["README.md"])
                target = self.manager.worktree_root / run_id / "unrelated"
                target.parent.mkdir(parents=True, exist_ok=True)
                if linked:
                    self.git("worktree", "add", "--detach", str(target), "HEAD")
                else:
                    target.mkdir()
                sentinel = target / "unrelated.txt"
                sentinel.write_bytes(b"unrelated\r\n")
                with self.assertRaises(RuntimeFailure) as refused:
                    self.manager.create(run_id, "unrelated")
                self.assertEqual("WORKSPACE_EXISTS", refused.exception.code)
                self.assertEqual(b"unrelated\r\n", sentinel.read_bytes())
                self.assertFalse(self.store.load(run_id)["tasks"][0]["workspace"])

    def test_interrupted_recovery_reuses_attempt_bound_receipt(self) -> None:
        for control in ("unchanged", "dirty", "replaced"):
            with self.subTest(control=control):
                run_id = self.create_run()
                self.add_task(run_id, "retry", ["README.md"], max_attempts=2)
                original = self.manager.create(run_id, "retry")["workspace"]
                self.store.start_task(run_id, "retry", worker_id="first-worker")
                self.store.fail_task(run_id, "retry", "Recover after the failed first attempt")
                with patch.object(self.manager.store, "assign_workspace", side_effect=InterruptedError):
                    with self.assertRaises(InterruptedError):
                        self.manager.create(run_id, "retry")
                receipt_path = self.store.run_dir(run_id) / "workspaces/retry/creation.json"
                before = receipt_path.read_bytes()
                receipt = json.loads(before)
                workspace = Path(receipt["workspace"])
                self.assertEqual(1, receipt["attempts"])
                self.assertNotEqual(original, str(workspace))
                if control == "dirty":
                    (workspace / "README.md").write_bytes(b"owned changes\r\n")
                elif control == "replaced":
                    self.git("worktree", "move", str(workspace), str(workspace.with_name("preserved")))
                    self.git("worktree", "add", "--detach", str(workspace), "HEAD")
                listed = self.git("worktree", "list", "--porcelain")
                if control == "unchanged":
                    recovered = WorkspaceManager(self.repo).create(run_id, "retry")
                    self.assertEqual(str(workspace), recovered["workspace"])
                    self.store.start_task(run_id, "retry", worker_id="second-worker",
                                          retry_hypothesis="Reuse the exact authenticated recovery worktree")
                    self.assertEqual(str(workspace), self.store.load(run_id)["tasks"][0]["workspace"])
                    self.store.fail_task(run_id, "retry", "Finish the fixture's admitted retry")
                else:
                    with self.assertRaises(RuntimeFailure) as refused:
                        WorkspaceManager(self.repo).create(run_id, "retry")
                    self.assertEqual("WORKSPACE_EXISTS", refused.exception.code)
                self.assertEqual(before, receipt_path.read_bytes())
                self.assertEqual(listed, self.git("worktree", "list", "--porcelain"))

    def test_killed_creator_recovers_before_task_admission(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "killed", ["README.md"])
        source = """
import sys
sys.path.insert(0, sys.argv[1])
from workspaces import WorkspaceManager
manager = WorkspaceManager(sys.argv[2])
assign = manager.store.assign_workspace
def assigning(*args, **kwargs):
    print('created', flush=True)
    return assign(*args, **kwargs)
manager.store.assign_workspace = assigning
manager.create(sys.argv[3], 'killed')
"""
        with FileLock(self.store.runs_root / ".requirements.lock"):
            child = subprocess.Popen(
                [sys.executable, "-c", source, str(ROOT / "harness"), str(self.repo), run_id],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            try:
                self.assertEqual("created\n", child.stdout.readline())
            finally:
                if child.poll() is None:
                    child.terminate()
                child.communicate()
            self.assertNotEqual(0, child.returncode)
        recovered = WorkspaceManager(self.repo).create(run_id, "killed")
        self.assertEqual(str(self.manager.worktree_root / run_id / "killed"), recovered["workspace"])
        self.store.start_task(run_id, "killed", worker_id="recovered-worker")
        self.assertEqual("RUNNING", self.store.load(run_id)["tasks"][0]["status"])

    def test_assignment_revalidates_resource_after_waiting_for_run_lock(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "replaced", ["README.md"])
        assign = self.manager.store.assign_workspace

        def replace_before_assignment(*args, **kwargs):
            target = Path(args[2])
            self.git("worktree", "move", str(target), str(target.with_name("original")))
            self.git("worktree", "add", "--detach", str(target), "HEAD")
            return assign(*args, **kwargs)

        with patch.object(self.manager.store, "assign_workspace", side_effect=replace_before_assignment):
            with self.assertRaises(RuntimeFailure) as refused:
                self.manager.create(run_id, "replaced")
        self.assertEqual("WORKSPACE_EXISTS", refused.exception.code)
        self.assertFalse(self.store.load(run_id)["tasks"][0]["workspace"])

    def test_assignment_cannot_cache_transient_symlink_destination(self) -> None:
        probe = self.repo / "symlink-probe"
        try:
            probe.symlink_to(self.repo, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"directory symlinks unavailable: {exc}")
        else:
            probe.unlink()
        run_id = self.create_run()
        self.add_task(run_id, "redirected", ["README.md"])
        unrelated = self.manager.worktree_root / run_id / "unrelated"
        unrelated.parent.mkdir(parents=True, exist_ok=True)
        self.git("worktree", "add", "--detach", str(unrelated), "HEAD")
        before = (unrelated / "README.md").read_bytes()
        assign = self.manager.store.assign_workspace
        transaction = self.manager.store._transaction
        target = self.manager.worktree_root / run_id / "redirected"
        original = target.with_name("original")

        def redirect_before_assignment(*args, **kwargs):
            target.rename(original)
            target.symlink_to(unrelated, target_is_directory=True)
            return assign(*args, **kwargs)

        def restore_before_transaction(*args, **kwargs):
            target.unlink()
            original.rename(target)
            return transaction(*args, **kwargs)

        with patch.object(self.manager.store, "assign_workspace", side_effect=redirect_before_assignment), \
             patch.object(self.manager.store, "_transaction", side_effect=restore_before_transaction):
            created = self.manager.create(run_id, "redirected")
        self.assertEqual(str(target), created["workspace"])
        self.assertEqual(str(target), self.store.load(run_id)["tasks"][0]["workspace"])
        self.assertEqual(before, (unrelated / "README.md").read_bytes())

    def test_interrupted_assignment_refuses_changed_or_unproven_resource(self) -> None:
        for control in ("dirty", "replacement", "tampered", "missing"):
            with self.subTest(control=control):
                run_id = self.create_run()
                self.add_task(run_id, "recover", ["README.md"])
                with patch.object(self.manager.store, "assign_workspace", side_effect=InterruptedError):
                    with self.assertRaises(InterruptedError):
                        self.manager.create(run_id, "recover")
                target = self.manager.worktree_root / run_id / "recover"
                receipt_path = self.store.run_dir(run_id) / "workspaces/recover/creation.json"
                if control == "dirty":
                    (target / "README.md").write_bytes(b"owned changes\r\n")
                elif control == "replacement":
                    self.git("worktree", "move", str(target), str(target.with_name("original")))
                    self.git("worktree", "add", "--detach", str(target), "HEAD")
                elif control == "tampered":
                    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                    receipt["attestation"] = "forged"
                    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
                else:
                    receipt_path.unlink()
                before = (target / "README.md").read_bytes()
                with self.assertRaises(RuntimeFailure) as refused:
                    WorkspaceManager(self.repo).create(run_id, "recover")
                self.assertEqual("WORKSPACE_EXISTS", refused.exception.code)
                self.assertEqual(before, (target / "README.md").read_bytes())
                self.assertFalse(self.store.load(run_id)["tasks"][0]["workspace"])

    def test_windows_lock_retries_only_contention_and_closes_on_failure(self) -> None:
        lock = FileLock(self.repo / ".architrave/test.lock")
        fake = SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0)
        with patch.dict(sys.modules, {"msvcrt": fake}), patch.object(os, "name", "nt"), \
                patch("architrave_runtime.time.sleep") as sleep:
            with patch.object(fake, "locking", create=True, side_effect=[
                OSError(errno.EACCES, "lock contention"),
                OSError(errno.EDEADLK, "lock contention"), None, None,
            ]) as locking:
                with lock:
                    self.assertFalse(lock.handle.closed)
                self.assertEqual([fake.LK_NBLCK] * 3 + [fake.LK_UNLCK],
                                 [call.args[1] for call in locking.call_args_list])
                self.assertEqual(2, sleep.call_count)
            sleep.reset_mock()
            with patch.object(fake, "locking", create=True,
                              side_effect=OSError(errno.EBADF, "invalid descriptor")) as locking:
                with self.assertRaises(OSError) as failed:
                    lock.__enter__()
                self.assertEqual(errno.EBADF, failed.exception.errno)
                self.assertEqual(1, locking.call_count)
                self.assertIsNone(lock.handle)
                sleep.assert_not_called()

    def test_collect_rejects_out_of_scope_change(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "scoped", ["README.md"])
        created = self.manager.create(run_id, "scoped")
        (Path(created["workspace"]) / "outside.txt").write_text("escape\n", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeFailure, "out-of-scope"):
            self.manager.collect(run_id, "scoped")

    def test_collect_rejects_secret_looking_patch(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "secret", ["README.md"])
        created = self.manager.create(run_id, "secret")
        (Path(created["workspace"]) / "README.md").write_text(
            "sk-1234567890ABCDEFGHIJKLMN\n",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(RuntimeFailure, "secret material"):
            self.manager.collect(run_id, "secret")

    def test_collect_captures_already_staged_changes(self) -> None:
        # Regression for Finding #7a: `git diff` (no ref) is empty whenever a change is fully
        # staged (working tree == index), so collecting a candidate patch from it silently
        # drops any content a worker already `git add`-ed. Diffing against HEAD instead must
        # capture staged content just as reliably as unstaged content.
        run_id = self.create_run()
        created = self.observed_candidate(run_id, "staged", staged=True)
        workspace = Path(created["workspace"])
        index_before = subprocess.run(["git", "diff", "--cached"], cwd=workspace, check=True, capture_output=True).stdout
        candidate = self.manager.collect(run_id, "staged")
        patch_text = (self.repo / candidate["patch"]).read_text(encoding="utf-8")
        self.assertIn("after", patch_text)
        self.assertIn("README.md", candidate["changedPaths"])
        self.assertEqual(index_before, subprocess.run(
            ["git", "diff", "--cached"], cwd=workspace, check=True, capture_output=True).stdout)
        self.assertFalse((self.repo / candidate["patch"]).with_name("status.json").exists())

    def test_coordinator_integration_applies_scoped_patch_and_records_artifact(self) -> None:
        run_id = self.create_run()
        self.observed_candidate(run_id, "integrate")
        unrelated = self.repo / "allowed/value.txt"
        unrelated.write_text("changed destination\n", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as drift:
            self.manager.integrate(run_id, "integrate", confirmed=True)
        self.assertEqual("CANDIDATE_SOURCE_STALE", drift.exception.code)
        self.assertEqual("before\n", (self.repo / "README.md").read_text(encoding="utf-8"))
        unrelated.write_text("before\n", encoding="utf-8")
        result = self.manager.integrate(run_id, "integrate", confirmed=True)
        self.assertEqual("integrated", result["status"])
        self.assertEqual("after\n", (self.repo / "README.md").read_text(encoding="utf-8"))
        state = self.store.load(run_id)
        self.assertGreaterEqual(len(state["artifacts"]), 1)
        self.assertEqual("workspace.integrated", self.store.events(run_id)[-1]["type"])
        repeated = self.manager.integrate(run_id, "integrate", confirmed=True)
        self.assertEqual("already-integrated", repeated["status"])
        self.assertEqual(1, sum(event["type"] == "workspace.integrated" for event in self.store.events(run_id)))
        self.assertEqual("after\n", (self.repo / "README.md").read_text(encoding="utf-8"))

    def test_collection_requires_an_observed_worker_result(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "unobserved", ["README.md"])
        created = self.manager.create(run_id, "unobserved")
        (Path(created["workspace"]) / "README.md").write_text("unobserved\n", encoding="utf-8")
        self.store.start_task(run_id, "unobserved", worker_id="unobserved-worker")
        self.store.finish_worker(run_id, "unobserved", worker_id="unobserved-worker", status="FINISHED")
        self.assertEqual("produce-artifacts", state_summary(self.store.load(run_id))["nextAction"]["kind"])
        with self.assertRaises(RuntimeFailure) as missing:
            self.manager.collect(run_id, "unobserved")
        self.assertEqual("CANDIDATE_RESULT_REQUIRED", missing.exception.code)

    def test_wave_candidates_follow_only_recorded_integration_digest_changes(self) -> None:
        run_id = self.create_run()
        self.observed_candidate(run_id, "first")
        self.add_task(run_id, "second", ["allowed/**"], [
            sys.executable, "-c", "from pathlib import Path; Path('allowed/value.txt').write_text('second result\\n')",
        ])
        self.manager.create(run_id, "second")
        self.store.start_task(run_id, "second", worker_id="second-worker")
        candidate = execute_work_packet(self.store, run_id, "second", "second-worker")
        self.assertEqual("candidate", candidate["status"], candidate)
        first = self.manager.integrate(run_id, "first", confirmed=True)
        unexpected = self.repo / "unexpected.txt"
        unexpected.write_text("unrecorded destination change\n", encoding="utf-8")
        with self.assertRaises(RuntimeFailure) as drift:
            self.manager.integrate(run_id, "second", confirmed=True)
        self.assertEqual("CANDIDATE_SOURCE_STALE", drift.exception.code)
        unexpected.unlink()
        second = self.manager.integrate(run_id, "second", confirmed=True)
        self.assertEqual(first["source"]["observedDestinationSha256"], second["source"]["observedDestinationSha256"])
        self.assertNotEqual(first["source"]["destinationSha256"], second["source"]["destinationSha256"])
        self.assertEqual("after\n", (self.repo / "README.md").read_text(encoding="utf-8"))
        self.assertEqual("second result\n", (self.repo / "allowed/value.txt").read_text(encoding="utf-8"))
        self.assertEqual(2, sum(event["type"] == "workspace.integrated" for event in self.store.events(run_id)))

    def test_collection_cannot_reuse_a_prior_attempt_result(self) -> None:
        run_id = self.create_run()
        self.observed_candidate(run_id, "retry", max_attempts=2)
        self.store.fail_task(run_id, "retry", "Retry after new review evidence")
        self.store.start_task(run_id, "retry", worker_id="worker-retry",
                              retry_hypothesis="Recheck the candidate against the new review evidence")
        self.store.finish_worker(run_id, "retry", worker_id="worker-retry", status="FINISHED")
        with self.assertRaises(RuntimeFailure) as stale:
            self.manager.collect(run_id, "retry")
        self.assertEqual("CANDIDATE_SOURCE_STALE", stale.exception.code)

    def test_cleanup_refuses_active_or_dirty_workspace_without_force(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "active", ["README.md"])
        created = self.manager.create(run_id, "active")
        (Path(created["workspace"]) / "README.md").write_text("dirty\n", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeFailure, "active task"):
            self.manager.cleanup(run_id, "active")
        removed = self.manager.cleanup(run_id, "active", force=True)
        self.assertEqual("removed", removed["status"])
        self.assertFalse(Path(created["workspace"]).exists())

    def test_concurrent_mutating_tasks_cannot_share_unassigned_source(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "one", ["README.md"])
        self.add_task(run_id, "two", ["allowed/**"])
        self.store.start_task(run_id, "one", worker_id="worker-one")
        with self.assertRaisesRegex(RuntimeFailure, "isolated assigned workspaces"):
            self.store.start_task(run_id, "two", worker_id="worker-two")

    def test_concurrent_mutating_tasks_with_overlapping_scopes_are_serialized(self) -> None:
        run_id = self.create_run()
        self.add_task(run_id, "one", ["README.md"])
        self.add_task(run_id, "two", ["README.md"])
        self.manager.create(run_id, "one")
        self.manager.create(run_id, "two")
        self.store.start_task(run_id, "one", worker_id="worker-one")
        with self.assertRaisesRegex(RuntimeFailure, "overlapping mutable paths"):
            self.store.start_task(run_id, "two", worker_id="worker-two")

    def test_overlapping_mutable_scopes_are_serialized_across_runs(self) -> None:
        first_run = self.create_run()
        second_run = self.create_run()
        self.add_task(first_run, "one", ["README.md"])
        self.add_task(second_run, "two", ["README.md"])
        self.manager.create(first_run, "one")
        self.manager.create(second_run, "two")
        self.store.start_task(first_run, "one", worker_id="worker-one")
        with self.assertRaisesRegex(RuntimeFailure, "another Run"):
            self.store.start_task(second_run, "two", worker_id="worker-two")

    def test_concurrent_cross_run_starts_allow_exactly_one_overlap(self) -> None:
        first_run = self.create_run()
        second_run = self.create_run()
        self.add_task(first_run, "one", ["README.md"])
        self.add_task(second_run, "two", ["README.md"])
        self.manager.create(first_run, "one")
        self.manager.create(second_run, "two")
        barrier = threading.Barrier(2)
        outcomes: list[str] = []

        def start(run_id: str, task_id: str, worker_id: str) -> None:
            barrier.wait()
            try:
                self.store.start_task(run_id, task_id, worker_id=worker_id)
            except RuntimeFailure as exc:
                outcomes.append(exc.code)
            else:
                outcomes.append("STARTED")

        first = threading.Thread(target=start, args=(first_run, "one", "worker-one"))
        second = threading.Thread(target=start, args=(second_run, "two", "worker-two"))
        first.start()
        second.start()
        # Generous bound: start_task does git/HMAC work that is slow on loaded Windows hosts.
        first.join(timeout=120)
        second.join(timeout=120)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(["RESOURCE_CONFLICT", "STARTED"], sorted(outcomes))

    def test_uncertain_workspace_integration_cannot_replay(self) -> None:
        run_id = self.create_run()
        self.observed_candidate(run_id, "integrate")
        candidate = self.manager.collect(run_id, "integrate")
        self.store.prepare_side_effect(
            run_id,
            "integrate",
            operation="edit",
            target="repository",
            confirmed=True,
        )
        with self.assertRaisesRegex(RuntimeFailure, "wrong producer"):
            self.store.reconcile_side_effect(
                run_id,
                "integrate",
                result="not-applied",
                evidence_ref=candidate["patchArtifactRef"],
            )
        with self.assertRaisesRegex(RuntimeFailure, "already uncertain"):
            self.manager.integrate(run_id, "integrate", confirmed=True)
        self.assertEqual("before\n", (self.repo / "README.md").read_text(encoding="utf-8"))
        self.assertTrue((self.repo / candidate["patch"]).is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)