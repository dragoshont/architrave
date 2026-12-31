#!/usr/bin/env python3
"""Canonical, stdlib-only Architrave repository installer and updater."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import time


BEGIN = "<!-- architrave:begin -->"
END = "<!-- architrave:end -->"
KNOWLEDGE_AGENTS = (
    "architrave",
    "adversarial-judge",
    "product-research",
    "runtime-observer",
)
GATE_FILES = (
    "gate_runner.py",
    "delivery_audit.py",
    "delivery_check.py",
    "session_guard.py",
    "rubric.md",
)
GUIDANCE_FILES = (
    "docs/dashboard.md",
    "docs/lifecycle-state.md",
    "docs/lifecycle-evidence.md",
    "docs/software-coordination.md",
    "docs/program-board.md",
    "docs/delivery-authenticity.md",
    "docs/native-semantic-review.md",
    "docs/route-ribbon.md",
    "kit/examples/requirements.md",
)
IGNORE_RULES = (
    ".architrave/board-*.yaml",
    ".architrave/board-*.lock",
    ".architrave/.board-*.yaml.*",
    ".architrave/state.yaml",
    ".architrave/state.lock",
    ".architrave/.state.yaml.*",
    ".architrave/runs/",
    ".architrave/worktrees/",
    ".architrave/runtime.key",
    ".architrave/resources.lock",
)
APPLICATION_CONFIG = """{
  "platform": "web",
  "stack": "react",
  "designSource": { "type": "storybook", "path": ".storybook", "url": "http://localhost:6006" },
  "designMap": "docs/design/ui-map.json",
  "tokens": "tokens/tokens.json",
  "applyTo": ["src/**"],
  "build": "npm run build",
  "test": "npm test",
  "workers": { "defaultAdapter": "native", "enabledAdapters": ["native", "shell"] },
  "learning": {
    "runArtifactsPath": ".architrave/runs",
    "repoProfilePath": ".architrave/learning/repo-profile.md",
    "lessonsPath": ".architrave/learning/repo-lessons.md",
    "capture": ["run-artifacts", "gate-results", "judge-verdicts", "runtime-evidence", "repo-profile", "lessons"],
    "redactionPolicy": "no-secrets"
  }
}
"""
EXECUTOR_REGISTRY_SCHEMA = "architrave.executor-registry.v1"
TARGET_IDENTITY_FIELDS = {
    "provider",
    "artifact",
    "version",
    "sha256",
    "environment",
    "workspace",
    "acceptanceTarget",
}


class InstallerError(Exception):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def _lstat(path: Path) -> os.stat_result | None:
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _is_reparse(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _is_real_dir(info: os.stat_result) -> bool:
    return stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode) and not _is_reparse(info)


def _is_regular_file(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode) and not _is_reparse(info)


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.WaitForSingleObject.restype = ctypes.c_uint32
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle.restype = ctypes.c_int
        handle = kernel.OpenProcess(0x1000 | 0x100000, False, pid)
        if not handle:
            if ctypes.get_last_error() == 87:
                return False
            raise InstallerError("installer lock owner process cannot be observed; manual recovery required")
        try:
            state = kernel.WaitForSingleObject(handle, 0)
            if state not in {0, 258}:
                raise InstallerError("installer lock owner status is uncertain; manual recovery required")
            return state == 258
        finally:
            if not kernel.CloseHandle(handle):
                raise InstallerError("installer lock owner query handle could not be closed")
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def trusted_user_state_root() -> Path:
    if os.name == "nt":
        import ctypes

        buffer = ctypes.create_unicode_buffer(32768)
        result = ctypes.windll.shell32.SHGetFolderPathW(None, 40, None, 0, buffer)
        if result != 0 or not buffer.value:
            raise InstallerError("executor-install: Windows user profile path is unavailable")
        home = Path(buffer.value)
    else:
        import pwd

        home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if not home.is_absolute():
        raise InstallerError("executor-install: user profile path is not absolute")
    return home / ".architrave"


def approved_ssh_trust_root(state_root: Path) -> Path:
    return state_root.parent / ".ssh" if os.name == "nt" else state_root


def _ensure_private_directory(path: Path, label: str) -> None:
    if not path.parent.is_dir():
        raise InstallerError(f"{label}: trusted state parent is unavailable or unsafe")
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not _is_real_dir(info):
        raise InstallerError(f"{label}: trusted state directory is unsafe")
    if os.name != "nt":
        if info.st_uid != os.getuid():
            raise InstallerError(f"{label}: trusted state directory owner is unsafe")
        path.chmod(0o700)


def _atomic_private_json(path: Path, value: dict[str, object]) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, separators=(",", ":"), ensure_ascii=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _replace_private_bytes(content: bytes, destination: Path, label: str) -> None:
    _ensure_private_directory(destination.parent, label)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        _ensure_private_directory(destination.parent, label)
        os.replace(temporary, destination)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def install_native_host(kit: Path, *, session_dir: Path | None = None) -> int:
    """Explicit user install or bounded session staging; neither grants host capability."""
    label = "native-host-stage" if session_dir is not None else "native-host-install"
    if session_dir is not None:
        if (not session_dir.is_absolute() or session_dir.parent.name != "session-state"
                or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", session_dir.name)
                or not session_dir.is_dir() or session_dir.resolve() != session_dir
                or session_dir == kit.resolve() or kit.resolve() in session_dir.parents):
            raise InstallerError(f"{label}: expected an existing exact session-state directory", 2)
        info = session_dir.lstat()
        if not _is_real_dir(info) or os.name != "nt" and info.st_uid != os.getuid():
            raise InstallerError(f"{label}: session directory is unavailable or unsafe", 2)
        active = session_dir / "extensions" / "architrave-native"
        if active.is_symlink():
            raise InstallerError(f"{label}: native extension destination is unsafe", 2)
        if active.exists():
            if not active.is_dir():
                raise InstallerError(f"{label}: native extension destination is unsafe", 2)
            if any(path.name not in {"runtime", "installation.json", "extension.mjs"} for path in active.iterdir()):
                raise InstallerError(f"{label}: native extension destination contains unmanaged files", 2)
            manifest_path, entry = active / "installation.json", active / "extension.mjs"
            if any(active.iterdir()):
                require_source_file(manifest_path, label)
                require_source_file(entry, label)
                try:
                    previous = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (ValueError, OSError) as exc:
                    raise InstallerError(f"{label}: existing staged manifest is invalid", 2) from exc
                if (not isinstance(previous, dict) or previous.get("schema") != "architrave.native-installation.v1"
                        or previous.get("extensionSha256") != sha256_file(entry)
                        or not isinstance(previous.get("root"), str)
                        or Path(previous["root"]).parent != active / "runtime"):
                    raise InstallerError(f"{label}: existing native extension is not an intact session staging", 2)
    if sys.version_info < (3, 9):
        raise InstallerError("native-host-install requires Python 3.9+", 2)
    extension = kit / "extensions" / "architrave-native" / "bridge.mjs"
    require_source_file(extension, "native-host-install")
    for relative in ("harness/native_host.py", "harness/architrave_runtime.py",
                     "harness/worker_adapters.py", "harness/workspaces.py",
                     "harness/platform_launch.py", "gates/gate_runner.py"):
        require_source_file(kit / relative, "native-host-install")
    files = [(source, source.relative_to(kit).as_posix()) for source in sorted((kit / "harness").glob("*.py"))]
    pool = kit / "extensions" / "architrave-native" / "pool_replenishment.mjs"
    require_source_file(pool, "native-host-install")
    files.append((pool, "extensions/architrave-native/pool_replenishment.mjs"))
    if (kit / "harness" / "architecture_adapter.py").exists():
        # The optional architecture command source-launches this helper beside the adapter.
        files.append((kit / "harness" / "StructurizrIndex.java", "harness/StructurizrIndex.java"))
    files.extend((kit / "gates" / name, f"gates/{name}") for name in
                 ("gate_runner.py", "delivery_audit.py", "delivery_check.py"))
    for source, _ in files:
        require_source_file(source, "native-host-install")
    digest = hashlib.sha256(extension.read_bytes())
    for source, relative in files:
        digest.update(relative.encode("utf-8"))
        digest.update(source.read_bytes())
    if session_dir is None:
        state_root = trusted_user_state_root()
        _ensure_private_directory(state_root, "native-host-install")
        _ensure_private_directory(state_root / "native-host", "native-host-install")
        root = state_root / "native-host" / digest.hexdigest()
    else:
        _ensure_private_directory(session_dir / "extensions", label)
        _ensure_private_directory(active, label)
        _ensure_private_directory(active / "runtime", label)
        root = active / "runtime" / digest.hexdigest()
    _ensure_private_directory(root, "native-host-install")
    _ensure_private_directory(root / "extensions", "native-host-install")
    _ensure_private_directory(root / "extensions" / "architrave-native", "native-host-install")
    installed_files = {}
    for source, relative in files:
        destination = root / relative
        _replace_private_bytes(source.read_bytes(), destination, "native-host-install")
        installed_files[str(destination)] = sha256_file(destination)
    python = Path(sys.executable).resolve()
    if session_dir is None:
        copilot = state_root.parent / ".copilot"
        _ensure_private_directory(copilot, "native-host-install")
        _ensure_private_directory(copilot / "extensions", "native-host-install")
        active = copilot / "extensions" / "architrave-native"
        _ensure_private_directory(active, "native-host-install")
    content = extension.read_bytes()
    manifest = {
        "schema": "architrave.native-installation.v1", "version": plugin_version(kit, "native-host-install"),
        "root": str(root), "python": str(python), "pythonSha256": sha256_file(python),
        "extensionSha256": hashlib.sha256(content).hexdigest(), "files": installed_files,
    }
    _atomic_private_json(active / "installation.json", manifest)
    _replace_private_bytes(content, active / "extension.mjs", "native-host-install")
    print(json.dumps({"status": "staged" if session_dir is not None else "installed",
                     "extension": str(active), **manifest}, indent=2))
    print("Reload supported host extensions. Older hosts without tasks RPC fail early; there is no agent CLI fallback.",
          file=sys.stderr)
    return 0


def install_exact_target_executor(args: argparse.Namespace, kit: Path) -> int:
    source = kit / "trusted" / "exact_target_observer.py"
    require_source_file(source, "executor-install")
    source_bytes = source.read_bytes()
    state_root = trusted_user_state_root()
    executors_root = state_root / "executors"
    source_digest = hashlib.sha256(source_bytes).hexdigest()
    executor_root = executors_root / "exact-target-v1" / source_digest[:32]
    adapter = executor_root / "observer.py"
    executable = Path(sys.executable).resolve()
    if not executable.is_absolute() or not _is_regular_file(executable.lstat()):
        raise InstallerError("executor-install: Python executable is unsafe")
    executable_digest = sha256_file(executable)
    remote = bool(args.ssh_host)
    artifact_path_value = args.artifact_path if remote else str(Path(args.artifact_path).expanduser())
    workspace_value = args.workspace if remote else str(Path(args.workspace).expanduser())
    paths_are_absolute = (
        PurePosixPath(artifact_path_value).is_absolute() and PurePosixPath(workspace_value).is_absolute()
        if remote
        else Path(artifact_path_value).is_absolute() and Path(workspace_value).is_absolute()
    )
    if not paths_are_absolute:
        raise InstallerError("executor-install: artifact path and workspace must be absolute", code=2)
    if not re.fullmatch(r"[0-9a-f]{64}", args.sha256):
        raise InstallerError("executor-install: target SHA-256 must be 64 lowercase hex characters", code=2)
    identity = {
        "provider": args.provider,
        "artifact": args.artifact,
        "version": args.version,
        "sha256": args.sha256,
        "environment": args.environment,
        "workspace": workspace_value,
        "acceptanceTarget": args.acceptance_target,
    }
    if any(not isinstance(value, str) or not value for value in identity.values()) or set(identity) != TARGET_IDENTITY_FIELDS:
        raise InstallerError("executor-install: target identity fields must be non-empty", code=2)
    registry_path = state_root / "executors.json"
    registry: dict[str, object]
    if registry_path.exists():
        info = registry_path.lstat()
        if not _is_regular_file(info):
            raise InstallerError("executor-install: trusted executor registry is unsafe")
        if os.name != "nt" and (info.st_uid != os.getuid() or (info.st_mode & 0o077) != 0):
            raise InstallerError("executor-install: trusted executor registry permissions are unsafe")
        try:
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise InstallerError("executor-install: trusted executor registry is invalid") from exc
        if registry.get("schema") != EXECUTOR_REGISTRY_SCHEMA or not isinstance(registry.get("exactTarget"), dict):
            raise InstallerError("executor-install: trusted executor registry schema is invalid")
        targets = registry["exactTarget"].get("targets")
        if not isinstance(targets, list):
            raise InstallerError("executor-install: trusted target registry is invalid")
    else:
        registry = {"schema": EXECUTOR_REGISTRY_SCHEMA, "exactTarget": {"targets": []}}
        targets = registry["exactTarget"]["targets"]
    ssh_settings = None
    identity_source = None
    known_hosts_source = None
    identity_bytes = None
    known_hosts_bytes = None
    ssh_base = None
    ssh_root = None
    if remote:
        required_remote = {
            "ssh_user": args.ssh_user,
            "ssh_host_key_alias": args.ssh_host_key_alias,
            "ssh_executable": args.ssh_executable,
            "ssh_identity": args.ssh_identity,
            "ssh_known_hosts": args.ssh_known_hosts,
            "ssh_remote_python": args.ssh_remote_python,
            "ssh_remote_adapter": args.ssh_remote_adapter,
            "ssh_remote_adapter_sha256": args.ssh_remote_adapter_sha256,
        }
        if any(not value for value in required_remote.values()):
            raise InstallerError("executor-install: all SSH trust settings are required for a remote target", code=2)
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.ssh_host)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.ssh_host_key_alias)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.ssh_user)
            or not re.fullmatch(r"/[A-Za-z0-9_./+-]+", args.ssh_remote_python)
            or not re.fullmatch(r"/[A-Za-z0-9_./+-]+", args.ssh_remote_adapter)
            or not re.fullmatch(r"[0-9a-f]{64}", args.ssh_remote_adapter_sha256)
        ):
            raise InstallerError("executor-install: SSH host, user, remote paths, or adapter pin are invalid", code=2)
        ssh_executable = Path(args.ssh_executable).expanduser().resolve()
        identity_source = Path(args.ssh_identity).expanduser().resolve()
        known_hosts_source = Path(args.ssh_known_hosts).expanduser().resolve()
        if os.name == "nt":
            ssh_trust_root = approved_ssh_trust_root(state_root).resolve()
            for path, label in ((identity_source, "SSH identity"), (known_hosts_source, "SSH known-hosts")):
                try:
                    path.relative_to(ssh_trust_root)
                except ValueError as exc:
                    raise InstallerError(
                        f"executor-install: {label} must live under the approved user .ssh trust root"
                    ) from exc
        for path, label in (
            (ssh_executable, "SSH executable"),
            (identity_source, "SSH identity"),
            (known_hosts_source, "SSH known-hosts"),
        ):
            if not path.is_absolute() or not _is_regular_file(path.lstat()):
                raise InstallerError(f"executor-install: {label} is unsafe")
        identity_bytes = identity_source.read_bytes()
        known_hosts_bytes = known_hosts_source.read_bytes()
        identity_digest = hashlib.sha256(identity_bytes).hexdigest()
        known_hosts_digest = hashlib.sha256(known_hosts_bytes).hexdigest()
        relay_id = hashlib.sha256(
            (
                f"{args.ssh_user}@{args.ssh_host}:{args.ssh_port}\0"
                f"{identity_digest}\0{known_hosts_digest}\0"
                f"{json.dumps(identity, separators=(',', ':'), sort_keys=True)}\0"
                f"{artifact_path_value}\0{workspace_value}"
            ).encode("utf-8")
        ).hexdigest()[:16]
        ssh_base = state_root / "ssh"
        ssh_root = ssh_base / relay_id
        if os.name == "nt":
            identity_path = identity_source
            known_hosts = known_hosts_source
        else:
            identity_path = ssh_root / "identity"
            known_hosts = ssh_root / "known_hosts"
        ssh_settings = {
            "executable": str(ssh_executable),
            "executableSha256": sha256_file(ssh_executable),
            "host": args.ssh_host,
            "hostKeyAlias": args.ssh_host_key_alias,
            "port": args.ssh_port,
            "user": args.ssh_user,
            "identityFile": str(identity_path),
            "identityFileSha256": identity_digest,
            "knownHosts": str(known_hosts),
            "knownHostsSha256": known_hosts_digest,
            "remotePython": args.ssh_remote_python,
            "remoteAdapter": args.ssh_remote_adapter,
            "remoteAdapterSha256": args.ssh_remote_adapter_sha256,
        }
    target = {
        "identity": identity,
        "transport": "ssh" if remote else "local",
        "artifactPath": artifact_path_value,
        "workspaceMode": args.workspace_mode,
        "ssh": ssh_settings,
        "reconciliation": None,
    }
    reconciliation_values = (
        getattr(args, "reconcile_run_id", None),
        getattr(args, "reconcile_task_id", None),
        getattr(args, "reconcile_operation", None),
        getattr(args, "reconcile_target", None),
        getattr(args, "reconcile_outcome", None),
        getattr(args, "reconcile_process_id", None),
    )
    if any(value is not None for value in reconciliation_values):
        if any(value is None for value in reconciliation_values):
            raise InstallerError("executor-install: all reconciliation fields are required together", code=2)
        target["reconciliation"] = {
            "runId": reconciliation_values[0],
            "taskId": reconciliation_values[1],
            "operation": reconciliation_values[2],
            "target": reconciliation_values[3],
            "outcome": reconciliation_values[4],
            "processId": reconciliation_values[5],
        }
    targets[:] = [
        item
        for item in targets
        if not isinstance(item, dict) or item.get("identity") != identity
    ]
    targets.append(target)
    providers = sorted(
        {
            item["identity"]["provider"]
            for item in targets
            if isinstance(item, dict)
            and isinstance(item.get("identity"), dict)
            and isinstance(item["identity"].get("provider"), str)
        }
    )
    _ensure_private_directory(state_root, "executor-install")
    _ensure_private_directory(executors_root, "executor-install")
    _ensure_private_directory(executors_root / "exact-target-v1", "executor-install")
    _ensure_private_directory(executor_root, "executor-install")
    _replace_private_bytes(source_bytes, adapter, "executor-install")
    if remote:
        assert ssh_base is not None and ssh_root is not None
        assert identity_bytes is not None and known_hosts_bytes is not None
        if os.name != "nt":
            _ensure_private_directory(ssh_base, "executor-install")
            _ensure_private_directory(ssh_root, "executor-install")
            _replace_private_bytes(identity_bytes, Path(ssh_settings["identityFile"]), "executor-install")
            _replace_private_bytes(known_hosts_bytes, Path(ssh_settings["knownHosts"]), "executor-install")
    registry["exactTarget"] = {
        "executable": str(executable),
        "executableSha256": executable_digest,
        "adapter": str(adapter.resolve()),
        "adapterSha256": source_digest,
        "allowedProviders": providers,
        "allowedCheckpointTypes": ["SAFE_WRITE_TARGET_REQUIRED", "SIDE_EFFECT_RECONCILIATION_REQUIRED"],
        "timeoutSeconds": args.timeout_seconds,
        "targets": targets,
    }
    _atomic_private_json(registry_path, registry)
    print(f"Architrave trusted exact-target executor installed: {adapter}")
    print(f"Trusted target enrolled for provider: {args.provider}")
    return 0


def require_source_file(path: Path, label: str) -> None:
    info = _lstat(path)
    if info is None or not _is_regular_file(info):
        raise InstallerError(f"{label}: packaged source is not a regular non-link file: {path}")
    try:
        with path.open("rb") as stream:
            stream.read(1)
    except OSError as exc:
        raise InstallerError(f"{label}: packaged source is not readable: {path}") from exc


def require_source_tree(path: Path, label: str) -> None:
    info = _lstat(path)
    if info is None or not _is_real_dir(info):
        raise InstallerError(f"{label}: packaged source is not a real directory: {path}")
    for current, directories, files in os.walk(path, followlinks=False):
        current_path = Path(current)
        for name in (*directories, *files):
            entry = current_path / name
            entry_info = _lstat(entry)
            if entry_info is None:
                raise InstallerError(f"{label}: packaged source disappeared: {entry}")
            if name in directories:
                valid = _is_real_dir(entry_info)
            else:
                valid = _is_regular_file(entry_info)
            if not valid:
                raise InstallerError(f"{label}: packaged source tree contains an unsafe entry: {entry}")
            if name in files:
                require_source_file(entry, label)


class ManagedRoot:
    """Fail-closed writes confined to one canonical repository root."""

    def __init__(self, root: Path, label: str) -> None:
        try:
            resolved = root.expanduser().resolve(strict=True)
        except (FileNotFoundError, OSError) as exc:
            raise InstallerError(f"{label}: target dir not found: {root}") from exc
        info = _lstat(resolved)
        if info is None or not _is_real_dir(info):
            raise InstallerError(f"{label}: target root must resolve to a real directory")
        self.root = resolved
        self.identity = (info.st_dev, info.st_ino)
        self.label = label
        self.transaction: ManagedTransaction | None = None
        self.planned_dirs: set[Path] = set()

    def path(self, relative: str) -> Path:
        pure = PurePosixPath(relative)
        raw_parts = relative.split("/")
        if (
            not relative
            or pure.is_absolute()
            or "\\" in relative
            or ":" in relative
            or any(part in ("", ".", "..") for part in raw_parts)
        ):
            raise InstallerError(f"{self.label}: unsafe managed path '{relative}'")
        candidate = self.root.joinpath(*pure.parts)
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise InstallerError(f"{self.label}: managed path escapes target root: {relative}") from exc
        return candidate

    @contextmanager
    def pinned_parent(self, relative: str, *, create: bool = False):
        """Pin ancestors through each mutation; POSIX leaf operations use dir_fd."""
        path = self.path(relative)
        descriptors = []
        handles = []
        try:
            if os.name == "nt":
                import ctypes

                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                              ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
                kernel.CreateFileW.restype = ctypes.c_void_p
                kernel.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel.CloseHandle.restype = ctypes.c_int
                parents = [*reversed(self.root.parents), self.root]
                current = self.root
                for part in path.parent.relative_to(self.root).parts:
                    current /= part
                    parents.append(current)
                for parent in parents:
                    info = _lstat(parent)
                    if info is None and create and parent.is_relative_to(self.root):
                        parent.mkdir()
                        info = _lstat(parent)
                    if info is None or not _is_real_dir(info):
                        raise InstallerError(f"{self.label}: unsafe transaction parent: {parent}")
                    handle = kernel.CreateFileW(ManagedTransaction._native_path(parent), 1, 3, None,
                                                3, 0x02000000 | 0x00200000, None)
                    if handle == ctypes.c_void_p(-1).value:
                        raise OSError(ctypes.get_last_error(), f"cannot pin transaction parent: {parent}")
                    handles.append(handle)
                    after = _lstat(parent)
                    if (after is None or not _is_real_dir(after)
                            or (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino)):
                        raise InstallerError(f"{self.label}: transaction parent changed: {parent}")
                info = self.root.lstat()
                if (info.st_dev, info.st_ino) != self.identity:
                    raise InstallerError(f"{self.label}: target root changed")
                descriptor = None
                info = _lstat(path)
            else:
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                descriptor = os.open(self.root, flags)
                descriptors.append(descriptor)
                info = os.fstat(descriptor)
                if (info.st_dev, info.st_ino) != self.identity:
                    raise InstallerError(f"{self.label}: target root changed")
                for part in path.parent.relative_to(self.root).parts:
                    if create:
                        try:
                            os.mkdir(part, dir_fd=descriptor)
                        except FileExistsError:
                            pass
                    descriptor = os.open(part, flags, dir_fd=descriptor)
                    descriptors.append(descriptor)
                try:
                    info = os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
                except FileNotFoundError:
                    info = None
            if info is not None and not _is_regular_file(info):
                raise InstallerError(f"{self.label}: unsafe transaction file: {relative}")
            yield path if descriptor is None else path.name, descriptor
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)
            if handles:
                for handle in reversed(handles):
                    kernel.CloseHandle(handle)

    def preflight_dir(self, relative: str) -> None:
        path = self.path(relative)
        current = self.root
        for part in path.relative_to(self.root).parts:
            current /= part
            info = _lstat(current)
            if info is None:
                return
            if not _is_real_dir(info):
                raise InstallerError(
                    f"{self.label}: unsafe managed path '{relative}': "
                    f"component '{part}' is not a real directory"
                )

    def require_dir(self, relative: str) -> Path:
        self.preflight_dir(relative)
        path = self.path(relative)
        info = _lstat(path)
        if info is None and path in self.planned_dirs:
            return path
        if info is None or not _is_real_dir(info):
            raise InstallerError(
                f"{self.label}: unsafe managed path '{relative}': directory is missing or unsafe"
            )
        return path

    def ensure_dir(self, relative: str) -> Path:
        path = self.path(relative)
        if self.transaction is not None:
            self.preflight_dir(relative)
            self.planned_dirs.add(path)
            return path
        current = self.root
        built: list[str] = []
        for part in path.relative_to(self.root).parts:
            current /= part
            built.append(part)
            info = _lstat(current)
            if info is None:
                current.mkdir()
            elif not _is_real_dir(info):
                raise InstallerError(
                    f"{self.label}: unsafe managed path '{relative}': "
                    f"component '{part}' is not a real directory"
                )
            self.require_dir("/".join(built))
        return path

    def preflight_file(self, relative: str) -> None:
        path = self.path(relative)
        parent = path.parent
        if parent != self.root:
            self.preflight_dir(parent.relative_to(self.root).as_posix())
        info = _lstat(path)
        if info is not None and not _is_regular_file(info):
            raise InstallerError(
                f"{self.label}: unsafe managed path '{relative}': "
                "destination is not a regular non-link file"
            )

    def require_file(self, relative: str) -> Path:
        self.preflight_file(relative)
        path = self.path(relative)
        info = _lstat(path)
        if info is None or not _is_regular_file(info):
            raise InstallerError(
                f"{self.label}: unsafe managed path '{relative}': regular file is missing or unsafe"
            )
        return path

    def preflight_tree(self, relative: str) -> None:
        self.preflight_dir(relative)
        path = self.path(relative)
        info = _lstat(path)
        if info is None:
            return
        if not _is_real_dir(info):
            raise InstallerError(f"{self.label}: unsafe managed tree '{relative}'")
        for current, directories, files in os.walk(path, followlinks=False):
            current_path = Path(current)
            for name in (*directories, *files):
                entry = current_path / name
                entry_info = _lstat(entry)
                if entry_info is None:
                    raise InstallerError(f"{self.label}: managed entry disappeared: {entry}")
                if name in directories:
                    valid = _is_real_dir(entry_info)
                else:
                    valid = _is_regular_file(entry_info)
                if not valid:
                    raise InstallerError(
                        f"{self.label}: unsafe managed tree '{relative}': unsafe entry '{entry}'"
                    )

    def _write_temp(self, parent: Path, data: bytes, mode: int) -> Path:
        if parent != self.root:
            self.require_dir(parent.relative_to(self.root).as_posix())
        temp = parent / f".architrave.tmp.{uuid.uuid4().hex}"
        descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb", closefd=True) as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp, stat.S_IMODE(mode))
            return temp
        except Exception:
            try:
                os.close(descriptor)
            except OSError:
                pass
            temp.unlink(missing_ok=True)
            raise

    def replace_bytes(self, relative: str, data: bytes, mode: int = 0o644) -> None:
        if self.transaction is not None:
            self.transaction.stage_write(relative, data, mode, create_only=False)
            return
        self.preflight_file(relative)
        path = self.path(relative)
        parent_relative = path.parent.relative_to(self.root).as_posix()
        parent = self.root if path.parent == self.root else self.require_dir(parent_relative)
        temp = self._write_temp(parent, data, mode)
        try:
            self.preflight_file(relative)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        self.require_file(relative)

    def create_bytes(self, relative: str, data: bytes, mode: int = 0o644) -> None:
        if self.transaction is not None:
            self.transaction.stage_write(relative, data, mode, create_only=True)
            return
        self.preflight_file(relative)
        path = self.path(relative)
        if _lstat(path) is not None:
            raise InstallerError(f"{self.label}: managed destination already exists: {relative}")
        parent_relative = path.parent.relative_to(self.root).as_posix()
        if path.parent != self.root:
            self.require_dir(parent_relative)
        try:
            self.preflight_file(relative)
            if _lstat(path) is not None:
                raise InstallerError(f"{self.label}: managed destination appeared before create: {relative}")
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, stat.S_IMODE(mode))
        except FileExistsError as exc:
            raise InstallerError(
                f"{self.label}: managed destination appeared before create: {relative}"
            ) from exc
        try:
            with os.fdopen(descriptor, "wb", closefd=True) as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(path, stat.S_IMODE(mode))
        except Exception:
            try:
                os.close(descriptor)
            except OSError:
                pass
            path.unlink(missing_ok=True)
            raise
        self.require_file(relative)

    def replace_file(self, source: Path, relative: str) -> None:
        require_source_file(source, self.label)
        source_info = source.lstat()
        self.replace_bytes(relative, source.read_bytes(), stat.S_IMODE(source_info.st_mode))

    def create_file(self, source: Path, relative: str) -> None:
        require_source_file(source, self.label)
        source_info = source.lstat()
        self.create_bytes(relative, source.read_bytes(), stat.S_IMODE(source_info.st_mode))

    def remove_file(self, relative: str) -> None:
        if self.transaction is not None:
            self.transaction.stage_remove(relative)
            return
        self.preflight_file(relative)
        path = self.path(relative)
        if _lstat(path) is None:
            return
        self.require_file(relative)
        path.unlink()
        if _lstat(path) is not None:
            raise InstallerError(f"{self.label}: managed file remains after removal: {relative}")

    def copy_tree(self, source: Path, relative: str) -> None:
        require_source_tree(source, self.label)
        self.preflight_tree(relative)
        self.ensure_dir(relative)
        for current, directories, files in os.walk(source, followlinks=False):
            directories[:] = sorted(name for name in directories if name != "__pycache__")
            files = sorted(name for name in files if not name.endswith(".pyc"))
            current_path = Path(current)
            suffix = current_path.relative_to(source)
            destination_dir = PurePosixPath(relative, *suffix.parts).as_posix()
            self.ensure_dir(destination_dir)
            for name in files:
                destination = PurePosixPath(destination_dir, name).as_posix()
                self.replace_file(current_path / name, destination)


class ManagedTransaction:
    active: list["ManagedTransaction"] = []

    @staticmethod
    def _native_path(path: Path) -> str:
        value = str(path)
        if os.name != "nt" or value.startswith("\\\\?\\"):
            return value
        return "\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value

    def __init__(self, managed: ManagedRoot) -> None:
        self.managed = managed
        self.root = managed.root
        self.lock = self.root / ".architrave-install.lock"
        self.directory = self.root / ".architrave-install-transaction"
        self.operations: list[dict[str, object]] = []
        self.created_dirs: set[Path] = set()
        self.manual_action = False
        self.lock_descriptor: int | None = None
        self.lock_bytes: bytes | None = None

    def _open_lock(self, create: bool) -> int:
        if os.name != "nt":
            return os.open(self.lock, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) |
                           (os.O_CREAT | os.O_EXCL if create else 0), 0o600)
        import ctypes
        import msvcrt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                      ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = kernel.CreateFileW(self._native_path(self.lock), 0xC0000000, 7, None,
                                    1 if create else 3, 0x00200080, None)
        if handle == ctypes.c_void_p(-1).value:
            error = ctypes.get_last_error()
            if error in {80, 183}:
                raise FileExistsError(error, "installer lock exists")
            raise OSError(error, "installer lock cannot be opened")
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
        except OSError:
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel.CloseHandle.restype = ctypes.c_int
            kernel.CloseHandle(handle)
            raise

    def _lock_file(self, descriptor: int, unlock: bool = False) -> None:
        if os.name == "nt":
            import msvcrt
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_UNLCK if unlock else msvcrt.LK_NBLCK, 4096)
        else:
            import fcntl
            fcntl.flock(descriptor, fcntl.LOCK_UN if unlock else fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _lock_matches(self, expected: bytes) -> bool:
        if self.lock_descriptor is None:
            return False
        opened = os.fstat(self.lock_descriptor)
        current = _lstat(self.lock)
        os.lseek(self.lock_descriptor, 0, os.SEEK_SET)
        return (current is not None and _is_regular_file(current) and
                (opened.st_dev, opened.st_ino) == (current.st_dev, current.st_ino) and
                os.read(self.lock_descriptor, 4097) == expected)

    def _assert_lock_owned(self) -> None:
        if self.lock_bytes is None or not self._lock_matches(self.lock_bytes):
            raise InstallerError("install/update lock ownership changed; preserve transaction for manual recovery")

    def _release_lock(self) -> None:
        if self.lock_descriptor is None:
            return
        try:
            if self.lock_bytes is not None and self._lock_matches(self.lock_bytes):
                self.lock.unlink(missing_ok=True)
            elif self.lock_bytes is not None:
                self.manual_action = True
                print("MANUAL_ACTION_REQUIRED: changed installer lock preserved", file=sys.stderr)
        finally:
            descriptor, self.lock_descriptor = self.lock_descriptor, None
            try:
                self._lock_file(descriptor, unlock=True)
            finally:
                os.close(descriptor)

    def _write_manifest(self, value: dict[str, object]) -> None:
        self._write_artifact("manifest.json", (json.dumps(value, separators=(",", ":")) + "\n").encode())

    def _artifact(self, relative: str):
        return self.managed.pinned_parent(f".architrave-install-transaction/{relative}")

    @staticmethod
    def _read_entry(name, parent) -> tuple[bytes, int]:
        if os.name == "nt":
            import ctypes
            import msvcrt

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                          ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
            kernel.CreateFileW.restype = ctypes.c_void_p
            handle = kernel.CreateFileW(ManagedTransaction._native_path(Path(name)), 0x80000000,
                                        7, None, 3, 0x00200000, None)
            if handle == ctypes.c_void_p(-1).value:
                error = ctypes.get_last_error()
                if error in {2, 3}:
                    raise FileNotFoundError(error, "transaction input disappeared")
                raise OSError(error, "transaction input cannot be opened")
            try:
                descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
            except OSError:
                kernel.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel.CloseHandle(handle)
                raise
        else:
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not _is_regular_file(info):
                raise InstallerError("transaction input is not a regular file")
            return stream.read(), stat.S_IMODE(info.st_mode)

    def _read_artifact(self, relative: str) -> bytes:
        with self._artifact(relative) as (name, parent):
            return self._read_entry(name, parent)[0]

    def _write_artifact(self, relative: str, data: bytes, mode: int = 0o600) -> None:
        with self._artifact(relative) as (name, parent):
            temporary = f".architrave.tmp.{uuid.uuid4().hex}"
            temporary_name = Path(name).parent / temporary if parent is None else temporary
            descriptor = os.open(temporary_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode, dir_fd=parent)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                    if os.name != "nt":
                        os.fchmod(stream.fileno(), stat.S_IMODE(mode))
                os.replace(temporary_name, name, src_dir_fd=parent, dst_dir_fd=parent)
            finally:
                try:
                    os.unlink(temporary_name, dir_fd=parent)
                except FileNotFoundError:
                    pass

    def _recovery_manifest(self) -> dict[str, object]:
        self.managed.preflight_tree(".architrave-install-transaction")
        try:
            manifest = json.loads(self._read_artifact("manifest.json"))
        except (ValueError, UnicodeError) as exc:
            raise InstallerError("unreadable installer recovery manifest; manual recovery required") from exc
        if not isinstance(manifest, dict) or manifest.get("status") != "prepared":
            raise InstallerError("invalid installer recovery manifest; manual recovery required")
        operations = manifest.get("operations")
        applied, in_flight = manifest.get("applied"), manifest.get("inFlight")
        if (not isinstance(operations, list) or type(applied) is not int or not 0 <= applied <= len(operations)
                or in_flight is not None and (type(in_flight) is not int or in_flight != applied
                                             or not 0 <= in_flight < len(operations))):
            raise InstallerError("invalid installer recovery progress; manual recovery required")
        for index, item in enumerate(operations):
            if (not isinstance(item, dict) or item.get("kind") not in {"write", "remove"}
                    or not isinstance(item.get("relative"), str)
                    or type(item.get("existed")) is not bool
                    or type(item.get("createOnly", False)) is not bool
                    or item.get("backup") != (f"backup/{index}" if item["existed"] else None)
                    or item["kind"] == "write" and item.get("stage") != f"stage/{index}"
                    or item.get("backupSha256") is not None and (
                        not isinstance(item["backupSha256"], str)
                        or not re.fullmatch(r"[a-f0-9]{64}", item["backupSha256"]))
                    or item.get("createOnly") and (
                        not isinstance(item.get("expectedSha256"), str)
                        or not re.fullmatch(r"[a-f0-9]{64}", item["expectedSha256"]))):
                raise InstallerError("invalid installer recovery operation; manual recovery required")
            self.managed.preflight_file(item["relative"])
            if item.get("backup"):
                with self._artifact(item["backup"]):
                    pass
        directories = manifest.get("createdDirectories", [])
        if not isinstance(directories, list) or not all(isinstance(value, str) for value in directories):
            raise InstallerError("invalid installer recovery directories; manual recovery required")
        for relative in directories:
            self.managed.path(relative)
            self.managed.preflight_dir(relative)
        return manifest

    def _recover(self) -> None:
        self._assert_lock_owned()
        manifest = self._recovery_manifest()
        operations = manifest.get("operations", [])
        applied = int(manifest.get("applied", 0))
        in_flight = manifest["inFlight"]
        recoverable = [(index, item) for index, item in enumerate(operations)
                       if index < applied or index == in_flight]
        for _index, item in reversed(recoverable):
            with self.managed.pinned_parent(item["relative"], create=True) as (destination, parent):
                try:
                    info = os.stat(destination, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    info = None
                if item["kind"] == "write" and item.get("createOnly"):
                    with self._artifact(item["stage"]) as (stage, stage_parent):
                        stage_info = os.stat(stage, dir_fd=stage_parent, follow_symlinks=False)
                        owned = (info is not None and
                                 (info.st_dev, info.st_ino) == (stage_info.st_dev, stage_info.st_ino)
                                 and hashlib.sha256(self._read_entry(destination, parent)[0]).hexdigest()
                                 == item["expectedSha256"])
                    if owned:
                        os.unlink(destination, dir_fd=parent)
                    elif info is not None:
                        self.manual_action = True
                        print(f"MANUAL_ACTION_REQUIRED: late/custom create-only destination preserved: {item['relative']}",
                              file=sys.stderr)
                    continue
                if item["kind"] == "remove" and info is not None:
                    continue
                if item.get("backup"):
                    with self._artifact(item["backup"]) as (backup, backup_parent):
                        try:
                            content, _ = self._read_entry(backup, backup_parent)
                        except FileNotFoundError:
                            restored = (info is not None and item.get("backupSha256") is not None
                                        and hashlib.sha256(self._read_entry(destination, parent)[0]).hexdigest()
                                        == item["backupSha256"])
                            if not restored:
                                raise InstallerError("recovery backup is missing; manual recovery required")
                        else:
                            if (item.get("backupSha256") is not None
                                    and hashlib.sha256(content).hexdigest() != item["backupSha256"]):
                                raise InstallerError("recovery backup changed; manual recovery required")
                            os.replace(backup, destination, src_dir_fd=backup_parent, dst_dir_fd=parent)
                elif not item.get("existed") and info is not None:
                    os.unlink(destination, dir_fd=parent)
        for directory in sorted(
            (self.root / value for value in manifest.get("createdDirectories", [])),
            key=lambda path: len(path.parts),
            reverse=True,
        ):
            try:
                directory.rmdir()
            except OSError:
                pass
        shutil.rmtree(self.directory)

    def __enter__(self) -> "ManagedTransaction":
        self.managed.preflight_file(".architrave-install.lock")
        created = False
        try:
            descriptor = self._open_lock(create=True)
            created = True
        except FileExistsError:
            descriptor = self._open_lock(create=False)
        self.lock_descriptor = descriptor
        locked = False
        try:
            self._lock_file(descriptor)
            locked = True
            if not created:
                os.lseek(descriptor, 0, os.SEEK_SET)
                previous = os.read(descriptor, 4097)
                try:
                    owner = json.loads(previous)
                    pid = owner["pid"]
                    if not isinstance(pid, int) or isinstance(pid, bool) or not 0 < pid <= 0x7FFFFFFF:
                        raise ValueError("invalid owner PID")
                    if (not isinstance(owner["nonce"], str) or
                            not re.fullmatch(r"[0-9a-f]{32}", owner["nonce"])):
                        raise ValueError("invalid owner nonce")
                except (ValueError, KeyError, TypeError):
                    raise InstallerError("unreadable/in-progress installer lock ownership; manual recovery required")
                if _pid_alive(pid):
                    raise InstallerError(f"{self.managed.label}: target is locked by another install/update")
                if not self._lock_matches(previous):
                    raise InstallerError("installer lock identity changed during dead-owner recovery; preserved")
            self.lock_bytes = (json.dumps({"pid": os.getpid(), "createdAt": time.time(),
                                           "nonce": uuid.uuid4().hex}) + "\n").encode("utf-8")
            os.lseek(descriptor, 0, os.SEEK_SET)
            os.ftruncate(descriptor, 0)
            if os.write(descriptor, self.lock_bytes) != len(self.lock_bytes):
                raise InstallerError("installer ownership write was incomplete; manual recovery required")
            os.fsync(descriptor)
            self._assert_lock_owned()
            if _lstat(self.directory) is not None:
                self._recover()
            with self.managed.pinned_parent(".architrave-install-transaction/.initializing", create=True) as (_, parent):
                for name in ("stage", "backup"):
                    os.mkdir(self.directory / name if parent is None else name, dir_fd=parent)
        except Exception:
            if locked:
                self._release_lock()
            else:
                self.lock_descriptor = None
                os.close(descriptor)
            raise
        self.managed.transaction = self
        self.active.append(self)
        return self

    def stage_write(self, relative: str, data: bytes, mode: int, *, create_only: bool) -> None:
        self.managed.preflight_file(relative)
        destination = self.managed.path(relative)
        if create_only and _lstat(destination) is not None:
            raise InstallerError(f"{self.managed.label}: managed destination already exists: {relative}")
        index = len(self.operations)
        self._write_artifact(f"stage/{index}", data, mode)
        self.operations.append(
            {"kind": "write", "relative": relative, "stage": f"stage/{index}", "mode": mode,
             "createOnly": create_only, "expectedSha256": hashlib.sha256(data).hexdigest()}
        )
        parent = destination.parent
        while parent != self.root and _lstat(parent) is None:
            self.created_dirs.add(parent)
            parent = parent.parent

    def stage_remove(self, relative: str) -> None:
        self.managed.preflight_file(relative)
        self.operations.append({"kind": "remove", "relative": relative})

    def commit(self) -> None:
        self._assert_lock_owned()
        manifest_operations: list[dict[str, object]] = []
        for index, operation in enumerate(self.operations):
            backup_name = None
            backup_digest = None
            relative = str(operation["relative"])
            self.managed.preflight_file(relative)
            existed = _lstat(self.managed.path(relative)) is not None
            if existed:
                with self.managed.pinned_parent(relative) as (destination, parent):
                    content, mode = self._read_entry(destination, parent)
                    backup_name = f"backup/{index}"
                    self._write_artifact(backup_name, content, mode)
                    backup_digest = hashlib.sha256(content).hexdigest()
            manifest_operations.append(
                {
                    **operation,
                    "existed": existed,
                    "backup": backup_name,
                    "backupSha256": backup_digest,
                }
            )
        manifest = {
            "status": "prepared",
            "applied": 0,
            "inFlight": None,
            "operations": manifest_operations,
            "createdDirectories": [
                path.relative_to(self.root).as_posix()
                for path in sorted(self.created_dirs, key=lambda value: len(value.parts))
            ],
        }
        self._write_manifest(manifest)
        fail_after = os.environ.get("ARCHITRAVE_INSTALL_FAIL_AFTER")
        try:
            for index, operation in enumerate(manifest_operations):
                self._assert_lock_owned()
                if fail_after is not None and int(fail_after) == index:
                    raise OSError(f"injected install/update failure at replacement {index}")
                relative = str(operation["relative"])
                manifest["inFlight"] = index
                self._write_manifest(manifest)
                with self.managed.pinned_parent(relative, create=True) as (destination, parent):
                    if operation["kind"] == "write":
                        with self._artifact(operation["stage"]) as (stage, stage_parent):
                            if operation.get("createOnly"):
                                os.link(stage, destination, src_dir_fd=stage_parent, dst_dir_fd=parent,
                                        follow_symlinks=False)
                            else:
                                os.replace(stage, destination, src_dir_fd=stage_parent, dst_dir_fd=parent)
                    else:
                        try:
                            os.unlink(destination, dir_fd=parent)
                        except FileNotFoundError:
                            pass
                manifest["applied"] = index + 1
                manifest["inFlight"] = None
                self._write_manifest(manifest)
        except Exception:
            if self.lock_bytes is not None and self._lock_matches(self.lock_bytes):
                self._recover()
            raise
        shutil.rmtree(self.directory)
        if self in self.active:
            self.active.remove(self)

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.managed.transaction = None
        try:
            if exc_type is None:
                self.commit()
            elif self.directory.exists() and self.lock_bytes is not None and self._lock_matches(self.lock_bytes):
                shutil.rmtree(self.directory)
        finally:
            self._release_lock()
            if self in self.active:
                self.active.remove(self)

    def abort(self) -> None:
        self.managed.transaction = None
        if (self.directory.exists() and not (self.directory / "manifest.json").exists()
                and self.lock_bytes is not None and self._lock_matches(self.lock_bytes)):
            shutil.rmtree(self.directory)
        self._release_lock()
        if self in self.active:
            self.active.remove(self)


class JsonObject(list[tuple[str, object]]):
    pass


def read_update_profile(config_path: Path) -> str:
    try:
        parsed = json.loads(
            config_path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=lambda pairs: JsonObject(pairs),
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InstallerError(f"update: invalid architrave.config.json ({exc})", 2) from exc
    if not isinstance(parsed, JsonObject):
        raise InstallerError("update: invalid architrave.config.json (root must be a JSON object)", 2)
    kind_like = [key for key, _ in parsed if key.lower() == "kind"]
    if any(key != "kind" for key in kind_like):
        raise InstallerError(
            "update: invalid architrave.config.json (kind property is case-sensitive)", 2
        )
    kinds = [value for key, value in parsed if key == "kind"]
    if len(kinds) > 1:
        raise InstallerError(
            "update: invalid architrave.config.json (kind must occur at most once)", 2
        )
    if not kinds:
        return "application"
    if kinds[0] != "knowledge" or not isinstance(kinds[0], str):
        raise InstallerError(
            "update: invalid architrave.config.json (kind must be absent or 'knowledge')", 2
        )
    return "knowledge"


def plugin_version(kit: Path, label: str) -> str:
    try:
        manifest = json.loads((kit / "plugin.json").read_text(encoding="utf-8"))
        version = manifest["version"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise InstallerError(f"{label}: plugin version is invalid") from exc
    if not isinstance(version, str) or not version:
        raise InstallerError(f"{label}: plugin version is invalid")
    return version


def preflight_common(
    managed: ManagedRoot,
    kit: Path,
    *,
    source_trees: tuple[str, ...],
    destination_trees: tuple[str, ...],
    destination_files: tuple[str, ...],
    source_files: tuple[str, ...],
) -> None:
    for source_tree in source_trees:
        require_source_tree(kit / source_tree, managed.label)
    for source_file in source_files:
        require_source_file(kit / source_file, managed.label)
    for destination_tree in destination_trees:
        managed.preflight_tree(destination_tree)
    for destination_file in destination_files:
        managed.preflight_file(destination_file)


def preflight_text(managed: ManagedRoot, relative: str) -> None:
    path = managed.path(relative)
    if _lstat(path) is None:
        return
    try:
        managed.require_file(relative).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise InstallerError(f"{managed.label}: managed text file is not readable UTF-8: {relative}") from exc


def run_codex(kit: Path, managed: ManagedRoot, *, preflight: bool, label: str) -> None:
    if sys.version_info < (3, 11):
        raise InstallerError(f"{label}: --codex requires Python 3.11+", 2)
    helper = kit / "tools" / "codex-roles.py"
    spec = importlib.util.spec_from_file_location("architrave_codex_roles", helper)
    if spec is None or spec.loader is None:
        raise InstallerError(f"{label}: cannot load Codex role helper")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    outputs = module.planned_outputs(kit, managed.root)
    if preflight:
        return
    for destination, content in outputs:
        relative = destination.relative_to(managed.root).as_posix()
        managed.ensure_dir(destination.parent.relative_to(managed.root).as_posix())
        managed.replace_bytes(relative, content)


def install_agents(managed: ManagedRoot, kit: Path, profile: str) -> None:
    managed.ensure_dir(".github/agents")
    if profile == "knowledge":
        for name in KNOWLEDGE_AGENTS:
            managed.replace_file(kit / "agents" / f"{name}.agent.md", f".github/agents/{name}.agent.md")
        print("  ok agents -> .github/agents/ (knowledge crew)")
        return
    for source in sorted((kit / "agents").glob("*.agent.md")):
        managed.replace_file(source, f".github/agents/{source.name}")
    print("  ok agents -> .github/agents/")


def report_preserved_agents(managed: ManagedRoot, kit: Path, profile: str) -> None:
    print("  - agents left unchanged (--agents replaces managed roles; reconcile local edits first)")
    try:
        require_source_tree(kit / "agents", "update")
    except (InstallerError, OSError):
        print("    comparison unavailable: packaged agents/")
        return
    for source in sorted((kit / "agents").glob("*.agent.md")):
        if profile == "knowledge" and source.name.removesuffix(".agent.md") not in KNOWLEDGE_AGENTS:
            continue
        relative = f".github/agents/{source.name}"
        try:
            require_source_file(source, "update")
            managed.preflight_file(relative)
            if _lstat(managed.path(relative)) is None:
                print(f"    missing: {relative}")
                continue
            with managed.pinned_parent(relative) as (name, parent):
                content, _ = ManagedTransaction._read_entry(name, parent)
            if content != source.read_bytes():
                print(f"    differs from kit: {relative}")
        except (InstallerError, OSError):
            print(f"    comparison unavailable: {relative}")


def update_agents(managed: ManagedRoot, kit: Path, profile: str) -> None:
    managed.ensure_dir(".github/agents")
    if profile == "knowledge":
        retained = {f"{name}.agent.md" for name in KNOWLEDGE_AGENTS}
        for source in sorted((kit / "agents").glob("*.agent.md")):
            if source.name not in retained:
                managed.remove_file(f".github/agents/{source.name}")
        for name in KNOWLEDGE_AGENTS:
            managed.replace_file(kit / "agents" / f"{name}.agent.md", f".github/agents/{name}.agent.md")
        print("  ok agents refreshed (knowledge crew)")
        return
    for source in sorted((kit / "agents").glob("*.agent.md")):
        managed.replace_file(source, f".github/agents/{source.name}")
    print("  ok agents refreshed")


def copy_shared_assets(managed: ManagedRoot, kit: Path) -> None:
    managed.ensure_dir("gates")
    for name in GATE_FILES:
        managed.replace_file(kit / "gates" / name, f"gates/{name}")
    print("  ok gates")
    managed.ensure_dir("knowledge")
    managed.copy_tree(kit / "knowledge", "knowledge")
    print("  ok knowledge")
    managed.ensure_dir("harness")
    managed.copy_tree(kit / "harness", "harness")
    print("  ok harness")
    for relative in GUIDANCE_FILES:
        managed.ensure_dir(PurePosixPath(relative).parent.as_posix())
        managed.replace_file(kit / relative, relative)
    print("  ok adopted agent and delivery guidance")
    print("  optional joined Copilot Run bridge (supported hosts only): python <kit>/tools/install_update.py native-host-install")


def update_gitignore(managed: ManagedRoot) -> None:
    path = managed.path(".gitignore")
    if _lstat(path) is None:
        content = ""
    else:
        content = managed.require_file(".gitignore").read_text(encoding="utf-8")
    existing = set(content.splitlines())
    missing = [rule for rule in IGNORE_RULES if rule not in existing]
    if not missing:
        print("  - .gitignore already ignores Architrave private runtime files")
        return
    content += "\n# Architrave: private run evidence and isolated worker trees stay local.\n"
    content += "".join(f"{rule}\n" for rule in missing)
    managed.replace_bytes(".gitignore", content.encode("utf-8"))
    print("  ok .gitignore updated")


def update_agents_stanza(managed: ManagedRoot, kit: Path) -> None:
    path = managed.path("AGENTS.md")
    if _lstat(path) is None:
        content = "# AGENTS.md\n"
    else:
        content = managed.require_file("AGENTS.md").read_bytes().decode("utf-8")
    if content.count(BEGIN) != content.count(END):
        raise InstallerError(f"{managed.label}: AGENTS.md has unbalanced managed markers; repair it before updating")
    stanza = (kit / "templates" / "AGENTS.stanza.md").read_text(encoding="utf-8").rstrip()
    block = f"{BEGIN}\n{stanza}\n{END}"
    if BEGIN in content:
        begin, end = content.index(BEGIN), content.index(END)
        if content.count(BEGIN) != 1 or end < begin or BEGIN not in content.splitlines() or END not in content.splitlines():
            raise InstallerError(f"{managed.label}: AGENTS.md has malformed managed markers; repair it before updating")
        refreshed = content[:begin] + block + content[end + len(END):]
    else:
        separator = "\n" if content.endswith("\n") else "\n\n"
        refreshed = content + separator + block + "\n"
    managed.replace_bytes("AGENTS.md", refreshed.encode("utf-8"))
    print("  ok AGENTS.md stanza refreshed")


def assert_required_tree_staged(transaction: ManagedTransaction) -> None:
    staged = {str(item["relative"]) for item in transaction.operations if item["kind"] == "write"}
    required = {
        "harness/board_data.py",
        "harness/board_view.py",
        "harness/board.css",
        "harness/board.js",
        "harness/architrave_runtime.py",
        "harness/native_host.py",
        "gates/gate_runner.py",
        "knowledge/execution-policy.md",
    }
    missing = sorted(required - staged)
    if missing:
        raise InstallerError(
            "install/update transaction is missing required managed tree files: " + ", ".join(missing)
        )


def install(args: argparse.Namespace, kit: Path) -> int:
    managed = ManagedRoot(Path(args.target or os.getcwd()), "install")
    if managed.root == kit:
        raise InstallerError("install: refusing to install the kit into itself")
    constitutions = tuple(sorted(kit.glob("constitution-*.md")))
    source_files = (
        "templates/AGENTS.stanza.md",
        "templates/copilot-setup-steps.yml",
        "plugin.json",
    )
    if args.profile == "knowledge":
        source_files += ("kit/examples/knowledge.architrave.json",)
    elif not constitutions:
        raise InstallerError("install: packaged constitutions are missing")
    preflight_common(
        managed,
        kit,
        source_trees=("agents", "gates", "knowledge", "harness"),
        destination_trees=(
            ".github/agents",
            ".github/workflows",
            "gates",
            "knowledge",
            "harness",
        ),
        destination_files=GUIDANCE_FILES + (
            "architrave.config.json",
            ".gitignore",
            "AGENTS.md",
            "constitution-apple.md",
            "constitution-windows.md",
            ".github/workflows/copilot-setup-steps.yml",
            "gates/.kit-version",
        ),
        source_files=source_files + GUIDANCE_FILES,
    )
    for source in constitutions:
        require_source_file(source, "install")
    for relative in (".gitignore", "AGENTS.md"):
        preflight_text(managed, relative)
    try:
        (kit / "templates" / "AGENTS.stanza.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise InstallerError("install: packaged AGENTS stanza is not readable UTF-8") from exc
    version = plugin_version(kit, "install")
    if args.codex:
        run_codex(kit, managed, preflight=True, label="install")

    transaction = ManagedTransaction(managed)
    transaction.__enter__()
    print(f"Architrave -> installing into: {managed.root}")
    for directory in (".github/agents", ".github/workflows", "gates", "knowledge", "harness"):
        managed.ensure_dir(directory)
    install_agents(managed, kit, args.profile)
    copy_shared_assets(managed, kit)
    if args.profile == "application":
        for source in constitutions:
            managed.replace_file(source, source.name)
        print("  ok constitution -> constitution-*.md")
    else:
        print("  - constitution-*.md skipped (knowledge profile)")

    config = managed.path("architrave.config.json")
    if _lstat(config) is None:
        if args.profile == "knowledge":
            managed.create_file(kit / "kit" / "examples" / "knowledge.architrave.json", "architrave.config.json")
        else:
            managed.create_bytes("architrave.config.json", APPLICATION_CONFIG.encode("utf-8"))
        print(f"  ok scaffolded architrave.config.json (profile: {args.profile})")
    else:
        print("  - architrave.config.json present - left as-is")

    update_gitignore(managed)
    update_agents_stanza(managed, kit)
    setup = managed.path(".github/workflows/copilot-setup-steps.yml")
    if _lstat(setup) is None:
        managed.create_file(
            kit / "templates" / "copilot-setup-steps.yml",
            ".github/workflows/copilot-setup-steps.yml",
        )
        print("  ok .github/workflows/copilot-setup-steps.yml")
    else:
        print("  - copilot-setup-steps.yml present - merge jq install manually")
    if args.codex:
        run_codex(kit, managed, preflight=False, label="install")
    assert_required_tree_staged(transaction)
    managed.replace_bytes("gates/.kit-version", f"{version}\n".encode("utf-8"))
    transaction.__exit__(None, None, None)
    print(f"  ok stamped gates/.kit-version = {version}")
    print(f"\nDone. Edit architrave.config.json to match this repo (profile: {args.profile}).")
    return 2 if transaction.manual_action else 0


def update(args: argparse.Namespace, kit: Path) -> int:
    managed = ManagedRoot(Path(args.target or os.getcwd()), "update")
    if managed.root == kit:
        raise InstallerError("update: refusing to update the kit into itself")
    managed.preflight_file("architrave.config.json")
    config = managed.path("architrave.config.json")
    if _lstat(config) is None:
        raise InstallerError(
            f"update: {managed.root} has no safe architrave.config.json - run python tools/install_update.py install first"
        )
    profile = read_update_profile(managed.require_file("architrave.config.json"))
    constitutions = tuple(sorted(kit.glob("constitution-*.md")))
    if profile == "application" and not constitutions:
        raise InstallerError("update: packaged constitutions are missing")
    source_trees = ("gates", "knowledge", "harness") + (("agents",) if args.agents else ())
    destination_trees = ("gates", "knowledge", "harness")
    if args.agents:
        destination_trees += (".github/agents",)
    preflight_common(
        managed,
        kit,
        source_trees=source_trees,
        destination_trees=destination_trees,
        destination_files=GUIDANCE_FILES + (
            "architrave.config.json",
            ".gitignore",
            "AGENTS.md",
            "constitution-apple.md",
            "constitution-windows.md",
            "gates/.kit-version",
        ),
        source_files=GUIDANCE_FILES + (
            "templates/AGENTS.stanza.md",
            "plugin.json",
        ),
    )
    for source in constitutions:
        require_source_file(source, "update")
    for relative in (".gitignore", "AGENTS.md"):
        preflight_text(managed, relative)
    try:
        (kit / "templates" / "AGENTS.stanza.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise InstallerError("update: packaged AGENTS stanza is not readable UTF-8") from exc
    if args.codex:
        run_codex(kit, managed, preflight=True, label="update")
    version = plugin_version(kit, "update")

    transaction = ManagedTransaction(managed)
    transaction.__enter__()
    print(f"Architrave -> refreshing assets in: {managed.root} (kit v{version})")
    for directory in ("gates", "knowledge", "harness"):
        managed.ensure_dir(directory)
    if args.agents:
        update_agents(managed, kit, profile)
    else:
        report_preserved_agents(managed, kit, profile)
    copy_shared_assets(managed, kit)
    if profile == "knowledge":
        for name in ("constitution-apple.md", "constitution-windows.md"):
            managed.remove_file(name)
        print("  ok constitution removed/skipped (knowledge profile)")
    else:
        for source in constitutions:
            managed.replace_file(source, source.name)
        print("  ok constitution refreshed")
    update_gitignore(managed)
    update_agents_stanza(managed, kit)
    if args.codex:
        run_codex(kit, managed, preflight=False, label="update")
    assert_required_tree_staged(transaction)
    managed.replace_bytes("gates/.kit-version", f"{version}\n".encode("utf-8"))
    transaction.__exit__(None, None, None)
    print(f"  ok stamped gates/.kit-version = {version}")
    print("Done. (architrave.config.json left untouched.)")
    return 2 if transaction.manual_action else 0


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="install_update.py")
    subcommands = result.add_subparsers(dest="command", required=True)

    install_parser = subcommands.add_parser("install")
    install_parser.add_argument("--profile", choices=("application", "knowledge"), default="application")
    install_parser.add_argument("--codex", action="store_true")
    install_parser.add_argument("target", nargs="?")

    update_parser = subcommands.add_parser("update")
    update_parser.add_argument("--agents", action="store_true")
    update_parser.add_argument("--codex", action="store_true")
    update_parser.add_argument("target", nargs="?")

    executor = subcommands.add_parser("executor-install")
    executor.add_argument("--provider", required=True)
    executor.add_argument("--artifact", required=True)
    executor.add_argument("--artifact-path", required=True)
    executor.add_argument("--version", required=True)
    executor.add_argument("--sha256", required=True)
    executor.add_argument("--environment", required=True)
    executor.add_argument("--workspace", required=True)
    executor.add_argument("--acceptance-target", required=True)
    executor.add_argument(
        "--workspace-mode",
        choices=("exact-directory", "absent-or-exact-directory"),
        default="exact-directory",
    )
    executor.add_argument("--timeout-seconds", type=int, choices=range(1, 31), default=10)
    executor.add_argument("--ssh-host")
    executor.add_argument("--ssh-host-key-alias")
    executor.add_argument("--ssh-port", type=int, choices=range(1, 65536), default=22)
    executor.add_argument("--ssh-user")
    executor.add_argument("--ssh-executable")
    executor.add_argument("--ssh-identity")
    executor.add_argument("--ssh-known-hosts")
    executor.add_argument("--ssh-remote-python")
    executor.add_argument("--ssh-remote-adapter")
    executor.add_argument("--ssh-remote-adapter-sha256")
    executor.add_argument("--reconcile-run-id")
    executor.add_argument("--reconcile-task-id")
    executor.add_argument("--reconcile-operation")
    executor.add_argument("--reconcile-target")
    executor.add_argument("--reconcile-outcome", choices=("applied-closed", "closed-unknown"))
    executor.add_argument("--reconcile-process-id", type=int)
    subcommands.add_parser("native-host-install", help="install the minimal joined Copilot host extension and pinned Python bridge")
    native_stage = subcommands.add_parser("native-host-stage", help="stage a pinned native entry only inside an existing session-state directory; no user-profile install")
    native_stage.add_argument("session_dir", help="exact existing absolute session-state/<uuid> directory; not an SDK identity grant")
    canvas = subcommands.add_parser("canvas-install", help="opt-in install/refresh of the single-file Copilot Route Ribbon")
    canvas.add_argument("target")
    companion = subcommands.add_parser("companion-install", help="explicit one-file user companion adoption; default-on in future supported sessions")
    companion.add_argument("copilot_home", help="existing Copilot home directory; no global path is guessed")
    adoption = subcommands.add_parser("adoption-status", help="read-only version/hash provenance, never session-loaded proof")
    adoption.add_argument("target", nargs="?", default=".")
    return result


def install_canvas(kit: Path, target: Path) -> int:
    relative = ".github/extensions/architrave-ribbon/extension.mjs"
    source = kit / relative
    require_source_file(source, "canvas-install")
    managed = ManagedRoot(target, "canvas-install")
    if managed.root == kit:
        raise InstallerError("canvas-install: the kit already includes its project canvas")
    managed.preflight_tree(".github/extensions/architrave-ribbon")
    managed.preflight_file(relative)
    transaction = ManagedTransaction(managed)
    transaction.__enter__()
    managed.ensure_dir(".github/extensions/architrave-ribbon")
    managed.replace_file(source, relative)
    transaction.__exit__(None, None, None)
    print(f"Route Ribbon installed/refreshed: {managed.path(relative)}")
    print("Reload supported Copilot extensions. Optional canvas only; no plugin settings or canonical Run state changed.")
    return 0


def install_companion(kit: Path, copilot_home: Path) -> int:
    """Adopt only the passive renderer, not the plugin's agent/skill catalogs."""
    source = kit / ".github" / "extensions" / "architrave-ribbon" / "extension.mjs"
    require_source_file(source, "companion-install")
    managed = ManagedRoot(copilot_home, "companion-install")
    relative = "extensions/architrave-ribbon/extension.mjs"
    managed.preflight_tree("extensions/architrave-ribbon")
    managed.preflight_file(relative)
    transaction = ManagedTransaction(managed)
    transaction.__enter__()
    managed.ensure_dir("extensions/architrave-ribbon")
    managed.replace_file(source, relative)
    transaction.__exit__(None, None, None)
    print(f"Session companion installed/refreshed: {managed.path(relative)}")
    print("Future supported sessions auto-open once. Existing opt-out/preferences are preserved; no agents, skills, permissions or plugin settings changed.")
    return 0


