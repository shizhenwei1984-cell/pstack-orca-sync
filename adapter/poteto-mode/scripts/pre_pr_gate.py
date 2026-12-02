#!/usr/bin/env python3
"""Check the local revision and its review evidence before opening a PR."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path


INTERROGATE_FIELDS = (
    "design_premises_challenged", "skipped_lifecycle_hooks", "adjacent_routes_checked",
)
CONTRACT_SUFFIXES = (".yml", ".yaml", ".json", ".ts", ".tsx", ".d.ts")
NULLABLE = re.compile(
    r"""\bnullable["']?\s*:\s*true\b|(?<!\|)\|\s*null\b|\bnull\s*\|(?!\|)"""
    r"""|\btype["']?\s*:\s*\[\s*(?:[^,\[\]\n]+,\s*)*["']?null["']?\s*(?=[,\]])"""
    r"""|^(?P<indent> *)["']?type["']?:[ \t]*(?:#[^\n]*)?"""
    r"""(?:\n(?P=indent) *-[ \t]+[^\n]+)*?"""
    r"""\n(?P=indent) *-[ \t]+["']?null["']?[ \t]*(?=\r?$|#)""",
    re.ASCII | re.MULTILINE,
)
HUNK = re.compile(rb"^@@ -[0-9]+(?:,[0-9]+)? \+([0-9]+)(?:,([0-9]+))? @@", re.MULTILINE)


@dataclass(frozen=True)
class Settings:
    base: str
    review_receipt: Path | None = None
    require_review: bool = False
    require_interrogate_fields: bool = False
    allow_symlinks: tuple[str, ...] = ()
    contract_evidence: Path | None = None
    format_check_cmd: str | None = None
    schema_check_cmd: str | None = None


def nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def review_item(value: object) -> bool:
    return nonempty(value) or (
        isinstance(value, dict) and any(
            nonempty(entry) if isinstance(entry, str) else bool(entry)
            for entry in value.values()
        )
    )


