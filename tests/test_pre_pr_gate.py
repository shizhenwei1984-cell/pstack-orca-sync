import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "adapter/poteto-mode/scripts/pre_pr_gate.py"


class PrePrGateTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name)
        self.git("init", "-q", "-b", "main")
        self.write("README.md", "initial\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def write(self, name, content):
        path = self.repo / name
        path.write_text(content, encoding="utf-8")
        return path

    def git(self, *args):
        return subprocess.check_output([
            "git", "-C", str(self.repo), "-c", "user.name=Test", "-c",
            "user.email=test@example.invalid", *args,
        ], text=True).strip()

    def gate(self, expected, *args, payload=None, env=None):
        environment = os.environ.copy()
        for key in ("PRE_PR_GATE_CONFIG", "SKIP_PRE_PR_GATE_REASON"):
            environment.pop(key, None)
        environment.update(env or {})
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)], cwd=self.repo,
            input=json.dumps(payload) if payload is not None else None,
            env=environment, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def check(self, expected, *args, **kwargs):
        return self.gate(expected, "check", "--repo", self.repo, "--base", self.base,
                         "--json", *args, **kwargs)

    def test_symlinks_check_branch_and_index_and_allow_exact_paths(self):
        (self.repo / "branch link").symlink_to("README.md")
        self.git("add", "branch link")
        self.git("commit", "-qm", "symlink")
        (self.repo / "staged\tlink").symlink_to("README.md")
        self.git("add", "staged\tlink")
        report = self.check(1)
        self.assertEqual(report["checks"]["symlinks"]["paths"], ["branch link", "staged\tlink"])
        self.check(1, "--allow-symlinks", "branch link")
        self.check(0, "--allow-symlinks", "branch link,staged\tlink")

    def test_contract_guard_checks_committed_and_staged_additions(self):
        self.write("schema.yml", "property:\n  nullable: true\n")
        self.git("add", "schema.yml")
        self.git("commit", "-qm", "add schema")
        self.write("model.d.ts", "type Example = string | null;\n")
        self.git("add", "model.d.ts")
        self.write("example.md", "type NotAContract = string | null;\n")
        self.git("add", "example.md")
        report = self.check(1)
        self.assertEqual(report["checks"]["contract"]["paths"], ["model.d.ts", "schema.yml"])
        evidence = self.write("contract.md", "")
        self.check(1, "--contract-evidence", evidence)
        self.write("contract.md", "Confirmed nullable API consumers.")
        self.check(0, "--contract-evidence", evidence)

    def test_review_head_independence_and_interrogate_fields(self):
        self.check(1, "--require-review")
        receipt = {
            "reviewed_head": self.base, "author_model": "author", "reviewer_model": "reviewer",
            "design_premises_challenged": ["Authenticated traffic only"],
            "skipped_lifecycle_hooks": ["Headers and logs inspected"],
            "adjacent_routes_checked": ["/v2/sibling"],
        }
        path = self.write("receipt.json", json.dumps(receipt))
        args = ["--review-receipt", path, "--require-interrogate-fields"]
        self.check(0, *args)
        self.write("receipt.json", json.dumps({
            **receipt, "design_premises_challenged": [{"premise": "Authenticated traffic only"}],
        }))
        self.check(0, *args)
        self.check(1, "--require-interrogate-fields")
        self.write("receipt.json", json.dumps({**receipt, "skipped_lifecycle_hooks": []}))
        self.check(1, *args)
        self.write("receipt.json", json.dumps({**receipt, "reviewer_model": "author",
                                              "independent": True, "dispatch_id": "worker"}))
        self.check(1, *args)
        self.write("receipt.json", json.dumps({"reviewed_head": self.base,
                                              "independent": True, "reviewer_id": "worker"}))
        self.check(0, "--review-receipt", path)
        self.git("commit", "--allow-empty", "-qm", "new head")
        self.check(1, "--review-receipt", path)

    def test_optional_commands_run_from_the_repo_and_report_failure(self):
        report = self.check(1, "--format-check-cmd", "test -f README.md",
                            "--schema-check-cmd", "exit 7")
        self.assertEqual(report["checks"]["format"]["returncode"], 0)
        self.assertEqual(report["checks"]["schema"]["returncode"], 7)

    def test_nullable_contract_syntax(self):
        for name, source, expected in [
            ("logical.ts", "export const x = (a: string) => a || null;\n", 0),
            ("logical.ts", "export const x = null || value;\n", 0),
            ("left.ts", "export type Foo = null | string;\n", 1),
            ("right.ts", "export type Foo = string | null;\n", 1),
            ("continuation.ts", "export type Foo = string |\n  null;\n", 1),
            ("continuation.ts", "export type Foo = string\n  | null;\n", 1),
            ("schema.json", '{"type": ["string", "null"]}\n', 1),
            ("schema.yaml", 'type: [string, "null"]\n', 1),
            ("schema.yaml", 'type:\n  - string\n  - "null"\n', 1),
            ("schema.yaml", 'type:\n- "null"\n- string\n', 1),
            ("schema.yaml", 'type:\n  - string\nenum:\n  - "null"\n', 0),
            ("schema.yaml", 'type: [string]\nexample: ["null"]\n', 0),
        ]:
            with self.subTest(name=name, source=source):
                self.write(name, source)
                self.git("add", name)
                try:
                    report = self.check(expected)
                    self.assertEqual(report["checks"]["contract"]["paths"], [name] if expected else [])
                finally:
                    self.git("rm", "-f", name)

    def test_nullable_contract_checks_changed_lines_with_existing_context(self):
        self.write("schema.yaml", 'existing:\n  type: [string, "null"]\nnew:\n  type:\n    - string\n')
        self.git("add", "schema.yaml")
        self.git("commit", "-qm", "contract baseline")
        self.base = self.git("rev-parse", "HEAD")
        self.write("schema.yaml", 'existing:\n  type: [string, "null"]\nnew:\n  type:\n    - number\n')
        self.git("add", "schema.yaml")
        self.check(0)
        self.write("schema.yaml", 'existing:\n  type: [string, "null"]\nnew:\n  type:\n    - string\n    - "null"\n')
        self.git("add", "schema.yaml")
        self.assertEqual(self.check(1)["checks"]["contract"]["paths"], ["schema.yaml"])

    def test_interrogate_fields_reject_empty_items(self):
        fields = ("design_premises_challenged", "skipped_lifecycle_hooks", "adjacent_routes_checked")
        receipt = {"reviewed_head": self.base, "author_model": "author", "reviewer_model": "reviewer",
                   **dict.fromkeys(fields, ["Probe with evidence"])}
        for field in fields:
            for item in ("", "  ", None, {}, {"probe": "  ", "evidence": None}, 7):
                with self.subTest(field=field, item=item):
                    path = self.write("receipt.json", json.dumps({**receipt, field: ["Valid probe", item]}))
                    review = self.check(1, "--review-receipt", path,
                                        "--require-interrogate-fields")["checks"]["review"]
                    self.assertTrue(any(field in issue for issue in review["issues"]))

    def test_index_removal_clears_committed_symlink_and_nullable_contract(self):
        (self.repo / "sym").symlink_to("README.md")
        self.write("model.ts", "export type Foo = string | null;\n")
        self.git("add", "sym", "model.ts")
        self.git("commit", "-qm", "add symlink and nullable type")
        report = self.check(1)["checks"]
        self.assertEqual(report["symlinks"]["paths"], ["sym"])
        self.assertEqual(report["contract"]["paths"], ["model.ts"])
        self.git("rm", "sym", "model.ts")
        report = self.check(0)["checks"]
        self.assertEqual(report["symlinks"]["paths"], [])
        self.assertEqual(report["contract"]["paths"], [])

    def test_hook_detects_pr_calls_in_wrappers_redirections_and_substitutions(self):
        self.write(".pre-pr-gate.json", json.dumps({"base": self.base, "require_review": True}))
        for command in [
            "command -p gh pr create", "command -- gh pr create", "time -p gh pr create",
            "exec -a gh gh pr create", "env -u GITHUB_TOKEN gh pr create",
            "command -p env -u GITHUB_TOKEN gh pr create",
            "</dev/null gh pr create", "2>/dev/null gh pr create", "1>&2 gh pr create",
            "gh pr >/dev/null create", "bash -e -c 'gh pr create'",
            "bash -c -- 'gh pr create'", "sh -o errexit -c 'gh pr create'",
            "`gh pr create --title x`",
            '"$(gh pr create --title x)"', 'echo "$(echo "$(gh pr create)")"',
            "echo $(gh pr create --title x)",
            "gh -R owner/repo pr create", "gh --repo owner/repo pr create",
            "gh --repo=owner/repo pr create",
        ]:
            with self.subTest(command=command):
                result = self.gate(2, "hook-pre-tool-use", payload={"command": command})
                self.assertIn("failed: review", result["reason"])

    def test_hook_rejects_env_working_directory_with_passing_review(self):
        self.write(".pre-pr-gate.json", json.dumps({"base": self.base}))
        for option in ("-C /tmp", "--chdir /tmp", "--chdir=/tmp", "-C/tmp"):
            with self.subTest(option=option):
                command = f"env {option} gh pr create"
                result = self.gate(2, "hook-pre-tool-use", payload={"command": command})
                self.assertIn("working directory", result["reason"])

    def test_hook_skips_literal_heredocs_and_quoted_substitution_text(self):
        self.write(".pre-pr-gate.json", json.dumps({"base": self.base, "require_review": True}))
        for command in [
            "cat <<'EOF'\ngh pr create --title foo\nEOF",
            "cat <<-EOF\n\tgh pr create --title foo\n\tEOF",
            "cat <<'FIRST' <<'SECOND'\ngh pr create\nFIRST\ngh pr create\nSECOND",
            """echo '$(gh pr create)' '`gh pr create`'""",
            r'echo "\$(gh pr create)"',
            "command -v gh pr create",
        ]:
            with self.subTest(command=command):
                self.assertEqual(self.gate(0, "hook-pre-tool-use", payload={"command": command}), {})
        self.gate(2, "hook-pre-tool-use", payload={"command": "cat <<'EOF'\ntext\nEOF\ngh pr create"})

    def test_escape_hatch_logs_reason_and_skips_even_invalid_repo(self):
        report = self.gate(0, "check", "--repo", self.repo / "missing", "--base", "bad",
                           "--allow-skip-reason", "Emergency fix")
        self.assertTrue(report["skipped"])
        self.assertEqual(report["skip_reason"], "Emergency fix")
        report = self.check(0, env={"SKIP_PRE_PR_GATE_REASON": "Approval recorded"})
        self.assertEqual(report["skip_reason"], "Approval recorded")

    def test_hook_skips_non_pr_commands_and_denies_scoped_pr_creation(self):
        commands = ["echo 'gh pr create'", "git status", "gh pr list",
                    "echo '&&' gh pr create", "printf '%s' gh pr create", "echo \"gh pr create && git status\""]
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.gate(0, "hook-pre-tool-use", payload={
                    "tool_name": "Bash", "tool_input": {"command": command},
                }), {})
        config = self.write(".pre-pr-gate.json", json.dumps({
            "base": self.base, "require_review": True,
        }))
        for payload in [
            {"tool_name": "Bash", "tool_input": {"command": "gh pr create --title 'hello'"}},
            {"tool_name": "Shell", "tool_input": {"command": "git status && gh pr create"}},
            {"tool_name": "Bash", "tool_input": {"command": "gh pr create>log.txt"}},
            {"toolName": "run_command", "toolInput": {"CommandLine": "command /usr/bin/gh pr create"}},
            {"toolCall": {"name": "run_command", "args": {
                "CommandLine": "git status\ngh pr create", "Cwd": str(self.repo),
            }}},
        ]:
            with self.subTest(payload=payload):
                report = self.gate(2, "hook-pre-tool-use", payload=payload)
                self.assertEqual(report["permission"], "deny")
        payload = {"command": "gh pr create"}
        report = self.gate(0, "hook-pre-tool-use", payload=payload,
                           env={"SKIP_PRE_PR_GATE_REASON": "Approved override"})
        self.assertEqual(report["skip_reason"], "Approved override")
        alt = self.write("alternate.json", json.dumps({"base": self.base}))
        self.assertEqual(self.gate(0, "hook-pre-tool-use", payload=payload,
                                  env={"PRE_PR_GATE_CONFIG": str(alt)}), {})
        self.assertTrue(config.is_file())