def adoption_status(kit: Path, target: Path) -> int:
    """Read-only bytes/provenance; never claims a host loaded these instructions."""
    target = target.resolve()
    paths = {
        "harness/lifecycle.py": "harness/lifecycle.py",
        "harness/architrave_runtime.py": "harness/architrave_runtime.py",
        "gates/gate_runner.py": "gates/gate_runner.py",
        "agents/architrave.agent.md": ".github/agents/architrave.agent.md",
        "skills/architrave-cto/SKILL.md": None,
    }
    identities = {}
    for source, destination in paths.items():
        source_file = kit / source
        installed_file = target / destination if destination else None
        identities[source] = {
            "sourceSha256": sha256_file(source_file),
            "adoptedSha256": sha256_file(installed_file) if installed_file and installed_file.is_file() else None,
            "match": source_file.read_bytes() == installed_file.read_bytes() if installed_file and installed_file.is_file() else None,
        }
    stamp = target / "gates/.kit-version"
    print(json.dumps({
        "sourceVersion": plugin_version(kit, "adoption-status"), "sourcePath": str(kit.resolve()),
        "adoptedKitVersion": stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else None,
        "target": str(target), "identities": identities, "provenance": "read-only exact filesystem bytes",
        "sessionLoadedInstructions": "UNKNOWN; require host-loaded skill event/new-session observation",
        "hostWorkers": "UNKNOWN; query supported owner surface, not canonical activeWorkers",
        "consumerRunRepair": "not performed; owner-bound public APIs only", "mutationPerformed": False,
    }, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    kit = Path(__file__).resolve().parents[1]
    try:
        if args.command == "install":
            return install(args, kit)
        if args.command == "update":
            return update(args, kit)
        if args.command == "native-host-install":
            return install_native_host(kit)
        if args.command == "native-host-stage":
            return install_native_host(kit, session_dir=Path(args.session_dir))
        if args.command == "canvas-install":
            return install_canvas(kit, Path(args.target))
        if args.command == "companion-install":
            return install_companion(kit, Path(args.copilot_home))
        if args.command == "adoption-status":
            return adoption_status(kit, Path(args.target))
        return install_exact_target_executor(args, kit)
    except InstallerError as exc:
        if str(exc):
            print(str(exc), file=sys.stderr)
        return exc.code
    except (OSError, UnicodeError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    finally:
        for transaction in list(ManagedTransaction.active):
            transaction.abort()


if __name__ == "__main__":
    raise SystemExit(main())
