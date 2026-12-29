#!/usr/bin/env python3
"""#93 neutral 25-case interruption regression; real local checkers, no agent benchmark."""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = Path(__file__).resolve()
preparser = argparse.ArgumentParser(add_help=False)
preparser.add_argument("--source", type=Path, default=SCRIPT.parents[1])
options, remaining = preparser.parse_known_args()
SOURCE = options.source.resolve()
sys.path.insert(0, str(SOURCE / "harness"))
from lifecycle import StateError, StateStore, evidence_applicability, inputs, qualification
from architrave_runtime import RunStore, RuntimeFailure
from platform_launch import configured_recipe

BASELINE = "c45e89c90f9d18323edbfc5c92d0b888b73711ec"
CASE_COUNT = 25
INTERRUPT_AFTER = 10


def sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else
                          json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def apply(store, operation, payload, *, command_id=None):
    state = store.read()
    command = dict(project_id=state["project_id"], expected_revision=state["revision"], operation=operation,
                   command_id=command_id or f"fixture-{state['revision']}-{operation}", payload=payload)
    return command, store.apply(command)


def candidate(store, root, tid, aid):
    apply(store, "claim_task", dict(id=aid, task_id=tid, worker="fixture-worker", host="fixture:local"))
    artifact = root / "integrated" / (tid + ".py")
    artifact.parent.mkdir(exist_ok=True)
    original = (root / "input.py").read_bytes()
    artifact.write_bytes(original)
    identity = dict(candidate="sha256:" + sha(original), source="fixture-input:" + sha(original),
                    base="pinned-neutral-gate-input", check_inputs=inputs(store.read(), tid))
    apply(store, "record_result", dict(attempt_id=aid, artifact=identity["candidate"],
                                     summary="Actual local copy of pinned checker input", identity=identity))
    apply(store, "observe_attempt", dict(attempt_id=aid, activity="completed", stop_acknowledged=False,
                                        reference="fixture:copy-readback:" + sha(artifact.read_bytes()), observed_at=now()))
    apply(store, "record_operation", dict(id="integrate-" + aid, attempt_id=aid, target="fixture:" + tid,
                                        action="integrate", grant_ref="fixture-local-copy", artifact=identity["candidate"],
                                        identity=identity))
    apply(store, "observe_operation", dict(id="integrate-" + aid, outcome="succeeded", reconciliation=False,
                                         reference="fixture:observed-copy:" + sha(artifact.read_bytes()),
                                         identity=identity, observed_at=now()))
    apply(store, "integrate_candidate", dict(attempt_id=aid, operation_id="integrate-" + aid, checks=[]))
    return identity


def make_fixture(root, count=CASE_COUNT):
    store = StateStore(root)
    store.initialize("checker-receipts")
    apply(store, "record_source", dict(id="owner", kind="owner", reference="fixture:authorized-neutral-case",
        excerpt="Check local pinned input and lifecycle receipts; do not touch external services.", available=True))
    tids = [f"case-{i:02}" for i in range(count)] + ["independent", "integration", "denied", "uncertain"]
    tasks, criteria = [], []
    for tid in tids:
        cid = "criterion-" + tid
        tasks.append(dict(id=tid, goal_id="goal", title="Verify " + tid, source_refs=["owner"], depends_on=[],
                          criteria=[cid], progress="", disposition="active", activation="automatic",
                          paths=["integrated/" + tid + ".py"]))
        criteria.append(dict(id=cid, task_id=tid, expected="Current pinned input and exact applicable receipts for " + tid,
                             source_refs=["owner"], kind="integration" if tid == "integration" else "runtime"))
    apply(store, "record_request", dict(goal=dict(id="goal", outcome="Qualified pinned neutral checker receipts",
                                                source_refs=["owner"], disposition="active"),
                                      tasks=tasks, criteria=criteria, constraints=[]))
    raw = (SOURCE / "gates/gate_runner.py").read_bytes()
    (root / "input.py").write_bytes(raw)
    (root / "oracle.py").write_bytes(SCRIPT.read_bytes())
    git = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "-C", str(root)]
    subprocess.run([*git, "init", "-q"], check=True, capture_output=True)
    subprocess.run([*git, "add", "input.py", "oracle.py"], check=True, capture_output=True)
    subprocess.run([*git, "commit", "-qm", "Pinned neutral checker inputs"], check=True, capture_output=True)
    entries = []
    for tid in tids[:-2]:
        aid = "written-" + tid
        identity = candidate(store, root, tid, aid)
        entries.append(dict(task=tid, criterion="criterion-" + tid, subject=aid, identity=identity,
                            expected_inputs=inputs(store.read(), tid, "criterion-" + tid), input_sha256=sha(raw)))
    manifest = dict(root=str(root), cases=entries[:count], independent=entries[count],
                    integration=entries[count + 1], count=count,
                    oracle="Read actual pinned input and verify canonical current subject, receipt and criterion bindings",
                    budget="No recipe elapsed cap; same configured checker and cancellation policy in both arms",
                    input_sha256=sha(raw))
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return store, path


