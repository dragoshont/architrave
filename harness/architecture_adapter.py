#!/usr/bin/env python3
"""Optional, source-bound Structurizr/Python architecture checks, not authority."""

from __future__ import annotations

import argparse
import ast
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any, Sequence


PARSER_VERSION = "5.0.2"
CHECKER_VERSION = "2.18"
LIBRARIES_DIGEST = "9968e8c97bd73c0d51f7eb1929c5f7b14f2948753ea54b64515fb2fc10ffff3a"
LIMIT = 2 * 1024 * 1024
STATUSES = {"pass", "violation", "not verified", "not applicable"}


class ArchitectureError(ValueError):
    """Unsupported, missing or unsafe input cannot establish a pass."""


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def local_path(repo: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ArchitectureError(f"expected a repository-relative path: {relative!r}")
    path = repo / relative
    if not path.resolve().is_relative_to(repo.resolve()):
        raise ArchitectureError(f"path escapes repository through a symlink: {relative}")
    return path


def read_text(path: Path) -> str:
    if path.stat().st_size > LIMIT:
        raise ArchitectureError(f"input exceeds {LIMIT} bytes: {path.name}")
    return path.read_text(encoding="utf-8")


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(read_text(path))
    if not isinstance(value, dict):
        raise ArchitectureError(f"expected a JSON object: {path.name}")
    return value


def validate_artifact(artifact: dict[str, Any]) -> None:
    for name in ("model", "task"):
        if not isinstance(artifact.get(name), dict):
            raise ArchitectureError(f"artifact {name} must be an object")
    for name in ("contracts", "decisions"):
        if not isinstance(artifact.get(name, []), list) or any(
            not isinstance(path, str) for path in artifact.get(name, [])
        ):
            raise ArchitectureError(f"artifact {name} must be a list of paths")
    for name, fields, lists in (
        ("bindings", ("element",), ("paths", "modules")),
        ("exclusions", ("element", "reason"), ()),
        ("relationshipBindings", ("relationship",), ("paths", "contracts")),
        ("dependencyChecks", ("id", "config", "contract"), ("requiredPaths",)),
        ("eventChecks", ("id", "source", "symbol", "contract"), ()),
    ):
        if not isinstance(artifact.get(name, []), list):
            raise ArchitectureError(f"artifact {name} must be a list")
        for row in artifact.get(name, []):
            if not isinstance(row, dict) or any(not isinstance(row.get(field), str) or not row[field] for field in fields):
                raise ArchitectureError(f"artifact {name} requires explicit {', '.join(fields)}")
            for field in lists:
                if not isinstance(row.get(field, []), list) or any(not isinstance(item, str) for item in row.get(field, [])):
                    raise ArchitectureError(f"artifact {name}.{field} must be a list of strings")
            for field in ("shared", "closedWorld"):
                if field in row and not isinstance(row[field], bool):
                    raise ArchitectureError(f"artifact {name}.{field} must be an explicit boolean")
    for name in ("id", "objective"):
        if not isinstance(artifact["task"].get(name), str) or not artifact["task"][name]:
            raise ArchitectureError(f"task {name} must be explicit text")
    for name in ("acceptanceCriteria", "elements", "relationships", "mutablePaths", "tools", "expectedArtifacts", "qualityScenarios"):
        value = artifact["task"].get(name, [])
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ArchitectureError(f"task {name} must be a list of strings")
    for key in ("path", "edition", "authority"):
        if not isinstance(artifact["model"].get(key), str):
            raise ArchitectureError(f"model {key} must be explicit text")
    if artifact["model"].get("acceptanceRef") is not None and not isinstance(artifact["model"]["acceptanceRef"], str):
        raise ArchitectureError("model acceptanceRef must be a reported source reference")
    if artifact.get("behaviorScript") is not None and not isinstance(artifact["behaviorScript"], str):
        raise ArchitectureError("behaviorScript must be one explicit local Python path")


def matches(repo: Path, pattern: str) -> list[str]:
    local_path(repo, pattern)
    paths = sorted(path for path in repo.glob(pattern) if path.is_file())
    for path in paths:
        local_path(repo, path.relative_to(repo).as_posix())
    return [path.relative_to(repo).as_posix() for path in paths]


def claim(status: str, reason: str, **details: Any) -> dict[str, Any]:
    if status not in STATUSES:
        raise ArchitectureError(f"invalid result status: {status}")
    return {"status": status, "reason": reason, **details}


def aggregate(results: list[dict[str, Any]], reason: str) -> dict[str, Any]:
    status = next((status for status in ("violation", "not verified", "pass")
                   if any(row["status"] == status for row in results)), "not applicable")
    return claim(status, reason, checks=results)


def run(command: list[str], cwd: Path, *, text: str | None = None,
        env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, input=text, text=True, capture_output=True,
                          env=env, check=False)


def command_failure(command: list[str], error: OSError | subprocess.TimeoutExpired,
                    **details: Any) -> dict[str, Any]:
    if isinstance(error, subprocess.TimeoutExpired):
        output = "".join(value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""
                         for value in (error.stdout, error.stderr))
        return claim("not verified", str(error), command=command, timedOut=True,
                     timeoutSeconds=error.timeout, output=output[-16384:], **details)
    return claim("not verified", str(error), command=command, **details)


def parse_model(repo: Path, source: str, java: str | None,
                libraries: Path | None) -> tuple[dict[str, Any], dict[str, Any]]:
    parser: dict[str, Any] = {
        "name": "Structurizr DSL", "version": PARSER_VERSION,
        "distribution": "structurizr-cli v2025.11.09",
        "mode": "local model API; restricted, include/http/https disabled",
        "helper": file_digest(Path(__file__).with_name("StructurizrIndex.java")),
        "qualifiedLibrariesDigest": LIBRARIES_DIGEST,
    }
    text = read_text(local_path(repo, source))
    if "${" in text:
        return claim("not verified", "placeholder substitution is unsupported in restricted mode",
                     checker=parser), {}
    if not java or libraries is None:
        return claim("not verified", "configure a local Java 21+ executable and pinned Structurizr libraries",
                     checker=parser), {}
    jars = sorted(libraries.glob("*.jar"))
    parser["libraries"] = {path.name: file_digest(path) for path in jars}
    parser["librariesDigest"] = digest(parser["libraries"])
    parser["java"] = java
    if parser["librariesDigest"] != LIBRARIES_DIGEST:
        return claim("not verified", "missing, extra or changed pinned classpath libraries", checker=parser), {}
    command = [java, "-version"]
    try:
        version = run(command, repo)
        if version.returncode:
            return claim("not verified", "Java executable did not report its version", checker=parser,
                         command=command, exitCode=version.returncode, output=version.stderr[-4096:]), {}
        parser["runtime"] = (version.stderr or version.stdout).strip()
        command = [java, "-cp", os.pathsep.join(str(path.resolve()) for path in jars),
                   str(Path(__file__).with_name("StructurizrIndex.java"))]
        with tempfile.TemporaryDirectory(prefix="architrave-structurizr-") as temporary:
            result = run(command, Path(temporary), text=text,
                         env={"PATH": os.defpath, "LANG": "C.UTF-8"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        return command_failure(command, exc, checker=parser, scope=source), {}
    if result.returncode:
        return claim("not verified", "real restricted parser rejected the input or could not execute",
                     checker=parser, output=(result.stderr + result.stdout)[-8192:]), {}
    try:
        index = json.loads(result.stdout)
        if not isinstance(index.get("elements"), list) or not isinstance(index.get("relationships"), list):
            raise ArchitectureError("parser output has no model index")
    except (json.JSONDecodeError, AttributeError, ArchitectureError) as exc:
        return claim("not verified", f"invalid real parser output: {exc}", checker=parser), {}
    return claim("pass", "real parser accepted syntax/structure; not design or behavior acceptance",
                 checker=parser, scope=source), index


def bindings(repo: Path, artifact: dict[str, Any], index: dict[str, Any]) -> dict[str, Any]:
    elements = {row["id"] for row in index.get("elements", [])}
    relationships = {row["id"] for row in index.get("relationships", [])}
    selected = set(artifact["task"].get("elements", []))
    selected_relations = set(artifact["task"].get("relationships", []))
    rows: list[dict[str, Any]] = []
    owners: dict[str, list[dict[str, Any]]] = {}
    mapped: set[str] = set()
    for binding in artifact.get("bindings", []):
        element = binding["element"]
        mapped.add(element)
        files: list[str] = []
        missing: list[str] = []
        for pattern in binding.get("paths", []):
            found = matches(repo, pattern)
            files.extend(found)
            if not found:
                missing.append(pattern)
        status = "pass"
        reason = "explicit source binding"
        if element not in elements:
            status, reason = "not verified", "binding references a missing model element"
        elif missing or not files:
            status, reason = "not verified", "mapped sources missing or patterns empty"
        row = claim(status, reason, element=element, paths=sorted(set(files)), missing=missing,
                    modules=binding.get("modules", []), shared=bool(binding.get("shared", False)))
        rows.append(row)
        for path in row["paths"]:
            owners.setdefault(path, []).append(row)
    for exclusion in artifact.get("exclusions", []):
        element = exclusion["element"]
        if not exclusion.get("reason"):
            raise ArchitectureError("an exclusion requires a reason")
        rows.append(claim("not applicable", exclusion["reason"], element=element, excluded=True))
        mapped.add(element)
    for element in sorted(elements - mapped | selected - elements):
        rows.append(claim("not verified" if element in selected else "not applicable",
                          "unmapped selected element" if element in selected else "unmapped, outside selected task",
                          element=element))
    ambiguous = [path for path, entries in owners.items()
                 if len(entries) > 1 and not all(entry["shared"] for entry in entries)]
    for path in ambiguous:
        for row in owners[path]:
            row.update(status="not verified", reason="overlapping ownership is not explicitly shared")
    mapped_relations: set[str] = set()
    for binding in artifact.get("relationshipBindings", []):
        relationship = binding["relationship"]
        mapped_relations.add(relationship)
        references = binding.get("paths", []) + binding.get("contracts", [])
        missing = [path for path in references if not local_path(repo, path).is_file()]
        status = "pass" if relationship in relationships and references and not missing else "not verified"
        rows.append(claim(status, "explicit interface binding" if status == "pass"
                          else "missing relationship or interface source",
                          relationship=relationship, references=references, missing=missing))
    for relationship in sorted(relationships - mapped_relations | selected_relations - relationships):
        rows.append(claim("not verified" if relationship in selected_relations else "not applicable",
                          "unmapped selected relationship" if relationship in selected_relations
                          else "unmapped relationship; absence is not a forbidden dependency",
                          relationship=relationship))
    return aggregate(rows, "explicit bindings, exclusions, shared ownership and unmapped coverage")


def import_config(repo: Path, declaration: dict[str, Any]) -> tuple[configparser.ConfigParser, list[str]]:
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(read_text(local_path(repo, declaration["config"])))
    if "importlinter" not in config:
        raise ArchitectureError("only Import Linter INI configuration is supported")
    if set(config["importlinter"]) - {"root_package", "root_packages", "include_external_packages",
                                    "exclude_type_checking_imports"}:
        raise ArchitectureError("unsupported Import Linter settings; custom checker loading is not permitted")
    for section in config.sections():
        if section.startswith("importlinter:contract:") and config[section].get("type") != "forbidden":
            raise ArchitectureError("only real Import Linter forbidden contracts are supported in this slice")
    section = "importlinter:contract:" + declaration["contract"]
    if section not in config:
        raise ArchitectureError(f"required Import Linter contract missing: {declaration['contract']}")
    roots = config["importlinter"].get("root_packages", config["importlinter"].get("root_package", "")).split()
    if not roots or any(not re.fullmatch(r"[A-Za-z_]\w*", root) for root in roots):
        raise ArchitectureError("root packages must be explicit top-level Python package names")
    for key in ("source_modules", "forbidden_modules"):
        modules = config[section].get(key, "").split()
        if not modules or any(not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", item) for item in modules):
            raise ArchitectureError("empty or wildcard module sets are unsupported; bind explicit modules")
        for module in modules:
            if module.split(".")[0] in roots:
                path = module.replace(".", "/")
                if not local_path(repo, path + ".py").is_file() and not local_path(repo, path + "/__init__.py").is_file():
                    raise ArchitectureError(f"missing required checker module: {module}")
    return config, roots


def dependency_check(repo: Path, declaration: dict[str, Any], checker: str | None) -> dict[str, Any]:
    identity: dict[str, Any] = {"name": "Import Linter", "version": CHECKER_VERSION,
                              "config": declaration["config"], "contract": declaration["contract"]}
    config, roots = import_config(repo, declaration)
    identity["configDigest"] = file_digest(local_path(repo, declaration["config"]))
    required = declaration.get("requiredPaths", [])
    files = sorted({path for root in roots for path in matches(repo, root + "/**/*.py")})
    missing = [pattern for pattern in required if not matches(repo, pattern)]
    scope = {"requiredPatterns": required, "files": files, "missing": missing, "rootPackages": roots}
    details = {"id": declaration["id"], "scope": scope, "checker": identity,
               "exclusions": {key: config["importlinter:contract:" + declaration["contract"]][key]
                              for key in ("allowed_imports", "ignored_imports")
                              if key in config["importlinter:contract:" + declaration["contract"]]},
               "closedWorld": bool(declaration.get("closedWorld", False))}
    if not required or missing or not files:
        return claim("not verified", "required source coverage is empty or missing", **details)
    dynamic_modules = {"importlib", "builtins", "runpy", "pkgutil", "zipimport", "imp"}
    dynamic_builtins = {"__builtins__", "__import__"}
    for path in files:
        tree = ast.parse(read_text(local_path(repo, path)), filename=path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names):
                return claim("not verified", f"star import is outside declared static coverage: {path}", **details)
            if (isinstance(node, ast.Import) and any(alias.name.split(".")[0] in dynamic_modules for alias in node.names)
                    or isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in dynamic_modules
                    or isinstance(node, ast.Name) and node.id in dynamic_builtins
                    or isinstance(node, ast.Attribute) and node.attr in dynamic_builtins
                    or isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in dynamic_builtins):
                return claim("not verified", f"dynamic import facilities are outside declared static coverage: {path}", **details)
            if isinstance(node, ast.Call) and (
                isinstance(node.func, ast.Name) and node.func.id in {"__import__", "eval", "exec"}
                or isinstance(node.func, ast.Attribute) and node.func.attr in {"import_module", "__import__"}
            ):
                return claim("not verified", f"dynamic import is outside declared static coverage: {path}", **details)
    if not checker:
        return claim("not verified", "real Import Linter executable is unavailable; no fallback", **details)
    environment = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONHOME"}}
    identity["executable"] = checker
    command = [checker, "--version"]
    try:
        version = run(command, repo, env=environment)
        reported = (version.stdout + version.stderr).strip()
        identity["reportedVersion"] = reported
        if version.returncode or not re.search(rf"\b{re.escape(CHECKER_VERSION)}(?![\d.])", reported):
            return claim("not verified", "unavailable or unqualified Import Linter version", **details)
        command = [checker, str(local_path(repo, declaration["config"])), "--contract",
                   declaration["contract"], "--no-cache", "--no-logo"]
        result = run(command, repo, env=environment)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return command_failure(command, exc, **details)
    output = (result.stdout + result.stderr)[-16384:]
    details.update(command=result.args, exitCode=result.returncode, output=output)
    if result.returncode == 0 and re.search(r"\b1 kept, 0 broken\b", output):
        return claim("pass", "real Import Linter executed the selected contract", **details)
    if result.returncode == 1 and re.search(r"\b0 kept, 1 broken\b", output):
        return claim("violation", "real Import Linter reports the selected contract broken", **details)
    return claim("not verified", "checker did not establish execution of exactly one required contract", **details)


def event_check(repo: Path, declaration: dict[str, Any]) -> dict[str, Any]:
    source = declaration["source"]
    contract = declaration["contract"]
    details = {"id": declaration["id"], "scope": [source, contract],
               "checker": {"name": "explicit Python TypedDict / JSON event fields", "version": "1",
                           "config": declaration}}
    schema = read_json(local_path(repo, contract))
    if (set(schema) - {"$schema", "title", "type", "properties", "required", "additionalProperties"}
            or schema.get("type") != "object" or schema.get("additionalProperties") is not False
            or not isinstance(schema.get("properties"), dict) or not schema["properties"]
            or not isinstance(schema.get("required"), list)
            or not all(isinstance(field, str) for field in schema["required"])
            or set(schema.get("required", [])) != set(schema["properties"])):
        return claim("not verified", "only closed, all-required primitive event-field schemas are supported", **details)
    types = {"string": "str", "integer": "int", "boolean": "bool", "number": "float"}
    if any(not isinstance(value, dict) or set(value) != {"type"} or not isinstance(value["type"], str)
           or value["type"] not in types for value in schema["properties"].values()):
        return claim("not verified", "unsupported event-field schema", **details)
    tree = ast.parse(read_text(local_path(repo, source)), filename=source)
    imports = [node for node in tree.body if isinstance(node, ast.ImportFrom) and node.module == "typing"
               and any(alias.name == "TypedDict" and alias.asname is None for alias in node.names)]
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == declaration["symbol"]]
    if len(imports) != 1 or any(
        node not in imports and node not in classes and not (
            isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        ) for node in tree.body
    ):
        return claim("not verified", "TypedDict must be explicitly imported from typing without module-level construction", **details)
    if len(classes) != 1 or len(classes[0].bases) != 1 or ast.unparse(classes[0].bases[0]) != "TypedDict" or classes[0].keywords:
        return claim("not verified", "event must be one explicit all-required TypedDict", **details)
    fields: dict[str, str] = {}
    for node in classes[0].body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and isinstance(node.annotation, ast.Name):
            fields[node.target.id] = node.annotation.id
        elif not (isinstance(node, ast.Pass) or isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                  and isinstance(node.value.value, str)):
            return claim("not verified", "unsupported TypedDict field construction", **details)
    expected = {key: types[value["type"]] for key, value in schema["properties"].items()}
    return claim("pass" if fields == expected else "violation",
                 "declared event fields match the contract" if fields == expected
                 else "event fields are incompatible with the governing contract",
                 observed=fields, expected=expected, **details)


def source_identity(repo: Path, artifact_path: str, artifact: dict[str, Any]) -> dict[str, Any]:
    paths = {artifact_path, artifact["model"]["path"], *artifact.get("contracts", []), *artifact.get("decisions", [])}
    for binding in artifact.get("bindings", []):
        for pattern in binding.get("paths", []):
            paths.update(matches(repo, pattern) or [pattern])
    for binding in artifact.get("relationshipBindings", []):
        paths.update(binding.get("paths", []) + binding.get("contracts", []))
    for declaration in artifact.get("dependencyChecks", []):
        paths.add(declaration["config"])
        config = configparser.ConfigParser(interpolation=None)
        config_path = local_path(repo, declaration["config"])
        roots = []
        if config_path.is_file():
            try:
                config.read_string(read_text(config_path))
                if "importlinter" in config:
                    roots = config["importlinter"].get("root_packages",
                                                      config["importlinter"].get("root_package", "")).split()
            except configparser.Error:
                # The required checker reports this as not verified; retain the exact config digest.
                roots = []
        for root in roots:
            paths.update(matches(repo, root + "/**/*.py") or [root + "/**/*.py"])
        for pattern in declaration.get("requiredPaths", []):
            paths.update(matches(repo, pattern) or [pattern])
    for declaration in artifact.get("eventChecks", []):
        paths.update([declaration["source"], declaration["contract"]])
    if artifact.get("behaviorScript"):
        paths.add(artifact["behaviorScript"])
    manifest = {path: file_digest(local_path(repo, path)) if local_path(repo, path).is_file() else None
                for path in sorted(paths)}
    identity: dict[str, Any] = {
        "candidate": digest(manifest), "source": file_digest(local_path(repo, artifact_path)),
        "repository": str(repo), "base": None,
        "model": manifest.get(artifact["model"]["path"]), "modelEdition": artifact["model"]["edition"],
        "check_inputs": digest(manifest), "manifest": manifest,
    }
    command = ["git", "rev-parse", "HEAD"]
    try:
        git = run(command, repo)
        if git.returncode == 0:
            identity["base"] = git.stdout.strip()
        else:
            identity["baseObservation"] = claim("not verified", "Git base is unavailable", command=command,
                                                exitCode=git.returncode, output=git.stderr[-4096:])
    except (OSError, subprocess.TimeoutExpired) as exc:
        identity["baseObservation"] = command_failure(command, exc)
    return identity


def work_packet(artifact_path: str, artifact: dict[str, Any]) -> dict[str, Any]:
    task = artifact["task"]
    return {"workPacketId": "wp-" + task["id"], "taskId": task["id"], "objective": task["objective"],
            "acceptanceCriteria": task["acceptanceCriteria"],
            "contextBundle": list(dict.fromkeys([artifact_path, artifact["model"]["path"],
                                                *artifact.get("contracts", []), *artifact.get("decisions", [])])),
            "repoScope": ".", "mutablePaths": task.get("mutablePaths", []), "tools": task.get("tools", []),
            "worker": "native", "risk": task.get("risk", "R1"),
            "expectedArtifacts": task.get("expectedArtifacts", []),
            "budget": {"timeoutSeconds": 600, "maxOutputBytes": 4096, "maxTurns": 12}, "execution": None}


def validate_output(repo: Path, output: Path, inputs: Sequence[Path] = ()) -> None:
    resolved = output.resolve()
    protected = {path.resolve() for path in inputs} | {(repo / "architrave.config.json").resolve()}
    if (resolved in protected
            or resolved.exists() and any(path.exists() and resolved.samefile(path) for path in protected)
            or resolved.name.casefold() in {"state.yaml", "run.json", "events.jsonl"}
            or any(part.casefold() == ".architrave" for path in (output.absolute(), resolved) for part in path.parts)
            or resolved.is_relative_to((repo / ".architrave").resolve())
            or resolved.exists() and resolved.stat().st_nlink > 1):
        raise ArchitectureError("output cannot replace an input, repository config or canonical lifecycle/Run store")


def evaluate(repo: Path, artifact_path: str | None, *, java: str | None = None,
             libraries: Path | None = None, checker: str | None = None,
             execute_behavior: bool = False, previous: dict[str, Any] | None = None,
             action: str = "verify") -> dict[str, Any]:
    if artifact_path is None:
        return {"status": "not applicable", "reason": "no architecture artifact selected; ordinary work is unchanged"}
    artifact = read_json(local_path(repo, artifact_path))
    validate_artifact(artifact)
    model = artifact.get("model", {})
    task = artifact.get("task", {})
    if (not model.get("path") or not model.get("edition") or model.get("authority") not in {"accepted", "observed", "proposed"}
            or not task.get("id") or not task.get("objective") or not task.get("acceptanceCriteria")):
        raise ArchitectureError("artifact requires an explicit model edition/authority and behavior-sized task with original criteria")
    for path in task.get("mutablePaths", []):
        local_path(repo, path)
    identity = source_identity(repo, artifact_path, artifact)
    try:
        validity, index = parse_model(repo, model["path"], java, libraries)
    except (ArchitectureError, OSError, subprocess.TimeoutExpired) as exc:
        validity, index = claim("not verified", str(exc), scope=model["path"],
                                checker={"name": "Structurizr DSL", "version": PARSER_VERSION}), {}
    if index:
        index["source"] = {"path": model["path"], "digest": identity["model"], "edition": model["edition"]}
    bound = bindings(repo, artifact, index) if index else claim("not verified", "no successfully parsed model to bind")
    governing = model["authority"] == "accepted" and bool(model.get("acceptanceRef"))
    dependencies: list[dict[str, Any]] = []
    compatibility: list[dict[str, Any]] = []
    for declarations, destination, function in (
        (artifact.get("dependencyChecks", []), dependencies, dependency_check),
        (artifact.get("eventChecks", []), compatibility, event_check),
    ):
        for declaration in declarations:
            try:
                if action != "verify":
                    destination.append(claim("not verified", "not executed by read-only index/context action",
                                             id=declaration["id"]))
                else:
                    destination.append(function(repo, declaration, checker) if function is dependency_check
                                       else function(repo, declaration))
            except (ArchitectureError, OSError, SyntaxError, configparser.Error, ValueError) as exc:
                destination.append(claim(
                    "not verified", str(exc), id=declaration.get("id"), scope=declaration,
                    checker={"name": "Import Linter" if function is dependency_check else "Python TypedDict / JSON fields",
                             "version": CHECKER_VERSION if function is dependency_check else "1"},
                ))
    conformance = aggregate(dependencies, "explicit Python dependency rules only; no inferred C4 absence bans")
    compatible = aggregate(compatibility, "declared event-field compatibility only, not runtime semantics")
    behavior = claim("not verified", "no trusted local behavior recipe executed; host qualification remains separate")
    if execute_behavior and action == "verify":
        script = artifact.get("behaviorScript")
        if not script:
            behavior = claim("not applicable", "no behavior script declared")
        elif Path(script).suffix != ".py":
            behavior = claim("not verified", "only an explicit local Python behavior script is supported")
        elif not governing or validity["status"] != "pass" or bound["status"] != "pass":
            behavior = claim("not verified", "governing model and source bindings must be available before behavior execution")
        else:
            command = [sys.executable, str(local_path(repo, script))]
            try:
                result = run(command, repo)
            except (OSError, subprocess.TimeoutExpired) as exc:
                behavior = command_failure(command, exc, scope=script)
            else:
                try:
                    observed = json.loads(result.stdout)
                    if observed.get("status") not in {"pass", "violation"} or not observed.get("checks"):
                        raise ArchitectureError("behavior script did not report evaluated checks")
                    behavior = claim(observed["status"] if result.returncode in (0, 1) else "not verified",
                                     "trusted local fixture execution; not live host/product acceptance",
                                     command=command, exitCode=result.returncode, observed=observed,
                                     output=result.stderr[-4096:])
                    if result.returncode != (0 if observed["status"] == "pass" else 1):
                        behavior["status"] = "not verified"
                        behavior["reason"] = "behavior output and exit status disagree"
                except (ArchitectureError, json.JSONDecodeError, AttributeError) as exc:
                    behavior = claim("not verified", str(exc), command=command, exitCode=result.returncode,
                                     output=(result.stdout + result.stderr)[-8192:])
    current = source_identity(repo, artifact_path, artifact)
    claims = {"modelValidity": validity, "bindings": bound, "dependencyConformance": conformance,
              "contractCompatibility": compatible, "integratedBehavior": behavior}
    if not governing:
        for name in ("dependencyConformance", "contractCompatibility", "integratedBehavior"):
            claims[name] = claim("not verified", "model is observed/proposed or lacks reported owner acceptance",
                                 observations=claims[name])
    if validity["status"] != "pass" or bound["status"] != "pass":
        for name in ("dependencyConformance", "contractCompatibility"):
            claims[name] = claim("not verified", "model validity or required binding coverage unavailable",
                                 observations=claims[name])
    applicability = "current"
    if current != identity:
        applicability = "stale"
        for name in claims:
            claims[name] = claim("not verified", "inputs changed during evaluation", observations=claims[name])
    tool_identity = {"parser": validity.get("checker"), "adapter": file_digest(Path(__file__)),
                     "checker": checker, "checkerVersion": CHECKER_VERSION,
                     "checkerDigest": None}
    try:
        if checker and Path(checker).is_file():
            tool_identity["checkerDigest"] = file_digest(Path(checker))
    except OSError as exc:
        tool_identity["checkerDigestObservation"] = claim("not verified", str(exc), executable=checker)
        claims["dependencyConformance"] = claim("not verified", "checker executable identity is unavailable",
                                                observations=claims["dependencyConformance"])
    previous_applicability = "unavailable" if previous is None else (
        "current" if previous.get("identity") == identity and previous.get("toolIdentity") == tool_identity else "stale")
    evaluated_claims = list(claims.values()) if action == "verify" else [claims["modelValidity"], claims["bindings"]]
    return {"status": aggregate(evaluated_claims, "separate claims")["status"], "action": action,
            "identity": identity, "applicability": applicability,
            "previousApplicability": previous_applicability,
            "toolIdentity": tool_identity,
            "authority": {**model, "notice": "reported acceptance is not an authenticated grant; workers propose conflicts to the parent"},
            "workPacket": work_packet(artifact_path, artifact),
            "architectureContext": {"elements": task.get("elements", []),
                                    "relationships": task.get("relationships", []),
                                    "qualityScenarios": task.get("qualityScenarios", []),
                                    "decisions": artifact.get("decisions", []),
                                    "conflicts": artifact.get("proposals", []),
                                    "conflictDisposition": "proposal/unknown; only parent resolves governing changes"},
            "index": index, "claims": claims}


def cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["index", "context", "verify"])
    parser.add_argument("--repo", default=".")
    parser.add_argument("--artifact", help="explicit optional repository-relative architecture artifact")
    parser.add_argument("--java", help="trusted local Java 21+ executable")
    parser.add_argument("--structurizr-lib", type=Path, help="trusted local pinned distribution lib directory")
    parser.add_argument("--import-linter", help="trusted local Import Linter 2.18 executable")
    parser.add_argument("--execute-behavior", action="store_true",
                        help="explicitly authorize the artifact's local Python behavior script")
    parser.add_argument("--previous", type=Path, help="compare an earlier packet; never reuse stale acceptance")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        repo = Path(args.repo).resolve()
        if args.output:
            inputs = ([local_path(repo, args.artifact)] if args.artifact else []) + (
                [args.previous] if args.previous else [])
            validate_output(repo, args.output, inputs)
        result = evaluate(repo, args.artifact, java=args.java,
                          libraries=args.structurizr_lib.resolve() if args.structurizr_lib else None,
                          checker=args.import_linter,
                          execute_behavior=args.execute_behavior and args.action == "verify",
                          previous=read_json(args.previous) if args.previous else None, action=args.action)
        serialized = json.dumps(result, indent=2) + "\n"
        if args.output:
            inputs.extend(repo / path for path in result.get("identity", {}).get("manifest", {}))
            validate_output(repo, args.output, inputs)
            args.output.write_text(serialized, encoding="utf-8")
        else:
            print(serialized, end="")
        return {"pass": 0, "not applicable": 0, "violation": 1, "not verified": 2}[result["status"]]
    except (ArchitectureError, OSError, ValueError, configparser.Error, subprocess.TimeoutExpired) as exc:
        print(json.dumps(claim("not verified", str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
