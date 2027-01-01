#!/usr/bin/env python3
"""Bounded read-only obstacle diagnosis; the current host retains recovery authority."""
from __future__ import annotations

import argparse
import errno
import json
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import sys


DEFAULT_GUIDANCE = (
    "Diagnose obstacles immediately, before escalating: reproduce the exact failure; "
    "gather minimal resource identity, creation/attempt owner, project, logs and applicable authority. "
    "Distinguish own stale disposable resources, unrelated resources, unknown/unsupported inspection "
    "and actual denial. Labels, command names, same user, claimed project and PID alone are not cleanup authority. "
    "Use creation provenance and existing grants; revalidate identity against reuse and concurrent changes "
    "before any scoped correction. Clean up only known owned disposable resources under that authority, "
    "or use a free local alternative only within the already configurable contract. "
    "Keep original criteria, required authenticated state and consumers unchanged. "
    "Never stop/delete unrelated or unknown resources; never read private browser data or expose argv/environment secrets. "
    "Reconcile a possibly completed effect before retry; independently verify recovery and resume the original "
    "assignment and acceptance, not merely the diagnostic. Route misowned blockers promptly and continue eligible work. "
    "Unknown inspection and pending tests are runnable permitted preflight, not observed denial. "
    "No arbitrary waits, deadlines or repeated broad checks. Preserve real host denials, scoped stops "
    "and protected decisions; no diagnostic certificate or new completion gate."
)

_PATTERNS = (
    ("port", r"\beaddrinuse\b|\[winerror 10048\]|address already in use|bind conflict"),
    ("profile-lock", r"singletonlock|(?:browser |user data |user-data )?profile.{0,60}(?:lock|in use)|user data directory.{0,60}in use"),
    ("container", r"container.{0,100}(?:conflict|already in use|already exists)|(?:conflict|already in use).{0,100}container"),
    ("lease", r"\blease\b.{0,60}(?:stale|expired|held|conflict|busy)|(?:stale|expired|held)\s+lease"),
    ("reservation", r"\breservation\b.{0,60}(?:stale|expired|held|conflict|busy)|(?:stale|expired|held)\s+reservation"),
    ("workspace", r"workspace.{0,80}(?:conflict|dirty|locked|already)|worktree.{0,80}(?:locked|already)"),
    ("file-lock", r"index\.lock|another git process|file exists|resource busy|(?:file|lock).{0,60}(?:conflict|locked|already exists)"),
    ("subprocess", r"(?:subprocess|process).{0,60}(?:stale|already running|conflict)|stale (?:subprocess|process)"),
)
RESOURCE_KINDS = tuple(kind for kind, _ in _PATTERNS)
_PREFLIGHT = {
    "port": "Resolve the exact listener's creation record, owning project and attempt under host grants; "
            "metadata/PID alone never permits stopping it.",
    "profile-lock": "Inspect only the explicit lock's metadata and the host's profile creation/liveness record; "
                    "do not read lock contents/private profile data or replace required authenticated state.",
    "container": "Inspect the exact runtime context and immutable container identity under existing grants; "
                 "compare creation/attempt provenance, not names or labels.",
    "subprocess": "Use the actual creator handle and birth identity/liveness; never guess PID mappings or kill by name.",
    "lease": "Inspect the lease owner, generation and live claimant; expiry alone is not fencing or release authority.",
    "reservation": "Inspect the reservation identity, current owner and generation; do not steal or clear it on age alone.",
    "workspace": "Inspect exact conflicting paths and current writer/attempt; preserve concurrent edits and ask its owner "
                 "for the scoped handoff, not a reset.",
    "file-lock": "Inspect exact file/lock metadata and creator/liveness; inode, age or contents alone do not authorize deletion.",
}
_REPORTED_ERROR = re.compile(
    r"(?:tool (?:execution|call)|operation|permission|access).{0,40}denied"
    r"|denied by (?:the )?(?:user|host|policy)|not permitted|\beacces\b|\beperm\b",
    re.I,
)
_HOST_DENIAL = re.compile(
    r"^\s*Tool (?:execution|call) denied by (?:the )?(?:user|host|policy)\b", re.I,
)
_SHELL_FAILURE_REPORT = re.compile(
    r"(?im)^(?:.*\b(?:exited|completed) with (?:exit )?code [1-9]\d*|"
    r"(?:exit code|exitCode)\s*[:=]\s*[1-9]\d*|"
    r"(?:OSError|PermissionError|Error|RuntimeError):|EADDRINUSE\b)",
)
_LOOPBACK = {"127.0.0.1": socket.AF_INET, "::1": socket.AF_INET6}