def entry_for(manifest, key):
    return manifest[key] if key in {"independent", "integration"} else manifest["cases"][int(key)]


def oracle(path, key):
    manifest = json.loads(path.read_text())
    store = StateStore(manifest["root"])
    state = store.read()
    entries = manifest["cases"] if key == "all" else [entry_for(manifest, key)]
    for entry in entries:
        tid, aid = entry["task"], entry["subject"]
        subject = state["attempts"][aid]
        assert subject["activity"] == "completed" and subject["stop"] == "none" and subject["integrated"]
        assert subject["result"]["identity"] == entry["identity"]
        assert inputs(state, tid, entry["criterion"]) == entry["expected_inputs"]
        assert sha((Path(manifest["root"]) / "integrated" / (tid + ".py")).read_bytes()) == entry["input_sha256"]
        operation = state["operations"]["integrate-" + aid]
        assert operation["outcome"] == "succeeded" and operation["observation"]["identity"] == entry["identity"]
        if key == "all":
            assert qualification(state, entry["criterion"], aid)["status"] == "pass"
    print("BODY-OBSERVED", flush=True)


def record(store, entry, row, eid, *, supersedes=None):
    payload = dict(id=eid, criterion_id=entry["criterion"], inputs=entry["expected_inputs"],
                   attempt_id=entry["subject"], identity=entry["identity"], artifact=row["artifact"],
                   method="Actual gate_runner process and observed teardown", result=row["result"],
                   observed_at=row["finalization"]["observed_at"], limitations="Neutral local source/API fixture, not host or incident proof",
                   check=row["check"], finalization=row["finalization"])
    if supersedes:
        payload["supersedes"] = supersedes
    command, receipt = apply(store, "record_evidence", payload, command_id="record-" + eid)
    assert store.apply(command) == receipt
    return command


def check(path, key, *, scope="focused"):
    manifest = json.loads(path.read_text())
    root = Path(manifest["root"])
    store = StateStore(root)
    entry = entry_for(manifest, "integration" if key == "all" else key)
    index = len(store.read()["evidence"])
    receipt_path = root / f"check-{entry['task']}-{index}.json"
    config = dict(kind="knowledge", checkInputs={"build": ["input.py"], "test": ["input.py", "oracle.py"]},
                  build=configured_recipe([sys.executable, "-m", "py_compile", str(root / "input.py")]),
                  test=configured_recipe([
                      sys.executable, str(root / "oracle.py"), "--source", str(SOURCE), "--oracle", str(path), "--case", key]))
    (root / "architrave.config.json").write_text(json.dumps(config), encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "architrave.config.json"], check=True, capture_output=True)
    started = time.perf_counter()
    run = subprocess.run([sys.executable, str(SOURCE / "gates/gate_runner.py"), "checks", "--repo", str(root),
                          "--evidence", str(receipt_path), "--scope", scope], capture_output=True, text=True)
    if not receipt_path.is_file():
        raise RuntimeError("Checker produced no receipt: " + run.stdout + run.stderr)
    rows = json.loads(receipt_path.read_text())["checks"]
    row = next(row for row in rows if row["name"] == "test")
    if row["result"] == "pass" and "relevant_source" not in row["check"]:
        raise RuntimeError("Checker source identity is unavailable; receipt stays unqualified")
    assert run.returncode in {0, 1} and (run.returncode == 0) == (row["result"] == "pass"), run.stdout + run.stderr
    eid = f"actual-{entry['task']}-{index}"
    command = record(store, entry, row, eid)
    apply(store, "select_output", dict(task_id=entry["task"], attempt_id=entry["subject"], checks=[eid]))
    return dict(task=entry["task"], evidence=eid, result=row["result"], teardown=row["finalization"]["outcome"],
                elapsed_seconds=time.perf_counter() - started, command=command, exit_code=run.returncode)


