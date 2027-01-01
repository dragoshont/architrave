#!/usr/bin/env python3
"""Isolated WorkPacket workspaces and coordinator integration."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid
from typing import Any, Sequence

from architrave_runtime import FileLock, RunStore, RuntimeFailure, find_task, redact, worker_result_registered
from worker_adapters import git_status, path_allowed, workspace_fingerprint


def git(repository: Path, arguments: Sequence[str], *, input_text: str | None = None,
        environment: dict[str, str] | None = None) -> str:
    process = subprocess.run(
        ["git", *arguments],
        cwd=repository,
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
        env={**os.environ, **environment} if environment else None,
    )
    if process.returncode != 0:
        raise RuntimeFailure(
            "GIT_WORKSPACE",
            process.stderr.strip() or process.stdout.strip() or f"git {' '.join(arguments)} failed",
        )
    return process.stdout


def load_worker_config(repository: Path) -> dict[str, Any]:
    path = repository / "architrave.config.json"
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeFailure("CONFIG_INVALID", f"invalid JSON config: {exc}") from exc
    return value.get("workers") or {}


class WorkspaceManager:
    def __init__(self, repository: Path | str):
        self.repository = Path(repository).resolve()
        self.store = RunStore(self.repository)
        workers = load_worker_config(self.repository)
        configured = Path(workers.get("worktreeRoot") or ".architrave/worktrees")
        if configured.is_absolute() or ".." in configured.parts:
            raise RuntimeFailure("PATH_ESCAPE", "workers.worktreeRoot must stay inside the repository")
        self.worktree_root = (self.repository / configured).resolve()
        try:
            self.worktree_root.relative_to(self.repository)
        except ValueError as exc:
            raise RuntimeFailure("PATH_ESCAPE", "workers.worktreeRoot escapes the repository") from exc

    def create(self, run_id: str, task_id: str) -> dict[str, Any]:
        find_task(self.store.load(run_id), task_id)
        receipt_path = self.store.run_dir(run_id) / "workspaces" / task_id / "creation.json"
        with FileLock(receipt_path.with_suffix(".lock")):
            return self._create(run_id, task_id, receipt_path)

    def _creation_identity(self, path: Path) -> dict[str, Any]:
        pointer = path / ".git"
        if path.is_symlink() or pointer.is_symlink() or not pointer.is_file():
            raise RuntimeFailure("WORKSPACE_EXISTS", f"workspace is not an owned linked worktree: {path}")
        git_dir = Path(git(path, ["rev-parse", "--absolute-git-dir"]).strip()).resolve()
        common = Path(git(path, ["rev-parse", "--git-common-dir"]).strip())
        common = (path / common).resolve()
        expected = Path(git(self.repository, ["rev-parse", "--git-common-dir"]).strip())
        if common != (self.repository / expected).resolve():
            raise RuntimeFailure("WORKSPACE_EXISTS", f"workspace belongs to another repository: {path}")
        directory = path.lstat()
        metadata = git_dir.lstat()
        return {
            "directory": [directory.st_dev, directory.st_ino],
            "gitDirectory": str(git_dir),
            "gitDirectoryIdentity": [metadata.st_dev, metadata.st_ino],
            "gitPointer": pointer.read_bytes().decode("utf-8"),
        }

    def _validate_creation(self, path: Path, receipt: dict[str, Any]) -> None:
        if (str(path) != receipt["workspace"]
                or receipt["identity"] != self._creation_identity(path)
                or git(path, ["rev-parse", "HEAD"]).strip() != receipt["commit"]
                or git(path, ["rev-parse", "--abbrev-ref", "HEAD"]).strip() != "HEAD"
                or git_status(path)):
            raise RuntimeFailure("WORKSPACE_EXISTS", f"created workspace changed before assignment: {path}")

    def _create(self, run_id: str, task_id: str, receipt_path: Path) -> dict[str, Any]:
        state = self.store.load(run_id)
        task = find_task(state, task_id)
        if task["status"] not in {"NOT_READY", "READY"}:
            raise RuntimeFailure("WORKSPACE_LATE_ASSIGNMENT", "workspace must be created before task start")
        # Every task -- mutating or read-only -- executes untrusted worker code against a
        # disposable detached worktree, never the live checkout. Read-only tasks still need
        # isolation: a worker may forge canonical Run state or read secrets (e.g. the runtime
        # signing key) if it can reach the coordinator's real working tree.
        path = (self.worktree_root / run_id / task_id).resolve()
        try:
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            if (not isinstance(receipt, dict)
                    or not hmac.compare_digest(str(receipt.get("attestation", "")),
                                               self.store._artifact_attestation(receipt))
                    or receipt.get("runId") != run_id or receipt.get("taskId") != task_id
                    or receipt.get("commit") != state["baseline"]["commit"]):
                raise ValueError("creation receipt does not belong to this task")
        except FileNotFoundError:
            receipt = None
        except (OSError, ValueError, RuntimeFailure) as exc:
            raise RuntimeFailure("WORKSPACE_EXISTS", "cannot authenticate existing creation receipt") from exc
        same_attempt = receipt is not None and receipt.get("attempts") == task["attempts"]
        if same_attempt:
            path = Path(receipt["workspace"])
        elif path.exists() and task["attempts"] > 0:
            prior_attempt = (receipt is not None and isinstance(receipt.get("attempts"), int)
                             and 0 <= receipt["attempts"] < task["attempts"])
            if not prior_attempt and task.get("workspace") != str(path):
                raise RuntimeFailure("WORKSPACE_EXISTS", f"workspace already exists: {path}")
            path = path.with_name(f"{task_id}-recovery-{uuid.uuid4().hex[:8]}")
        try:
            path.relative_to(self.worktree_root)
        except ValueError as exc:
            raise RuntimeFailure("PATH_ESCAPE", "worktree path escapes configured root") from exc
        if path.exists():
            try:
                owned = (
                    same_attempt
                    and receipt.get("workspace") == str(path)
                    and (task["attempts"] > 0 or task.get("workspace") in {None, str(path)})
                )
                if owned:
                    self._validate_creation(path, receipt)
            except (OSError, ValueError, KeyError, RuntimeFailure):
                owned = False
            if not owned:
                raise RuntimeFailure("WORKSPACE_EXISTS", f"workspace already exists: {path}")
        else:
            if same_attempt:
                raise RuntimeFailure("WORKSPACE_EXISTS", f"recorded created workspace is missing: {path}")
            path.parent.mkdir(parents=True, exist_ok=True)
            git(self.repository, ["worktree", "add", "--detach", str(path), state["baseline"]["commit"]])
            receipt = {
                "runId": run_id, "taskId": task_id, "workspace": str(path),
                "commit": state["baseline"]["commit"], "attempts": task["attempts"],
                "identity": self._creation_identity(path),
            }
            receipt["attestation"] = self.store._artifact_attestation(receipt)
            # Persist creation ownership before assignment can block or be interrupted.
            self.store._atomic_write(receipt_path, receipt)
        if task.get("workspace") != str(path):
            self.store.assign_workspace(
                run_id, task_id, str(path),
                validate_workspace=lambda workspace: self._validate_creation(workspace, receipt),
            )
        status = "created" if task["mutablePaths"] else "created-disposable"
        return {"status": status, "workspace": str(path), "taskId": task_id, "commit": state["baseline"]["commit"]}

    def collect(self, run_id: str, task_id: str) -> dict[str, Any]:
        state = self.store.load(run_id)
        task = find_task(state, task_id)
        if not task.get("workspace"):
            raise RuntimeFailure("WORKSPACE_NOT_ASSIGNED", "task has no assigned workspace")
        workspace = Path(task["workspace"]).resolve()
        if workspace == self.repository:
            raise RuntimeFailure("WORKSPACE_NOT_ISOLATED", "candidate collection requires an isolated worktree")
        source = {
            "workspace": str(workspace), "commit": git(workspace, ["rev-parse", "HEAD"]).strip(),
            "ref": git(workspace, ["rev-parse", "--abbrev-ref", "HEAD"]).strip(),
            "workspaceSha256": workspace_fingerprint(workspace),
            "destination": str(self.repository), "destinationSha256": workspace_fingerprint(self.repository),
        }
        changed = sorted(git_status(workspace))
        escaped = [path for path in changed if not path_allowed(path, task["mutablePaths"])]
        if escaped:
            raise RuntimeFailure(
                "MUTABLE_PATH_ESCAPE",
                "workspace contains out-of-scope changes",
                details={"paths": escaped},
            )
        artifact_dir = self.store.run_dir(run_id) / "workspaces" / task_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        # A temporary index includes untracked files without changing the observed worker index.
        with tempfile.TemporaryDirectory(prefix="collect-", dir=artifact_dir) as temporary:
            environment = {"GIT_INDEX_FILE": str(Path(temporary) / "index")}
            git(workspace, ["read-tree", "HEAD"], environment=environment)
            git(workspace, ["add", "-N", "."], environment=environment)
            patch = git(workspace, ["diff", "HEAD", "--binary"], environment=environment)
        if workspace_fingerprint(workspace) != source["workspaceSha256"]:
            raise RuntimeFailure("CANDIDATE_SOURCE_STALE", "workspace changed during candidate collection")
        redacted_patch = redact(patch)
        if redacted_patch != patch:
            raise RuntimeFailure("SECRET_IN_PATCH", "candidate patch appears to contain secret material")
        receipts = [item for item in state["artifacts"] if item["producer"] == "worker"
                    and item["kind"] == "worker-result" and f"task:{task_id}" in item["evidenceRefs"]]
        if not receipts:
            raise RuntimeFailure("CANDIDATE_RESULT_REQUIRED", "collect requires an observed native or shell worker result")
        receipt = receipts[-1]
        raw = (self.repository / receipt["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != receipt["sha256"]:
            raise RuntimeFailure("ARTIFACT_TAMPERED", "worker result changed after observation")
        try:
            observed = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeFailure("CANDIDATE_RESULT_INVALID", "worker result is not readable JSON") from exc
        if not isinstance(observed, dict):
            raise RuntimeFailure("CANDIDATE_RESULT_INVALID", "worker result must be an object")
        binding = observed.get("source") or {}
        events = self.store.events(run_id)
        started = next((event for event in reversed(events)
                        if event["type"] == "task.started" and event.get("taskId") == task_id), None)
        result_owner = (observed.get("binding") or {}).get("workerId") or observed.get("workerId")
        worker = next((item for item in state["workers"] if item["id"] == result_owner), None)
        destination = binding.get("destinationSha256")
        for event in events:
            if not started or event["sequence"] <= started["sequence"] or event["type"] != "workspace.integrated":
                continue
            prior = event["payload"]
            prior_source = prior.get("source") or {}
            if prior_source.get("destination") == str(self.repository) and prior_source.get("destinationSha256") == destination:
                destination = prior.get("destinationSha256")
        if (observed.get("status") != "candidate" or not worker or worker["status"] != "FINISHED"
                or not started or result_owner != started["payload"]["workerId"]
                or not worker_result_registered(events, receipt, started)
                or not binding.get("destinationSha256") or destination != source["destinationSha256"]
                or any(binding.get(key) != source[key]
                       for key in ("workspace", "commit", "workspaceSha256", "destination"))):
            raise RuntimeFailure("CANDIDATE_SOURCE_STALE", "source or destination no longer matches the current worker result")
        source["workerResultRef"] = f"artifact:{receipt['id']}"
        source["observedDestinationSha256"] = binding["destinationSha256"]
        source["attempt"] = str(task["attempts"])
        suffix = uuid.uuid4().hex[:10]
        patch_path = artifact_dir / f"candidate-{suffix}.patch"
        with patch_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(patch)
        patch_artifact_id = f"workspace-patch-{task_id}-{suffix}"
        self.store._record_workspace_artifact(
            run_id,
            artifact_id=patch_artifact_id,
            kind="candidate-patch",
            path=patch_path.relative_to(self.repository).as_posix(),
            evidence_refs=[f"task:{task_id}"],
        )
        return {
            "status": "candidate",
            "taskId": task_id,
            "workspace": str(workspace),
            "changedPaths": changed,
            "patch": patch_path.relative_to(self.repository).as_posix(),
            "patchArtifactRef": f"artifact:{patch_artifact_id}",
            "source": source,
        }

    def integrate(self, run_id: str, task_id: str, *, confirmed: bool = False) -> dict[str, Any]:
        state = self.store.load(run_id)
        task = find_task(state, task_id)
        events = self.store.events(run_id)
        finished_at = max((event["sequence"] for event in events
                           if event["type"] == "worker.finished" and event.get("taskId") == task_id), default=0)
        integrated = next((event for event in reversed(events)
                           if event["type"] == "workspace.integrated" and event.get("taskId") == task_id
                           and event["sequence"] > finished_at), None)
        if integrated:
            return {**integrated["payload"], "status": "already-integrated"}
        if task["status"] != "WAITING_RESOURCE" or task.get("lease") or not finished_at:
            raise RuntimeFailure("CANDIDATE_NOT_READY", "only a settled successful worker candidate can be integrated")
        decision = self.store.policy_check(run_id, "repository", "edit", confirmed=confirmed)
        if decision["status"] != "allowed":
            raise RuntimeFailure("MUTATION_DENIED", f"workspace integration is {decision['status']}", details=decision)
        dirty_main = git_status(self.repository)
        overlap = sorted(path for path in dirty_main if path_allowed(path, task["mutablePaths"]))
        if overlap:
            raise RuntimeFailure(
                "INTEGRATION_COLLISION",
                "main workspace already has changes in mutable paths",
                details={"paths": overlap},
            )
        candidate = self.collect(run_id, task_id)
        patch_path = self.repository / candidate["patch"]
        patch = patch_path.read_text(encoding="utf-8")
        if not patch.strip():
            raise RuntimeFailure("EMPTY_CANDIDATE", "candidate patch is empty")
        git(self.repository, ["apply", "--check", "--binary", str(patch_path)])
        self.store.prepare_side_effect(
            run_id,
            task_id,
            operation="edit",
            target="repository",
            confirmed=confirmed,
            integration_source=candidate["source"],
        )
        git(self.repository, ["apply", "--binary", str(patch_path)])
        git(self.repository, ["apply", "--reverse", "--check", "--binary", str(patch_path)])
        self.store.reconcile_side_effect(
            run_id,
            task_id,
            result="applied",
            evidence_ref=candidate["patchArtifactRef"],
        )

        def mark_integrated(run: dict[str, Any]) -> dict[str, Any]:
            current = find_task(run, task_id)
            return {"taskId": task_id, "workspace": current["workspace"], "patch": candidate["patch"],
                    "source": candidate["source"], "destinationSha256": workspace_fingerprint(self.repository)}

        self.store._transaction(
            run_id,
            mark_integrated,
            event_type="workspace.integrated",
            actor="coordinator",
            task_id=task_id,
            evidence_refs=[candidate["patchArtifactRef"]],
        )
        return {**candidate, "status": "integrated"}

    def cleanup(self, run_id: str, task_id: str, *, force: bool = False) -> dict[str, Any]:
        state = self.store.load(run_id)
        task = find_task(state, task_id)
        workspace_value = task.get("workspace")
        if not workspace_value:
            return {"status": "absent", "taskId": task_id}
        workspace = Path(workspace_value).resolve()
        if workspace == self.repository:
            return {"status": "shared", "taskId": task_id}
        if task["status"] not in {"COMPLETED", "FAILED", "SKIPPED", "CANCELLED"} and not force:
            raise RuntimeFailure("WORKSPACE_ACTIVE", "refusing to remove a workspace for an active task")
        if workspace.exists() and git_status(workspace) and not force:
            raise RuntimeFailure("WORKSPACE_DIRTY", "refusing to remove a dirty workspace without --force")
        git(self.repository, ["worktree", "remove", "--force" if force else str(workspace), *([str(workspace)] if force else [])])
        with contextlib.suppress(OSError):
            workspace.parent.rmdir()
        return {"status": "removed", "taskId": task_id, "workspace": str(workspace)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage isolated Architrave WorkPacket workspaces")
    parser.add_argument("--repo", default=".")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("create", "collect", "integrate", "cleanup"):
        current = subparsers.add_parser(command)
        current.add_argument("run_id")
        current.add_argument("task_id")
        if command == "integrate":
            current.add_argument("--confirmed", action="store_true")
        if command == "cleanup":
            current.add_argument("--force", action="store_true")
    return parser


def cli(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        manager = WorkspaceManager(args.repo)
        if args.command == "create":
            result = manager.create(args.run_id, args.task_id)
        elif args.command == "collect":
            result = manager.collect(args.run_id, args.task_id)
        elif args.command == "integrate":
            result = manager.integrate(args.run_id, args.task_id, confirmed=args.confirmed)
        else:
            result = manager.cleanup(args.run_id, args.task_id, force=args.force)
        print(json.dumps({"status": "ok", "result": redact(result)}, indent=2))
        return 0
    except RuntimeFailure as exc:
        print(
            json.dumps(
                {"status": "failed", "error": {"code": exc.code, "message": exc.message, "details": redact(exc.details)}},
                indent=2,
            ),
            file=sys.stderr,
        )
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(cli())