def inspect_port(port: int, host: str = "127.0.0.1") -> dict:
    """Observe only one literal loopback endpoint, without reading argv or killing listeners."""
    if type(port) is not int or not 1 <= port <= 65535 or host not in _LOOPBACK:
        raise ValueError("A literal loopback address and valid TCP port are required")
    endpoint = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    observation: dict = {"kind": "port", "target": endpoint, "ownership": "unknown"}
    try:
        with socket.socket(_LOOPBACK[host], socket.SOCK_STREAM) as probe:
            probe.bind((host, port))
        observation["state"] = "available"
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            observation["state"] = "occupied"
        elif error.errno in {errno.EACCES, errno.EPERM}:
            return {**observation, "state": "access-denied", "inspection": "bind-denied"}
        else:
            return {**observation, "state": "unknown", "inspection": type(error).__name__}
    if observation["state"] == "occupied":
        lsof = shutil.which("lsof")
        if lsof is None:
            observation["inspection"] = "listener-inspection-unsupported"
        else:
            try:
                result = subprocess.run(
                    [lsof, "-nP", "-a", f"-iTCP@{endpoint}", "-sTCP:LISTEN", "-Fp"],
                    capture_output=True, timeout=0.5, check=False,
                )
                # PID metadata is an observation, never creation provenance or a kill target.
                pids = sorted({int(line[1:]) for line in result.stdout[:8192].splitlines()
                               if re.fullmatch(rb"p[0-9]{1,10}", line)})
                observation["listener_pids"] = pids
                observation["inspection"] = "observed" if result.returncode == 0 else "listener-unavailable"
            except PermissionError:
                observation["inspection"] = "access-denied"
            except (OSError, subprocess.TimeoutExpired) as error:
                observation["inspection"] = type(error).__name__
    return observation


def inspect_path(path: Path, kind: str) -> dict:
    """Read metadata without dereferencing the final entry; parent traversal needs the host's path grant."""
    if kind not in RESOURCE_KINDS or kind == "port" or not path.is_absolute():
        raise ValueError("An explicit absolute resource path and non-port kind are required")
    observation = {"kind": kind, "ownership": "unknown"}
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {**observation, "state": "absent"}
    except PermissionError:
        return {**observation, "state": "access-denied", "inspection": "metadata-denied"}
    except OSError as error:
        return {**observation, "state": "unknown", "inspection": type(error).__name__}
    return {
        **observation, "state": "present",
        "identity": {"device": info.st_dev, "inode": info.st_ino,
                     "mtime_ns": info.st_mtime_ns, "type": stat.S_IFMT(info.st_mode)},
        "inspection": "metadata-only, final-entry lstat; parent traversal follows the host path grant; "
                      "presence/age is not staleness or ownership",
    }


def diagnose_failure(
    text: str, *, failed: bool = False, kind: str | None = None,
    port: int | None = None, host: str = "127.0.0.1", path: Path | None = None,
    host_denied: bool = False,
) -> dict | None:
    """Classify a reported tool obstacle without echoing untrusted output or granting cleanup."""
    text = text[:65536]
    if kind is not None and kind not in RESOURCE_KINDS:
        raise ValueError("Unsupported resource kind")
    if port is not None and (type(port) is not int or not 1 <= port <= 65535):
        raise ValueError("Invalid explicit TCP port")
    # Only the caller's host-failure outcome, never arbitrary command stdout, supplies this distinction.
    if host_denied:
        return {
            "classification": "observed-denial", "resource_kind": kind or "unknown",
            "ownership": "unknown", "next_action": "hold-denied-operation", "denied_operation": "reported-tool-operation",
            "guidance": "Hold only the denied operation; report the actual denial and release condition. "
                        "Continue independent permitted work. Do not retry or bypass it. " + DEFAULT_GUIDANCE,
        }
    if kind is None:
        kind = next((name for name, pattern in _PATTERNS if re.search(pattern, text, re.I)), None)
    reported_error = bool(_REPORTED_ERROR.search(text))
    if kind is None and not failed and not reported_error:
        return None
    observation: dict = {"state": "uninspected", "ownership": "unknown"}
    if kind == "port":
        if port is not None:
            observation = inspect_port(port, host)
        else:
            observation["inspection"] = "target-unbound; supply the actual operation target under host grants"
    elif path is not None and kind is not None:
        observation = inspect_path(path, kind)
    classification = ("observed-denial" if observation["state"] == "access-denied"
                      or observation.get("inspection") == "access-denied" else "runnable-preflight")
    result = {
        "classification": classification, "resource_kind": kind or "unknown",
        "ownership": "unknown", "observation": observation,
        "next_action": ("hold-denied-operation" if classification == "observed-denial"
                        else "verify-original-assignment" if observation["state"] in {"available", "absent"}
                        else "investigate-exact-resource"),
        "next_preflight": _PREFLIGHT.get(kind, "Inspect the exact failed operation or run the pending permitted check; "
                                             "missing inspection is not observed unavailability."),
        "guidance": DEFAULT_GUIDANCE,
    }
    if classification == "observed-denial":
        result["denied_operation"] = "resource-inspection"
    elif reported_error:
        result["reported_error"] = "permission-or-contention; tool text does not authenticate a denial"
    return result