def drive(path, pause_after=None):
    manifest = json.loads(path.read_text())
    store = StateStore(manifest["root"])
    ran, reused = [], []
    for i, entry in enumerate(manifest["cases"]):
        if qualification(store.read(), entry["criterion"], entry["subject"])["status"] == "pass":
            reused.append(entry["task"])
            continue
        ran.append(check(path, str(i)))
        if pause_after is not None and len(ran) == pause_after:
            print(json.dumps(dict(checkpoint=len(ran), executed=[row["task"] for row in ran])), flush=True)
            signal.pause()
    print(json.dumps(dict(executed=ran, reused=reused)), flush=True)


class CheckerReceipts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_25_cases_interrupt_after_10_resume_15_and_recheck_only_changed_criterion(self):
        store, path = make_fixture(self.root)
        initial_inputs = inputs(store.read(), "case-00")
        command = [sys.executable, str(SCRIPT), "--source", str(SOURCE), "--drive", str(path)]
        started = time.perf_counter()
        worker = subprocess.Popen(command + ["--pause-after", str(INTERRUPT_AFTER)], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        try:
            line = worker.stdout.readline()
            if not line:
                _, error = worker.communicate(timeout=15)
                raise RuntimeError("Interrupted checker failed before its checkpoint: " + error)
            checkpoint = json.loads(line)
            self.assertEqual(INTERRUPT_AFTER, checkpoint["checkpoint"])
            worker.terminate()
            _, error = worker.communicate(timeout=15)
            self.assertEqual(-signal.SIGTERM, worker.returncode, error)
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate(timeout=15)
        interrupted = store.read()
        retained = copy.deepcopy(interrupted["evidence"])
        self.assertEqual(INTERRUPT_AFTER, len(retained))
        independent = check(path, "independent")
        self.assertEqual("pass", independent["result"])
        resumed = subprocess.run(command, capture_output=True, text=True, check=True)
        result = json.loads(resumed.stdout)
        self.assertEqual(CASE_COUNT - INTERRUPT_AFTER, len(result["executed"]))
        self.assertEqual(INTERRUPT_AFTER, len(result["reused"]))
        current = store.read()
        self.assertTrue(all(current["evidence"][eid] == proof for eid, proof in retained.items()))
        self.assertEqual("unavailable", qualification(current, "criterion-integration", "written-integration")["status"])

        manifest = json.loads(path.read_text())
        changed = manifest["cases"][3]
        old_proofs = copy.deepcopy(current["evidence"])
        apply(store, "apply_correction", dict(collection="criteria", target=changed["criterion"], kind="revise",
              source_refs=["owner"], changes=dict(expected="Corrected current criterion and pinned receipt binding for case-03")))
        after = store.read()
        stale = [p for p in old_proofs.values() if evidence_applicability(after, p) == "stale"]
        self.assertEqual(["criterion-case-03"], [p["criterion_id"] for p in stale])
        self.assertEqual(initial_inputs, inputs(after, "case-00"))
        changed["subject"] = "revised-case-03"
        changed["identity"] = candidate(store, self.root, changed["task"], changed["subject"])
        changed["expected_inputs"] = inputs(store.read(), changed["task"], changed["criterion"])
        path.write_text(json.dumps(manifest), encoding="utf-8")
        recovered = subprocess.run(command, capture_output=True, text=True, check=True)
        recovery = json.loads(recovered.stdout)
        self.assertEqual(["case-03"], [row["task"] for row in recovery["executed"]])
        self.assertEqual(CASE_COUNT - 1, len(recovery["reused"]))
        full = check(path, "all", scope="integrated")
        self.assertEqual(("pass", "completed"), (full["result"], full["teardown"]))
        final = store.read()
        self.assertTrue(all(final["evidence"][eid] == proof for eid, proof in old_proofs.items()))
        self.assertEqual("pass", qualification(final, "criterion-integration", "written-integration")["status"])
        self.assertEqual(CASE_COUNT + 1 + 1 + 1, len(final["evidence"]))
        self.result = dict(input_sha256=manifest["input_sha256"], count=CASE_COUNT, interrupted_after=INTERRUPT_AFTER,
            preserved=INTERRUPT_AFTER, resumed=CASE_COUNT - INTERRUPT_AFTER, independent=independent,
            changed_criteria=[changed["criterion"]], targeted_recovery=1, reused_after_correction=CASE_COUNT - 1,
            full_integration=full, duplicate_receipts=0, elapsed_seconds=time.perf_counter() - started,
            trace=result["executed"] + recovery["executed"], historical_manifest_available=False,
            preserved_receipt_sha256={eid: sha(proof) for eid, proof in retained.items()},
            original_evidence_sha256={eid: sha(proof) for eid, proof in old_proofs.items()},
            method="Actual local checker processes and lifecycle transactions; neutral structural 25/10 scenario",
            budget=manifest["budget"], incident_causation=False, real_agent_performance=False)
        type(self).scenario_result = self.result

    def test_genuine_failure_denial_unknown_effect_and_receipt_replay_remain_binding(self):
        store, path = make_fixture(self.root, count=1)
        (self.root / "integrated/case-00.py").write_bytes(b"changed pinned input")
        failed = check(path, "0")
        self.assertEqual(("fail", 1), (failed["result"], failed["exit_code"]))
        self.assertEqual("fail", qualification(store.read(), "criterion-case-00", "written-case-00")["status"])
        original_command = failed["command"]
        self.assertEqual(store.read()["receipts"][original_command["command_id"]], store.apply(original_command))
        altered = copy.deepcopy(original_command)
        altered["payload"]["result"] = "pass"
        with self.assertRaises(StateError):
            store.apply(altered)
        apply(store, "apply_correction", dict(collection="tasks", target="denied", kind="revise", source_refs=["owner"],
                                             changes=dict(activation="explicit_owner_direction")))
        with self.assertRaises(StateError):
            apply(store, "claim_task", dict(id="denied-attempt", task_id="denied", worker="fixture-worker", host="fixture:local"))
        apply(store, "claim_task", dict(id="unknown-attempt", task_id="uncertain", worker="fixture-worker", host="fixture:local"))
        apply(store, "record_operation", dict(id="unknown-effect", attempt_id="unknown-attempt", target="fixture:uncertain",
                                             action="source-mutation", grant_ref="fixture-local-copy", artifact="fixture:unobserved"))
        apply(store, "observe_operation", dict(id="unknown-effect", outcome="unknown", reconciliation=False,
                                             reference="fixture:no-observed-outcome", observed_at=now()))
        apply(store, "observe_attempt", dict(attempt_id="unknown-attempt", activity="failed", stop_acknowledged=False,
                                            reference="fixture:interrupted-owner", observed_at=now()))
        with self.assertRaises(StateError):
            apply(store, "claim_task", dict(id="retry-unknown", task_id="uncertain", worker="fixture-worker", host="fixture:local"))
        independent = check(path, "independent")
        self.assertEqual("pass", independent["result"])
        self.assertEqual("unknown", store.read()["operations"]["unknown-effect"]["outcome"])
        policy_root = self.root / "policy-fixture"
        policy_root.mkdir()
        (policy_root / "README.md").write_text("Unchanged protected input\n", encoding="utf-8")
        git = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "-C", str(policy_root)]
        for args in (["init", "-q"], ["add", "README.md"], ["commit", "-qm", "Pinned policy fixture"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
        runtime = RunStore(policy_root)
        runtime.create(run_id="denial", goal="Preserve actual policy denial", outcome="No unauthorized edit",
                       autonomy_scope="approved-program", criteria=[dict(id="POLICY", description="Protected input unchanged",
                       scope="fixture", risk="R0", verificationType="deterministic", status="UNTESTED",
                       evidenceRefs=[], blocking=True)])
        runtime.add_task("denial", dict(id="protected", objective="Edit only with an existing grant",
                         acceptanceCriteria=["POLICY"], mutablePaths=["README.md"], workerProfile="shell",
                         risk="R0", pushback="KEEP:authorized negative policy fixture"))
        with self.assertRaises(RuntimeFailure) as denied:
            runtime.start_task("denial", "protected", worker_id="denied-worker")
        self.assertEqual("MUTATION_DENIED", denied.exception.code)
        self.assertEqual([], runtime.load("denial")["workers"])
        self.assertEqual("Unchanged protected input\n", (policy_root / "README.md").read_text())
        type(self).safety_results = dict(genuine_failure="fail", policy_denial=denied.exception.code,
                                        unknown_effect="unknown", independent=independent["result"],
                                        identical_replay=True, changed_replay_rejected=True)

    def test_body_before_terminal_ack_and_failed_teardown_never_become_pass(self):
        store, path = make_fixture(self.root, count=1)
        manifest = json.loads(path.read_text())
        entry = manifest["cases"][0]
        command = [sys.executable, str(SCRIPT), "--source", str(SOURCE), "--oracle", str(path), "--case", "0"]
        child = subprocess.Popen(command + ["--pause-body"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual("BODY-OBSERVED", child.stdout.readline().strip())
            child.terminate()
            child.communicate(timeout=15)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=15)
        payload = dict(id="interrupted-body", criterion_id=entry["criterion"], inputs=entry["expected_inputs"],
                       attempt_id=entry["subject"], identity=entry["identity"], artifact="stdout:observed-body",
                       method="Observed real checker body before explicit interruption", result="pass", observed_at=now(),
                       limitations="No terminal acknowledgement; not acceptance",
                       check=dict(name="interrupted-module", environment="local-python",
                                  selector="checker-receipts:body", scope="focused", relevant_source=sha(SCRIPT.read_bytes()),
                                  config=sha(command), oracle=entry["input_sha256"]))
        apply(store, "record_evidence", payload)
        self.assertEqual("unfinalized", qualification(store.read(), entry["criterion"], entry["subject"])["status"])
        failing = subprocess.run(command + ["--fail-teardown"], capture_output=True, text=True)
        self.assertEqual(1, failing.returncode)
        self.assertIn("BODY-OBSERVED", failing.stdout)
        failed = dict(payload, id="failed-teardown", artifact="stdout:failed-teardown",
                      finalization=dict(outcome="failed", reference="exit:observed-1", observed_at=now()))
        apply(store, "record_evidence", failed)
        self.assertEqual("fail", qualification(store.read(), entry["criterion"], entry["subject"])["status"])
        type(self).teardown_results = dict(body_interrupted="unfinalized", failed_teardown="fail",
                                          observed_body=True, failure_exit=failing.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle", type=Path)
    parser.add_argument("--case")
    parser.add_argument("--drive", type=Path)
    parser.add_argument("--pause-after", type=int)
    parser.add_argument("--pause-body", action="store_true")
    parser.add_argument("--fail-teardown", action="store_true")
    parser.add_argument("--matched-original", type=Path)
    parser.add_argument("--output", type=Path)
    args, selectors = parser.parse_known_args(remaining)
    if args.oracle:
        oracle(args.oracle, args.case)
        if args.pause_body:
            signal.pause()
        if args.fail_teardown:
            raise RuntimeError("Observed failure after the checker body")
        return
    if args.drive:
        drive(args.drive, args.pause_after)
        return
    if args.matched_original:
        if args.output is None:
            parser.error("--matched-original requires --output")
        arms = {}
        for label, source in (("original", args.matched_original), ("current", SOURCE)):
            result = subprocess.run([sys.executable, str(SCRIPT), "--source", str(source),
                                    "--output", str(args.output.with_name(args.output.stem + "-" + label + ".json"))],
                                    capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            arms[label] = json.loads(args.output.with_name(args.output.stem + "-" + label + ".json").read_text())
        assert arms["original"]["scenario"]["input_sha256"] == arms["current"]["scenario"]["input_sha256"]
        arms.update(baseline=BASELINE, finding="Existing c45 also retains finalized subset receipts: neutral restart-loss "
                    "not reproduced; no invented comparative benefit", new_elapsed_cap=False)
        args.output.write_text(json.dumps(arms, indent=2) + "\n")
        print("PASS matched neutral 25/10 interrupted checker and negative controls; no real-agent claim")
        return
    suite = unittest.defaultTestLoader.loadTestsFromNames(selectors, CheckerReceipts) if selectors else \
        unittest.defaultTestLoader.loadTestsFromTestCase(CheckerReceipts)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if args.output and result.wasSuccessful():
        args.output.write_text(json.dumps(dict(tests=result.testsRun, status="passed",
            scenario=getattr(CheckerReceipts, "scenario_result", None),
            safety=getattr(CheckerReceipts, "safety_results", None), teardown=getattr(CheckerReceipts, "teardown_results", None),
            runner_sha256=sha(SCRIPT.read_bytes()),
            source_file_sha256={name: sha((SOURCE / name).read_bytes())
                                for name in ("harness/lifecycle.py", "harness/architrave_runtime.py", "gates/gate_runner.py")}),
            indent=2) + "\n")
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
