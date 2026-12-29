#!/usr/bin/env python3
"""Focused #96 source checks and matched offline replay; never a live-host benchmark."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "b86d16c8c0bc44b3b5db948a7f3102f561102251"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Optional generated synthetic trace report")
    parser.add_argument("--replay-only", action="store_true")
    parser.add_argument("--event-refill", action="store_true", help="Only the new fifty-packet A/B/C event/D1 cases")
    args = parser.parse_args()
    if args.event_refill:
        replay = subprocess.run(["node", str(ROOT / "scripts/test-pool-replenishment.mjs")],
                                cwd=ROOT, capture_output=True)
        if replay.returncode:
            sys.stderr.buffer.write(replay.stderr)
            raise SystemExit(replay.returncode)
        report = json.loads(replay.stdout)
        if args.output:
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({key: report[key] for key in ["evidence", "results", "controls", "eventControls"]}, indent=2))
        return
    baseline = subprocess.check_output(["git", "show", f"{BASELINE}:extensions/architrave-native/bridge.mjs"], cwd=ROOT)
    if not args.replay_only:
        for command in [
            [sys.executable, str(ROOT / "scripts/test-native-host.py"), "-k", "incremental", "-v"],
            ["node", "--experimental-vm-modules", str(ROOT / "scripts/test-native-review.mjs"), "--incremental-only"],
        ]:
            subprocess.run(command, cwd=ROOT, check=True)
    replay = subprocess.run(["node", "--experimental-vm-modules", str(ROOT / "scripts/test-native-review.mjs"),
                             "--incremental-replay"], input=baseline, cwd=ROOT, capture_output=True, check=True)
    report = json.loads(replay.stdout)
    report["source"] = {
        "baseline": BASELINE,
        "baselineTree": subprocess.check_output(["git", "rev-parse", f"{BASELINE}^{{tree}}"], cwd=ROOT, text=True).strip(),
        "baselineBridgeSha256": hashlib.sha256(baseline).hexdigest(),
        "candidateBridgeSha256": hashlib.sha256((ROOT / "extensions/architrave-native/bridge.mjs").read_bytes()).hexdigest(),
        "fixtureSha256": hashlib.sha256((ROOT / "benchmarks/fixtures/incremental-dispatch/backlog.json").read_bytes()).hexdigest(),
        "python": sys.version.split()[0],
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
    }
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ["evidence", "graphItems", "repetitions", "summary", "cost"]}, indent=2))


if __name__ == "__main__":
    main()
