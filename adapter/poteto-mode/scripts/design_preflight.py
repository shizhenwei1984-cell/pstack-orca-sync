#!/usr/bin/env python3
"""Check the evidence behind a design before splitting implementation into PRs."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class CheckResult:
    check: str
    issues: list[str] = field(default_factory=list)
    details: dict[str, object] = field(default_factory=dict)
    error: str | None = None

    @property
    def passed(self) -> bool:
        return not (self.issues or self.error)

    def report(self) -> dict[str, object]:
        return {**asdict(self), "passed": self.passed}


def object_value(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("expected an object")
    return value


def read_object(path: Path) -> dict:
    try:
        return object_value(json.loads(path.read_text(encoding="utf-8")))
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def strings(value: object) -> list[str]:
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",")] if value.strip() else []
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError("expected non-empty strings")
    return value


def entries(value: object) -> list[dict]:
    if not isinstance(value, list):
        raise ValueError("expected a list of objects")
    return [object_value(item) for item in value]


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace", check=False,
    )


def git(repo: Path, *args: str) -> str:
    result = run("git", "-C", str(repo), *args)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout


def drift(repo: Path, base: str, remote: str, branch: str, paths: list[str],
          symbols: list[str], no_fetch: bool = False) -> CheckResult:
    target = f"refs/remotes/{remote}/{branch}"
    git(repo, "check-ref-format", target)
    git(repo, "check-ref-format", f"refs/heads/{branch}")
    if not no_fetch:
        git(repo, "fetch", "--no-tags", "--", remote, f"+refs/heads/{branch}:{target}")
    base_sha = git(repo, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    target_sha = git(repo, "rev-parse", "--verify", "--end-of-options", f"{target}^{{commit}}").strip()
    revision = f"{base_sha}..{target_sha}"
    commits = git(repo, "log", "--format=%H %s", revision, "--", *paths).splitlines() if paths else []
    collisions = []
    if symbols:
        patch = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-prefix",
                    "--unified=0", f"{base_sha}...{target_sha}", "--")
        additions = []
        in_hunk = False
        for line in patch.split("\n"):
            if line.startswith("diff --git "):
                in_hunk = False
            elif line.startswith("@@ "):
                in_hunk = True
            elif in_hunk and line.startswith("+"):
                additions.append(line[1:])
        for symbol in sorted(set(symbols)):
            left = r"(?<!\w)" if re.match(r"\w", symbol) else ""
            right = r"(?!\w)" if re.search(r"\w$", symbol) else ""
            pattern = re.compile(left + re.escape(symbol) + right)
            if any(pattern.search(line) for line in additions):
                collisions.append(symbol)
    issues = []
    if commits:
        issues.append("Trunk changed watched paths.")
    if collisions:
        issues.append("Trunk added watched symbols.")
    return CheckResult("drift", issues, {
        "base": base_sha, "target_ref": target, "target": target_sha,
        "commits": commits, "symbol_collisions": collisions,
    })


@dataclass(frozen=True)
class ForgeRepo:
    exists: bool
    archived: bool
    pushed_at: str | None
    html_url: str | None

    def timestamp(self) -> datetime | None:
        if self.pushed_at is None:
            return None
        timestamp = datetime.fromisoformat(self.pushed_at.removesuffix("Z") + (
            "+00:00" if self.pushed_at.endswith("Z") else ""
        ))
        if timestamp.utcoffset() is None:
            raise ValueError("pushed_at must include a time zone")
        return timestamp


def query_host(host: str, name: str) -> dict:
    result = run("gh", "api", "--hostname", host, f"repos/{name}")
    if result.returncode:
        if re.search(r"\(HTTP 404\)\s*$", result.stderr):
            return {"exists": False}
        raise ValueError(f"{host}: {result.stderr.strip() or 'gh api failed'}")
    return {**object_value(json.loads(result.stdout)), "exists": True}


def forge_hosts(repo_name: str, target_host: str, hosts: list[str],
                fixture: Path | None = None) -> CheckResult:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo_name):
        raise ValueError("--repo-name must be owner/repo")
    target_host = target_host.lower()
    hosts = [host.lower() for host in hosts]
    if target_host not in hosts or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host) for host in hosts):
        raise ValueError("--hosts must contain the target and use bare hostnames")
    metadata = {host.lower(): value for host, value in read_object(fixture).items()} if fixture else None
    repos = {}
    for host in sorted(set(hosts)):
        value = query_host(host, repo_name) if metadata is None else metadata.get(host, {"exists": False})
        value = object_value(value)
        exists = value.get("exists")
        archived = value.get("archived", False)
        pushed_at, html_url = value.get("pushed_at"), value.get("html_url")
        if type(exists) is not bool or type(archived) is not bool:
            raise ValueError(f"{host}: exists and archived must be booleans")
        if any(item is not None and not isinstance(item, str) for item in (pushed_at, html_url)):
            raise ValueError(f"{host}: pushed_at and html_url must be strings or null")
        repos[host] = ForgeRepo(exists, archived, pushed_at, html_url)
    timestamps = {host: repo.timestamp() for host, repo in repos.items()}
    target = repos[target_host]
    target_time = timestamps[target_host]
    active_hosts = [host for host, repo in repos.items()
                    if host != target_host and repo.exists and not repo.archived]
    newer = [host for host in active_hosts if timestamps[host] is not None and
             (target_time is None or timestamps[host] > target_time)]
    issues = []
    if not target.exists:
        issues.append(f"{target_host}: target repository is missing.")
    elif target.archived:
        issues.append(f"{target_host}: target repository is archived.")
    if newer:
        issues.append(f"More recently pushed repositories: {', '.join(newer)}.")
    return CheckResult("forge_hosts", issues, {
        "repository": repo_name, "target_host": target_host,
        "hosts": {host: asdict(repo) for host, repo in repos.items()},
        "active_alternatives": active_hosts, "newer_hosts": newer,
    })


def path_pattern(value: object) -> str:
    if isinstance(value, dict):
        if set(value) == {"Ref"} and isinstance(value["Ref"], str) and value["Ref"].strip():
            return f"!Ref {value['Ref']}"
        if set(value) == {"Fn::Sub"}:
            value = value["Fn::Sub"]
            if isinstance(value, list) and len(value) == 2 and isinstance(value[1], dict):
                value = value[0]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"unsupported PathPattern: {value!r}")
    return value


def json_patterns(node: object) -> set[str]:
    patterns: set[str] = set()
    if isinstance(node, list):
        for child in node:
            patterns.update(json_patterns(child))
    if isinstance(node, dict):
        if "DefaultCacheBehavior" in node:
            patterns.add("*")
        if "CacheBehaviors" in node:
            for behavior in entries(node["CacheBehaviors"]):
                patterns.add(path_pattern(behavior.get("PathPattern")))
        for key, child in node.items():
            if key not in {"CacheBehaviors", "DefaultCacheBehavior"}:
                patterns.update(json_patterns(child))
    return patterns


_YAML_TOKEN = re.compile(r"""'(?:[^']|'')*'|"(?:[^"\\]|\\.)*"|(?:^|\s+)#.*$""")
_YAML_FIELD = re.compile(r"""(?:['"])?(CacheBehaviors|DefaultCacheBehavior|PathPattern)(?:['"])?:(?= |$) *(.*)$""")


