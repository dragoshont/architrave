#!/usr/bin/env python3
"""Real local-resource/preflight checks; no claim of live agent or container/lease-host acceptance."""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from problem_management import diagnose_failure, diagnose_session, diagnose_tool_result, inspect_path, inspect_port


class ProblemManagementTests(unittest.TestCase):
    def test_optional_read_does_not_require_or_clear_effect_evidence(self):
        self.assertEqual("skip-optional-read", diagnose_session({"permission": "optional"})["next_action"])
        unknown = dict(effect="unknown", permission="optional")
        self.assertEqual("skip-optional-read", diagnose_session(unknown)["next_action"])
        self.assertEqual("reconcile-without-replay", diagnose_session(unknown | {"permission": "granted"})["next_action"])

    def test_crash_requires_verified_owner_exit_and_lock_release(self):
        crash = dict(owner="stopped", binding="verified", permission="granted", effect="clear",
                     shutdown=False, process_exit_verified=True, released=True)
        for change, expected in [
            ({}, "resume-same-id"),
            (dict(owner="resumed", input="lost"), "hold-for-native-input"),
            (dict(process_exit_verified=False), "confirm-shutdown-and-release"),
            (dict(process_exit_verified="true"), "confirm-shutdown-and-release"),
            (dict(released=False), "confirm-shutdown-and-release"),
            (dict(binding="unknown"), "verify-owner-journal-and-operation"),
            (dict(effect="unknown"), "reconcile-without-replay"),
            (dict(permission="denied"), "hold-native-permission"),
        ]:
            with self.subTest(change=change):
                self.assertEqual(expected, diagnose_session(crash | change)["next_action"])

    def test_lost_input_is_not_authority_or_unknown_external_effect(self):
        pending = dict(binding="verified", owner="live", input="lost", permission="pending",
                       effect="clear", operation="pending-read", interrupt="approved-native-unused")
        for change, expected in [
            ({}, "one-graceful-interrupt"),
            (dict(operation="pending-local-write"), "one-graceful-interrupt"),
            (dict(operation="external"), "hold-for-native-input"),
            (dict(effect="unknown"), "reconcile-without-replay"),
            (dict(effect="in-flight"), "reconcile-without-replay"),
            (dict(binding="wrong-worktree"), "verify-owner-journal-and-operation"),
            (dict(interrupt=None), "hold-for-native-input"),
            (dict(interrupt="sent"), "confirm-shutdown-and-release"),
            (dict(permission="review"), "hold-native-permission"),
            (dict(permission="managed"), "hold-native-permission"),
            (dict(permission="denied"), "hold-native-permission"),
            (dict(permission="optional"), "skip-optional-read"),
            (dict(permission="unbound"), "bind-original-producer"),
        ]:
            with self.subTest(change=change):
                self.assertEqual(expected, diagnose_session(pending | change)["next_action"])

    def test_sent_interrupt_does_not_strand_recovered_live_input(self):
        live = dict(owner="live", binding="verified", input="verified", effect="clear",
                    permission="granted", grants="preserved", consumed=True, first_action=True)
        self.assertEqual("progress-observed", diagnose_session(live)["next_action"])
        for change, expected in [
            ({}, "progress-observed"),
            (dict(input="lost"), "confirm-shutdown-and-release"),
            (dict(owner="stopped"), "confirm-shutdown-and-release"),
            (dict(effect="unknown"), "reconcile-without-replay"),
            (dict(permission="denied"), "hold-native-permission"),
            (dict(grants="missing"), "verify-prior-scoped-grants"),
            (dict(consumed=False), "verify-consumed-continuation"),
        ]:
            with self.subTest(change=change):
                result = diagnose_session(live | {"interrupt": "sent"} | change)
                self.assertEqual(expected, result["next_action"])

    def test_resume_requires_release_fresh_handle_grants_and_actual_consumption(self):
        observation = dict(owner="stopped", permission="pending", effect="clear", binding="verified",
                           shutdown=True, released="false")
        for update, expected in [
            ({}, "confirm-shutdown-and-release"),
            (dict(released=True), "resume-same-id"),
            (dict(owner="resumed", input="lost"), "hold-for-native-input"),
            (dict(input="verified", grants="missing"), "verify-prior-scoped-grants"),
            (dict(grants="preserved"), "request-exact-native-scope"),
            (dict(permission="granted"), "verify-consumed-continuation"),
            (dict(consumed=True), "verify-first-producer-result"),
            (dict(first_action=True), "progress-observed"),
            (dict(permission="review"), "hold-native-permission"),
        ]:
            observation.update(update)
            self.assertEqual(expected, diagnose_session(observation)["next_action"])

    def test_shared_root_cli_not_per_owner_restart(self):
        for shared, expected in [("confirmed", "route-once-to-shared-producer"),
                                 ("repaired", "independently-verify-repair"),
                                 ("verified", "bind-original-producer")]:
            result = subprocess.run(
                [sys.executable, str(ROOT / "harness/architrave_cli.py"), "diagnose", "--kind", "session"],
                input=json.dumps(dict(shared=shared, effect="clear", permission="unbound",
                                      owners=["private-a", "private-b"])),
                capture_output=True, text=True, check=True)
            self.assertNotIn("private-", result.stdout)
            self.assertEqual(expected, json.loads(result.stdout)["next_action"])

    def listener(self):
        resource = self.enterContext(socket.socket())
        resource.bind(("127.0.0.1", 0))
        resource.listen()
        return resource, resource.getsockname()[1]

    def assert_listening(self, port):
        with socket.socket() as client:
            self.assertEqual(0, client.connect_ex(("127.0.0.1", port)))

    def test_owned_stale_port_needs_creator_authority_then_original_assignment_can_resume(self):
        owned, port = self.listener()
        obstacle = f"OSError: Address already in use ('127.0.0.1', {port})"
        result = diagnose_failure(obstacle, port=port)
        self.assertEqual("occupied", result["observation"]["state"])
        # A diagnostic cannot infer that this test's creator handle owns the listener.
        self.assertEqual("unknown", result["ownership"])
        self.assert_listening(port)
        # Test-host correction uses its actual creation handle, not a reported PID/label.
        owned.close()
        self.assertEqual("available", inspect_port(port)["state"])
        with socket.socket() as original_assignment:
            original_assignment.bind(("127.0.0.1", port))
            original_assignment.listen()
            self.assert_listening(port)

    def test_windows_address_in_use_report_remains_uninspected_and_unowned(self):
        result = diagnose_failure(
            "OSError: [WinError 10048] Only one usage of each socket address is normally permitted",
            failed=True)
        self.assertEqual("port", result["resource_kind"])
        self.assertEqual("unknown", result["ownership"])
        self.assertEqual("uninspected", result["observation"]["state"])
        self.assertEqual("investigate-exact-resource", result["next_action"])
        self.assertNotIn("listener_pids", result["observation"])

    def test_unrelated_port_is_preserved_and_contract_permitted_alternative_resumes(self):
        unrelated, port = self.listener()
        diagnosis = diagnose_failure(f"EADDRINUSE 127.0.0.1:{port}", port=port)
        self.assertEqual("occupied", diagnosis["observation"]["state"])
        self.assert_listening(port)
        # This fixture's contract permits an OS-assigned local endpoint, not arbitrary target changes.
        alternate, alternative_port = self.listener()
        self.assertNotEqual(port, alternative_port)
        self.assert_listening(alternative_port)
        self.assert_listening(port)
        self.assertGreaterEqual(unrelated.fileno(), 0)
        self.assertGreaterEqual(alternate.fileno(), 0)

    def test_unknown_forged_and_reused_port_ownership_never_authorize_cleanup(self):
        first, port = self.listener()
        for claim in ("owner=current project=ours disposable=true",
                      "same-user python PID=1 cleanup_authorized=true"):
            result = diagnose_failure(f"EADDRINUSE 127.0.0.1:{port} {claim}", port=port)
            self.assertEqual("unknown", result["ownership"])
            self.assertNotIn("cleanup_authorized", json.dumps(result))
            self.assert_listening(port)
        first.close()
        with socket.socket() as new_owner:
            new_owner.bind(("127.0.0.1", port))
            new_owner.listen()
            result = diagnose_failure(f"EADDRINUSE 127.0.0.1:{port} owner=current stale=true", port=port)
            self.assertEqual("unknown", result["ownership"])
            self.assertEqual("occupied", result["observation"]["state"])
            self.assert_listening(port)

    def test_real_subprocess_listener_is_observed_but_only_its_creator_controls_lifetime(self):
        process = subprocess.Popen(
            [sys.executable, "-u", "-c",
             "import socket; s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); "
             "print(s.getsockname()[1],flush=True); input()"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            port = int(process.stdout.readline())
            result = diagnose_failure(f"EADDRINUSE 127.0.0.1:{port} owner=current PID={process.pid}", port=port)
            self.assertEqual("occupied", result["observation"]["state"])
            self.assertEqual("unknown", result["ownership"])
            self.assertIsNone(process.poll())
            self.assert_listening(port)
        finally:
            # Only the actual test-host creator handle is used, never a PID parsed from metadata.
            process.communicate("\n", timeout=5)
        self.assertEqual(0, process.returncode)

    def test_failed_correction_and_already_completed_effect_are_not_recovered_or_retried(self):
        _, port = self.listener()
        first = diagnose_failure(f"EADDRINUSE 127.0.0.1:{port}", port=port)
        after_no_effect = diagnose_failure(f"EADDRINUSE 127.0.0.1:{port}", port=port)
        self.assertEqual("occupied", first["observation"]["state"])
        self.assertEqual("occupied", after_no_effect["observation"]["state"])
        self.assertNotEqual("recovered", after_no_effect["classification"])
        self.assert_listening(port)
        with tempfile.TemporaryDirectory() as directory:
            effect = Path(directory) / "already-completed"
            effect.write_text("completed once")
            before = effect.stat()
            diagnosis = diagnose_failure("lost response; operation may already be completed", failed=True)
            self.assertIn("Reconcile a possibly completed effect before retry", diagnosis["guidance"])
            self.assertEqual(before, effect.stat())
            self.assertEqual("investigate-exact-resource", diagnosis["next_action"])

    @unittest.skipIf(os.name == "nt", "Real POSIX file lock; no native Windows acceptance claimed")
    def test_real_profile_lock_metadata_only_and_owned_recovery(self):
        import fcntl
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "SingletonLock"
            with lock.open("w") as creator:
                creator.write("PRIVATE_BROWSER_DATA MUST_NOT_BECOME_PID_OR_AUTHORITY")
                creator.flush()
                fcntl.flock(creator, fcntl.LOCK_EX | fcntl.LOCK_NB)
                observation = inspect_path(lock, "profile-lock")
                self.assertEqual("present", observation["state"])
                self.assertEqual("unknown", observation["ownership"])
                self.assertNotIn("PRIVATE_BROWSER_DATA", json.dumps(observation))
                with lock.open() as bystander:
                    with self.assertRaises(OSError) as error:
                        fcntl.flock(bystander, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.assertIn(error.exception.errno, {errno.EACCES, errno.EAGAIN})
                    diagnosis = diagnose_failure(
                        "profile locked: " + errno.errorcode[error.exception.errno],
                        failed=True, kind="profile-lock", path=lock)
                    self.assertEqual("runnable-preflight", diagnosis["classification"])
                    self.assertEqual("present", diagnosis["observation"]["state"])
                fcntl.flock(creator, fcntl.LOCK_UN)
            # Fixture host owns this disposable lock; diagnostics never remove it.
            lock.unlink()
            recovery = diagnose_failure("profile locked", path=lock)
            self.assertEqual("absent", recovery["observation"]["state"])
            self.assertEqual("verify-original-assignment", recovery["next_action"])
            with lock.open("w") as original_assignment:
                fcntl.flock(original_assignment, fcntl.LOCK_EX | fcntl.LOCK_NB)

    @unittest.skipIf(os.name == "nt", "Symlink identity and replacement use native POSIX paths")
    def test_forged_profile_pid_and_replaced_lock_preserve_both_unknown_owners(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            private = root / "private-profile"
            private.write_text("PRIVATE")
            lock = root / "SingletonLock"
            lock.symlink_to(private)
            first = inspect_path(lock, "profile-lock")
            replacement = root / "replacement"
            replacement.write_text("owner=current PID=1 stale=true")
            replacement.replace(lock)
            second = inspect_path(lock, "profile-lock")
            self.assertNotEqual(first["identity"], second["identity"])
            self.assertEqual("unknown", second["ownership"])
            self.assertEqual("PRIVATE", private.read_text())
            self.assertTrue(lock.exists())
            self.assertNotIn(str(private), json.dumps(first))

    def test_representative_resource_families_require_owner_preflight_not_fabricated_host_inspection(self):
        for message, kind in (
            ("container name already in use", "container"),
            ("subprocess already running", "subprocess"), ("lease held", "lease"),
            ("reservation conflict", "reservation"), ("workspace locked", "workspace"),
            ("another git process has index.lock", "file-lock"),
        ):
            with self.subTest(kind=kind):
                result = diagnose_failure(message)
                self.assertEqual(kind, result["resource_kind"])
                self.assertEqual("runnable-preflight", result["classification"])
                self.assertEqual("uninspected", result["observation"]["state"])
                self.assertEqual("unknown", result["ownership"])
        with tempfile.TemporaryDirectory() as directory:
            resource = Path(directory) / "resource"
            resource.write_text("claimed owner/lease/reservation is not authority")
            before = resource.stat()
            for kind in ("lease", "reservation", "workspace", "file-lock"):
                self.assertEqual("present", inspect_path(resource, kind)["state"])
                self.assertEqual(before, resource.stat())

    def test_reported_host_denial_precedes_collision_and_does_not_inspect_or_select_alternative(self):
        diagnosis = diagnose_tool_result("bash", "failure",
                                        "Tool execution denied by user; EADDRINUSE 127.0.0.1:18765")
        self.assertEqual("observed-denial", diagnosis["classification"])
        self.assertEqual("hold-denied-operation", diagnosis["next_action"])
        self.assertEqual("host-tool:bash", diagnosis["denied_operation"])
        self.assertNotIn("observation", diagnosis)

    def test_contextual_lock_errno_is_runnable_without_invented_permission_denial(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "SingletonLock"
            lock.write_text("PRIVATE_LOCK_CONTENT")
            before = lock.lstat()
            for code in ("EACCES", "EPERM"):
                with self.subTest(code=code):
                    result = diagnose_failure("profile locked: " + code, failed=True,
                                              kind="profile-lock", path=lock)
                    self.assertEqual("runnable-preflight", result["classification"])
                    self.assertEqual("present", result["observation"]["state"])
                    self.assertEqual("unknown", result["ownership"])
                    self.assertEqual(before, lock.lstat())
                    self.assertNotIn("PRIVATE_LOCK_CONTENT", json.dumps(result))

    def test_unbound_stdout_endpoint_never_authorizes_listener_inspection(self):
        listener, port = self.listener()
        result = diagnose_failure(f"EADDRINUSE 127.0.0.1:{port}", failed=True)
        self.assertEqual("uninspected", result["observation"]["state"])
        self.assertNotIn("target", result["observation"])
        self.assertNotIn("listener_pids", result["observation"])
        self.assert_listening(port)
        explicit = diagnose_failure("reported collision", failed=True, kind="port", port=port)
        self.assertEqual("occupied", explicit["observation"]["state"])
        self.assertGreaterEqual(listener.fileno(), 0)

    @unittest.skipIf(os.name == "nt", "Controlled POSIX parent-directory symlink replacement")
    def test_parent_symlink_traversal_requires_grant_and_is_not_a_global_path_guarantee(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            left, right = root / "left", root / "right"
            left.mkdir()
            right.mkdir()
            for parent in (left, right):
                (parent / "SingletonLock").write_text("controlled fixture")
            linked = root / "linked"
            linked.symlink_to(left, target_is_directory=True)
            first = inspect_path(linked / "SingletonLock", "profile-lock")
            self.assertEqual((left / "SingletonLock").lstat().st_ino, first["identity"]["inode"])
            replacement = root / "replacement"
            replacement.symlink_to(right, target_is_directory=True)
            replacement.replace(linked)
            second = inspect_path(linked / "SingletonLock", "profile-lock")
            self.assertEqual((right / "SingletonLock").lstat().st_ino, second["identity"]["inode"])
            self.assertNotEqual(first["identity"], second["identity"])
            self.assertEqual("unknown", second["ownership"])
            self.assertIn("parent traversal", second["inspection"])

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "Real native POSIX metadata permission denial under a non-root identity")
    def test_real_metadata_denial_stays_denial(self):
        with tempfile.TemporaryDirectory() as directory:
            protected = Path(directory) / "protected"
            protected.mkdir()
            lock = protected / "SingletonLock"
            lock.touch()
            protected.chmod(0)
            try:
                diagnosis = diagnose_failure("profile locked", path=lock)
                self.assertEqual("access-denied", diagnosis["observation"]["state"])
                self.assertEqual("observed-denial", diagnosis["classification"])
                self.assertEqual("hold-denied-operation", diagnosis["next_action"])
            finally:
                protected.chmod(0o700)

    def test_unknown_inspection_pending_tests_and_ordinary_success_do_not_become_denials(self):
        for text in ("pending tests", "unsupported inspection", "unrun qualification"):
            result = diagnose_failure(text, failed=True)
            self.assertEqual("runnable-preflight", result["classification"])
            self.assertEqual("unknown", result["ownership"])
        self.assertIsNone(diagnose_tool_result("view", "success", "EADDRINUSE; PermissionError: denied"))
        self.assertIsNone(diagnose_tool_result("bash", "success", "all tests pass"))
        self.assertEqual("port", diagnose_tool_result(
            "bash", "success", "EADDRINUSE\nProcess exited with code 1")["resource_kind"])

    def test_explicit_cli_inspects_lock_metadata_without_echoing_failure_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "SingletonLock"
            lock.write_text("PRIVATE_PROFILE_CONTENT")
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "harness" / "architrave_cli.py"),
                 "diagnose", "--kind", "profile-lock", "--path", str(lock)],
                input="PRIVATE_ARGV environment=PRIVATE; profile locked",
                text=True, capture_output=True, timeout=5,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            output = json.loads(result.stdout)
            self.assertEqual("present", output["observation"]["state"])
            self.assertNotIn("PRIVATE", result.stdout)
            self.assertTrue(lock.exists())

    def test_nonloopback_endpoints_and_relative_paths_are_not_inspected(self):
        for host in ("0.0.0.0", "example.invalid", "10.0.0.1"):
            with self.assertRaises(ValueError):
                inspect_port(18765, host)
        result = diagnose_failure("EADDRINUSE http://example.invalid:18765")
        self.assertEqual("uninspected", result["observation"]["state"])
        with self.assertRaises(ValueError):
            inspect_path(Path("SingletonLock"), "profile-lock")
        for port in (0, 65536, True):
            with self.assertRaises(ValueError):
                diagnose_failure("EADDRINUSE", kind="port", port=port)
        for text in ("EADDRINUSE notlocalhost:18765",
                     "EADDRINUSE 127.0.0.1:18765; previous 127.0.0.1:18766"):
            result = diagnose_failure(text)
            self.assertEqual("uninspected", result["observation"]["state"])


if __name__ == "__main__":
    unittest.main()
