#!/usr/bin/env python3
"""Source-bound completion checks for declared host work, not a second task ledger.

Local logs/artifacts and reviewer declarations are evidence, not tamper-proof
attestations. Provider-specific meaning remains an independent review obligation.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from urllib.parse import unquote, urlparse

import delivery_audit as audit
import gate_runner as gate

SCHEMA = "architrave.delivery.v1"
MAX_JSON = 16 * 1024 * 1024
READ_ONLY_FOLLOWUP = "Read-only follow-up (no new delivery acceptance): "
UNRELATED_FOLLOWUP = "Unrelated follow-up (prior scope remains NOT DELIVERED): "


def session_report_path(session_id: str) -> Path:
    if not isinstance(session_id, str) or not gate.SESSION_UUID.fullmatch(session_id.lower()):
        raise ValueError("a host session UUID is required")
    return gate.session_home() / session_id.lower() / "files" / "architrave-delivery.json"


def file_identity(path: Path) -> dict:
    path = path.expanduser().absolute()
    if path.is_symlink() or any(
        p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())
        for p in (path, *path.parents)
    ):
        raise ValueError("linked evidence paths are not supported")
    if not path.is_file():
        raise ValueError(f"evidence file missing: {path.name}")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return {"path": str(path), "sha256": h.hexdigest()}


def verify_file(value: object) -> None:
    if not isinstance(value, dict) or not isinstance(value.get("path"), str):
        raise ValueError("evidence needs a path and SHA256")
    if not Path(value["path"]).is_absolute():
        raise ValueError("evidence paths must be absolute")
    if not isinstance(value.get("sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", value["sha256"]):
        raise ValueError("evidence SHA256 is missing/invalid")
    if file_identity(Path(value["path"])) != {"path": value["path"], "sha256": value["sha256"]}:
        raise ValueError(f"evidence identity changed: {value['path']}")


def _audit_command(report: dict, *arguments: str) -> str:
    command = [sys.executable, "-B", str(Path(__file__).with_name("gate_runner.py")), "delivery-audit",
               "--repo", report["repo"], "--session", report["session_id"], *arguments]
    return subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)


def _repository_mismatch(report: dict) -> str:
    return (f"delivery repository identity differs; declared repository: {report['repo']}\n"
            "From the declared repository, run:\n" + _audit_command(report, "--check") + "\n"
            "If the withdrawn scope validates, finish its honest non-delivery response from that repository. "
            "This does not rebind the declaration or accept delivery; do not repeat withdrawal from another repository.")


def read_json(path: Path) -> dict:
    file_identity(path)
    if path.stat().st_size > MAX_JSON:
        raise ValueError("delivery JSON exceeds the supported size")
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("delivery JSON must be an object")
    return value


def events(session_id: str, *, strict: bool = False, identity: dict | None = None) -> list[dict]:
    path = session_report_path(session_id).parents[1] / "events.jsonl"
    file_identity(path)
    result = []
    with path.open(encoding="utf-8") as handle:
        if identity is not None:
            info = os.fstat(handle.fileno())
            identity.update(device=str(info.st_dev), inode=str(info.st_ino))
        for line in handle:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                if strict:
                    raise ValueError("host journal contains an incomplete record") from None
                continue  # Concurrent trailing log fragments do not become evidence.
            if strict:
                if (not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]
                        or not isinstance(item.get("type"), str) or not item["type"]
                        or item.get("parentId") is not None and not isinstance(item["parentId"], str)):
                    raise ValueError("host journal contains an unidentified record")
                result.append(item)
            elif isinstance(item, dict) and isinstance(item.get("data"), dict):
                result.append(item)
    return result


def _app_event_data(row: dict) -> dict:
    value = row.get("data")
    return value if isinstance(value, dict) else {}


def app_session_anchor(session_id: str, workspace: str, repository: str) -> dict:
    identity: dict = {}
    rows = events(session_id, strict=True, identity=identity)
    path = session_report_path(session_id).parents[1] / "events.jsonl"
    current = path.stat()
    if identity != {"device": str(current.st_dev), "inode": str(current.st_ino)}:
        raise ValueError("host journal was replaced during observation")
    headers = [row for row in rows if row["type"] == "session.start"]
    if not headers:
        raise ValueError("host journal header is unavailable")
    header = headers[0]
    data = _app_event_data(header)
    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    if (data.get("sessionId") != session_id or context.get("cwd") != workspace
            or context.get("repository") != repository):
        raise ValueError("host journal session/workspace/repository differs")
    return {**identity, "headerId": header["id"], "afterEventId": rows[-1]["id"]}


def app_host_terminal(session_id: str, binding: dict) -> dict:
    required = ("rootClientId", "workerClientId", "taskId", "attemptId", "inputs", "stateRepository",
                "workspace", "repository", "promptSha256", "requestedAt", "nativeToolCallId")
    if not isinstance(binding, dict) or any(not isinstance(binding.get(key), str) or not binding[key] for key in required):
        raise ValueError("exact App request binding is incomplete")
    if not isinstance(binding.get("journal"), dict):
        raise ValueError("host request journal anchor is unavailable")
    identity: dict = {}
    rows = events(session_id, strict=True, identity=identity)
    path = session_report_path(session_id).parents[1] / "events.jsonl"
    info = path.stat()
    anchor = binding["journal"]
    if (identity != {"device": str(info.st_dev), "inode": str(info.st_ino)}
            or any(str(anchor.get(key)) != identity[key] for key in ("device", "inode"))):
        raise ValueError("host journal identity changed")
    headers = [row for row in rows if row["type"] == "session.start"]
    if not headers or headers[0]["id"] != anchor["headerId"]:
        raise ValueError("host journal header changed")
    data = _app_event_data(headers[0])
    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    if (data.get("sessionId") != session_id or context.get("cwd") != binding["workspace"]
            or context.get("repository") != binding["repository"]):
        raise ValueError("host journal binding differs")
    anchors = [i for i, row in enumerate(rows) if row["id"] == anchor.get("afterEventId")]
    if anchor.get("afterEventId") is not None and len(anchors) != 1:
        raise ValueError("host request journal anchor is unavailable or ambiguous")
    window = rows[anchors[0]:] if anchors else rows
    by_id = {row["id"]: row for row in window}
    if len(by_id) != len(window):
        raise ValueError("host journal has duplicate identities")
    prefix = f"Execute only selected lifecycle task {binding['taskId']}, attempt {binding['attemptId']}.\n"
    messages = [row for row in window[1:] if row["type"] == "user.message" and not row.get("agentId")
                and _app_event_data(row).get("source") == f"agent-{binding['rootClientId']}"
                and isinstance(_app_event_data(row).get("content"), str)
                and row["data"]["content"].startswith(prefix)
                and hashlib.sha256(row["data"]["content"].encode()).hexdigest() == binding["promptSha256"]]
    if len(messages) != 1:
        raise ValueError("exact host request is unavailable or ambiguous")
    message = messages[0]
    if message.get("checkpoint"):
        raise ValueError("replayed host request is not current terminal proof")
    if not anchors:
        parent = message.get("parentId")
        previous = [i for i, row in enumerate(rows) if row["id"] == parent]
        if len(previous) != 1 or previous[0] >= rows.index(message):
            raise ValueError("current request ancestry anchor is unavailable")
        window = rows[previous[0]:]
        by_id = {row["id"]: row for row in window}
    received = message["data"]
    content = received["content"]
    marker = content.find('{"stateRepository":')
    if marker < 0:
        raise ValueError("scoped native request payload is unavailable")
    payload, end = json.JSONDecoder().raw_decode(content[marker:])
    expected = {"stateRepository": binding["stateRepository"], "verifiedAppWorkspace": binding["workspace"],
                "reportedRepository": binding["repository"], "canonicalWorkerId": binding["workerClientId"],
                "claimedAttemptId": binding["attemptId"]}
    if (not isinstance(payload, dict) or content[marker + end:].strip()
            or any(payload.get(key) != value for key, value in expected.items())):
        raise ValueError("scoped native request payload differs")
    if "claimedInputs" in payload:
        if payload["claimedInputs"] != binding["inputs"]:
            raise ValueError("scoped native request inputs differ")
    else:
        preclaim = payload.get("observedPreClaimContext")
        tasks = preclaim.get("tasks", []) if isinstance(preclaim, dict) else []
        scoped = [task for task in tasks if isinstance(task, dict) and task.get("id") == binding["taskId"]] if isinstance(tasks, list) else []
        if (len(scoped) != 1 or not isinstance(scoped[0].get("acceptance"), list)
                or not scoped[0]["acceptance"] or any(
                    not isinstance(item, dict) or item.get("inputs") != binding["inputs"]
                    for item in scoped[0]["acceptance"])):
            raise ValueError("legacy scoped native request inputs are unavailable")
    if (any(not isinstance(received.get(key), str) or not received[key] for key in ("messageId", "interactionId"))
            or timestamp(message["timestamp"]) < timestamp(binding["requestedAt"])):
        raise ValueError("host request identity/time is unavailable")
    transformed = received.get("transformedContent")
    wrapper = re.search(r"<cross_session_message>\n(.*?)</cross_session_message>",
                        transformed, re.S) if isinstance(transformed, str) else None
    if (not wrapper or f"from_session_id: {binding['rootClientId']}\n" not in wrapper[1]
            or f"source_tool_call_id: {binding['nativeToolCallId']}\n" not in wrapper[1]):
        raise ValueError("current native request wrapper differs")
    starts = [row for row in window if row["type"] == "assistant.turn_start" and not row.get("agentId")
              and row.get("parentId") == message["id"]
              and _app_event_data(row).get("turnId") == received.get("turnId")
              and _app_event_data(row).get("interactionId") == received["interactionId"]]
    if len(starts) != 1:
        raise ValueError("exact consuming host turn is unavailable or ambiguous")
    barriers = {"session.start", "session.resume", "session.checkpoint", "session.compaction_complete"}
    positions = {row["id"]: i for i, row in enumerate(window)}
    terminals = []
    for terminal in window:
        if (terminal["type"] != "session.task_complete" or terminal.get("agentId")
                or _app_event_data(terminal).get("success") is not True):
            continue
        cursor, chain, seen = terminal, [], set()
        while cursor["id"] != message["id"]:
            if (cursor["id"] in seen or cursor.get("parentId") not in by_id
                    or positions[cursor["parentId"]] >= positions[cursor["id"]]):
                break
            seen.add(cursor["id"])
            chain.append(cursor)
            cursor = by_id[cursor["parentId"]]
        else:
            between = window[1:window.index(terminal) + 1]
            if (timestamp(terminal["timestamp"]) < timestamp(starts[0]["timestamp"])
                    or starts[0]["id"] not in seen or any(row.get("checkpoint") for row in chain)
                    or any(not row.get("agentId") and (row["type"] in barriers or
                           row["type"] == "user.message" and row["id"] != message["id"]) for row in between)):
                continue
            terminals.append(terminal)
    if len(terminals) != 1:
        raise ValueError("unique uninterrupted successful host terminal is unavailable")
    terminal = terminals[0]
    return {"messageEventId": message["id"], "messageId": received["messageId"],
            "turnStartEventId": starts[0]["id"], "interactionId": received["interactionId"],
            "terminalEventId": terminal["id"], "terminalAt": terminal["timestamp"],
            "runtimeSessionId": session_id, "journal": {**identity, "headerId": headers[0]["id"]}}


def timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("observation timestamp is missing")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("observation timestamp has no timezone")
    return parsed


def current_scan(root: Path, report: dict) -> dict:
    return audit.scan(root, base=report["base_sha"], all_files=bool(report.get("all_files")),
                      documents=report.get("document_paths"), reqs=report["reqs"],
                      source_paths=report.get("source_paths"))


def source_evidence(snapshot: dict) -> str:
    """Source/config/docs shared by every outcome, excluding mutable REQ rows."""
    return audit.digest({
        "base_sha": snapshot["base_sha"], "source_files": snapshot["source_files"],
        "documents": snapshot["documents"][1:], "source_paths": snapshot.get("source_paths"),
        "selection": snapshot["selection"],
    })


def owner_cutoff(report: dict, log: list[dict], ids: list[str] | None = None) -> datetime:
    known = {r["event_id"] for r in report["owner_requests"]}
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(item, str) for item in ids)):
        raise ValueError("freshness anchors must be lists of original owner event IDs")
    selected = known if ids is None else set(ids)
    if not selected or not selected <= known:
        raise ValueError("freshness anchors must reference bound original owner events")
    times = [timestamp(e.get("timestamp")) for e in log if e.get("id") in selected]
    if len(times) != len(selected):
        raise ValueError("freshness owner anchors are absent or ambiguous")
    return max(times)


def host_completed(report: dict, log: list[dict]) -> bool:
    if report.get("schema") != SCHEMA or report.get("state") != "sealed" or not report.get("sealed_at"):
        return False
    sealed = timestamp(report["sealed_at"])
    terminal = any(e.get("type") == "session.task_complete"
                   and timestamp(e.get("timestamp")) > sealed for e in log)
    # Merely backdating an unfinished declaration cannot retire it.
    return terminal and not review_errors(report)


def declared_for(root: Path, session_id: str) -> bool:
    path = session_report_path(session_id)
    if not path.exists():
        return False
    report = read_json(path)
    return Path(report["repo"]).resolve() == repository_root(root)


def repository_root(path: Path) -> Path:
    return Path(audit.git(path.resolve(), "rev-parse", "--show-toplevel").decode().strip()).resolve()


def caller_repository(path: Path) -> Path | None:
    """Return the caller's Git root, or None only for a confirmed non-repository folder."""
    path = path.resolve()
    process = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(path), "rev-parse", "--show-toplevel"],
        capture_output=True, env={**os.environ, "LC_ALL": "C", "LANG": "C"},
    )
    if process.returncode == 0:
        return Path(process.stdout.decode().strip()).resolve()
    error = process.stderr.decode("utf-8", errors="replace").strip()
    if (process.returncode == 128 and path.is_dir()
            and error == "fatal: not a git repository (or any of the parent directories): .git"
            and not any(key in os.environ for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"))):
        # A corrupt .git directory can produce the same diagnostic as no repository.
        for parent in (path, *path.parents):
            try:
                (parent / ".git").lstat()
            except FileNotFoundError:
                continue
            break
        else:
            return None
    raise ValueError("git rev-parse failed: " + error)


RELAY_TOOLS = {"create_session": "kickoff", "send_session_message": "message"}
RELAY_HEADER = re.compile(r"\A(?:<current_datetime>[^<\n]*</current_datetime>\s*)?"
                          r"<cross_session_message>\n(.*?)\n</cross_session_message>", re.S)
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
RELAY_SOURCE = re.compile(rf"agent-({UUID})")
DIRECT_OWNER_SOURCES = (None, "", "user", "human")
# The host's own delegation results name the session that received the text.
RELAY_RECIPIENT = {"create_session": re.compile(rf"\(id: ({UUID})\)"),
                   "send_session_message": re.compile(rf"Session ID: ({UUID})\.")}
HOST_SOURCE = re.compile(rf"\bhost:({UUID})\b")
QUOTED = re.compile(r"\u201c([^\u201c\u201d]+)\u201d|\"([^\"\n]+)\"")
MIN_QUOTE_WORDS = 4
BULLET = r"(?:[-*\u2022]|\d+[.)])"
RELAY_UNSUPPORTED = ("relayed owner direction is not verifiable: {}. Quote complete owner sentences or "
                     "cite host:<owner event id>, or bring only a genuinely new decision to the owner; "
                     "no host permission is implied")


def _words(text: str) -> str:
    return " ".join(text.split())


def owner_quotes(text: str) -> list[str]:
    """Quoted passages of at least MIN_QUOTE_WORDS words; backtick literals are not quotes."""
    found = []
    for match in QUOTED.finditer(text):
        quote = _words(match.group(1) or match.group(2))
        if len(quote.split()) >= MIN_QUOTE_WORDS and quote not in found:
            found.append(quote)
    return found


def complete_statement(quote: str, content: str) -> bool:
    """Match verbatim words bounded by sentences, paragraphs or explicit list items."""
    words = quote.split()
    if not words:
        return False
    passage = r"\s+".join(re.escape(word) for word in words)
    for match in re.finditer(passage, content):
        before, after = content[:match.start()], content[match.end():]
        previous_lines, _, line_prefix = before.rpartition("\n")
        starts = (not before.strip()
                  or re.search(r"[.!?]\s+\Z", before)
                  or (not previous_lines.rstrip().endswith((";", ":"))
                      and (re.search(r"\n[^\S\n]*\n[^\S\n]*\Z", before)
                           or re.fullmatch(rf"[^\S\n]*{BULLET}[^\S\n]+", line_prefix))))
        ends = (not after.strip()
                or (words[-1][-1] in ".!?" and after[:1].isspace())
                or re.match(r"[.!?](?=\s|\Z)", after)
                or (words[-1][-1] not in ";:"
                    and re.match(rf"[^\S\n]*\n[^\S\n]*(?:\n|{BULLET}[^\S\n]+)", after)))
        if starts and ends:
            return True
    return False


def choice_record(event: dict, log: list[dict]) -> dict:
    """A host-recorded owner answer to an ask_user question, kept whole.

    Supported evidence: ``human_response.recorded`` with actor ``human_response``
    and responseKind ``ask_user``, tied to one successful ask_user call.
    """
    data = event.get("data") or {}
    response = data.get("response") or {}
    content = response.get("content")
    if (event.get("type") != "human_response.recorded" or data.get("actor") != "human_response"
            or response.get("responseKind") != "ask_user" or not str(data.get("requestId", "")).strip()
            or not isinstance(content, dict) or not content):
        raise ValueError("event is not a host-recorded owner answer")
    start, _ = tool_evidence(data.get("toolCallId"), log)
    if start["data"].get("toolName") != "ask_user":
        raise ValueError("the owner answer is not tied to an ask_user question")
    if sum(e.get("type") == "human_response.recorded" and e["data"].get("toolCallId") == data["toolCallId"]
           for e in log) != 1:
        raise ValueError("the owner answer is ambiguous")
    question = {"message": response.get("message"), "requestedSchema": response.get("requestedSchema")}
    value = {k: event.get(k) for k in ("id", "timestamp", "type")}
    value["data"] = {k: data.get(k) for k in ("requestId", "toolCallId", "actor", "response")}
    return {"reference": {"event_id": event["id"], "sha256": audit.digest(value), "attachments": [],
                          "choice": {"request_id": data["requestId"], "tool_call_id": data["toolCallId"]}},
            "text": "\n".join(answer_words(content)), "question": question,
            "display": {"event_id": event["id"], "question": response.get("message"),
                        "options": response.get("requestedSchema"), "answer": content}}


def answer_words(content: object) -> list[str]:
    """Only text the owner selected or typed; the agent's question and unselected options are context."""
    if isinstance(content, str):
        return [content] if content.strip() else []
    if isinstance(content, dict):
        return [word for value in content.values() for word in answer_words(value)]
    if isinstance(content, list):
        return [word for value in content for word in answer_words(value)]
    return []


def owner_inputs(log: list[dict]) -> list[dict]:
    """Every attributable owner input in a log, in host order: direct messages and confirmed choices.

    Confirmed choices count only in a session no other session coordinates; there an
    answer could have been supplied by an agent, which this host record does not show.
    """
    coordinated = any(e.get("type") == "user.message" and e["data"].get("source") not in DIRECT_OWNER_SOURCES
                      for e in log)
    found = []
    for index, event in enumerate(log):
        try:
            when = timestamp(event.get("timestamp"))
            if event.get("type") == "user.message":
                text = direct_owner_content(event)
                found.append({"id": event["id"], "at": (when, index), "text": text, "event": event})
            elif event.get("type") == "human_response.recorded" and not coordinated:
                record = choice_record(event, log)
                found.append({"id": event["id"], "at": (when, index), "text": record["text"],
                              "event": event, "choice": record})
        except (ValueError, KeyError, TypeError):
            continue
    return found


def state_context(sender_log: list[dict]) -> dict:
    """Canonical state at the coordinator's host-recorded working directory, read-only.

    The coordinator's single ``session.start`` records its ``context.cwd``. Both the
    coordinator's draft preflight and the receiving session read that same place,
    never their own working directory or a sibling store.
    """
    starts = [e for e in sender_log if e.get("type") == "session.start"]
    cwd = (starts[0]["data"].get("context") or {}).get("cwd") if len(starts) == 1 else None
    if not isinstance(cwd, str) or not cwd.strip():
        raise ValueError("the coordinator's working directory is not host-recorded, so its canonical state "
                         "cannot be bound")
    path = Path(cwd)
    if not path.is_dir():
        raise ValueError(f"the coordinator's recorded working directory {cwd} is not readable here, so its "
                         "canonical state cannot be bound")
    root = caller_repository(path)
    if root is None:
        return {"cwd": cwd, "root": None, "state": None}
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
    from lifecycle import StateStore
    store = StateStore(root)
    return {"cwd": cwd, "root": str(root), "state": store.read() if store.selected() else None}


def resolve_owner_sources(text: str, log: list[dict], before: datetime) -> dict:
    """Bind a delegation to complete owner sources sent no later than ``before``.

    Sources are complete quoted owner sentences or ``host:<event id>`` citations of a
    direct owner message or confirmed choice. Only the owner's typed or selected
    words become ``statements``; the agent's question and options are display
    context, and canonical corrections are generated binding notes. Canonical
    corrections of cited scope must carry their owner sources. Other later
    owner input must also be cited: a state citation alone cannot establish
    whether those words affect the relayed direction.
    """
    quotes = owner_quotes(text)
    cited_ids = list(dict.fromkeys(HOST_SOURCE.findall(text)))
    if not quotes and not cited_ids:
        raise ValueError("it quotes or cites no owner instruction (a summary or approval label is not the owner's words)")
    inputs = owner_inputs(log)
    earlier = [item for item in inputs if item["at"][0] <= before]
    cited = {}
    for quote in quotes:
        hits = [item for item in earlier if "choice" not in item and quote in _words(item["text"])]
        if not hits:
            raise ValueError(f"\u201c{quote[:80]}\u201d is not in an earlier direct owner message")
        whole = [item for item in hits if complete_statement(quote, item["text"])]
        if not whole:
            raise ValueError(f"\u201c{quote[:80]}\u201d clips an owner sentence; quote it whole so its "
                             "conditions travel, or cite host:<event id>")
        latest = max(whole, key=lambda item: item["at"])
        cited[latest["id"]] = latest
    for event_id in cited_ids:
        hits = [item for item in earlier if item["id"] == event_id]
        if len(hits) != 1:
            raise ValueError(f"host:{event_id} is not one earlier owner message or confirmed choice in the sender's log")
        cited[event_id] = hits[0]
    for item in cited.values():
        if "choice" in item:
            for later in inputs:
                if (later["at"] > item["at"] and "choice" in later
                        and later["choice"]["question"] == item["choice"]["question"]):
                    raise ValueError(f"host:{item['id']} was superseded by the owner's later answer "
                                     f"host:{later['id']} to the same question")
    context = state_context(log)
    state = context["state"]
    binding = []
    if state:
        by_source = {sid: source["reference"][5:] for sid, source in state["sources"].items()
                     if source.get("kind") == "owner" and str(source.get("reference", "")).startswith("host:")}
        cited_sources = {sid for sid, ref in by_source.items() if ref in cited}
        for correction in state["corrections"]:
            collection, target = correction.get("collection"), correction.get("target")
            row = state.get(collection, {}).get(target)
            if not row or correction.get("kind") == "resolve":
                continue
            origin = set((correction.get("before") or {}).get("source_refs") or [])
            origin |= set((correction.get("before") or {}).get("resolution_sources") or [])
            if not origin & cited_sources:
                continue
            refs = {by_source.get(r) for r in correction.get("source_refs") or []}
            if None in refs or not refs <= set(cited):
                raise ValueError(f"canonical {correction['kind']} of {collection[:-1]} {target} changes the cited "
                                 "direction; cite the owner's correction with it")
            after = correction.get("after") or {}
            if collection == "decisions" and correction["kind"] == "supersede":
                note = f"decision {target} superseded by {after.get('id')}: {after.get('resolution')}"
            else:
                before_row = correction.get("before") or {}
                changes = {k: v for k, v in after.items() if k != "source_refs" and before_row.get(k) != v}
                note = f"{correction['kind']} {collection[:-1]} {target}: {json.dumps(changes, sort_keys=True)}"
            binding.append(f"{note} (owner sources {', '.join('host:' + r for r in sorted(refs))})")
    first = min(item["at"] for item in cited.values())
    missing = [f"host:{item['id']}" for item in inputs if item["at"] > first and item["id"] not in cited]
    if missing:
        subject = (f"later owner input {missing[0]} is not cited; its effect" if len(missing) == 1 else
                   f"later owner inputs {', '.join(missing)} are not cited; their effect")
        raise ValueError(f"{subject} on the cited direction cannot be established from canonical state at the "
                         f"coordinator's recorded working directory {context['cwd']}")
    ordered = sorted(cited.values(), key=lambda item: item["at"])
    return {"owners": [item["choice"]["reference"] if "choice" in item else owner_reference(item["id"], log)
                       for item in ordered],
            "statements": [item["text"] for item in ordered if item["text"]],
            "choices": [item["choice"]["display"] for item in ordered if "choice" in item],
            "binding": binding, "quotes": quotes,
            "state": {"cwd": context["cwd"], "root": context["root"], "selected": state is not None}}


def relay_reference(event: dict, log: list[dict]) -> dict:
    """Bind an agent-relayed message to the owner's complete earlier direction in the sender's log.

    Supported seam: the host sets ``source: agent-<sender>`` and prefixes a
    ``<cross_session_message>`` header naming the sender's delegation tool call.
    The sender's local log must record that exact successful create_session or
    send_session_message text, and the host result must name this session as its
    recipient. One hop only; the relay grants intent scope, never host permission.
    """
    data = event["data"]
    content = data.get("content")
    try:
        match = RELAY_SOURCE.fullmatch(str(data.get("source", "")))
        if (not match or event.get("agentId") or data.get("parentToolCallId")
                or not isinstance(content, str) or not content.strip()):
            raise ValueError("the message is not a host-recorded relay from another session")
        sender = match.group(1)
        header = RELAY_HEADER.match(str(data.get("transformedContent", "")))
        fields = dict(line.split(": ", 1) for line in (header.group(1).splitlines() if header else [])
                      if ": " in line)
        call = fields.get("source_tool_call_id", "")
        if fields.get("from_session_id") != sender or not call.strip():
            raise ValueError("the host relay header does not name the sender and its delegation call")
        starts = [e["data"].get("sessionId") for e in log if e.get("type") == "session.start"]
        if len(starts) != 1 or not starts[0]:
            raise ValueError("this session's host start record is missing, so the recipient is unproven")
        try:
            sender_log = events(sender)
        except (ValueError, OSError) as exc:
            raise ValueError(f"the sender's session log is not available here ({exc})") from None
        start, end = tool_evidence(call, sender_log)
        tool = start["data"].get("toolName")
        arguments = start["data"].get("arguments")
        sent = arguments.get(RELAY_TOOLS.get(tool, "")) if isinstance(arguments, dict) else None
        if isinstance(sent, dict):
            sent = sent.get("prompt")
        if tool not in RELAY_TOOLS or sent != content:
            raise ValueError("the relayed text differs from the sender's recorded delegation")
        result = end["data"].get("result")
        result = result.get("content") if isinstance(result, dict) else result
        named = RELAY_RECIPIENT[tool].findall(str(result or ""))
        if named != [starts[0]]:
            raise ValueError("the host delegation result names a different or no recipient session")
        sent_at = timestamp(start.get("timestamp"))
        if timestamp(event.get("timestamp")) < sent_at:
            raise ValueError("the relay predates its recorded delegation")
        resolved = resolve_owner_sources(content, sender_log, sent_at)
    except ValueError as exc:
        raise ValueError(RELAY_UNSUPPORTED.format(exc)) from None
    value = {k: event.get(k) for k in ("id", "timestamp", "type")}
    value["data"] = {k: data.get(k) for k in ("content", "source")}
    return {"event_id": event["id"], "sha256": audit.digest(value),
            "attachments": [item for owner in resolved["owners"] for item in owner["attachments"]],
            "relay": {"session_id": sender, "tool_call_id": call, "tool": tool, "recipient": starts[0],
                      "owner_requests": resolved["owners"], "excerpts": resolved["quotes"],
                      "statements": resolved["statements"], "choices": resolved["choices"],
                      "binding": resolved["binding"], "state": resolved["state"]}}


def owner_words(reference: dict, event: dict) -> str:
    """Verbatim owner language only: a relay contributes cited owner messages and selected answers,
    never the agent's question, unselected options or generated canonical notes."""
    if "relay" in reference:
        return "\n\n".join(reference["relay"]["statements"])
    return event["data"]["content"]


def direct_owner_content(event: dict) -> str:
    """The owner's typed text of a direct owner message, or ValueError."""
    data = event["data"]
    content = data.get("content")
    if (event.get("type") != "user.message" or event.get("agentId")
            or data.get("parentToolCallId") or data.get("source") not in DIRECT_OWNER_SOURCES
            or not isinstance(content, str) or not content.strip()
            or content.startswith("You have not yet marked the task as complete")):
        raise ValueError("event is not an attributable original owner instruction")
    transformed = str(data.get("transformedContent", ""))
    # The owner typed ``content``. The host appends its own notification/reminder
    # blocks to ``transformedContent`` of genuine owner input; those are not bound,
    # while a relay envelope there still marks a message from another session.
    if (any(marker in content.lower()
            for marker in ("<cross_session_message", "<system_notification", "<system_reminder"))
            or "<cross_session_message" in transformed.lower()):
        raise ValueError("event is not an attributable original owner instruction")
    return content


def owner_reference(event_id: str, log: list[dict], *, relay: bool = False) -> dict:
    """Reference an original owner message; ``relay=True`` also accepts a verified relay.

    The default stays strict for protected approvals that must come from the owner
    in this session.
    """
    matches = [e for e in log if e.get("id") == event_id]
    if len(matches) != 1:
        raise ValueError("original owner event is absent or ambiguous")
    event = matches[0]
    data = event["data"]
    if relay and RELAY_SOURCE.fullmatch(str(data.get("source", ""))):
        return relay_reference(event, log)
    direct_owner_content(event)
    attachments = data.get("attachments") or []
    value = {k: event.get(k) for k in ("id", "timestamp", "type")}
    value["data"] = {k: data.get(k) for k in ("content", "source", "attachments")}
    identities = []
    for item in attachments:
        if not isinstance(item, dict) or item.get("type") != "file" or not isinstance(item.get("path"), str):
            raise ValueError("owner attachment cannot be bound to a local file")
        identities.append(file_identity(Path(item["path"])))
    return {"event_id": event_id, "sha256": audit.digest(value), "attachments": identities}


def tool_evidence(call_id: str, log: list[dict], *, success: bool = True) -> tuple[dict, dict]:
    if not isinstance(call_id, str) or not call_id.strip():
        raise ValueError("tool observation needs a nonempty call identity")
    starts = [e for e in log if e.get("type") == "tool.execution_start"
              and e["data"].get("toolCallId") == call_id]
    ends = [e for e in log if e.get("type") == "tool.execution_complete"
            and e["data"].get("toolCallId") == call_id]
    if len(starts) != 1 or len(ends) != 1 or ends[0]["data"].get("success") is not success:
        raise ValueError("tool observation missing, ambiguous or unsuccessful")
    return starts[0], ends[0]


def strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for child in value.values() for s in strings(child)]
    if isinstance(value, list):
        return [s for child in value for s in strings(child)]
    return []


def child_session(session_id: str, log: list[dict]) -> bool:
    for event in log:
        data = event["data"]
        if (event.get("type") == "tool.execution_start"
                and data.get("toolName") in {"create_session", "open_pr_session", "open_issue_session", "fork_session"}):
            try:
                _, result = tool_evidence(data.get("toolCallId"), log)
            except ValueError:
                continue
            if re.search(r"\b" + re.escape(session_id) + r"\b",
                         " ".join(strings(result["data"].get("result")))):
                return True
    return False


def first_source_edit(root: Path, log: list[dict], after: datetime, *, include_ledger: bool = False) -> datetime | None:
    config = gate.load_config(root) if (root / "architrave.config.json").exists() else {}
    ledger = (root / config.get("requirements", "SPEC.md")).resolve()
    edits = []
    for event in log:
        data = event["data"]
        if event.get("type") != "tool.execution_start" or data.get("toolName") not in {"apply_patch", "edit", "create"}:
            continue
        when = timestamp(event.get("timestamp"))
        if when < after:
            continue
        args = data.get("arguments")
        paths = []
        if data["toolName"] == "apply_patch":
            raw = args if isinstance(args, str) else (args or {}).get("patch", "")
            paths = re.findall(r"(?m)^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", raw)
        elif isinstance(args, dict) and isinstance(args.get("path"), str):
            paths = [args["path"]]
        for value in paths:
            value = value.strip()
            path = (root / value).resolve()
            if include_ledger or path != ledger:
                # Tool events do not record the originating cwd, so a relative
                # target cannot be placed outside this repository; fail closed.
                if path.is_relative_to(root) or not Path(value).is_absolute():
                    edits.append(when)
    return min(edits) if edits else None

def observation_errors(expected: dict, observed: object) -> list[str]:
    """Relational checks, not a claim that arbitrary adapter prose is authentic."""
    if not isinstance(observed, dict):
        return ["required outcome has no observation"]
    errors = []
    if observed.get("kind") != expected.get("kind") or observed.get("outcome") != "passed":
        errors.append("observed kind/outcome does not satisfy the required outcome")
    kind = expected.get("kind")
    if kind == "integration":
        for key in ("entrypoint", "provider", "target"):
            if not isinstance(expected.get(key), str) or not expected[key].strip():
                errors.append(f"required integration {key} is missing")
            elif observed.get(key) != expected[key]:
                errors.append(f"integration {key} differs from the original expectation")
        if observed.get("enabled") is not True or observed.get("provider_invoked") is not True:
            errors.append("required integration was disabled or not invoked")
        if observed.get("result_mode") != "fresh":
            errors.append("substitute/replayed/readback output is not fresh execution")
        run = observed.get("run_id")
        if not isinstance(run, str) or not run.strip() or any(
            observed.get(key) != run for key in ("provider_run_id", "result_run_id")
        ):
            errors.append("entrypoint, provider and result must join to the same run")
        try:
            verify_file(observed.get("effective_config"))
        except (ValueError, OSError) as exc:
            errors.append(f"effective configuration is not bound: {exc}")
    elif kind == "visual":
        if (not observed.get("consumer") or not isinstance(observed.get("width"), int)
                or isinstance(observed.get("width"), bool) or observed["width"] <= 0):
            errors.append("rendered consumer and actual width are required")
        if observed.get("rendered") is not True or observed.get("reference_compared") is not True:
            errors.append("source/XML/asset counts do not prove rendered-reference acceptance")
        if observed.get("coverage_checked") is not True:
            errors.append("component/content coverage is not established by image counts")
        for key in ("consumer", "width"):
            if key in expected and observed.get(key) != expected[key]:
                errors.append(f"visual {key} differs from the intended reading surface")
    elif kind != "source":
        errors.append("unknown outcome kind; use source, integration or visual")
    return errors


def board_errors(value: object, report: dict, log: list[dict]) -> list[str]:
    if not isinstance(value, dict):
        return ["non-trivial work requires an opened and observed scoped board"]
    try:
        cutoff = owner_cutoff(report, log, report.get("board_owner_event_ids"))
        if value.get("unavailable") is True:
            if not isinstance(value.get("reason"), str) or not value["reason"].strip():
                raise ValueError("unavailable board needs its explicit reason")
            if value.get("displayed") is not False:
                raise ValueError("unavailable board cannot claim displayed success")
            if value.get("basis") == "host-tool-absent":
                # Absence cannot be proved by calling a nonexistent tool. This
                # is an explicit limitation covered by the mandatory digest-bound
                # review, not a machine-verified display or a permission grant.
                if not isinstance(value.get("capability_observation"), str) or not value["capability_observation"].strip():
                    raise ValueError("host-tool absence needs its reported capability observation")
                return []
            failed, _ = tool_evidence(value["tool_error_call_id"], log, success=False)
            if failed["data"].get("toolName") not in {"open_canvas", "list_canvas_capabilities"}:
                raise ValueError("board unavailability must be a failed canvas capability/open observation")
            if timestamp(failed.get("timestamp")) < cutoff:
                raise ValueError("board unavailability predates the current owner scope")
            return []
        opened, _ = tool_evidence(value["open_call_id"], log)
        read, result = tool_evidence(value["read_call_id"], log)
        oa, ra = opened["data"].get("arguments"), read["data"].get("arguments")
        if (opened["data"].get("toolName") != "open_canvas"
                or read["data"].get("toolName") != "invoke_canvas_action"
                or not isinstance(oa, dict) or not isinstance(ra, dict)
                or oa.get("canvasId") != "browser" or ra.get("actionName") != "read_page"
                or oa.get("instanceId") != ra.get("instanceId")):
            raise ValueError("board needs matching successful browser open/read calls")
        url = urlparse((oa.get("input") or {}).get("url", ""))
        if url.scheme != "file" or url.netloc not in ("", "localhost"):
            raise ValueError("board observation currently supports local file browser canvases only")
        native = unquote(url.path)
        if os.name == "nt" and re.match(r"^/[A-Za-z]:", native):
            native = native[1:]
        path = Path(native).resolve()
        expected = session_report_path(report["session_id"]).parent / "program-board.html"
        if path != expected.resolve():
            raise ValueError("board path does not belong to this session")
        text = path.read_text(encoding="utf-8")
        observed = json.dumps(result["data"].get("result", {}), ensure_ascii=False)
        if any(not re.search(r"\b" + re.escape(rid) + r"\b", text)
               or not re.search(r"\b" + re.escape(rid) + r"\b", observed) for rid in report["reqs"]):
            raise ValueError("board scope/observation does not cover this task's requirements")
        _, read_end = tool_evidence(value["read_call_id"], log)
        opened_at = timestamp(opened.get("timestamp"))
        read_at = timestamp(read_end.get("timestamp"))
        if opened_at > timestamp(read.get("timestamp")):
            raise ValueError("board read precedes open")
        if timestamp(read.get("timestamp")) < cutoff:
            raise ValueError("board observation predates the current owner scope")
        first_edit = first_source_edit(Path(report["repo"]), log, cutoff)
        if first_edit is not None and read_at > first_edit:
            raise ValueError("board was not observed before the first recorded source edit")
        if report.get("sealed_at") and read_at > timestamp(report["sealed_at"]):
            raise ValueError("board startup occurred after source was sealed")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return [f"board: {exc}"]
    return []


def report_digest(report: dict) -> str:
    return audit.digest({k: v for k, v in report.items() if k != "review"})


def review_errors(report: dict) -> list[str]:
    review = report.get("review")
    if not isinstance(review, dict) or not isinstance(review.get("session_id"), str):
        return ["independent delivery review is missing"]
    if review["session_id"] == report["session_id"]:
        return ["delivery reviewer must differ from the implementing session"]
    sha = report_digest(report)
    if review.get("sha256") != sha:
        return ["review binds different delivery bytes"]
    verified, reason = gate.review_session(review["session_id"], "PASS", subject=sha)
    if verified != "verified":
        return [f"review is not verified: {reason or verified}"]
    try:
        log = events(review["session_id"])
    except (ValueError, OSError) as exc:
        return [f"review log unavailable: {exc}"]
    pattern = re.compile(r"(?m)^\s*Delivery digest:\s*" + re.escape(sha) + r"\s*$")
    for event in log:
        data = event["data"]
        if event.get("type") == "session.task_complete":
            text = data.get("summary", "")
        elif event.get("type") == "tool.execution_start" and data.get("toolName") == "send_session_message":
            text = (data.get("arguments") or {}).get("message", "")
        else:
            continue
        if isinstance(text, str) and gate.ruling(text) == "PASS" and pattern.search(text):
            return []
    return ["reviewer's actual report does not bind this delivery digest"]


def owner_permits(row: dict, owners: list[dict], log: list[dict]) -> bool:
    """A protected substitute/fixture needs the bound owner's own complete words, not just an event ID.

    For a relay only its verified owner statements count, never coordinator text,
    an agent question, an unselected option or a generated canonical note.
    """
    quote = row.get("owner_quote")
    bound = [r for r in owners if r["event_id"] == row.get("owner_event_id")]
    if not isinstance(quote, str) or len(bound) != 1:
        return False
    event = next((e for e in log if e.get("id") == bound[0]["event_id"]), None)
    quote = _words(quote)
    return bool(event and quote and complete_statement(quote, owner_words(bound[0], event)))


def check_report(root: Path, report: dict, *, require_review: bool = True) -> list[str]:
    errors = []
    try:
        if report.get("schema") != SCHEMA or Path(report["repo"]).resolve() != root.resolve():
            raise ValueError("delivery schema/repository identity differs")
        session_id = report["session_id"]
        session_report_path(session_id)
        if report.get("state") != "sealed":
            errors.append("delivery is not sealed")
        reqs = report.get("reqs")
        if not isinstance(reqs, list) or not reqs or not all(isinstance(r, str) for r in reqs):
            raise ValueError("explicit delivery requirement scope is missing")
        current = current_scan(root, report)
        if current["requirements"] != report.get("original_requirements"):
            errors.append("requirements/acceptance changed since owner-bound intake; explicitly re-declare corrections")
        if not isinstance(report.get("audit"), dict) or current["source_sha256"] != report["audit"].get("source_sha256"):
            errors.append("source/config/document inventory changed since delivery capture")
        log = events(session_id)
        owners = report.get("owner_requests")
        if not isinstance(owners, list) or not owners:
            raise ValueError("original owner references are missing")
        for reference in owners:
            if owner_reference(reference["event_id"], log, relay=True) != reference:
                errors.append("original owner reference or attachment changed")
        anchors = report.get("owner_anchors")
        if anchors is not None and (not isinstance(anchors, dict) or set(anchors) != set(reqs)):
            raise ValueError("every requirement needs its owner freshness anchor")
        for reference in report.get("references", []):
            verify_file(reference)
        errors.extend(board_errors(report.get("board"), report, log))
        findings = {r["id"]: r for r in current["findings"]}
        dispositions = report.get("dispositions", {})
        if not isinstance(dispositions, dict) or set(dispositions) != set(findings):
            errors.append("every current candidate needs a disposition; unknown/stale candidates are not accepted")
        else:
            for key, row in dispositions.items():
                if (not isinstance(row, dict) or row.get("decision") not in
                        {"existing", "not-substitute", "owner-requested"}
                        or any(not isinstance(row.get(k), str) or not row[k].strip()
                               for k in ("purpose", "reachability", "effective_state", "reason"))):
                    errors.append("candidate has unresolved purpose/reachability/effective state")
                elif row["decision"] == "owner-requested" and not owner_permits(row, owners, log):
                    errors.append("candidate permission is not bound to a complete verbatim quote of an "
                                  "original owner reference")
        expected = report.get("expected", {})
        observations = report.get("observations", {})
        if not isinstance(expected, dict) or set(expected) != set(reqs):
            errors.append("every requirement needs an explicit expected outcome")
        elif not isinstance(observations, dict) or set(observations) != set(reqs):
            errors.append("every requirement needs an outcome observation")
        else:
            for rid in reqs:
                if not isinstance(expected[rid], dict):
                    errors.append(f"{rid}: malformed expected outcome")
                    continue
                errors.extend(f"{rid}: {error}" for error in observation_errors(expected[rid], observations[rid]))
                if expected[rid].get("kind") == "visual" and expected[rid].get("reference_required") is True:
                    if not report.get("references") and not any(r.get("attachments") for r in owners):
                        errors.append(f"{rid}: requested visual reference is not preserved")
                row = observations[rid]
                if not isinstance(row, dict):
                    continue
                try:
                    proof = row.get("proof")
                    verify_file(proof)
                    observed_sid = row.get("session_id", session_id)
                    if observed_sid != session_id and not child_session(observed_sid, log):
                        raise ValueError("observation is neither this session nor a recorded child")
                    observed_log = log if observed_sid == session_id else events(observed_sid)
                    start, end = tool_evidence(row["tool_call_id"], observed_log)
                    cutoff = owner_cutoff(report, log, anchors[rid] if anchors is not None else None)
                    if rid in report.get("proof_after", {}):
                        cutoff = max(cutoff, timestamp(report["proof_after"][rid]))
                    if timestamp(start.get("timestamp")) < cutoff:
                        errors.append(f"{rid}: earlier tool results cannot establish this task's fresh acceptance")
                    if timestamp(end.get("timestamp")) < timestamp(start.get("timestamp")):
                        errors.append(f"{rid}: observation ends before its invocation")
                    output = " ".join(strings(end["data"].get("result")))
                    if proof["sha256"].lower() not in output.lower():
                        raise ValueError("proof digest is absent from the cited tool result")
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    errors.append(f"{rid}: proof inspection blocked: {exc}")
                if not isinstance(row.get("meaning"), str) or not row["meaning"].strip():
                    errors.append(f"{rid}: observed proof needs its bounded meaning")
        if require_review:
            errors.extend(review_errors(report))
            config = gate.load_config(root) if (root / "architrave.config.json").exists() else {}
            path, error = gate.requirements_path(root, config.get("requirements", "SPEC.md"))
            if error:
                errors.append(error)
            else:
                rows, _, parse_errors = gate.parse_requirements(path.read_text(encoding="utf-8-sig"), set(reqs))
                errors.extend(parse_errors)
                errors.extend(f"{rid}: code is not ready" for rid in reqs
                              if rows.get(rid, {}).get("status", "").lower() not in gate.REQ_CODE_READY)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        errors.append(f"delivery inspection blocked: {exc}")
    return errors


def terminal_summary(report: dict) -> str:
    terminal = report["terminal"]
    return (f"Architrave {terminal['kind']}: NOT DELIVERED; no requirements accepted by this termination.\n"
            f"Reason: {terminal['reason']}\n"
            f"Evidence digest: {audit.digest(terminal['evidence'])}\n"
            f"Source digest: {terminal['source_sha256']}")


def terminal_errors(root: Path, report: dict) -> list[str]:
    try:
        if report.get("schema") != SCHEMA or Path(report["repo"]).resolve() != root.resolve():
            raise ValueError("terminal repository/schema mismatch")
        terminal = report["terminal"]
        if report.get("state") != "paused" or terminal["kind"] not in {"blocked", "waiting", "handoff"}:
            raise ValueError("unknown non-delivery terminal state")
        if (not isinstance(terminal["reason"], str) or not terminal["reason"].strip()
                or "\n" in terminal["reason"] or "\r" in terminal["reason"]):
            raise ValueError("non-delivery reason must be one nonempty line")
        timestamp(terminal["recorded_at"])
        if not isinstance(terminal["evidence"], list) or not terminal["evidence"]:
            raise ValueError("non-delivery termination needs actual evidence")
        for evidence in terminal["evidence"]:
            try:
                verify_file(evidence)
            except ValueError as exc:
                saved = session_report_path(report["session_id"]).parent / "<new-immutable-evidence-copy>"
                raise ValueError(
                    f"{exc}\nRecovery requires a newer, distinct original owner message addressing this scope. "
                    "From the declared repository, amend with its actual event ID:\n"
                    + _audit_command(report, "--amend", "--request", "<newer-owner-event-id>")
                    + f"\nThen make a new immutable saved copy under {saved.parent} and record a fresh pause:\n"
                    + _audit_command(report, "--pause", terminal["kind"], "--reason", terminal["reason"],
                                     "--evidence", str(saved))
                    + "\nUse the newly printed summary. Resume, another pause or completion-summary cannot rebind "
                    "changed evidence; do not edit report hashes or restore old bytes to bypass this denial."
                ) from exc
        log = events(report["session_id"])
        if not report["owner_requests"]:
            raise ValueError("original owner references are missing")
        for reference in report["owner_requests"]:
            if owner_reference(reference["event_id"], log, relay=True) != reference:
                raise ValueError("terminal owner reference changed")
        for reference in report.get("references", []):
            verify_file(reference)
        current = current_scan(root, report)
        if current["requirements"] != report["original_requirements"]:
            raise ValueError("requirements changed; amend against an original owner instruction")
        if current["source_sha256"] != terminal["source_sha256"]:
            raise ValueError("source changed after pause; deliberately resume or amend the scope")
    except (ValueError, KeyError, OSError, TypeError) as exc:
        return [f"non-delivery inspection blocked: {exc}"]
    return []


def paused_completion_time(report: dict, log: list[dict]) -> datetime | None:
    if report.get("schema") != SCHEMA or report.get("state") != "paused":
        return None
    declared = Path(report["repo"])
    if not declared.is_absolute() or repository_root(declared) != declared.resolve():
        raise ValueError("paused declaration repository identity differs")
    reqs = report["reqs"]
    if (not isinstance(reqs, list) or not reqs
            or any(not isinstance(rid, str) or not re.fullmatch(r"REQ-[A-Za-z0-9_.-]+", rid) for rid in reqs)
            or len(set(reqs)) != len(reqs)
            or set(report["original_requirements"]["requirements"]) != set(reqs)):
        raise ValueError("paused declaration requirement scope is malformed")
    owners = report["owner_requests"]
    if not isinstance(owners, list) or not owners:
        raise ValueError("paused declaration original owner bindings are missing")
    owner_ids = set()
    evidence = []
    for owner in owners:
        if (not isinstance(owner, dict) or not isinstance(owner.get("event_id"), str)
                or not owner["event_id"].strip() or owner["event_id"] in owner_ids
                or not isinstance(owner.get("sha256"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", owner["sha256"])
                or not isinstance(owner.get("attachments"), list)):
            raise ValueError("paused declaration original owner binding is malformed")
        owner_ids.add(owner["event_id"])
        evidence.extend(owner["attachments"])
    terminal = report["terminal"]
    if terminal["kind"] not in {"blocked", "waiting", "handoff"}:
        raise ValueError("unknown non-delivery terminal state")
    if (not isinstance(terminal["reason"], str) or not terminal["reason"].strip()
            or "\n" in terminal["reason"] or "\r" in terminal["reason"]
            or any(not isinstance(terminal.get(key), str)
                   or not re.fullmatch(r"[a-f0-9]{64}", terminal[key])
                   for key in ("source_sha256", "prior_digest"))
            or not isinstance(terminal["evidence"], list) or not terminal["evidence"]):
        raise ValueError("paused declaration terminal binding is malformed")
    evidence.extend(terminal["evidence"])
    # Validate immutable identities without rehashing mutable historical files.
    for item in evidence:
        if (not isinstance(item, dict) or not isinstance(item.get("path"), str)
                or not Path(item["path"]).is_absolute() or not isinstance(item.get("sha256"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])):
            raise ValueError("paused declaration evidence identity is malformed")
    recorded = timestamp(terminal["recorded_at"])
    summary = terminal_summary(report)
    completed = [
        timestamp(event.get("timestamp")) for event in log
        if event.get("type") == "session.task_complete"
        and event["data"].get("summary") == summary
        and timestamp(event.get("timestamp")) > recorded
    ]
    return min(completed) if completed else None


def check_session(root: Path, session_id: str, *, allow_withdrawal: bool = True,
                  completion_hook: bool = False, completion_summary: str | None = None) -> list[str]:
    try:
        report = read_json(session_report_path(session_id))
        if report.get("session_id") != session_id.lower():
            return ["delivery session identity differs"]
        root = caller_repository(root) if completion_hook else repository_root(root)
        declared = Path(report["repo"]).resolve()
        completed = None
        if completion_hook and allow_withdrawal and report.get("state") == "paused":
            log = events(session_id)
            completed = paused_completion_time(report, log)
            if completed is None:
                # The host cwd can be the coordinator's repo, while the
                # explicitly declared work and handoff belong to another repo.
                if repository_root(declared) != declared:
                    return [_repository_mismatch(report)]
                errors = terminal_errors(declared, report)
                if completion_summary != terminal_summary(report):
                    errors.append("paused completion must use the exact non-delivery summary printed by --pause "
                                  "or --completion-summary")
                return errors
        # Retirement is tied to reviewed evidence and a real host completion,
        # not to the repository from which a later read-only turn is closed.
        elif completion_hook and allow_withdrawal and host_completed(report, events(session_id)):
            log = events(session_id)
            completed = min(timestamp(e.get("timestamp")) for e in log
                            if e.get("type") == "session.task_complete"
                            and timestamp(e.get("timestamp")) > timestamp(report["sealed_at"]))
        elif declared != root:
            return [_repository_mismatch(report)]
        elif report.get("state") == "withdrawn":
            errors = withdrawal_errors(root, report)
            return errors if allow_withdrawal or errors else ["scope was withdrawn; no delivery acceptance is claimed"]
        elif report.get("state") == "paused":
            errors = terminal_errors(root, report)
            if not allow_withdrawal:
                errors.append("scope is paused; no delivery acceptance is claimed")
            return errors
        if completed is not None:
            if any(first_source_edit(target, log, completed, include_ledger=True) is not None
                   for target in {root, declared} - {None}):
                return ["new source edits after host completion require a new owner-bound scope"]
            if not isinstance(completion_summary, str) or not completion_summary.strip():
                return ["retired follow-up completion requires a nonempty summary; "
                        "no new delivery acceptance is claimed"]
            return []
        return check_report(root, report)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return [f"delivery inspection blocked: {exc}"]


def newer_requests(report: dict, event_ids: list[str], log: list[dict]) -> list[dict]:
    if not event_ids:
        raise ValueError("a newer original --request event is required")
    known = {r["event_id"] for r in report["owner_requests"]}
    cutoff = max(timestamp(e.get("timestamp")) for e in log if e.get("id") in known)
    additions = [owner_reference(event_id, log, relay=True) for event_id in event_ids]
    for reference in additions:
        event = next(e for e in log if e.get("id") == reference["event_id"])
        if reference["event_id"] in known or timestamp(event.get("timestamp")) <= cutoff:
            raise ValueError("a newer, distinct owner instruction is required")
    return additions


def withdrawal_errors(root: Path, report: dict, *, fresh: bool = True) -> list[str]:
    try:
        if report.get("schema") != SCHEMA or Path(report["repo"]).resolve() != root.resolve():
            raise ValueError("withdrawal repository/schema mismatch")
        reference = report["withdrawal"]["owner_request"]
        log = events(report["session_id"])
        if owner_reference(reference["event_id"], log, relay=True) != reference:
            raise ValueError("withdrawal owner reference changed")
        event = next(e for e in log if e.get("id") == reference["event_id"])
        quote = report["withdrawal"]["quote"]
        if not isinstance(quote, str) or not quote.strip() or quote not in owner_words(reference, event):
            raise ValueError("withdrawal quotation is not in the original owner instruction")
        if fresh:
            current = current_scan(root, report)
            if current["source_sha256"] != report["withdrawal"]["source_sha256"]:
                raise ValueError("source or requirements changed after withdrawal; prepare a new scope")
    except (ValueError, KeyError, OSError, TypeError, StopIteration) as exc:
        return [f"withdrawal inspection blocked: {exc}"]
    return []


def write_report(path: Path, report: dict, *, create: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        file_identity(path)
    if create:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
            handle.write("\n")
    else:
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as handle:
                json.dump(report, handle, indent=2)
                handle.write("\n")
            temporary.replace(path)
        finally:
            if temporary.exists():
                temporary.unlink()


def relay_command(args) -> int:
    """Read-only: does a relay (received, or a coordinator's draft) carry complete owner direction?"""
    try:
        sid = (args.session or os.environ.get("COPILOT_AGENT_SESSION_ID", "")).lower()
        session_report_path(sid)
        log = events(sid)
        if bool(args.draft) == bool(args.request):
            raise ValueError("--relay-check needs exactly one of --draft <file> or --request <relay-event-id>")
        if args.draft:
            text = Path(args.draft).read_text(encoding="utf-8-sig")
            try:
                relay = resolve_owner_sources(text, log, datetime.now(timezone.utc))
            except ValueError as exc:
                raise ValueError(RELAY_UNSUPPORTED.format(exc)) from None
            relay["owner_requests"] = relay["owners"]
        else:
            if len(args.request) != 1:
                raise ValueError("--relay-check verifies one --request at a time")
            reference = owner_reference(args.request[0], log, relay=True)
            relay = reference.get("relay")
            if relay is None:
                print("delivery-audit: OWNER direct original owner message in this session; "
                      "no relay to verify and no host permission implied")
                return 0
    except (ValueError, OSError, KeyError, TypeError, UnicodeError) as exc:
        print(f"delivery-audit: BLOCK - {exc}", file=sys.stderr)
        return 2
    owners, state = relay["owner_requests"], relay["state"]
    print(f"delivery-audit: RELAY-VERIFIED {len(owners)} complete owner source(s) "
          f"{', '.join(o['event_id'] for o in owners)}; other delegation text remains sender guidance; "
          "host permissions are separate and unchanged")
    for statement in relay["statements"]:
        print("OWNER " + statement.replace("\n", "\n      "))
    for choice in relay["choices"]:
        print(f"CONTEXT host:{choice['event_id']} agent question {json.dumps(choice['question'])}; "
              f"options {json.dumps(choice['options'], sort_keys=True)}; "
              f"selected {json.dumps(choice['answer'], sort_keys=True, ensure_ascii=False)}")
    for note in relay["binding"]:
        print("BINDING canonical correction " + note)
    print(f"STATE {state['root']} at coordinator working directory {state['cwd']}" if state["selected"] else
          f"STATE none selected at coordinator working directory {state['cwd']}; no canonical correction is "
          "visible to this check")
    return 0


def session_command(args) -> int:
    try:
        sid = (args.session or os.environ.get("COPILOT_AGENT_SESSION_ID", "")).lower()
        path = session_report_path(sid)
        root = Path(args.repo).resolve()
        if args.prepare:
            reqs = list(dict.fromkeys(r.strip().upper() for r in (args.reqs or "").split(",") if r.strip()))
            if not reqs or not args.request or not args.source:
                raise ValueError("--prepare requires --reqs, explicit --source paths and original --request event IDs")
            snapshot = audit.scan(root, base=args.base, all_files=args.all_files,
                                  documents=args.document, reqs=reqs, source_paths=args.source)
            log = events(sid)
            if path.exists():
                prior = read_json(path)
                if prior.get("session_id") != sid:
                    raise ValueError("delivery session identity differs")
                if prior.get("state") == "withdrawn":
                    retired = not withdrawal_errors(root, prior, fresh=False)
                elif prior.get("state") == "paused":
                    retired = (paused_completion_time(prior, log) is not None
                               or not terminal_errors(Path(prior["repo"]).resolve(), prior))
                else:
                    retired = host_completed(prior, log)
                if not retired:
                    raise ValueError("active declaration exists; use --amend or --withdraw with a newer owner instruction")
                newer_requests(prior, args.request, log)
                archive = path.with_name(f"architrave-delivery-{report_digest(prior)}.json")
                # Preserve the old report before starting the next task.
                with archive.open("xb") as handle:
                    handle.write(path.read_bytes())
                path.unlink()
            report = {
                "schema": SCHEMA, "state": "prepared", "session_id": sid, "repo": str(root),
                "prepared_at": datetime.now(timezone.utc).isoformat(),
                "reqs": reqs, "base_sha": snapshot["base_sha"], "all_files": args.all_files,
                "document_paths": args.document,
                "source_paths": snapshot["source_paths"],
                "original_requirements": snapshot["requirements"],
                "owner_requests": [owner_reference(event_id, log, relay=True) for event_id in args.request],
                "owner_anchors": {rid: list(args.request) for rid in reqs},
                "board_owner_event_ids": list(args.request),
                "references": [file_identity(Path(name)) for name in args.reference or []],
                "expected": {rid: {"kind": "unclassified"} for rid in reqs},
                "audit": snapshot, "board": None, "dispositions": {}, "observations": {}, "review": None,
            }
            write_report(path, report, create=True)
            print(f"delivery-audit: PREPARED {path}")
            print("Set expected source/integration/visual outcomes from the owner request before implementing; "
                  "open/read the scoped program board. This grants no new operation permission.")
            print("Intake source is bound; after source changes, seal before recording fresh acceptance observations.")
            return 0
        report = read_json(path)
        if report.get("schema") != SCHEMA or report["session_id"] != sid:
            raise ValueError("declared delivery belongs to another repository/session")
        if Path(report["repo"]).resolve() != root:
            raise ValueError(_repository_mismatch(report))
        if args.completion_summary:
            log = events(sid)
            summary = None
            if report.get("state") == "paused" and paused_completion_time(report, log) is not None:
                summary = (UNRELATED_FOLLOWUP
                           + "The prior scope remains NOT DELIVERED; this follow-up accepts no requirements.")
            elif host_completed(report, log):
                summary = READ_ONLY_FOLLOWUP + "No new delivery acceptance is claimed by this follow-up."
            errors = (check_session(Path.cwd(), sid, completion_hook=True, completion_summary=summary)
                      if summary is not None else terminal_errors(root, report))
            if errors:
                raise ValueError("; ".join(errors))
            print(summary if summary is not None else terminal_summary(report))
            return 0
        if (args.seal or args.pause) and host_completed(report, events(sid)):
            raise ValueError("host-completed work needs a new owner-bound --prepare or --amend")
        if args.pause:
            if report.get("state") not in {"prepared", "sealed"}:
                raise ValueError("only active work may pause; use --resume before another transition")
            if not args.reason or not args.evidence:
                raise ValueError("--pause requires --reason and actual --evidence file paths")
            current = current_scan(root, report)
            report["terminal"] = {
                "kind": args.pause, "reason": args.reason,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "evidence": [file_identity(Path(name)) for name in args.evidence],
                "source_sha256": current["source_sha256"], "prior_digest": report_digest(report),
            }
            report["state"] = "paused"
            report["review"] = None
            errors = terminal_errors(root, report)
            if errors:
                raise ValueError("; ".join(errors))
            write_report(path, report)
            print(terminal_summary(report))
            return 0
        if args.resume:
            errors = terminal_errors(root, report)
            if errors:
                raise ValueError("; ".join(errors))
            report.setdefault("terminal_history", []).append(report.pop("terminal"))
            report["state"] = "prepared"
            report["review"] = None
            write_report(path, report)
            print("delivery-audit: RESUMED unchanged scope; not delivery acceptance or new authority")
            return 0
        if args.withdraw:
            log = events(sid)
            additions = newer_requests(report, args.request or [], log)
            if len(additions) != 1 or not isinstance(args.reason, str) or not args.reason.strip():
                raise ValueError("--withdraw needs one newer --request and a verbatim --reason quotation")
            event = next(e for e in log if e.get("id") == additions[0]["event_id"])
            if args.reason not in owner_words(additions[0], event):
                raise ValueError("withdrawal reason must quote the original owner instruction")
            current = current_scan(root, report)
            prior_digest = report_digest(report)
            prior_bytes = path.read_bytes()
            report["state"] = "withdrawn"
            report["owner_requests"].extend(additions)
            report["withdrawal"] = {
                "owner_request": additions[0], "quote": args.reason,
                "prior_digest": prior_digest, "source_sha256": current["source_sha256"],
            }
            errors = withdrawal_errors(root, report)
            if errors:
                raise ValueError("; ".join(errors))
            archive = path.with_name(f"architrave-delivery-{prior_digest}.json")
            with archive.open("xb") as handle:
                handle.write(prior_bytes)
            write_report(path, report)
            print("delivery-audit: WITHDRAWN by referenced owner instruction; not delivery acceptance")
            return 0
        if args.amend:
            if report.get("state") == "withdrawn":
                raise ValueError("withdrawn work needs a new owner-bound --prepare")
            log = events(sid)
            known = {r["event_id"] for r in report["owner_requests"]}
            additions = newer_requests(report, args.request or [], log)
            reqs = list(dict.fromkeys(r.strip().upper() for r in args.reqs.split(",") if r.strip())) if args.reqs else report["reqs"]
            removed = sorted(set(report["reqs"]) - set(reqs))
            explicit_drop = {r.strip().upper() for r in (args.drop or "").split(",") if r.strip()}
            if set(removed) != explicit_drop:
                raise ValueError("--amend must explicitly name exactly the removed requirements with --drop")
            documents = args.document if args.document is not None else report.get("document_paths")
            paths = args.source if args.source is not None else report.get("source_paths")
            current = audit.scan(root, base=report["base_sha"], all_files=bool(report.get("all_files")),
                                 documents=documents, reqs=reqs, source_paths=paths)
            prior_digest = report_digest(report)
            def contract_for(contract, rid):
                return {"requirement": contract["requirements"].get(rid),
                        "corrections": [c for c in contract["corrections"]
                                        if rid in re.findall(r"REQ-[A-Za-z0-9_.-]+", c["target"])
                                        or c["target"].strip().lower() == "all"]}

            changed = [rid for rid in reqs if contract_for(current["requirements"], rid)
                       != contract_for(report["original_requirements"], rid)]
            same_sources = (isinstance(report.get("audit"), dict)
                            and source_evidence(current) == source_evidence(report["audit"])
                            and not args.reference)
            preserved = set(reqs) & set(report["reqs"]) - set(changed) if same_sources else set()
            anchors = report.get("owner_anchors", {rid: sorted(known) for rid in report["reqs"]})
            new_ids = [r["event_id"] for r in additions]
            board_unchanged = (reqs == report["reqs"] and not changed
                               and current.get("source_paths") == report.get("source_paths")
                               and documents == report.get("document_paths"))
            report.setdefault("history", []).append({
                "sha256": prior_digest, "requirements": report["original_requirements"],
                "owner_event_ids": sorted(known),
                "dropped_reqs": removed, "changed_reqs": changed,
                "source_paths": report.get("source_paths"), "document_paths": report.get("document_paths"),
                "preserved_reqs": sorted(preserved),
            })
            if not board_unchanged:
                report["board"] = None
            report["board_owner_event_ids"] = (report.get("board_owner_event_ids", sorted(known))
                                                if board_unchanged else new_ids)
            old_observations = report.get("observations", {})
            captured_at = datetime.now(timezone.utc).isoformat()
            proof_after = report.get("proof_after", {})
            report.update(state="prepared", prepared_at=datetime.now(timezone.utc).isoformat(),
                          reqs=reqs, original_requirements=current["requirements"], document_paths=documents,
                          owner_requests=report["owner_requests"] + additions,
                          owner_anchors={rid: anchors[rid] if rid in preserved else new_ids for rid in reqs},
                          proof_after={rid: proof_after[rid] if rid in preserved else captured_at
                                       for rid in reqs if rid not in preserved or rid in proof_after},
                          expected={rid: report["expected"][rid] if rid in preserved else {"kind": "unclassified"}
                                    for rid in reqs},
                          audit=current,
                          dispositions={key: value for key, value in report.get("dispositions", {}).items()
                                        if key in {row["id"] for row in current["findings"]}},
                          observations={rid: old_observations[rid] for rid in preserved if rid in old_observations},
                          review=None)
            if paths is not None:
                report["source_paths"] = current["source_paths"]
            if "terminal" in report:
                report.setdefault("terminal_history", []).append(report.pop("terminal"))
            report.pop("sealed_at", None)
            report["references"].extend(file_identity(Path(name)) for name in args.reference or [])
            write_report(path, report)
            print(f"delivery-audit: AMENDED {path}; previous scope retained, aggregate acceptance cleared")
            print(f"Scope diff: dropped={removed}; changed={changed}; preserved={sorted(preserved)}; current={reqs}")
            print(f"Delivery digest: {report_digest(report)}")
            return 0
        if args.seal:
            if report.get("state") not in {"prepared", "sealed"}:
                raise ValueError("inactive work needs explicit --resume or a new owner-bound --prepare")
            current = current_scan(root, report)
            if current["requirements"] != report["original_requirements"]:
                raise ValueError("requirements changed; preserve the intake and re-declare against actual owner corrections")
            if (not isinstance(report.get("audit"), dict)
                    or source_evidence(current) != source_evidence(report["audit"])):
                # Re-sealing must not launder a successful run from older source.
                report["observations"] = {}
                report["proof_after"] = {rid: datetime.now(timezone.utc).isoformat() for rid in report["reqs"]}
                print("delivery-audit: source changed; re-observe outcomes after this capture")
            report["audit"] = current
            report["state"] = "sealed"
            report["sealed_at"] = datetime.now(timezone.utc).isoformat()
            report["review"] = None
            write_report(path, report)
            print(f"delivery-audit: SEALED {path}; {len(current['findings'])} candidates require disposition")
            print("Sealing source does not accept the task. Record observations/dispositions and obtain a digest-bound review.")
            return 0
        errors = (terminal_errors(root, report) + ["scope is paused; not delivery acceptance"]
                  if report.get("state") == "paused" else
                  withdrawal_errors(root, report) if report.get("state") == "withdrawn"
                  else check_report(root, report))
        for error in errors:
            print(f"BLOCK delivery: {error}")
        print(f"Delivery digest: {report_digest(report)}")
        label = "WITHDRAWN (not delivery acceptance)" if report.get("state") == "withdrawn" else "PASS (declared scope only)"
        print("delivery-audit: BLOCK" if errors else "delivery-audit: " + label)
        return 2 if errors else 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"delivery-audit: BLOCK - {exc}", file=sys.stderr)
        return 2