def yaml_lines(source: str) -> list[tuple[int, str]]:
    lines = []
    scalar_indent = None
    for raw in source.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if scalar_indent is not None and indent > scalar_indent:
            continue
        if raw[indent] == "\t":
            raise ValueError("YAML indentation must use spaces")
        scalar_indent = None
        line = _YAML_TOKEN.sub(lambda match: "" if match.group().lstrip().startswith("#")
                               else match.group(), raw[indent:]).rstrip()
        if re.search(r":\s*(?:!\S+\s+)?[|>](?:[+-]\d?|\d[+-]?)?$", line) and not line.startswith("PathPattern:"):
            scalar_indent = indent
        lines.append((indent, line))
    return lines


def yaml_pattern(value: str) -> str:
    if value.startswith("!Ref "):
        return path_pattern({"Ref": yaml_pattern(value[5:].strip())})
    if value.startswith("!Sub "):
        return yaml_pattern(value[5:].strip())
    if value.startswith("'") and value.endswith("'"):
        return path_pattern(value[1:-1].replace("''", "'"))
    if value.startswith('"'):
        return path_pattern(json.loads(value))
    if value in {"null", "~"} or value.startswith(("!", "&", "*", "[", "{", "|", ">")):
        raise ValueError(f"unsupported YAML PathPattern: {value!r}")
    return path_pattern(value)


def yaml_path_value(value: str, lines: list[tuple[int, str]], index: int, indent: int) -> str:
    if value not in {"", "!Sub"}:
        return yaml_pattern(value)
    if index + 1 < len(lines):
        next_indent, child = lines[index + 1]
        if value == "!Sub" and next_indent >= indent and child.startswith("- "):
            return yaml_pattern(child[2:].strip())
        if not value and next_indent > indent:
            if child == "Fn::Sub:":
                return yaml_path_value("!Sub", lines, index + 1, next_indent)
            for key, tag in (("Ref: ", "!Ref "), ("Fn::Sub: ", "!Sub ")):
                if child.startswith(key):
                    return yaml_pattern(tag + child[len(key):])
    raise ValueError(f"unsupported YAML PathPattern: {value!r}")


