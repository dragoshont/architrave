#!/usr/bin/env python3
"""Matched neutral #97 cases against an unchanged source, not a real-agent benchmark."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

BASELINE = "c45e89c90f9d18323edbfc5c92d0b888b73711ec"
BASELINE_TREE = "7c23154f2ee90f2fa7cb2fbd5da87e256374476e"
NOW = "2026-12-27T17:00:00Z"
ORACLE = {**{f"ready-{i:02}": ("ready_to_qualify", "qualify") for i in range(10)},
          "missing": ("implementation_needed", "work"),
          "unknown": ("unknown_prerequisite", "preflight"),
          "unavailable": ("blocked", None),
          "denied": ("blocked", None),
          "integration": ("integration_review_pending", "integrate"),
          "dependent": ("integration_review_pending", None),
          "stale": ("implementation_needed", "reevaluate"),
          "running": ("running", None),
          "cancelled": ("held", None),
          "uncertain": ("held", None),
          "verified": ("verified_complete", None)}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def trial(source: Path):
    sys.path.insert(0, str(source / "harness"))
    spec = importlib.util.spec_from_file_location("classification_cases", source / "scripts/test-lifecycle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    case = module.Lifecycle()
    case.setUp()
    trace, unsupported = [], []
    begun = time.perf_counter()

    def observe(payload):
        try:
            case.command("observe_prerequisite", payload)
        except module.StateError as error:
            if error.code != "OPERATION":
                raise
            unsupported.append({"operation": "observe_prerequisite", "criterion": payload["criterion_id"],
                                "code": error.code})

    def written(tid, *, integrated=True):
        aid = "written-" + tid
        case.claim(tid, aid)
        case.result(aid, identity=case.identity("tree:" + tid))
        case.observation("completed", aid=aid)
        if integrated:
            case.operation("op-" + tid, "integrate", aid=aid)
            case.observe_operation("succeeded", oid="op-" + tid)
            case.command("integrate_candidate", dict(attempt_id=aid, operation_id="op-" + tid, checks=[]))
        return aid

    try:
        for tid in ORACLE:
            case.request(tid)
        for tid in list(ORACLE)[:10] + ["unknown", "unavailable", "denied", "stale"]:
            written(tid)
        written("integration", integrated=False)
        case.correction("dependent", {"depends_on": ["integration"]})
        case.correction("criterion-stale", {"expected": "Revised original acceptance"}, collection="criteria")
        case.correction("denied", {"activation": "explicit_owner_direction"})
        case.candidate("verified", "accepted-verified", "tree:verified")
        case.claim("running", "running-owner")
        command = dict(project_id="project", command_id="duplicate-start",
                       expected_revision=case.store.read()["revision"], operation="claim_task",
                       payload=dict(id="cancelled-owner", task_id="cancelled", worker="worker", host="host:fixture"))
        first = case.store.apply(command)
        duplicate = case.store.apply(command)
        assert first == duplicate
        case.command("request_stop", dict(attempt_id="cancelled-owner"))
        case.observation("cancelled", aid="cancelled-owner", ack=True)
        case.claim("uncertain", "uncertain-owner")
        case.operation("uncertain-effect", aid="uncertain-owner")
        case.observation("failed", aid="uncertain-owner")
        for tid, status in (("unknown", "unknown"), ("unavailable", "unavailable"), ("denied", "denied")):
            payload = dict(criterion_id="criterion-" + tid, status=status, evidence={
                "unknown": "Health inspection not yet run", "unavailable": "Configured dependency absent in fixture",
                "denied": "Owner prohibits the exact protected comparison"}[tid],
                reference="fixture:observation-" + tid, observed_at=NOW)
            if status == "unknown":
                payload["preflight"] = dict(action="Read fixture-health.txt only", grant_ref="owner")
            else:
                payload.update(owner="owner:" + tid, release_condition={
                    "unavailable": "Configured dependency health reports available",
                    "denied": "Owner and host authorize exactly the protected comparison"}[tid])
            observe(payload)
        view = module.snapshot(case.store.read(), now=NOW)
        if "runnable_actions" in view:
            actions = {item["task_id"]: item["kind"] for item in view["runnable_actions"]}
        else:
            actions = {task["id"]: "reevaluate" if task["progress"] == "Code ready" else "work"
                       for task in view["tasks"] if not task["holds"] and task["readiness"] != "current"}
        tasks = {task["id"]: task for task in view["tasks"]}
        # No classification is invented for the old implementation; its actual proposed actions are scored.
        false_blocker = [tid for tid, (_, expected) in ORACLE.items() if expected and tid not in actions]
        false_ready = [tid for tid, actual in actions.items() if ORACLE[tid][1] is None
                       or actual != ORACLE[tid][1]]
        classifications = {tid: task.get("classification", "unreported") for tid, task in tasks.items()}
        mismatches = [tid for tid, (expected, _) in ORACLE.items()
                      if classifications[tid] != expected]
        snapshot_seconds = time.perf_counter() - begun
        verified_before = [tid for tid, task in tasks.items() if task["readiness"] == "current"
                           and task["acceptance"] and all(c["qualification"]["status"] == "pass"
                                                        for c in task["acceptance"])]
        completed, latencies = [], []
        for tid in list(ORACLE)[:10]:
            if actions.get(tid) != "qualify":
                continue
            started = time.perf_counter()
            case.command("claim_task", dict(id="check-" + tid, task_id=tid, worker="qualifier", host="fixture:check",
                                            read_only=True, purpose="qualification"))
            subprocess.run([sys.executable, "-c", "assert sum(range(5)) == 10"], check=True,
                           capture_output=True, text=True)
            case.checked_proof("actual-check-" + tid, "written-" + tid, name="neutral-required-oracle")
            case.observation("completed", aid="check-" + tid)
            case.command("select_output", dict(task_id=tid, attempt_id="written-" + tid,
                                              checks=["actual-check-" + tid]))
            task = module.snapshot(case.store.read(), now=NOW, task_ids=[tid])["tasks"][0]
            assert task["classification"] == "verified_complete"
            elapsed = time.perf_counter() - started
            latencies.append(elapsed)
            completed.append(tid)
            trace.append({"task": tid, "admission": "observed StateStore claim", "oracle": "sum(range(5)) == 10",
                          "process_exit": 0, "classification": task["classification"], "seconds": elapsed})
        reclassified = None
        if actions.get("unknown") == "preflight":
            (case.root / "fixture-health.txt").write_text("available\n", encoding="utf-8")
            case.command("claim_task", dict(id="health-reader", task_id="unknown", worker="reader", host="fixture:reader",
                                            read_only=True, purpose="preflight"))
            assert (case.root / "fixture-health.txt").read_text(encoding="utf-8") == "available\n"
            case.command("observe_prerequisite", dict(criterion_id="criterion-unknown", status="available",
                         evidence="Observed fixture-health.txt reports available", reference="fixture:health-read",
                         observed_at=NOW, attempt_id="health-reader"), worker="reader")
            case.observation("completed", aid="health-reader")
            reclassified = module.snapshot(case.store.read(), now=NOW, task_ids=["unknown"])["tasks"][0]["classification"]
            assert reclassified == "ready_to_qualify"
        elapsed = time.perf_counter() - begun
        return dict(case_oracle_sha256=digest(ORACLE), input="identical case definitions, criteria, graph and permission policy",
                    false_blockers=len(false_blocker), false_blocker_tasks=false_blocker,
                    false_ready=len(false_ready), false_ready_tasks=false_ready,
                    classification_mismatches=mismatches, classifications=classifications,
                    proposed_actions=actions, ready_to_start_observed=len(actions),
                    verified_results_before=verified_before, newly_verified_fixture_results=completed,
                    ready_to_start_observation_seconds=snapshot_seconds, fixture_elapsed_seconds=elapsed,
                    time_to_verified_fixture_result_seconds=latencies,
                    fixture_completion_per_second=len(completed) / elapsed,
                    unsupported_observation_commands=unsupported, preflight_reclassification=reclassified,
                    duplicate_claim_receipt_identical=first == duplicate, trace=trace,
                    limits="Actual Python/StateStore fixture execution only; NOW is synthetic. No host workers, paid calls, "
                           "real-agent throughput, installed-product acceptance or elapsed-time gate.")
    finally:
        case.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--matched-original", type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    if args.matched_original:
        def arm(source):
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--source", str(source)],
                                    capture_output=True, text=True, check=True)
            return json.loads(result.stdout)
        original, corrected = arm(args.matched_original), arm(args.source)
        assert original["case_oracle_sha256"] == corrected["case_oracle_sha256"]
        assert not corrected["classification_mismatches"], corrected
        assert corrected["false_blockers"] == corrected["false_ready"] == 0, corrected
        assert len(corrected["newly_verified_fixture_results"]) == 10, corrected
        output = dict(baseline_head=BASELINE, baseline_tree=BASELINE_TREE, original=original, corrected=corrected)
    else:
        output = trial(args.source)
    rendered = json.dumps(output, indent=2, sort_keys=True) + "\n"
    if args.evidence:
        args.evidence.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
