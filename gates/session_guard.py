#!/usr/bin/env python3
"""Copilot startup guidance and advisory loop detection."""
from __future__ import annotations

import argparse
from collections.abc import Callable
from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
from problem_management import diagnose_tool_result, diagnostic_context


def bootstrap_context() -> str:
    root = Path(__file__).resolve().parents[1]
    marker = "Architrave@UNKNOWN"
    try:
        version = json.loads((root / "plugin.json").read_text(encoding="utf-8"))["version"]
        if isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][\w.+-]+)?", version):
            marker = f"Architrave@{version}"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    skill = root / "skills/architrave/SKILL.md"
    try:
        core, end, _ = skill.read_text(encoding="utf-8").partition("## Startup\n")[2].partition("\n## ")
        if end and core.strip():
            return marker + " " + " ".join(core.split())
    except (OSError, UnicodeError):
        pass
    return (f"{marker} startup guidance unavailable. Preserve full owner scope and corrections; "
            "hold consequential choices. UNKNOWN is not permission or completion. Respect refusals, "
            "stops and permissions; never retry denied reads or duplicate uncertain effects. "
            "Do not introduce gates, mandatory checks, timeouts, hash requirements or limits unless explicitly "
            "required by the design or a genuine underlying technical/security requirement. "
            "Trace constraints to explicit design or a documented technical, security, protocol or correctness need. "
            "Record emerging needs as a justified design amendment explaining the risk; no silent gate, no new approval ritual. "
            "No invented read-only/MVP scope or arbitrary count, size, time or format prerequisites; "
            "never require an operation's output to start it. Skip optional state, board and config reads. "
            "No pretesting phase. Justify each guard and its value for the affected operation. "
            "Keep required safety checks before risky actions. Exercise the earliest safe supported producer through its actual "
            "consumer before test scaffolding or broad suites; use focused tests, then targeted regression or full acceptance as required. "
            "For selected work use architrave_cli.py state --repo <target> context; if inaccessible report lifecycle unavailable. "
            "Continue independent authorized work; report exact remaining scope and next executable action.")


def _field(payload: dict[str, object], camel: str, snake: str) -> object:
    if camel in payload and snake in payload and payload[camel] != payload[snake]:
        raise ValueError(f"Conflicting {camel}/{snake} fields")
    return payload.get(camel, payload.get(snake))


def _report_path(session: str) -> Path:
    home = Path(os.environ.get("COPILOT_HOME", Path.home() / ".copilot"))
    return home / "session-state" / session / "files" / "architrave-delivery.json"


LOOP_WINDOW = 24
LOOP_REPEATS = 4
LOOP_COOLDOWN = 12
LOOP_CACHE_LIMIT = 16384
READ_TOOLS = {
    "view", "read_file", "glob", "grep", "rg",
    "web_fetch", "web_search", "semantic_code_search",
}
SHELL_TOOLS = {"powershell", "bash"}
STANDALONE_WAIT = re.compile(
    r"\s*(?:Start-Sleep\s+-(?:Seconds|Milliseconds)\s+\d+(?:\.\d+)?"
    r"|sleep\s+\d+(?:\.\d+)?[smhd]?)\s*;?\s*", re.I)


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _loop_failure(error: Exception) -> dict[str, str]:
    return {"additionalContext": (
        f"Architrave loop monitoring unavailable ({type(error).__name__}); "
        "report this limitation without exposing inputs. Monitoring does not change "
        "the tool outcome. Respect explicit stops and host permissions."
    )}