def yaml_patterns(source: str) -> set[str]:
    """Read block mappings and behavior sequences in a CloudFormation template."""
    patterns: set[str] = set()
    lines = yaml_lines(source)
    for index, (indent, line) in enumerate(lines):
        field_match = _YAML_FIELD.fullmatch(line)
        if not field_match:
            continue
        key, value = field_match.groups()
        if key == "DefaultCacheBehavior":
            patterns.add("*")
        if key != "CacheBehaviors" or value == "[]":
            continue
        if value:
            raise ValueError(f"unsupported YAML CacheBehaviors: {value!r}; use a block sequence or JSON")
        sequence_indent = None
        path = None
        item_indent = None
        for child_index in range(index + 1, len(lines)):
            child_indent, child = lines[child_index]
            dash = re.match(r"-(?: +|$)", child)
            if child_indent < indent or (child_indent == indent and not dash):
                break
            first_item = sequence_indent is None
            if sequence_indent is None:
                if not dash:
                    raise ValueError("CacheBehaviors must be a YAML sequence")
                sequence_indent = child_indent
            if child_indent < sequence_indent or (child_indent == sequence_indent and not dash):
                break
            if child_indent == sequence_indent:
                if not first_item and path is None:
                    raise ValueError("CacheBehaviors entry is missing PathPattern")
                item_indent = child_indent + dash.end() if child[dash.end():] else None
                path = None
                child = child[dash.end():]
            elif item_indent is None:
                item_indent = child_indent
            elif child_indent != item_indent:
                continue
            pattern = _YAML_FIELD.fullmatch(child)
            if pattern and pattern[1] == "PathPattern":
                if path is not None:
                    raise ValueError("CacheBehaviors entry has more than one PathPattern")
                path = yaml_path_value(pattern[2], lines, child_index, item_indent)
                patterns.add(path)
        if sequence_indent is None or path is None:
            raise ValueError("CacheBehaviors is missing a sequence entry with PathPattern")
    return patterns


def routes(templates: list[Path], scope: Path) -> CheckResult:
    inventory = {}
    for template in templates:
        raw = template.read_text(encoding="utf-8-sig")
        try:
            if raw.lstrip().startswith(("{", "[")) or template.suffix.lower() == ".json":
                patterns = json_patterns(json.loads(raw))
            else:
                patterns = yaml_patterns(raw)
            if not patterns:
                raise ValueError("no CloudFront cache behaviors found")
        except ValueError as exc:
            raise ValueError(f"{template}: {exc}") from exc
        inventory[str(template)] = sorted(patterns)
    scope_data = read_object(scope)
    included = set(strings(scope_data["included"]))
    excluded, missing_reasons = set(), set()
    for entry in entries(scope_data["excluded"]):
        pattern = path_pattern(entry.get("pattern"))
        reason = entry.get("reason")
        if isinstance(reason, str) and reason.strip():
            excluded.add(pattern)
        else:
            missing_reasons.add(pattern)
    discovered = {pattern for patterns in inventory.values() for pattern in patterns}
    unclassified = sorted(discovered - included - excluded)
    overlap = sorted(included & (excluded | missing_reasons))
    issues = []
    if unclassified:
        issues.append("CloudFront routes are missing a scope classification.")
    if missing_reasons:
        issues.append("Excluded routes are missing reasons.")
    if overlap:
        issues.append("CloudFront routes are both included and excluded.")
    return CheckResult("routes", issues, {
        "templates": inventory, "unclassified": unclassified,
        "missing_exclusion_reasons": sorted(missing_reasons),
        "overlapping_patterns": overlap,
    })


