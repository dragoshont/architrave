#!/usr/bin/env python3
"""Small deterministic Codex CLI double for structural packaging tests."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    args = sys.argv[1:]
    home = Path(os.environ["CODEX_HOME"])
    root = Path(os.environ["ARCHITRAVE_ROOT"])
    if args[:5] == ["plugin", "marketplace", "add", str(root), "--json"]:
        print(json.dumps({"name": "architrave"}))
        return 0
    if args[:4] == ["plugin", "add", "architrave@architrave", "--json"]:
        installed = home / "plugins" / "architrave"
        if installed.exists():
            shutil.rmtree(installed)
        manifest = json.loads((root / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        declared = Path(manifest["skills"])
        source = (root / declared).resolve()
        target = (installed / declared).resolve()
        if not source.is_relative_to(root.resolve()) or not target.is_relative_to(installed.resolve()):
            raise RuntimeError("declared skill distribution escapes the plugin")
        shutil.copytree(source, target)
        print(json.dumps({"pluginId": "architrave@architrave", "installedPath": str(installed)}))
        return 0
    if args[-3:] == ["debug", "prompt-input", "x"]:
        repo = Path(args[args.index("-C") + 1])
        print("architrave:architrave:")
        agents = repo / "AGENTS.md"
        if agents.is_file():
            print(agents.read_text(encoding="utf-8"), end="")
        return 0
    if "exec" in args and "--json" in args:
        repo = Path(args[args.index("-C") + 1])
        if not repo.resolve().is_relative_to(home.parent.resolve()):
            raise RuntimeError("fake gate execution escaped the isolated smoke repository")
        lines = args[-1].splitlines()
        command = shlex.split(lines[1]) if len(lines) > 1 else []
        expected = ["-B", str(root / "gates/gate_runner.py"), "checks", "--quick", "--repo", str(repo)]
        if (len(command) != 7 or Path(command[0]).resolve() != Path(sys.executable).resolve()
                or command[1:] != expected):
            raise RuntimeError("unsupported fake exec request")
        process = subprocess.run(command, cwd=repo, text=True, capture_output=True, check=False)
        print(json.dumps({"type": "item.completed", "item": {
            "type": "command_execution", "command": shlex.join(command),
            "aggregated_output": process.stdout + process.stderr, "exit_code": process.returncode,
            "status": "completed"}}))
        return 0
    if args[-3:] == ["mcp", "list", "--json"]:
        print(json.dumps([{"name": "architrave_fixture", "enabled": True}]))
        return 0
    print(f"unsupported fake codex invocation: {' '.join(args)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
