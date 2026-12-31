"""Read-only software observations for portable-coordination v1 trusted hosts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from lifecycle import StateStore, attempt_applicability, holds, location, parse, text, validate_paths

CORE_COMMIT = "7049c06f5d68debe31bc858a34a6347816a0c366"
SKILL_SHA256 = "8cf394c061c2eef97b39a6269f999914df7867645811a91166f4db64810a077b"


def binding(root: Path, task: str, attempt: str, actor: str) -> dict | None:
    """Read before reservation. No selected lifecycle means host-only ownership."""
    store = StateStore(root)
    store._safe()
    if not store.selected():
        return None
    state = store.read()
    row = state["attempts"].get(attempt)
    if (state["location"] != location(store.root) or not row or row["task_id"] != task
            or row["worker"] != actor or row["activity"] != "running" or row["stop"] != "none"
            or not row.get("scope") or attempt_applicability(state, row) != "current"):
        raise ValueError("reconcile lifecycle owner, attempt and inputs")
    read_only = row["scope"]["mode"] == "read_only"
    blockers = holds(state, task, ignore_attempt=attempt, read_only=read_only,
                     purpose=row.get("purpose"), criteria=row.get("criteria"))
    if blockers:
        raise ValueError("; ".join(blockers))
    return dict(project=state["project_id"], task=task, attempt=attempt, actor=actor,
                host=row["host"], inputs=row["inputs"], consumed=row["consumed"], **row["scope"])


def _git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=root,
                                   env=env, stderr=subprocess.PIPE).decode("utf-8").rstrip("\n")


def _checkout(root: Path) -> Path:
    root = root.resolve()
    if Path(_git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("expected checkout root")
    return root


def contract(root: Path) -> dict:
    root = _checkout(root)
    commit = _git(root, "rev-parse", "HEAD")
    if commit != CORE_COMMIT:
        raise ValueError("portable core commit mismatch")
    skill = root / "skills/portable-coordination/SKILL.md"
    digest = hashlib.sha256(skill.read_bytes()).hexdigest()
    if digest != SKILL_SHA256:
        raise ValueError("portable skill SHA-256 mismatch")
    return dict(commit=commit, skill_sha256=digest)


def subject(root: Path) -> dict:
    """Only a dedicated local candidate branch, never a delivery observation."""
    root = _checkout(root)
    return dict(target=f"git:{root}", scope=_git(root, "symbolic-ref", "HEAD"),
                version=_git(root, "log", "-1", "--format=%H:%T"), visibility="isolated")


def preflight(root: Path, intent: dict) -> None:
    """Compare the host-pinned assignment before the host reserves an effect."""
    args = intent["args"]
    owner = binding(root, intent["task"], args["attempt"], intent["actor"])
    if owner != args["binding"] or intent["before"] != subject(root):
        raise ValueError("stale assignment or Git subject")
    if intent["action"] == "commit":
        paths = args["paths"]
        validate_paths(paths)
        if not paths or (owner and (owner["mode"] != "mutable" or not _within(paths, owner["paths"]))):
            raise ValueError("outside mutable assignment")
        tree = args["tree"]
        if (not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", tree)
                or _git(root, "cat-file", "-t", tree) != "tree"
                or _git(root, "diff", "--no-ext-diff", "--cached", "--ignore-submodules=none",
                        "--name-only", "-z", tree, "--")):
            raise ValueError("expected exact staged tree")
        _changes(root, intent["before"]["version"].split(":")[0], tree, paths)
    elif intent["action"] == "test":
        if not isinstance(args["argv"], list) or not args["argv"] or not all(map(text, args["argv"])):
            raise ValueError("expected test command")
        if _git(root, "--no-optional-locks", "status", "--porcelain=v1", "-z",
                "--untracked-files=all", "--ignore-submodules=none", "--", ".", ":(top,exclude).architrave"):
            raise ValueError("dirty test checkout; use the exact clean candidate")
    elif intent["action"] != "ci" or not text(args["provider"]) or not text(args["workflow"]):
        raise ValueError("unsupported effect or missing CI target")


def _within(paths, scope):
    return all(any(p == s or p.startswith(s + "/") for s in scope) for p in paths)


def _changes(root, parent, target, paths):
    changed = _git(root, "diff", "--no-ext-diff", "--no-renames", "--ignore-submodules=none",
                   "--name-only", "-z", parent, target, "--").split("\0")[:-1]
    if not changed or not _within(changed, paths):
        raise ValueError("empty or unexpected commit scope")
    return changed


def _check(root, intent, event):
    if not event or event["intent"] != intent or not text(event["reference"]):
        raise ValueError("missing exact host observation")
    before, after = intent["before"], event["after"]
    if after != subject(root) or after != dict(before, version=after["version"]):
        raise ValueError("target or candidate moved")
    action, args = intent["action"], intent["args"]
    if action == "commit":
        commit, tree = after["version"].split(":")
        parent = _git(root, "log", "-1", "--format=%P", commit)
        if (not parent or " " in parent or tree != args["tree"]
                or _git(root, "log", "-1", "--format=%H:%T", parent) != before["version"]):
            raise ValueError("wrong parent or tree")
        paths = args["paths"]
        validate_paths(paths)
        return dict(changed=_changes(root, parent, commit, paths))
    if before != after:
        raise ValueError("check changed candidate")
    if action == "test" and isinstance(args["argv"], list) and args["argv"] and all(map(text, args["argv"])):
        if type(event["exit_code"]) is int:
            return dict(exit_code=event["exit_code"])
    if action == "ci" and text(args["provider"]) and text(args["workflow"]) and text(event["run_id"]):
        if (type(event["run_attempt"]) is int and event["run_attempt"] > 0
                and event["conclusion"] in {"success", "failure", "cancelled", "timed_out"}):
            return dict(run_id=event["run_id"], run_attempt=event["run_attempt"], conclusion=event["conclusion"])
    raise ValueError("no terminal check observation")


def receipt(root: Path, intent: dict, event: dict | None) -> dict:
    """Project a reserved Intent and independent native observation into a Receipt."""
    before = intent["before"]
    try:
        details = _check(root, intent, event)
    except (KeyError, TypeError, ValueError, OSError, subprocess.CalledProcessError):
        return dict(id=intent["id"], before=before, after=before, status="unknown",
                    evidence="reconcile exact host/provider operation and Git subject; do not resend")
    return dict(id=intent["id"], before=before, after=event["after"], status="applied",
                evidence=json.dumps(dict(intent=intent, reference=event["reference"], **details),
                                    sort_keys=True))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("operation", choices=["contract", "subject", "binding", "preflight", "receipt"])
    cli.add_argument("--repo", type=Path, required=True)
    options = cli.parse_args()
    try:
        if options.operation == "contract":
            result = contract(options.repo)
        elif options.operation == "subject":
            result = subject(options.repo)
        else:
            request = parse(sys.stdin.buffer.read(4194305))
            if options.operation == "binding":
                result = binding(options.repo, request["task"], request["attempt"], request["actor"])
            elif options.operation == "preflight":
                result = preflight(options.repo, request["intent"])
            else:
                result = receipt(options.repo, request["intent"], request.get("event"))
        print(json.dumps(result))
    except (KeyError, TypeError, ValueError, OSError, subprocess.CalledProcessError) as error:
        cli.exit(2, f"software observation unavailable: {error}\n")