def callers(roots: list[Path], pattern: str, disposition: Path,
            exclude_dirs: Sequence[str] = ()) -> CheckResult:
    regex = re.compile(pattern)
    if not pattern:
        raise ValueError("--pattern must be non-empty")
    exclusions = {".git", "node_modules", *exclude_dirs}
    roots = [root.resolve() for root in roots]
    if len({root.name for root in roots}) != len(roots):
        raise ValueError("caller roots must have distinct directory names")
    matches: dict[str, list[int]] = {}

    def fail_walk(error: OSError) -> None:
        raise error

    for root in roots:
        if not root.is_dir():
            raise ValueError(f"not a directory: {root}")
        for directory, subdirs, filenames in os.walk(root, onerror=fail_walk):
            subdirs[:] = sorted(set(subdirs) - exclusions)
            for name in sorted(filenames):
                path = Path(directory, name)
                if path.is_symlink() or not path.is_file():
                    continue
                data = path.read_bytes()
                if b"\0" in data:
                    continue
                try:
                    source = data.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                lines = [number for number, line in enumerate(source.splitlines(), 1) if regex.search(line)]
                if lines:
                    matches[f"{root.name}/{path.relative_to(root).as_posix()}"] = lines
    prefixes = set()
    for entry in entries(read_object(disposition)["dispositions"]):
        match, status, reason = entry.get("match"), entry.get("status"), entry.get("reason")
        if not isinstance(match, str) or not match.strip("/ "):
            raise ValueError("each caller disposition needs a non-empty match")
        if status in ("allowlisted", "private_only", "out_of_scope") and isinstance(reason, str) and reason.strip():
            prefixes.add(match.rstrip("/"))
    unclassified = sorted(path for path in matches
                          if not any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes))
    issues = ["Outbound callers are missing a disposition with a reason."] if unclassified else []
    return CheckResult("callers", issues, {"callers": matches, "unclassified": unclassified})


_CHECKS = {function.__name__: function for function in (drift, forge_hosts, routes, callers)}
_LIST_FIELDS = {"paths", "symbols", "hosts", "templates", "roots", "exclude_dirs"}
_PATH_FIELDS = {"repo", "fixture", "scope", "disposition"}
_REQUIRED = {
    "drift": {"repo", "base", "remote", "branch", "paths", "symbols"},
    "forge_hosts": {"repo_name", "target_host", "hosts"},
    "routes": {"templates", "scope"},
    "callers": {"roots", "pattern", "disposition"},
}
_OPTIONAL = {
    "drift": {"no_fetch"}, "forge_hosts": {"fixture"}, "routes": set(), "callers": {"exclude_dirs"},
}


def evaluate(name: str, inputs: object, directory: Path) -> CheckResult:
    try:
        config = object_value(inputs)
        if missing := _REQUIRED[name] - config.keys():
            raise ValueError(f"missing fields: {', '.join(sorted(missing))}")
        if unknown := config.keys() - _REQUIRED[name] - _OPTIONAL[name]:
            raise ValueError(f"unknown fields: {', '.join(sorted(unknown))}")
        args = {}
        for key, value in config.items():
            if key in _LIST_FIELDS:
                items = strings(value)
                if key in {"templates", "roots"}:
                    if not items:
                        raise ValueError(f"{key} must be non-empty")
                    items = [directory / item for item in items]
                args[key] = items
            elif key == "no_fetch":
                if type(value) is not bool:
                    raise ValueError(f"{key} must be a boolean")
                args[key] = value
            elif isinstance(value, str) and value.strip():
                args[key] = directory / value if key in _PATH_FIELDS else value
            else:
                raise ValueError(f"{key} must be a non-empty string")
        return _CHECKS[name](**args)
    except (OSError, ValueError, KeyError, re.error) as exc:
        return CheckResult(name, error=str(exc))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit compact JSON")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for key in (*_CHECKS, "all"):
        sub = subparsers.add_parser(key.replace("_", "-"))
        sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="emit compact JSON")
        if key == "all":
            sub.add_argument("--manifest", type=Path, required=True)
            continue
        for field_name in sorted(_REQUIRED[key] | _OPTIONAL[key]):
            option = "--" + field_name.replace("_", "-")
            if field_name == "templates":
                sub.add_argument("--template", dest="templates", action="append", required=True)
            elif field_name == "no_fetch":
                sub.add_argument(option, action="store_true", default=argparse.SUPPRESS)
            else:
                sub.add_argument(option, required=field_name in _REQUIRED[key], default=argparse.SUPPRESS)
    return parser.parse_args()


def main() -> int:
    args = vars(parse_args())
    command, compact = args.pop("command").replace("-", "_"), args.pop("json")
    if command == "all":
        try:
            manifest = args["manifest"].resolve()
            config = read_object(manifest)
            if not config or config.keys() - _CHECKS.keys():
                raise ValueError("manifest must configure drift, forge_hosts, routes or callers")
            results = [evaluate(name, config[name], manifest.parent)
                       for name in _CHECKS if name in config]
            report = {"check": "all", "passed": all(result.passed for result in results),
                      "checks": {result.check: result.report() for result in results}}
        except (OSError, ValueError) as exc:
            results = [CheckResult("all", error=str(exc))]
            report = results[0].report()
    else:
        results = [evaluate(command, args, Path.cwd())]
        report = results[0].report()
    print(json.dumps(report, indent=None if compact else 2, sort_keys=True))
    if any(result.error for result in results):
        return 2
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