def json_object(source: str) -> dict:
    value = json.loads(source)
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def git(repo: Path, *args: str) -> bytes:
    completed = subprocess.run(
        ["git", "--literal-pathspecs", "-C", str(repo), *args], capture_output=True, check=False,
    )
    if completed.returncode:
        raise ValueError(completed.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return completed.stdout


def load_settings(repo: Path, data: dict) -> Settings:
    allowed = Settings.__dataclass_fields__.keys()
    if unknown := data.keys() - allowed:
        raise ValueError(f"unknown gate fields: {', '.join(sorted(unknown))}")
    args = data.copy()
    for key in ("base", "format_check_cmd", "schema_check_cmd"):
        if key in args and not nonempty(args[key]):
            raise ValueError(f"{key} must be a non-empty string")
    if "base" not in args:
        raise ValueError("base is required")
    for key in ("require_review", "require_interrogate_fields"):
        if key in args and type(args[key]) is not bool:
            raise ValueError(f"{key} must be a boolean")
    for key in ("review_receipt", "contract_evidence"):
        if key in args:
            if not nonempty(args[key]):
                raise ValueError(f"{key} must be a non-empty path")
            args[key] = repo / args[key]
    if "allow_symlinks" in args:
        paths = args["allow_symlinks"]
        if isinstance(paths, str):
            paths = paths.split(",")
        if not isinstance(paths, list) or any(not nonempty(path) for path in paths):
            raise ValueError("allow_symlinks must contain non-empty paths")
        args["allow_symlinks"] = tuple(paths)
    return Settings(**args)


def raw_changes(repo: Path, revision: tuple[str, ...]) -> dict[str, str]:
    raw = git(repo, "diff", "--raw", "-z", "--no-renames", *revision, "--")
    records = raw.split(b"\0")[:-1]
    return {os.fsdecode(path): header.split()[1].decode("ascii")
            for header, path in zip(records[::2], records[1::2])}


def nullable_paths(repo: Path, revision: tuple[str, ...], changed: dict[str, str]) -> set[str]:
    found = set()
    for path, mode in changed.items():
        if not mode.startswith("100") or not path.lower().endswith(CONTRACT_SUFFIXES):
            continue
        patch = git(repo, "diff", "--no-renames", "--no-ext-diff", "--no-textconv",
                    "--no-color", "--unified=0", *revision, "--", path)
        changed_lines = [
            number
            for start, length in HUNK.findall(patch)
            for number in range(int(start), int(start) + int(length or b"1"))
        ]
        if not changed_lines:
            continue
        source = git(repo, "show", f":{path}").decode("utf-8", "replace")
        starts = [0, *(match.end() for match in re.finditer("\n", source))]
        added = [starts[number - 1] for number in changed_lines]
        for match in NULLABLE.finditer(source):
            first_line = source.rfind("\n", 0, match.start()) + 1
            index = bisect_left(added, first_line)
            if index < len(added) and added[index] < match.end():
                found.add(path)
                break
    return found


def review_issues(settings: Settings, head: str) -> list[str]:
    if settings.review_receipt is None:
        return ["A HEAD-bound independent review receipt is required."]
    try:
        receipt = json_object(settings.review_receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"Cannot read review receipt: {exc}"]
    issues = []
    if receipt.get("reviewed_head") != head:
        issues.append("The review receipt does not match HEAD.")
    reviewer, author = receipt.get("reviewer_model"), receipt.get("author_model")
    if nonempty(reviewer) and nonempty(author):
        independent = reviewer.strip() != author.strip()
    else:
        independent = receipt.get("independent") is True and any(
            nonempty(receipt.get(field)) for field in ("reviewer_id", "dispatch_id")
        )
    if not independent:
        issues.append("The receipt lacks independent reviewer evidence.")
    if settings.require_interrogate_fields:
        for field in INTERROGATE_FIELDS:
            value = receipt.get(field)
            if not isinstance(value, list) or not value or not all(map(review_item, value)):
                issues.append(f"The review receipt needs a non-empty list of evidence in {field}.")
    return issues


def check(repo: Path, settings: Settings) -> dict:
    base = git(repo, "rev-parse", "--verify", "--end-of-options", f"{settings.base}^{{commit}}").decode().strip()
    head = git(repo, "rev-parse", "--verify", "HEAD").decode().strip()
    root = Path(os.fsdecode(git(repo, "rev-parse", "--show-toplevel").rstrip(b"\n")))
    merge_base = git(root, "merge-base", base, head).decode().strip()
    revision = ("--cached", merge_base)
    changed = raw_changes(root, revision)
    symlinks = {path for path, mode in changed.items() if mode == "120000"}
    nullable = nullable_paths(root, revision, changed)
    disallowed = symlinks.difference(settings.allow_symlinks)
    evidence = settings.contract_evidence
    has_evidence = bool(nullable and evidence and evidence.is_file() and evidence.stat().st_size)
    checks = {
        "symlinks": {
            "passed": not disallowed, "paths": sorted(symlinks), "disallowed": sorted(disallowed),
        },
        "contract": {
            "passed": not nullable or has_evidence, "paths": sorted(nullable),
            "evidence": str(evidence) if evidence else None,
        },
    }
    if settings.review_receipt or settings.require_review or settings.require_interrogate_fields:
        issues = review_issues(settings, head)
        checks["review"] = {"passed": not issues, "issues": issues}
    for name, command in (("format", settings.format_check_cmd), ("schema", settings.schema_check_cmd)):
        if command:
            process = subprocess.run(
                command, cwd=repo, shell=True, capture_output=True, encoding="utf-8",
                errors="replace", check=False,
            )
            checks[name] = {"passed": process.returncode == 0, "returncode": process.returncode,
                            "stdout": process.stdout, "stderr": process.stderr}
    return {"passed": all(item["passed"] for item in checks.values()),
            "skipped": False, "base": base, "head": head, "checks": checks}


def skip_report(option: str = "") -> dict | None:
    reason = option.strip() or os.environ.get("SKIP_PRE_PR_GATE_REASON", "").strip()
    if reason:
        return {"passed": True, "skipped": True, "skip_reason": reason,
                "warning": "WARNING: PRE-PR GATE SKIPPED"}
    return None


# Match shell syntax only outside quoted words. The hook never evaluates shell text.
SHELL_TOKEN = re.compile(
    r"(?P<space>[ \t\r]+)|(?P<redirect>[0-9]*(?:<<<|<<-?|>>|[<>][&|>]?)|&>>?)"
    r"|(?P<separator>[;&|()\n])|(?P<comment>#[^\n]*)"
)


def shell_word(source: str, start: int, commands: list[list[str]],
               quoted: bool = False, stop: str = "") -> tuple[str, int]:
    parts = []
    pos = start
    while pos < len(source):
        char = source[pos]
        if quoted and char == '"':
            return "".join(parts), pos + 1
        if not quoted and (char == stop or char in " \t\r\n;&|()<>"):
            break
        if char == "\\" and pos + 1 < len(source):
            following = source[pos + 1]
            if not quoted or following in '$`"\\\n':
                if following != "\n":
                    parts.append(following)
                pos += 2
                continue
        if not quoted and char == "'":
            end = source.find("'", pos + 1)
            if end == -1:
                raise ValueError("Unterminated shell quote.")
            parts.append(source[pos + 1:end])
            pos = end + 1
        elif char == '"':
            part, pos = shell_word(source, pos + 1, commands, quoted=True)
            parts.append(part)
        elif char == "`" or source.startswith("$(", pos):
            marker, end = ("`", pos + 1) if char == "`" else (")", pos + 2)
            pos = read_shell_commands(source, end, commands, stop=marker)
            parts.append("$()")
        else:
            parts.append(char)
            pos += 1
    if quoted:
        raise ValueError("Unterminated shell quote.")
    return "".join(parts), pos


def skip_heredocs(source: str, pos: int, heredocs: list[tuple[str, bool]]) -> int:
    for delimiter, strip_tabs in heredocs:
        while pos < len(source):
            end = source.find("\n", pos)
            end = len(source) if end == -1 else end
            line = source[pos:end]
            pos = min(end + 1, len(source))
            if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                break
    return pos


def read_shell_commands(source: str, pos: int, commands: list[list[str]], stop: str = "") -> int:
    words = []
    heredocs = []
    redirect = ""
    while pos < len(source):
        char = source[pos]
        if char == stop:
            if words:
                commands.append(words)
            return pos + 1
        if source.startswith("\\\n", pos):
            pos += 2
            continue
        token = SHELL_TOKEN.match(source, pos)
        if token and token.lastgroup == "redirect":
            redirect = token.group()
            pos = token.end()
        elif token and token.lastgroup == "separator":
            if words:
                commands.append(words)
                words = []
            redirect = ""
            pos = token.end()
            if char == "(":
                pos = read_shell_commands(source, pos, commands, stop=")")
            if char == "\n" and heredocs:
                pos = skip_heredocs(source, pos, heredocs)
                heredocs.clear()
        elif token:
            pos = token.end()
        else:
            word, pos = shell_word(source, pos, commands, stop=stop)
            if redirect:
                operator = redirect.lstrip("0123456789")
                if operator in {"<<", "<<-"}:
                    heredocs.append((word, operator == "<<-"))
                redirect = ""
            else:
                words.append(word)
    if words:
        commands.append(words)
    return pos


def shell_commands(command: str) -> list[list[str]]:
    commands: list[list[str]] = []
    read_shell_commands(command, 0, commands)
    return commands


def command_name(word: str) -> str:
    return word.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")


def wrapper_args(words: list[str], wrapper: str) -> tuple[list[str], bool]:
    changes_dir = False
    while words and words[0].startswith("-"):
        option, *words = words
        if option == "--":
            break
        name = option.split("=", 1)[0] if option.startswith("--") else option[:2]
        if wrapper == "command" and name in {"-v", "-V"}:
            return [], changes_dir
        if wrapper == "env":
            changes_dir |= name in {"-C", "--chdir"}
            if option in {"-C", "--chdir", "-u", "--unset"}:
                words = words[1:]
        if wrapper == "exec" and option == "-a":
            words = words[1:]
        if wrapper == "gh" and option in {"-R", "--repo"}:
            words = words[1:]
    return words, changes_dir


def shell_script(words: list[str]) -> str:
    while words and words[0].startswith("-") and words[0] != "--":
        option, *words = words
        if option in {"-o", "-O", "--rcfile", "--init-file"}:
            words = words[1:]
        elif not option.startswith("--") and "c" in option:
            if words and words[0] == "--":
                words = words[1:]
            return words[0] if words else ""
    return ""


def pr_call(command: str) -> tuple[bool, bool]:
    """Return whether a compound command opens a PR and whether it changes directory."""
    creates_pr = changes_dir = False
    for words in shell_commands(command):
        while words:
            first, *words = words
            executable = command_name(first)
            if first in {"!", "if", "then", "elif", "else", "do", "{"} or re.match(r"^[A-Za-z_]\w*=", first):
                continue
            if executable in {"exec", "command", "env", "time"}:
                words, wrapper_cd = wrapper_args(words, executable)
                changes_dir |= wrapper_cd
                continue
            changes_dir |= executable in {"cd", "pushd", "popd"}
            if executable == "gh":
                words, _ = wrapper_args(words, executable)
                creates_pr |= words[:2] == ["pr", "create"]
            elif executable in {"bash", "sh", "zsh", "dash", "ksh"}:
                nested_pr, nested_cd = pr_call(shell_script(words))
                creates_pr |= nested_pr
                changes_dir |= nested_cd
            break
    return creates_pr, changes_dir


def hook_input(payload: dict) -> tuple[str, Path]:
    tool_call = payload.get("toolCall")
    sources = [tool_call.get("args")] if isinstance(tool_call, dict) else []
    sources.extend([payload.get("tool_input"), payload.get("toolInput"), payload])
    for source in sources:
        if not isinstance(source, dict):
            continue
        for field in ("command", "CommandLine", "commandLine"):
            command = source.get(field)
            if isinstance(command, str):
                cwd = next((item[key] for item in (source, payload)
                            for key in ("cwd", "Cwd", "working_directory", "workingDirectory")
                            if nonempty(item.get(key))), None)
                if cwd is None:
                    workspaces = payload.get("workspacePaths")
                    if isinstance(workspaces, list) and len(workspaces) == 1 and nonempty(workspaces[0]):
                        cwd = workspaces[0]
                return command, Path(cwd) if cwd else Path.cwd()
    return "", Path.cwd()


def hook_settings(repo: Path) -> Settings:
    override = os.environ.get("PRE_PR_GATE_CONFIG", "").strip()
    if override.startswith("{"):
        data = json_object(override)
    else:
        config = repo / (override or ".pre-pr-gate.json")
        if override or config.exists():
            data = json_object(config.read_text(encoding="utf-8"))
        else:
            data = {"base": "refs/remotes/origin/HEAD"}
    return load_settings(repo, data)


def deny(report: dict, reason: str) -> int:
    print(json.dumps({"permission": "deny", "decision": "deny", "reason": reason,
                      "report": report}, sort_keys=True))
    print(reason, file=sys.stderr)
    return 2


def hook() -> int:
    try:
        payload = json_object(sys.stdin.read())
        command, cwd = hook_input(payload)
        creates_pr, changes_dir = pr_call(command)
        if not creates_pr:
            print("{}")
            return 0
        if skipped := skip_report():
            print(json.dumps(skipped, sort_keys=True))
            print(json.dumps(skipped, sort_keys=True), file=sys.stderr)
            return 0
        if changes_dir:
            raise ValueError("Set the shell tool working directory directly before running gh pr create.")
        repo = Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel").rstrip(b"\n")))
        report = check(repo, hook_settings(repo))
    except (OSError, ValueError, RecursionError) as exc:
        return deny({"passed": False, "error": str(exc)}, f"Pre-PR gate input error. {exc}")
    if not report["passed"]:
        failed = ", ".join(name for name, result in report["checks"].items() if not result["passed"])
        return deny(report, f"Pre-PR gate failed: {failed}. Run the check subcommand for details.")
    print("{}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    cli = commands.add_parser("check")
    cli.add_argument("--repo", type=Path, required=True)
    cli.add_argument("--base", required=True)
    cli.add_argument("--json", action="store_true")
    cli.add_argument("--allow-skip-reason", default="")
    for key in Settings.__dataclass_fields__:
        if key == "base":
            continue
        option = "--" + key.replace("_", "-")
        cli.add_argument(option, default=argparse.SUPPRESS,
                         action="store_true" if key.startswith("require_") else "store")
    commands.add_parser("hook-pre-tool-use")
    args = vars(parser.parse_args())
    if args.pop("command") == "hook-pre-tool-use":
        return hook()
    repo, compact = args.pop("repo").resolve(), args.pop("json")
    if skipped := skip_report(args.pop("allow_skip_reason")):
        print(json.dumps(skipped, sort_keys=True))
        return 0
    try:
        report = check(repo, load_settings(repo, args))
    except (OSError, ValueError) as exc:
        print(json.dumps({"passed": False, "error": str(exc)}, sort_keys=True))
        return 2
    print(json.dumps(report, indent=None if compact else 2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