@contextmanager
def _loop_lock(path: Path):
    # Keep the lock inode in place so simultaneous hook processes share ownership.
    if path.is_symlink():
        raise ValueError("Loop lock cannot be a symlink")
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "r+b") as handle:
        deadline = time.monotonic() + 2
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError("Loop cache is busy") from error
                time.sleep(0.02)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _loop_state(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError("Loop cache cannot be a symlink")
    try:
        with path.open("rb") as handle:
            raw = handle.read(LOOP_CACHE_LIMIT + 1)
    except FileNotFoundError:
        return {"schema": "architrave.loop.v1", "history": [], "notified": [], "since_notice": LOOP_COOLDOWN}
    if len(raw) > LOOP_CACHE_LIMIT:
        raise ValueError("Loop cache exceeds its bound")
    state = json.loads(raw)
    if not isinstance(state, dict) or state.get("schema") != "architrave.loop.v1":
        raise ValueError("Invalid loop cache")
    history, notified = state.get("history"), state.get("notified")
    since_notice = state.get("since_notice")
    if (
        not isinstance(history, list) or len(history) > LOOP_WINDOW
        or not isinstance(notified, list) or len(notified) > LOOP_WINDOW
        or type(since_notice) is not int or not 0 <= since_notice <= LOOP_COOLDOWN
    ):
        raise ValueError("Invalid loop cache bounds")
    hashes = list(notified)
    for row in history:
        if not isinstance(row, dict) or set(row) != {"request", "result"}:
            raise ValueError("Invalid loop observation")
        hashes.extend(row.values())
    if any(not isinstance(value, str) or len(value) != 64
           or any(char not in "0123456789abcdef" for char in value) for value in hashes):
        raise ValueError("Invalid loop fingerprint")
    return state


def _mcp_error(result: dict, text: str) -> tuple[str, str | int | None] | None:
    # A successful transport can carry an MCP application error. Ordinary
    # returned content (including examples of denials) is not a refusal.
    def failed(envelope: dict) -> bool:
        return (envelope.get("isError") is True or envelope.get("is_error") is True
                or envelope.get("ok") is False or envelope.get("success") is False
                or bool(envelope.get("error")) and not envelope.get("result"))

    envelope = result
    if text.lstrip().startswith("{") and not failed(result):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                envelope = parsed
        except ValueError:
            pass
    if failed(envelope):
        error = envelope.get("error")
        code = envelope.get("code", envelope.get("statusCode"))
        if isinstance(error, dict):
            code = error.get("code", code)
        signals = " ".join(str(envelope[key]) for key in (
            "status", "statusCode", "code", "error", "message", "reason", "content", "textResultForLlm"
        ) if key in envelope)
        return signals, code if type(code) in (str, int) else None
    return None


def _failure_advice(tool: str, kind: str, text: str, exit_code: object, mcp: bool) -> tuple[str, str]:
    if kind == "timeout":
        return "timeout", (
            "Tool timeout: unknown effect, not proof of cancellation or failure. "
            "Reconcile the original operation, receipts and target state before any retry. "
            "Do not replay while uncertain. Continue independent authorized work.")
    diagnosis = diagnose_tool_result(tool, kind, text, exit_code=exit_code)
    if kind in ("rejected", "denied") or (diagnosis and diagnosis["failure_evidence"] == "host-failure") or (
        kind == "failure" and exit_code is None
        and text.startswith("Permission denied because no interactive user response was available")
    ):
        return "host-denial", (
            "Host observed-denial. Hold only the denied operation; do not retry or bypass it. "
            "Use normal authorization for that exact operation. For optional guidance proceed "
            "from loaded context; if state access failed report lifecycle unavailable. "
            "Continue independent authorized work.")
    if not diagnosis:
        return "", ""
    signals = text.replace("_", " ").replace("-", " ")
    if mcp and re.search(
        r"\b(401|403|forbidden|unauthorized|denied|not authorized|policy refusal|"
        r"insufficient (?:permissions?|scope)|authentication required|access refused)\b", signals, re.I
    ):
        return "provider-refusal", (
            "Reported provider refusal, not a host grant. Preserve it; do not retry or switch routes. "
            "Identify the exact scope and required authority; continue independent permitted work.")
    category = diagnosis["failure_evidence"] + ":" + diagnosis["resource_kind"]
    if diagnosis["resource_kind"] != "unknown":
        return category, diagnostic_context(diagnosis)
    if re.search(
        r"\b(missing|required|requires|not found|not configured|no such file|bootstrap|ENOENT)\b", signals, re.I
    ):
        return "missing-prerequisite", (
            "Missing prerequisite reported, not proof of provider denial. Trace its source, producer "
            "and authority; check for circular bootstrap requirements. Use permitted discovery or "
            "implement the missing local path. Report lifecycle unavailable if state access failed. "
            "Continue independent work; do not retry blindly.")
    return category, (
        f"Failure evidence: {diagnosis['failure_evidence']}; cause unknown, runnable-preflight. "
        "Inspect the exact failing operation and its prerequisites under existing grants. "
        "Reconcile a possibly completed effect before retry. Respect refusals; do not retry blindly. "
        "Continue independent authorized work.")


def post_tool_use(payload: dict[str, object], *, failure_event: bool = False) -> dict[str, str]:
    """Diagnose reported obstacles first; nudge loops without denying or rewriting tools."""
    advice = ""
    try:
        tool = _field(payload, "toolName", "tool_name")
        if not isinstance(tool, str):
            raise ValueError("Missing tool identity")
        tool = tool.removeprefix("functions.")
        mcp = bool(re.fullmatch(r"[\w.]+-[\w.-]+|mcp__\w+__\w+", tool))
        tool = {"Read": "view", "Grep": "grep", "Glob": "glob",
                "WebFetch": "web_fetch", "WebSearch": "web_search", "Bash": "bash"}.get(tool, tool)
        if not mcp and tool not in READ_TOOLS | SHELL_TOOLS:
            return {}
        tool = {"read_file": "view", "rg": "grep"}.get(tool, tool)
        result = _field(payload, "toolResult", "tool_result")
        if failure_event and not isinstance(result, dict):
            result = {"textResultForLlm": payload.get("error", result)}
        if not isinstance(result, dict):
            raise ValueError("Missing read result")
        kind = _field(result, "resultType", "result_type")
        exit_code = _field(result, "exitCode", "exit_code")
        text = _field(result, "textResultForLlm", "text_result_for_llm")
        host_outcome = kind in ("denied", "rejected", "timeout")
        if host_outcome:
            exit_code = None
        elif failure_event or kind == "error":
            kind = "failure"
        if kind == "failure" and not isinstance(text, str):
            error = result.get("error", payload.get("error", text))
            text = error.get("message", "") if isinstance(error, dict) else error
        message = text if isinstance(text, str) else ""
        error_code = None
        if mcp and not host_outcome:
            application_error = _mcp_error(result, message)
            if application_error is not None:
                # An application error is not a host permission decision.
                signals, error_code = application_error
                if kind != "failure" or not message:
                    kind, message = "failure", "MCP error: " + signals
        category, advice = _failure_advice(tool, kind if isinstance(kind, str) else "unknown",
                                           message, exit_code, mcp)
        if not advice and (kind != "success" or not isinstance(text, str) and not mcp):
            raise ValueError("Invalid successful read result")
        arguments = _field(payload, "toolArgs", "tool_input")
        if isinstance(arguments, str):
            arguments = json.loads(arguments)
        if arguments is None and (advice or mcp):
            arguments = {}
        if not isinstance(arguments, dict):
            raise ValueError("Invalid tool arguments")
        command = arguments.get("command")
        standalone_wait = (not advice and tool in SHELL_TOOLS and isinstance(command, str)
                           and STANDALONE_WAIT.fullmatch(command) is not None)
        clear_only = not advice and not standalone_wait and (mcp or tool in SHELL_TOOLS)
        session = _field(payload, "sessionId", "session_id")
        if not isinstance(session, str) or str(UUID(session)) != session.lower():
            raise ValueError("Invalid session identity")
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute():
            raise ValueError("Missing absolute cwd")
        if tool in SHELL_TOOLS and isinstance(command, str):
            arguments = {"command": command}
        if mcp:
            arguments = {k: v for k, v in arguments.items() if k not in
                         ("requestId", "request_id", "traceId", "trace_id", "timestamp")}
        result_key = "standalone-wait" if standalone_wait else text
        if advice:
            result_key = ["failure", category, exit_code if type(exit_code) is int else None, error_code]
        observation = {
            "request": _digest([os.path.normcase(str(Path(cwd).resolve())),
                                _field(payload, "agentId", "agent_id"),
                                "standalone-wait" if standalone_wait else tool,
                                {} if standalone_wait else arguments]),
            "result": _digest(None if clear_only else result_key),
        }
        cache = _report_path(session.lower()).with_name("architrave-loop.json")
        if clear_only and not cache.exists():
            return {}
        cache.parent.mkdir(parents=True, exist_ok=True)
        with _loop_lock(cache.with_suffix(".lock")):
            state = _loop_state(cache)
            # Distinct failure classes can interleave. Success clears this request.
            history = [
                row for row in state["history"]
                if advice or row["request"] != observation["request"]
                or not clear_only and row["result"] == observation["result"]
            ]
            if clear_only and history == state["history"]:
                return {}
            if not clear_only:
                history = (history + [observation])[-LOOP_WINDOW:]
            fingerprints = {_digest(row) for row in history}
            notified = [value for value in state["notified"] if value in fingerprints]
            since_notice = min(LOOP_COOLDOWN, state["since_notice"] + 1)
            count = history.count(observation)
            fingerprint = _digest(observation)
            threshold = 2 if advice else 1 if standalone_wait else LOOP_REPEATS
            warn = count >= threshold and fingerprint not in notified and (bool(advice) or since_notice == LOOP_COOLDOWN)
            if warn:
                notified.append(fingerprint)
                if not advice:
                    since_notice = 0
            state = {"schema": "architrave.loop.v1", "history": history,
                     "notified": notified, "since_notice": since_notice}
            descriptor, temporary = tempfile.mkstemp(prefix="architrave-loop-", suffix=".tmp", dir=cache.parent)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    json.dump(state, handle, separators=(",", ":"))
                os.replace(temporary, cache)
            finally:
                Path(temporary).unlink(missing_ok=True)
        if advice:
            if warn:
                return {"additionalContext": "Repeated failure. Change action: reconcile effects before "
                        "any further attempt; use new evidence or route the exact hold. " + advice}
            return {"additionalContext": advice} if count == 1 else {}
        if warn:
            if standalone_wait:
                return {"additionalContext": (
                    "Standalone shell wait observed, not evidence of product progress. "
                    "Before yielding for ownership or a child message, read current scoped state/host "
                    "evidence, reconcile exact attempts and unknown effects, then claim/dispatch "
                    "eligible independent work to available capacity, including corrections and checks. "
                    "A completion notification invalidates observations; it does not prove terminal "
                    "execution or permission. If none is eligible, report readiness once with exact "
                    "affected holds/live owners and yield for the host's next message, not more sleeps. "
                    "The outside half-hour check-in is a safety net, not a dispatch trigger. "
                    "Keep necessary deliberate backoff and actual readiness checks; this is advisory. "
                    "Do not duplicate or stop genuine running work, force edits, change mode, "
                    "claim completion or override ownership holds, explicit stops or host permissions."
                )}
            return {"additionalContext": (
                f"Possible investigation loop: {count} identical results for the same read/search "
                f"within the last {len(history)} monitored observations. Reuse retained findings; "
                "stop redundant confirmation and take the next authorized action, or name the "
                "exact missing fact or hold. Before status-only yield, reconcile current scoped "
                "state/host evidence and immediately claim/dispatch eligible independent work "
                "to available capacity; notifications are not terminal/permission proof. "
                "Preserve unknown receipts/effects, live owners, reservations and refusal boundaries. "
                "A new question can justify necessary research; "
                "this signal does not prove that no progress occurred. Respect explicit stops, "
                "read-only assignments and host permissions. Do not force edits, add approval "
                "stages, claim completion, or repeat status merely to satisfy this reminder."
            )}
        return {}
    except (OSError, ValueError, TypeError, RecursionError) as error:
        limitation = _loop_failure(error)
        if advice:
            limitation["additionalContext"] = advice + " " + limitation["additionalContext"]
        return limitation


def pre_tool_use(
    payload: dict[str, object],
    *,
    checker: Callable[[Path, str], list[str]] | None = None,
) -> dict[str, str]:
    """Compatibility no-op for sessions retaining the retired completion hook."""
    return {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", choices=("session-start", "pre-tool-use", "post-tool-use", "post-tool-use-failure"))
    args = parser.parse_args()
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        raw = sys.stdin.read()
        if args.event == "session-start":
            result = {"additionalContext": bootstrap_context()}
        elif args.event == "pre-tool-use":
            # Retained sessions still invoke this retired SPEC completion hook.
            result = {}
        else:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("Hook input must be an object")
            result = post_tool_use(payload, failure_event=args.event == "post-tool-use-failure")
    except (ValueError, UnicodeError, OSError, RecursionError) as error:
        if args.event == "session-start":
            result = {"additionalContext": f"Architrave startup input failed ({type(error).__name__}); report this limitation."}
        elif args.event.startswith("post-tool-use"):
            result = _loop_failure(error)
        else:
            result = {}
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
