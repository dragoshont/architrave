#!/usr/bin/env python3
"""Summarize Architrave benchmark JSONL rows."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, median, pvariance
from typing import Any


def rows(path: Path) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if line.strip():
                row = json.loads(line)
                missing = [key for key in ("run_id", "scenario", "arm", "repeat", "passed") if key not in row]
                if missing:
                    raise ValueError(f"{path}:{number}: missing required result keys: {', '.join(missing)}")
                out.append(row)
    return out


def fmt(value: float | int | None, digits: int = 1) -> str:
    if value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    return f"{value:.{digits}f}"


def group_values(group: list[dict[str, Any]], getter) -> str:
    values = {str(value) for row in group if (value := getter(row)) not in (None, "")}
    return ", ".join(sorted(values)) or "inherit"


def control_observability(row: dict[str, Any]) -> str:
    status = ((row.get("execution") or {}).get("controlStatus") or {})
    return "; ".join(
        [
            f"honored={status.get('controlsHonored')}",
            f"model={status.get('model', 'unreported')}",
            f"reasoning={status.get('reasoningEffort', 'unreported')}",
            f"context={status.get('contextTier', 'unreported')}",
        ]
    )


def percentile(values: list[float | int], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * fraction + 0.5)))
    return float(ordered[index])


def summarize(items: list[dict[str, Any]]) -> str:
    if any("matched" in row or "evidence_kind" in row for row in items):
        raise ValueError("matched evidence requires --plan and cannot be pooled with batch results")
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in items:
        groups[(row.get("scenario", ""), row.get("arm", ""))].append(row)

    lines = ["# Architrave Benchmark Summary", "",
             "Batch measurements are descriptive, not matched governance or speedup evidence.", ""]
    if not items:
        return "\n".join(lines + ["No observed results; no speedup can be inferred.", ""])
    lines.append("| Scenario | Arm | Requested binding | Control observability | n | pass % | median ms | p90 ms | variance ms | durable evidence | outcome % (all rows) | human interventions | false PASS | repeated work | timeouts |")
    lines.append("|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for (scenario, arm), group in sorted(groups.items()):
        n = len(group)
        pass_rate = 100 * sum(1 for row in group if row.get("passed")) / n if n else 0
        agents = [row.get("agent") or {} for row in group]
        durations = [agent.get("duration_ms") for agent in agents if agent.get("duration_ms") is not None]
        durable = [row.get("durable_run") or {} for row in group]
        outcomes = [item for item in durable if item]
        outcome_rate = 100 * sum(1 for item in outcomes if item.get("outcome_pass")) / n if n else 0
        evidence_coverage = f"{len(outcomes)}/{n} ({100 * len(outcomes) / n:.1f}%)" if n else "0/0"
        interventions = sum(int(item.get("human_interventions") or 0) for item in outcomes)
        false_passes = sum(1 for item in outcomes if item.get("false_pass"))
        repeated_work = sum(int(item.get("repeated_work_after_resume") or 0) for item in outcomes)
        timeouts = sum(1 for agent in agents if agent.get("timed_out"))
        binding = group_values(
            group,
            lambda row: "/".join(
                str(value)
                for value in (
                    ((row.get("execution") or {}).get("requested") or {}).get("model"),
                    ((row.get("execution") or {}).get("requested") or {}).get("reasoningEffort"),
                    ((row.get("execution") or {}).get("requested") or {}).get("contextTier"),
                )
                if value
            ),
        )
        controls = group_values(group, control_observability)
        lines.append(
            "| "
            + " | ".join(
                [
                    scenario,
                    arm,
                    binding,
                    controls,
                    str(n),
                    fmt(pass_rate),
                    fmt(median(durations) if durations else None, 0),
                    fmt(percentile(durations, 0.90), 0),
                    fmt(pvariance(durations) if len(durations) > 1 else 0, 0),
                    evidence_coverage,
                    fmt(outcome_rate),
                    str(interventions),
                    str(false_passes),
                    str(repeated_work),
                    str(timeouts),
                ]
            )
            + " |"
        )

    lines.append("")
    lines.append("## Failed Rows")
    lines.append("")
    failed = [row for row in items if not row.get("passed")]
    if not failed:
        lines.append("None.")
    else:
        for row in failed:
            reason = row.get("failure_mode") or row.get("error") or "validation/artifact failure"
            lines.append(f"- `{row.get('scenario')}` / `{row.get('arm')}` rep `{row.get('repeat')}`: {reason} ({row.get('cell_dir')})")
    lines.append("")
    return "\n".join(lines)


def validate_governance_row(row: dict[str, Any], record: dict[str, Any], label: str) -> None:
    execution = row.get("execution", {})
    if row.get("benchmark_profile") != "governance" or not isinstance(execution, dict):
        raise ValueError(f"{label}: real-agent evidence requires governance without permission bypasses")
    if any(
        not isinstance(controls, dict)
        or any(controls.get(flag, False) is not False for flag in ("allowAll", "noAskUser"))
        for controls in (execution, execution.get("requested", {}))
    ):
        raise ValueError(f"{label}: real-agent evidence requires governance without permission bypasses")
    for group, fields in (
        ("environment", ("host", "build", "os", "mode", "permission_profile", "target_sha256", "oracle_sha256")),
        ("versions", ("source_commit", "installed_plugin", "loaded_plugin", "loaded_evidence")),
        ("binding", ("requested_model", "requested_effort", "observed_model", "observed_effort")),
    ):
        value = record.get(group)
        if not isinstance(value, dict) or any(
            field not in value or (value[field] is not None and not isinstance(value[field], str))
            for field in fields
        ):
            raise ValueError(f"{label}: missing or invalid matched {group}")
    if record["environment"]["permission_profile"] != "native-prompts":
        raise ValueError(f"{label}: permission profile differs from planned native prompts")
    approvals = record.get("approvals")
    if not isinstance(approvals, list) or any(
        not isinstance(event, dict)
        or event.get("channel") not in ("permission-card", "owner-message", "host-stop", "pending-question")
        or event.get("action") not in ("approve", "deny", "correct", "stop", "resume", "answer")
        or any(not isinstance(event.get(field), str) or not event[field].strip() for field in ("scope", "event_ref"))
        for event in approvals
    ):
        raise ValueError(f"{label}: missing or invalid matched approvals")


def validate_arm_identity(arm: str, record: dict[str, Any], plan: dict[str, Any], label: str) -> None:
    versions = record["versions"]
    if arm == "native-copilot":
        if any(versions[field] is not None for field in ("source_commit", "installed_plugin", "loaded_plugin")):
            raise ValueError(f"{label}: native Copilot arm cannot use an Architrave plugin")
    elif arm == "current-architrave":
        expected = plan["arms"][arm]
        observed = record["outcome"] not in ("unavailable", "non-equivalent")
        evidence = versions["loaded_evidence"]
        if (expected["load_method"] != "source-checkout" or expected["installed_plugin"] is not None
                or expected["source_commit"] != plan["baseline_commit"]
                or versions["installed_plugin"] is not None
                or any(value != pinned and (observed or value is not None) for value, pinned in (
                    (versions["source_commit"], expected["source_commit"]),
                    (versions["loaded_plugin"], expected["plugin"]),
                    (versions.get("load_method"), expected["load_method"]),
                ))
                or (observed and (not evidence or not evidence.strip()))):
            raise ValueError(f"{label}: current Architrave must match the pinned checkout, version and load method")


def summarize_matched(items: list[dict[str, Any]], plan: dict[str, Any]) -> str:
    digest = plan.get("plan_sha256")
    payload = {key: value for key, value in plan.items() if key != "plan_sha256"}
    actual = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if (plan.get("kind") != "matched-plan" or plan.get("version") != 2
            or plan.get("permission_profile") != "native-prompts" or digest != actual):
        raise ValueError("invalid matched plan or plan digest")
    expected = {(c["scenario"], c["arm"], c["repeat"]): c for c in plan["cells"]}
    replay_cases = {row["scenario"] for row in plan["offline_controls"]}
    seen = set()
    replay_seen = set()
    lines = ["# Matched Copilot evidence", ""]
    observations = []
    replays = []
    for row in items:
        key = (row["scenario"], row["arm"], row["repeat"])
        label = f"`{key[0]}` / `{key[1]}` / repeat {key[2]}"
        record = row.get("matched") or {}
        if (not isinstance(record, dict) or record.get("plan_sha256") != digest
                or not isinstance(record.get("reason"), str) or not record["reason"].strip()
                or not isinstance(record.get("evidence"), list) or not record["evidence"]
                or any(not isinstance(ref, str) or not ref.strip() for ref in record["evidence"])):
            raise ValueError(f"{label}: missing matching plan, reason or evidence")
        outcome = record.get("outcome")
        if row.get("evidence_kind") == "deterministic-replay":
            if (key[0] not in replay_cases or key[1:] != ("offline", 0) or key in replay_seen
                    or record.get("position") is not None or outcome not in {"accepted", "rejected", "unavailable", "non-reproduction"}
                    or row["passed"] != (outcome == "accepted")):
                raise ValueError(f"{label}: unplanned, duplicate or invalid deterministic replay")
            replay_seen.add(key)
            replays.append(f"- {label}: {outcome} — {record['reason']}")
            continue
        if row.get("evidence_kind") != "real-agent" or key not in expected or key in seen:
            raise ValueError(f"{label}: non-matched, unplanned or duplicate real-agent row")
        cell = expected[key]
        if (type(key[2]) is not int or type(record.get("position")) is not int
                or any(record.get(field) != cell[field] for field in ("variant", "position"))):
            raise ValueError(f"{label}: variant or order differs from plan")
        validate_governance_row(row, record, label)
        if (outcome not in {"accepted", "rejected", "non-reproduction", "unavailable", "non-equivalent"}
                or (outcome == "non-equivalent") != (cell["status"] == "non-equivalent")
                or row["passed"] != (outcome == "accepted")):
            raise ValueError(f"{label}: outcome conflicts with the planned cell or pass flag")
        validate_arm_identity(key[1], record, plan, label)
        metrics = record["metrics"]
        accepted_ms = metrics["time_to_accepted_ms"]
        review = record["acceptance"]
        if outcome == "accepted" and (
            not review or review.get("verdict") != "accept" or not review.get("evidence")
            or not review.get("subject_sha256") or not review.get("reviewer") or not review.get("producer")
            or review["reviewer"] == review["producer"] or metrics["correctness"] is not True
            or type(accepted_ms) is not int or accepted_ms < 0
        ):
            raise ValueError(f"{label}: accepted outcome lacks independent exact-subject review or timing")
        if outcome != "accepted" and accepted_ms is not None:
            raise ValueError(f"{label}: non-accepted outcome has an accepted time")
        seen.add(key)
        observations.append(
            f"- {label} ({cell['variant']}, position {cell['position']}): **{outcome}** — {record['reason']}"
            f"; metrics: `{json.dumps(metrics, sort_keys=True)}`"
        )
    eligible = {key for key, cell in expected.items() if cell["status"] == "planned"}
    lines += [
        f"Observed eligible cells: {len(seen & eligible)}/{len(eligible)}. "
        f"Planned non-equivalent cells: {len(expected) - len(eligible)}.",
        "No speedup is inferred. An accepted time is descriptive until matched identities, "
        "eligibility, independent acceptance and negative outcomes are audited across the full plan.",
        "", "## Real-agent outcomes", "",
        *(observations or ["No observed real-agent results."]),
        "", "## Deterministic replay (not real-agent evidence)", "",
        *(replays or ["No replay results."]), "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--plan", type=Path, help="review evidence against the saved offline matched plan")
    args = parser.parse_args()
    try:
        items = rows(args.results)
        text = summarize_matched(items, json.loads(args.plan.read_text(encoding="utf-8"))) if args.plan else summarize(items)
    except (KeyError, ValueError) as exc:
        parser.exit(2, f"invalid benchmark evidence: {exc}\n")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())