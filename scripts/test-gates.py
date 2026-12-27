#!/usr/bin/env python3
"""Cross-platform smoke fixtures for the canonical Python gates."""

import contextlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "gates"))
from gate_runner import group_alive, ruling
from platform_launch import configured_recipe


def python_recipe(code):
    argv = [sys.executable, '-c', code]
    return configured_recipe(argv)


def receipts_for(repo, evidence, gate):
    value = json.loads(evidence.read_text(encoding='utf-8'))
    assert value['schema'] == 'architrave-gate-evidence/v1' and value['gate'] == gate, value
    return {row['name']: row for row in value['checks']}


def cancellation_cases(repo, config, knowledge):
    """Bound ignored-signal regressions and always clean up the exact owned groups."""
    evidence = repo / 'cancel-receipts.json'
    ready = repo / 'cancel-ready.json'
    member = (
        "import json, os, signal, time\nfrom pathlib import Path\n"
        "for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):\n"
        "    signal.signal(number, signal.SIG_IGN)\n"
        "Path('cancel-ready.tmp').write_text(json.dumps({'pid': os.getpid(), 'group': os.getpgrp()}))\n"
        "Path('cancel-ready.tmp').replace('cancel-ready.json')\n"
        "time.sleep(120)\n")
    for detached_output in (False, True):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            ready.unlink(missing_ok=True)
            evidence.unlink(missing_ok=True)
            recipe = member
            if detached_output:
                recipe = ("import subprocess, sys, time\nd = subprocess.DEVNULL\n"
                          f"subprocess.Popen([sys.executable, '-c', {member!r}], stdin=d, stdout=d, stderr=d)\n"
                          "time.sleep(120)\n")
            config(dict(knowledge, test=python_recipe(recipe)))
            process = subprocess.Popen(
                [sys.executable, str(repo / 'gates/gate_runner.py'), 'checks', '--evidence', str(evidence)],
                cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            owned_group = None
            try:
                deadline = time.monotonic() + 10
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert ready.exists(), f'ignored-signal recipe did not start (gate status {process.poll()})'
                owner = json.loads(ready.read_text(encoding='utf-8'))
                owned_group = owner['group']
                assert owned_group != process.pid, 'evidence recipe must have a separate group'
                started = time.monotonic()
                os.killpg(process.pid, number)
                # Cancellation must offer cooperative cleanup, not immediately kill the group.
                time.sleep(0.15)
                os.kill(owner['pid'], 0)
                assert process.poll() is None, 'ignored-signal recipe must survive until escalation'
                # Later signals must neither replace the original status nor restart the grace.
                later = signal.SIGHUP if number != signal.SIGHUP else signal.SIGTERM
                deadline = started + 5
                while process.poll() is None and time.monotonic() < deadline:
                    with contextlib.suppress(ProcessLookupError):
                        process.send_signal(later)
                    time.sleep(0.1)
                assert process.poll() is not None, 'cancelled gate failed to escalate an ignored signal within 5s'
                assert process.returncode == -number, f'original signal status lost: {process.returncode}'
                assert not evidence.exists(), 'cancelled run must not write a receipt'
                deadline = time.monotonic() + 5
                while group_alive(owned_group) and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert not group_alive(owned_group), f'cancelled recipe group {owned_group} survived'
                with contextlib.suppress(ProcessLookupError):
                    os.kill(owner['pid'], 0)
                    raise AssertionError(f'cancelled recipe PID {owner["pid"]} survived')
                wait = 'group' if detached_output else 'leader'
                print(f'ok    ignored-signal cancellation {wait} signal={int(number)} '
                      f'status={process.returncode} group empty, PID gone, no receipt')
            finally:
                for group in (owned_group, process.pid):
                    if group is not None:
                        with contextlib.suppress(ProcessLookupError, PermissionError):
                            os.killpg(group, signal.SIGKILL)
                process.wait(timeout=5)
                if owned_group is not None:
                    deadline = time.monotonic() + 5
                    while group_alive(owned_group) and time.monotonic() < deadline:
                        time.sleep(0.02)
                    assert not group_alive(owned_group), f'test cleanup left recipe group {owned_group} alive'
    config(knowledge)


def evidence_cases(repo, config, knowledge, gate):
    """Teardown observation behind --evidence; the default path is unchanged."""
    evidence = repo / 'receipts.json'
    gate('checks', '--quick', '--evidence', str(evidence), code=2, contains=('--evidence requires',))
    gate('checks', '--evidence', str(evidence), contains=('ARCHITRAVE-CHECKS: PASS',))
    rows = receipts_for(repo, evidence, 'checks')
    assert sorted(rows) == ['build', 'test'], rows
    for row in rows.values():
        assert row['result'] == 'pass' and row['exit'] == 0 and row['teardown'] == 'completed', row
        assert row['finalization']['outcome'] == 'completed', row
        assert row['finalization']['reference'] != row['artifact'], row
        assert row['check']['scope'] == 'focused' and row['check']['oracle'] and row['check']['config'], row
        assert row['check']['selector'] == knowledge[row['name']] and row['check']['name'] == 'gate:' + row['name'], row
        assert 'relevant_source' not in row['check'], 'untracked config must leave source identity unknown'

    git = ['git', '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', '-C', str(repo)]
    subprocess.run([*git, 'init', '-q'], check=True)
    subprocess.run([*git, 'add', '-A'], check=True)
    subprocess.run([*git, 'commit', '-qm', 'fixture'], check=True)
    gate('checks', '--evidence', str(evidence), '--scope', 'integrated')
    first = receipts_for(repo, evidence, 'checks')['test']['check']
    assert first['scope'] == 'integrated' and first['relevant_source'].startswith('git-tree:'), first
    (repo / '.architrave').mkdir(exist_ok=True)
    (repo / '.architrave' / 'state.yaml').write_text('revision: 2\n', encoding='utf-8')
    gate('checks', '--evidence', str(evidence), '--scope', 'integrated')
    assert receipts_for(repo, evidence, 'checks')['test']['check'] == first, 'receipt/state churn must not alter identity'
    (repo / 'notes.txt').write_text('changed', encoding='utf-8')
    gate('checks', '--evidence', str(evidence))
    changed = receipts_for(repo, evidence, 'checks')['test']['check']['relevant_source']
    assert changed.startswith('git-worktree:') and changed != first['relevant_source'], changed

    # Declared recipe inputs: the gate hashes only those paths from the actual tree.
    (repo / 'src').mkdir(exist_ok=True)
    (repo / 'src' / 'module.py').write_text('one', encoding='utf-8')
    config(dict(knowledge, checkInputs={'test': ['src/**']}))
    subprocess.run([*git, 'add', '-A'], check=True)
    subprocess.run([*git, 'commit', '-qm', 'declared inputs'], check=True)
    gate('checks', '--evidence', str(evidence))
    declared = receipts_for(repo, evidence, 'checks')
    test_source, build_source = declared['test']['check']['relevant_source'], declared['build']['check']['relevant_source']
    assert test_source.startswith('git-paths:') and build_source.startswith('git-tree:'), declared
    (repo / 'notes.txt').write_text('changed again', encoding='utf-8')
    (repo / 'src' / 'scratch.tmp').write_text('', encoding='utf-8')
    (repo / 'src' / 'scratch.tmp').unlink()
    gate('checks', '--evidence', str(evidence))
    unrelated = receipts_for(repo, evidence, 'checks')
    assert unrelated['test']['check']['relevant_source'] == test_source, 'unrelated change must keep declared identity'
    assert unrelated['build']['check']['relevant_source'] != build_source, 'undeclared recipes keep whole-tree identity'
    for change in (lambda: (repo / 'src' / 'module.py').write_text('two', encoding='utf-8'),
                   lambda: (repo / 'src' / 'new.py').write_text('', encoding='utf-8'),
                   lambda: (repo / 'src' / 'module.py').unlink()):
        change()
        gate('checks', '--evidence', str(evidence))
        current = receipts_for(repo, evidence, 'checks')['test']['check']['relevant_source']
        assert current.startswith('git-paths:') and current != test_source, current
        test_source = current
    config(dict(knowledge, checkInputs={'test': ['missing/**']}))
    gate('checks', '--evidence', str(evidence), contains=('WARN  checkInputs for test match no files',))
    assert 'relevant_source' not in receipts_for(repo, evidence, 'checks')['test']['check']
    config(dict(knowledge, checkInputs={'test': []}))
    gate('checks', '--quick', code=1, contains=('checkInputs.test must be a non-empty list',))
    config(knowledge)

    config(dict(knowledge, test=python_recipe('raise SystemExit(3)')))
    gate('checks', '--evidence', str(evidence), code=1)
    row = receipts_for(repo, evidence, 'checks')['test']
    assert (row['result'], row['exit'], row['teardown']) == ('fail', 3, 'completed'), row

    config(dict(knowledge, test=python_recipe('import time; time.sleep(1.5)')))
    gate('checks', '--evidence', str(evidence))
    row = receipts_for(repo, evidence, 'checks')['test']
    assert (row['result'], row['exit'], row['teardown']) == ('pass', 0, 'completed'), row
    print('ok    uncancelled recipe outlives cancellation grace')

    lingering = python_recipe(
        "import subprocess, sys; from pathlib import Path; d = subprocess.DEVNULL; "
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], stdin=d, stdout=d, stderr=d); "
        "Path('child.pid').write_text(str(p.pid))")
    config(dict(knowledge, test=lingering))
    try:
        gate('checks', '--evidence', str(evidence), code=1, contains=('processes remain in its process group',))
        row = receipts_for(repo, evidence, 'checks')['test']
        assert (row['result'], row['exit'], row['teardown']) == ('pass', 0, 'failed'), row
        assert row['finalization']['outcome'] == 'failed', row
    finally:
        os.kill(int((repo / 'child.pid').read_text()), signal.SIGKILL)
    try:
        gate('checks', contains=('ARCHITRAVE-CHECKS: PASS',))
    finally:
        os.kill(int((repo / 'child.pid').read_text()), signal.SIGKILL)

    for name in ('ready', 'interrupted'):
        (repo / name).unlink(missing_ok=True)
    evidence.unlink()
    config(dict(knowledge, test=python_recipe(
        "from pathlib import Path\nimport time\nPath('ready').write_text('1')\n"
        "try:\n    time.sleep(120)\nexcept KeyboardInterrupt:\n    Path('interrupted').write_text('1')")))
    process = subprocess.Popen([sys.executable, str(repo / 'gates/gate_runner.py'), 'checks', '--evidence', str(evidence)],
                               cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 60
        while not (repo / 'ready').exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        process.send_signal(signal.SIGINT)
        assert process.wait(timeout=60) == -signal.SIGINT, 'interrupted gate must retain SIGINT status'
        deadline = time.monotonic() + 10
        while not (repo / 'interrupted').exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert (repo / 'interrupted').exists(), 'SIGINT must reach the recipe process group'
        assert not evidence.exists(), 'cancelled run must not write a receipt'
    finally:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)

    # A host cancel signals the gate's whole process group; the recipe group must not be orphaned.
    for number in (signal.SIGTERM, signal.SIGHUP):
        for name in ('ready', 'stopped'):
            (repo / name).unlink(missing_ok=True)
        # A non-leader member, detached from the output pipe, stops slowly: the gate must wait for the group.
        member = ("import os, signal, sys, time\nfrom pathlib import Path\nPath('recipe.pid').write_text(str(os.getpid()))\n"
                  "def stop(*_):\n    time.sleep(0.5)\n    Path('stopped').write_text('1')\n    sys.exit(0)\n"
                  f"signal.signal({int(number)}, stop)\nPath('ready').write_text('1')\ntime.sleep(120)")
        config(dict(knowledge, test=python_recipe(
            "import subprocess, sys, time\nd = subprocess.DEVNULL\n"
            f"subprocess.Popen([sys.executable, '-c', {member!r}], stdin=d, stdout=d, stderr=d)\ntime.sleep(120)")))
        process = subprocess.Popen([sys.executable, str(repo / 'gates/gate_runner.py'), 'checks', '--evidence',
                                    str(evidence)], cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
        try:
            deadline = time.monotonic() + 60
            while not (repo / 'ready').exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            os.killpg(process.pid, number)
            code = process.wait(timeout=60)
            assert (repo / 'stopped').exists(), f'signal {int(number)} must reach and be waited for in the recipe group'
            assert code == -number, f'gate must exit with the signal status, got {code}'
            assert not evidence.exists(), 'cancelled run must not write a receipt'
        finally:
            with contextlib.suppress(OSError):
                os.killpg(process.pid, signal.SIGKILL)
            with contextlib.suppress(OSError, ValueError):
                os.killpg(os.getpgid(int((repo / 'recipe.pid').read_text())), signal.SIGKILL)
    config(knowledge)
    cancellation_cases(repo, config, knowledge)
    print('ok    evidence teardown receipts')


def main():
    assert ruling("PASS - build passed\nVerdict: PASS\n**Verdict: FAIL**") is None, (
        "conflicting labelled verdicts must not fall back to a bare PASS"
    )
    assert ruling("Verdict: PASS\n**Verdict: pass**") == "PASS"
    print("ok    labelled ruling agreement")
    # The rubric must describe what ruling() does with disagreeing labelled lines.
    rubric = ' '.join((ROOT / 'gates' / 'rubric.md').read_text(encoding='utf-8').split())
    assert 'never overrides the first' not in rubric, 'rubric must not say the first verdict line decides'
    example = re.search(r"`([^`]*verdict: \w+)` then `([^`]*verdict: \w+)`[^.;]*give no ruling", rubric, re.I)
    assert example, 'rubric must give a disagreeing labelled example that yields no ruling'
    assert ruling(example.group(1) + '\n' + example.group(2)) is None, example.groups()
    print("ok    rubric matches labelled ruling")
    scratch = ROOT / '.architrave' / 'test-fixtures'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='gates-', dir=scratch) as directory:
        repo = Path(directory)
        for folder, files in (('gates', ('gate_runner.py', 'rubric.md')),
                              ('harness', ('platform_launch.py',))):
            (repo / folder).mkdir()
            for filename in files:
                shutil.copy2(ROOT / folder / filename, repo / folder / filename)
        config_path = repo / 'architrave.config.json'
        knowledge = {
            'kind': 'knowledge',
            'build': python_recipe("from pathlib import Path; Path('build.ran').write_text('build')"),
            'test': python_recipe("from pathlib import Path; Path('test.ran').write_text('test')"),
        }

        def config(value):
            config_path.write_text(json.dumps(value), encoding='utf-8')

        def gate(name, *args, code=0, contains=()):
            result = subprocess.run([sys.executable, str(repo / 'gates/gate_runner.py'), name, *args],
                                    cwd=repo, capture_output=True, text=True)
            if result.returncode != code:
                raise AssertionError(f'{name} expected exit {code}, got {result.returncode}\n{result.stdout}{result.stderr}')
            for text in contains:
                if text not in result.stdout + result.stderr:
                    raise AssertionError(f'{name} missing {text!r}\n{result.stdout}{result.stderr}')
            print(f'ok    {name} {" ".join(args)}')
            return result

        config(knowledge)
        message = 'profile knowledge: UI design JSON validation not applicable'
        gate('checks', '--quick', contains=(message,))
        gate('checks')
        assert (repo / 'build.ran').is_file() and (repo / 'test.ran').is_file(), 'build/test did not execute'
        gate('reconcile', contains=('UI design reconciliation not applicable for knowledge profile',))
        if os.name == 'posix':
            evidence_cases(repo, config, knowledge, gate)
            config(knowledge)
        config(dict(knowledge, learning={'promotionPolicy': 'approval-required', 'lessonsPath': 'lessons.md'}))
        gate('checks', '--quick', contains=('WARN  ignored deprecated config key(s): learning.promotionPolicy; remove them',))
        config(knowledge)
        assert 'WARN' not in gate('checks', '--quick').stdout, 'no deprecation warning without ignored keys'
        gate('quality-gate', contains=(message, 'knowledge profile config valid'))
        result = gate('quality-gate', '--hook-json')
        assert result.stdout == '{"continue":true}' and result.stderr == '', 'hook success stream contract'
        assert len(result.stdout.encode('utf-8')) == 17, 'hook success bytes'
        config_path.write_text('{', encoding='utf-8')
        result = gate('quality-gate', '--hook-json', code=2, contains=('quality-gate: BLOCKING',))
        assert not result.stdout and 'quality-gate: BLOCKING' in result.stderr, 'hook blocking stream contract'

        (repo / 'strings').mkdir()
        strings = repo / 'strings/en.json'
        config(dict(knowledge, productCopy={'paths': ['strings/*.json']}))
        strings.write_text('{"signIn": "Sign in with Microsoft"}\n', encoding='utf-8')
        gate('checks', '--quick', contains=('ok    product copy (1 files)',))
        strings.write_text('{"status": "Registry only - not certified"}\n', encoding='utf-8')
        gate('checks', '--quick', code=1, contains=("strings/en.json:1: 'Registry only'",))
        gate('quality-gate', code=2)

        legacy = {
            'platform': 'web', 'stack': 'react',
            'designSource': {'type': 'design-doc', 'path': 'README.md'},
            'applyTo': ['src/**'], 'build': python_recipe("print('build-ok')"),
            'test': python_recipe("print('test-ok')"),
        }
        config(legacy)
        gate('checks', '--quick')
        gate('checks')
        gate('quality-gate')
        gate('reconcile')
        gate('backend-checks')
        (repo / 'design.json').write_text('{', encoding='utf-8')
        legacy['designSource']['path'] = 'design.json'
        config(legacy)
        gate('checks', '--quick', code=1)
    print('GATES: PASS')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, ValueError) as exc:
        print(f'FAIL  {exc}', file=sys.stderr)
        raise SystemExit(1)