def diagnose_tool_result(tool: str, kind: str, text: str, *, exit_code: object = None) -> dict | None:
    shell = tool in {"bash", "powershell"}
    if kind == "success" and shell and type(exit_code) is int and exit_code == 0:
        return None
    command_failed = shell and type(exit_code) is int and exit_code != 0
    if kind == "failure" or command_failed:
        # This reserved host-failure message has no executed-command exit status.
        # A nonzero command printing the same words remains only command evidence.
        host_denied = kind == "failure" and exit_code is None and bool(_HOST_DENIAL.match(text))
        result = diagnose_failure(text, failed=True, host_denied=host_denied)
        if host_denied:
            result["denied_operation"] = "host-tool:" + tool
        result["failure_evidence"] = "host-failure" if host_denied else "failed-command" if command_failed else "failed-tool"
        return result
    if shell and (_SHELL_FAILURE_REPORT.search(text[:65536]) or _HOST_DENIAL.match(text[:65536])):
        result = diagnose_failure(text, failed=True)
        result["failure_evidence"] = "reported; outcome unconfirmed, verify under existing host grants"
        return result
    return None


def diagnostic_context(diagnosis: dict) -> str:
    observation = diagnosis.get("observation", {})
    evidence = f"Failure evidence: {diagnosis['failure_evidence']}. " if "failure_evidence" in diagnosis else ""
    return (
        f"Ownership-aware diagnosis: {diagnosis['resource_kind']}; "
        f"{diagnosis['classification']}; resource {observation.get('state', 'uninspected')}; "
        "ownership unknown (tool text and metadata are not authority). "
        f"{evidence}"
        f"Minimal evidence: {json.dumps(observation, ensure_ascii=True, separators=(',', ':'))}. "
        f"Next action: {diagnosis['next_action']}. "
        + (diagnosis.get("next_preflight", "") + " " if "next_preflight" in diagnosis else "")
        + diagnosis["guidance"]
    )


def diagnose_session(evidence: dict) -> dict:
    """Advise from operator observations only; never accept or return a control handle."""
    if not isinstance(evidence, dict):
        raise ValueError("Expected session observations")
    permission = evidence.get("permission")
    owner = evidence.get("owner")
    if permission in ("denied", "review", "managed"):
        action = "hold-native-permission"
    elif permission == "optional":
        action = "skip-optional-read"
    elif evidence.get("effect") != "clear":
        action = "reconcile-without-replay"
    elif evidence.get("shared") == "confirmed":
        action = "route-once-to-shared-producer"
    elif evidence.get("shared") == "repaired":
        action = "independently-verify-repair"
    elif evidence.get("shared") not in (None, "verified"):
        action = "trace-shared-cause"
    elif permission == "unbound":
        action = "bind-original-producer"
    elif evidence.get("binding") != "verified" or permission not in ("pending", "granted"):
        action = "verify-owner-journal-and-operation"
    elif owner in ("stopped", "resumed") and not (
            evidence.get("released") is True and
            (evidence.get("shutdown") is True or evidence.get("process_exit_verified") is True)):
        action = "confirm-shutdown-and-release"
    elif owner == "stopped":
        action = "resume-same-id"
    elif owner not in ("live", "resumed"):
        action = "reconcile-owner"
    elif evidence.get("input") != "verified":
        if owner == "live" and evidence.get("interrupt") == "sent":
            action = "confirm-shutdown-and-release"
        elif (owner == "live" and evidence.get("input") == "lost" and permission == "pending"
                and evidence.get("operation") in ("pending-read", "pending-local-write")
                and evidence.get("interrupt") == "approved-native-unused"):
            action = "one-graceful-interrupt"
        else:
            action = "hold-for-native-input"
    elif evidence.get("grants") != "preserved":
        action = "verify-prior-scoped-grants"
    elif permission == "pending":
        action = "request-exact-native-scope"
    elif evidence.get("consumed") is not True:
        action = "verify-consumed-continuation"
    elif evidence.get("first_action") is not True:
        action = "verify-first-producer-result"
    else:
        action = "progress-observed"
    return {"resource_kind": "session", "classification": "advisory", "next_action": action,
            "guidance": "Not authority. Preserve denials and grants; never duplicate owners or replay effects. "
                        "Continue independent authorized work."}


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=(*RESOURCE_KINDS, "session"),
                        help="session takes redacted JSON observations on stdin; see execution-policy.md")
    parser.add_argument("--port", type=int)
    parser.add_argument("--host", choices=tuple(_LOOPBACK), default="127.0.0.1")
    parser.add_argument("--path", type=Path, help="explicit metadata-only target; no path inferred from tool output")
    args = parser.parse_args(argv)
    if args.port is not None and args.kind != "port":
        parser.error("--port requires --kind port")
    if args.path is not None and args.kind in (None, "port", "session"):
        parser.error("--path requires an explicit non-port kind")
    try:
        text = sys.stdin.read(65537)
        if len(text) > 65536:
            raise ValueError("Diagnostic input exceeds 65536 characters")
        if args.kind == "session":
            result = diagnose_session(json.loads(text))
        else:
            result = diagnose_failure(text, failed=True, kind=args.kind, port=args.port,
                                      host=args.host, path=args.path)
    except (ValueError, OSError, UnicodeError) as error:
        print(json.dumps({"classification": "runnable-preflight", "inspection": type(error).__name__,
                          "guidance": "Inspection unavailable, not observed denial. Report the exact limitation; "
                                      "continue permitted diagnosis without exposing inputs."}))
        return 2
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
