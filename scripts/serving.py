"""Project a verified Git archive into a separate Copilot local marketplace."""

import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tarfile

from bump_version import FIELDS, VERSION


INSTALLED_TESTS = {
    "scripts/test-delivery-check.py",
    "scripts/test-session-guard.py",
    "scripts/test-delivery-audit.py",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory(files):
    rows = [{"path": name, "mode": mode, "bytes": len(raw), "sha256": sha(raw)}
            for name, (mode, raw) in sorted(files.items())]
    return {"files": rows, "count": len(rows), "bytes": sum(row["bytes"] for row in rows),
            "sha256": sha(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode())}


def read_archive(path, entries):
    expected = {}
    for entry in entries.rstrip(b"\0").split(b"\0"):
        metadata, name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.decode().split()
        if (kind != "blob" or mode not in {"100644", "100755"}
                or Path(os.fsdecode(name)).is_absolute() or b".." in name.split(b"/")):
            raise ValueError(f"unsupported Git entry: {entry!r}")
        expected[os.fsdecode(name)] = (int(mode, 8) & 0o777, oid)
    files = {}
    with tarfile.open(path, "r:") as archive:
        for member in archive:
            if member.isdir():
                continue
            name = member.name
            if not member.isfile() or name not in expected or name in files:
                raise ValueError(f"unexpected archive entry: {name}")
            mode, oid = expected[name]
            raw = archive.extractfile(member).read()
            blob = f"blob {len(raw)}\0".encode() + raw
            digest = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
            if member.mode != mode or digest(blob).hexdigest() != oid:
                raise ValueError(f"archive differs from Git: {name}")
            files[name] = mode, raw
    if files.keys() != expected.keys():
        raise ValueError(f"missing archive entries: {expected.keys() - files.keys()}")
    return files


def verify_tree(root, expected):
    remaining = set(expected)

    def visit(directory):
        for path in directory.iterdir():
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                visit(path)
                continue
            name = path.relative_to(root).as_posix()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or name not in remaining
                    or (stat.S_IMODE(info.st_mode), path.read_bytes()) != expected[name]):
                raise ValueError(f"unexpected or changed serving entry: {name}")
            remaining.remove(name)

    visit(root)
    if remaining:
        raise ValueError(f"missing serving entries: {sorted(remaining)}")


def project(repo, output, installed):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])

    if os.name != "posix":
        raise ValueError("exact Git mode verification requires POSIX")
    commit = git("rev-parse", "HEAD^{commit}").decode().strip()
    tree = git("rev-parse", commit + "^{tree}").decode().strip()
    output = output.parent.resolve(strict=True) / output.name
    archive = output / "source.tar"
    market = output / "marketplace"
    kit = market / "architrave"
    manifest = market / ".github/plugin/marketplace.json"
    receipt = output / "inventory.json"
    if installed is None:
        output.mkdir(mode=0o700)
        git("-c", "tar.umask=0022", "archive", "--format=tar", "--output", archive, commit)
    else:
        if installed.absolute() != kit:
            raise ValueError(f"manager path must be {kit}")
    for path in (archive, kit, manifest, receipt):
        if any(p.is_symlink() for p in (path, *path.parents)):
            raise ValueError(f"linked package path: {path}")
    if installed is not None:
        for path in (archive, manifest, receipt):
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f"expected standalone package file: {path}")
    with archive.open("rb") as stream:
        archived = subprocess.check_output(["git", "get-tar-commit-id"], cwd=repo, stdin=stream)
    if archived.decode().strip() != commit:
        raise ValueError("archive commit differs from HEAD")
    source = read_archive(archive, git("ls-tree", "-rz", "--full-tree", commit))
    serving = {name: value for name, value in source.items()
               if name in INSTALLED_TESTS or not name.startswith(("assets/", "benchmarks/", "scripts/"))}
    if not INSTALLED_TESTS.issubset(serving):
        raise ValueError("missing installed regression")
    versions = {}
    for name, keys in FIELDS:
        value = json.loads(serving[name][1])
        for key in keys:
            value = value[key]
        versions[name + ":" + ".".join(map(str, keys))] = value
    version = versions["plugin.json:version"]
    if not isinstance(version, str) or not VERSION.fullmatch(version) or set(versions.values()) != {version}:
        raise ValueError(f"version drift: {versions}")
    catalog = json.loads(serving[".github/plugin/marketplace.json"][1])
    plugin, = catalog["plugins"]
    if plugin["name"] != "architrave" or plugin["source"] != ".":
        raise ValueError("unexpected source marketplace")
    catalog["name"] = "architrave-serving-" + commit[:12]
    plugin["source"] = "./architrave"
    data = (json.dumps(catalog, indent=2) + "\n").encode()
    record = {"commit": commit, "tree": tree, "versions": versions, "archive_sha256": sha(archive.read_bytes()),
              "source": inventory(source), "serving": inventory(serving), "marketplace_sha256": sha(data),
              "id": "architrave@" + catalog["name"]}
    if installed is None:
        for name, (mode, raw) in serving.items():
            path = kit / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(raw)
            path.chmod(mode)
        manifest.parent.mkdir(parents=True)
        manifest.write_bytes(data)
        receipt.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    verify_tree(kit, serving)
    if manifest.read_bytes() != data or json.loads(receipt.read_bytes()) != record:
        raise ValueError("marketplace or receipt differs from verified projection")
    print(json.dumps({**{k: v for k, v in record.items() if k not in ("source", "serving")},
                      **{k: {f: v for f, v in record[k].items() if f != "files"} for k in ("source", "serving")},
                      "path": str(kit)}, indent=2))
