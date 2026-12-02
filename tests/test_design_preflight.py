import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "adapter/poteto-mode/scripts/design_preflight.py"


class DesignPreflightTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def json_file(self, name, data):
        return self.write(name, json.dumps(data))

    def gate(self, expected, *args):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args), "--json"],
            cwd=self.root, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["passed"], expected == 0)
        return report

    def git(self, repo, *args):
        return subprocess.check_output([
            "git", "-C", str(repo), "-c", "user.name=Test", "-c",
            "user.email=test@example.invalid", *args,
        ], text=True).strip()

    def test_drift_fetches_trunk_and_checks_symbols_outside_watched_paths(self):
        trunk, topic = self.root / "trunk", self.root / "topic"
        trunk.mkdir()
        self.git(trunk, "init", "-q", "-b", "main")
        self.write("trunk/watched", "base\n")
        self.write("trunk/other", "OldName\n")
        self.git(trunk, "add", ".")
        self.git(trunk, "commit", "-qm", "base")
        base = self.git(trunk, "rev-parse", "HEAD")
        self.git(self.root, "clone", "-q", str(trunk), str(topic))
        args = ["drift", "--repo", topic, "--base", base, "--remote", "origin",
                "--branch", "main", "--paths", "watched", "--symbols", "NewName,OldName"]
        self.gate(0, *args, "--no-fetch")
        self.write("trunk/watched", "changed\n")
        self.write("trunk/other", "NewName\n")
        self.git(trunk, "commit", "-qam", "trunk drift")
        self.gate(0, *args, "--no-fetch")
        report = self.gate(1, *args)
        self.assertEqual(len(report["details"]["commits"]), 1)
        self.assertEqual(report["details"]["symbol_collisions"], ["NewName"])

    def test_forge_checks_missing_archived_newer_and_older_mirrors(self):
        target = {"exists": True, "archived": False, "pushed_at": "2026-01-01T11:00:00Z"}
        mirror = {"exists": True, "archived": False, "pushed_at": "2026-01-01T12:30:00+02:00"}
        for code, state, other in [
            (0, target, mirror),
            (1, target, {**mirror, "pushed_at": "2026-01-02T00:00:00Z"}),
            (0, target, {**mirror, "archived": True, "pushed_at": "2026-01-02T00:00:00Z"}),
            (1, {**target, "archived": True}, mirror),
            (1, {"exists": False}, mirror),
        ]:
            with self.subTest(state=state, other=other):
                fixture = self.json_file("hosts.json", {"git.one": state, "git.two": other})
                self.gate(code, "forge-hosts", "--repo-name", "owner/repo",
                          "--target-host", "git.one", "--hosts", "git.one,git.two",
                          "--fixture", fixture)

    def test_drift_ignores_a_symbol_deleted_only_on_the_topic(self):
        self.git(self.root, "init", "-q", "-b", "main")
        self.write("app.txt", "X-Origin-Verify: existing\n")
        self.git(self.root, "add", "app.txt")
        self.git(self.root, "commit", "-qm", "base")
        self.git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.write("app.txt", "")
        self.git(self.root, "commit", "-qam", "topic removal")
        report = self.gate(0, "drift", "--repo", self.root, "--base", "HEAD", "--remote", "origin",
                           "--branch", "main", "--paths", "app.txt", "--symbols", "X-Origin-Verify", "--no-fetch")
        self.assertEqual(report["details"]["commits"], [])
        self.assertEqual(report["details"]["symbol_collisions"], [])

    def test_drift_finds_added_symbols_with_diff_markers_and_punctuation(self):
        self.git(self.root, "init", "-q", "-b", "main")
        self.git(self.root, "commit", "--allow-empty", "-qm", "base")
        self.write("MetadataOnly", "++ MySecretSymbol\nhttps://example.com/v2/users\nNotAnExactName\n")
        self.git(self.root, "add", "MetadataOnly")
        self.git(self.root, "commit", "-qm", "trunk change")
        self.git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        for symbol in ("MySecretSymbol", "/v2/"):
            with self.subTest(symbol=symbol):
                report = self.gate(1, "drift", "--repo", self.root, "--base", "HEAD^", "--remote", "origin",
                                   "--branch", "main", "--paths", "unrelated", "--symbols",
                                   f"{symbol},ExactName,MetadataOnly", "--no-fetch")
                self.assertEqual(report["details"]["symbol_collisions"], [symbol])

    def test_forge_host_names_are_case_insensitive(self):
        for target, hosts, fixture_host in [
            ("github.com", "github.com,GITHUB.COM", "github.com"),
            ("GITHUB.COM", "github.com", "github.com"),
            ("github.com", "github.com", "Github.Com"),
        ]:
            with self.subTest(target=target, hosts=hosts, fixture_host=fixture_host):
                fixture = self.json_file("hosts.json", {fixture_host: {"exists": True}})
                report = self.gate(0, "forge-hosts", "--repo-name", "owner/repo",
                                   "--target-host", target, "--hosts", hosts, "--fixture", fixture)
                self.assertEqual(list(report["details"]["hosts"]), ["github.com"])

    def test_routes_rejects_conflicting_scope(self):
        template = self.json_file("edge.json", {"DefaultCacheBehavior": {}})
        scope = self.json_file("scope.json", {
            "included": ["*"], "excluded": [{"pattern": "*", "reason": "Separate owner"}],
        })
        report = self.gate(1, "routes", "--template", template, "--scope", scope)
        self.assertEqual(report["details"]["overlapping_patterns"], ["*"])

    def test_yaml_route_inventory_skips_block_scalar_contents(self):
        scope = self.json_file("scope.json", {"included": ["*"], "excluded": []})
        for header, body in [
            ("ZipFile: |", "    \treturn 1\n"),
            ("UserData: !Sub |", "    CacheBehaviors:\n      - PathPattern: '/fake/*'\n"),
            ("Description: |2-", "    CacheBehaviors:\n      - PathPattern: '/fake/*'\n"),
        ]:
            with self.subTest(header=header):
                template = self.write("edge.yaml", f"Resources:\n  {header}\n{body}  DefaultCacheBehavior: {{}}\n")
                report = self.gate(0, "routes", "--template", template, "--scope", scope)
                self.assertEqual(report["details"]["templates"], {str(template): ["*"]})

    def test_yaml_routes_read_long_form_substitution_sequence(self):
        template = self.write("edge.yaml", """CacheBehaviors:
  - PathPattern:
      Fn::Sub:
        - '/api/${Version}/*'
        - Version: !Ref Ver
""")
        scope = self.json_file("scope.json", {"included": ["/api/${Version}/*"], "excluded": []})
        self.gate(0, "routes", "--template", template, "--scope", scope)

    def test_routes_classify_yaml_intrinsics_and_json_defaults(self):
        yaml = self.write("edge.yaml", """Resources:
  Edge:
    Type: AWS::CloudFront::Distribution
    Properties:
      DistributionConfig:
        DefaultCacheBehavior:
          TargetOriginId: !Ref Origin
        CacheBehaviors:
        - TargetOriginId: !Ref Origin
          PathPattern: !Sub '/api/${Version}/*' # inline comment
        - PathPattern: "/literal#part/*"
        - PathPattern: !Ref ExtraRoute
        Origins:
        - Id: !Ref Origin
""")
        json_template = self.json_file("edge.json", {
            "DistributionConfig": {"CacheBehaviors": [{"PathPattern": "/other/*"}],
                                   "DefaultCacheBehavior": {}},
        })
        scope = {"included": ["*", "/api/${Version}/*", "/literal#part/*", "!Ref ExtraRoute"],
                 "excluded": [{"pattern": "/other/*", "reason": ""}]}
        args = ["routes", "--template", yaml, "--template", json_template, "--scope"]
        report = self.gate(1, *args, self.json_file("scope.json", scope))
        self.assertEqual(report["details"]["unclassified"], ["/other/*"])
        scope["excluded"][0]["reason"] = "Separate owner"
        self.gate(0, *args, self.json_file("scope.json", scope))
        scope["included"].remove("*")
        report = self.gate(1, *args, self.json_file("scope.json", scope))
        self.assertEqual(report["details"]["unclassified"], ["*"])

    def test_callers_group_lines_use_segment_prefixes_and_skip_binary_and_dependencies(self):
        self.write("service/src/send.py", "none\nhttps://tenant.local/api/v2\nhttps://tenant.local/v2/jobs\n")
        self.write("service/src-extra/send.py", "https://tenant.local/api/v2\n")
        for path in ["service/.git/config", "service/node_modules/pkg", "service/vendor/code"]:
            self.write(path, "https://tenant.local/api/v2\n")
        (self.root / "service/blob").write_bytes(b"\x00https://tenant.local/api/v2")
        entry = {"match": "service/src", "status": "private_only", "reason": "Internal service"}
        disposition = self.json_file("disposition.json", {"dispositions": [entry]})
        args = ["callers", "--roots", self.root / "service", "--pattern",
                r"tenant\.local/(api/v2|v2/)", "--exclude-dirs", "vendor",
                "--disposition", disposition]
        report = self.gate(1, *args)
        self.assertEqual(report["details"]["unclassified"], ["service/src-extra/send.py"])
        self.assertEqual(report["details"]["callers"]["service/src/send.py"], [2, 3])
        self.json_file("disposition.json", {"dispositions": [
            entry, {"match": "service/src-extra/send.py", "status": "allowlisted", "reason": "Shared proxy"},
        ]})
        self.gate(0, *args)

    def test_all_resolves_paths_from_manifest_and_reports_every_check(self):
        self.json_file("input/hosts.json", {"example.org": {"exists": True, "archived": False}})
        self.json_file("input/edge.json", {"DefaultCacheBehavior": {}})
        self.json_file("input/scope.json", {"included": [], "excluded": []})
        manifest = self.json_file("input/manifest.json", {
            "forge_hosts": {"repo_name": "owner/repo", "target_host": "example.org",
                            "hosts": ["example.org"], "fixture": "hosts.json"},
            "routes": {"templates": ["edge.json"], "scope": "scope.json"},
        })
        report = self.gate(1, "all", "--manifest", manifest)
        self.assertTrue(report["checks"]["forge_hosts"]["passed"])
        self.assertFalse(report["checks"]["routes"]["passed"])
        self.gate(2, "all", "--manifest", self.json_file("invalid.json", {"route": {}}))

    def test_routes_reports_unsupported_path_expression_as_input_error(self):
        template = self.json_file("edge.json", {"CacheBehaviors": [{"PathPattern": {"Fn::GetAtt": ["Route", "Path"]}}]})
        scope = self.json_file("scope.json", {"included": [], "excluded": []})
        self.gate(2, "routes", "--template", template, "--scope", scope)

    def test_yaml_route_substitution_with_a_variable_map(self):
        template = self.write("edge.yml", """Resources:
  Distribution:
    DistributionConfig:
      DefaultCacheBehavior: {}
      CacheBehaviors:
        - TargetOriginId: !Ref Origin
          PathPattern: !Sub
            - '/api/${Version}/*'
            - Version: !Ref VersionParameter
        -
          PathPattern:
            Ref: ExtraRoute
""")
        scope = self.json_file("scope.json", {"included": ["*", "/api/${Version}/*", "!Ref ExtraRoute"], "excluded": []})
        self.gate(0, "routes", "--template", template, "--scope", scope)
