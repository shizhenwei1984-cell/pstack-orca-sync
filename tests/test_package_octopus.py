import ast
import hashlib
import importlib.util
import json
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "package_octopus.py"
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 5000


def load_packager():
    spec = importlib.util.spec_from_file_location("package_octopus", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class PackageOctopusTests(unittest.TestCase):
    def run_packager(self, output_dir: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(ROOT), "--output-dir", str(output_dir)],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def build_once(self, tmp: Path) -> tuple[subprocess.CompletedProcess[str], Path]:
        out = tmp / "dist"
        result = self.run_packager(out)
        self.assertEqual(result.returncode, 0, msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        archive = out / f"{manifest['id']}-{manifest['version']}.octoplugin"
        self.assertTrue(archive.is_file(), f"missing archive {archive}\n{result.stdout}")
        return result, archive

    def test_archive_contract_and_printed_facts(self):
        with tempfile.TemporaryDirectory(prefix="pstack-octopus-package-test-") as td:
            result, archive = self.build_once(Path(td))

            stdout = result.stdout
            self.assertIn(f"path: {archive.resolve()}", stdout)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertIn(f"sha256: {digest}", stdout)
            self.assertRegex(stdout, r"entries: \d+")
            self.assertRegex(stdout, r"uncompressed_size: \d+")

            with zipfile.ZipFile(archive) as zf:
                infos = zf.infolist()
                names = [info.filename for info in infos]
                self.assertIn("plugin.json", names)
                self.assertLessEqual(len(infos), MAX_ENTRIES)
                self.assertLessEqual(sum(info.file_size for info in infos), MAX_UNPACKED_BYTES)

                for required in [
                    "plugin.json",
                    "src/main.mjs",
                    "src/prompt.mjs",
                    "src/config.mjs",
                    "tree/skills/swarm/SKILL.md",
                    "tree/VERSION",
                    "LICENSE",
                    "NOTICE.md",
                    "README.octopus.md",
                ]:
                    self.assertIn(required, names)

                forbidden_prefixes = (
                    ".git/", "tests/", "scripts/", "adapter/", ".notes/", "evidence/",
                    "node_modules/", "dist/",
                )
                for info in infos:
                    name = info.filename
                    self.assertFalse(name.startswith("/"), name)
                    self.assertNotRegex(name, r"^[A-Za-z]:")
                    self.assertNotIn("..", Path(name).parts, name)
                    self.assertFalse(name.startswith(forbidden_prefixes), name)
                    self.assertNotEqual(name, ".DS_Store")
                    self.assertFalse(name.endswith("/.DS_Store"), name)
                    self.assertNotIn("__pycache__", Path(name).parts, name)
                    self.assertFalse(name.endswith(".pyc"), name)
                    mode = info.external_attr >> 16
                    self.assertFalse(stat.S_ISLNK(mode), f"symlink entry {name}")

                packaged_manifest = json.loads(zf.read("plugin.json").decode("utf-8"))
                self.assertEqual(packaged_manifest["id"], "shizhenwei1984-cell.pstack")

    def test_archive_creation_is_deterministic(self):
        with tempfile.TemporaryDirectory(prefix="pstack-octopus-package-test-") as td:
            tmp = Path(td)
            _, first = self.build_once(tmp / "one")
            _, second = self.build_once(tmp / "two")
            self.assertEqual(hashlib.sha256(first.read_bytes()).hexdigest(), hashlib.sha256(second.read_bytes()).hexdigest())

    def test_archive_path_validation_rejects_unsafe_names(self):
        packager = load_packager()
        for bad in ["../x", "x/../y", "/absolute", "C:/absolute", "", ".", "./x"]:
            with self.subTest(bad=bad):
                self.assertFalse(packager.is_safe_archive_name(bad))
        for good in ["plugin.json", "src/main.mjs", "tree/skills/swarm/SKILL.md"]:
            with self.subTest(good=good):
                self.assertTrue(packager.is_safe_archive_name(good))

    def test_packager_uses_only_python_stdlib(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module.split(".")[0])
        allowed_stdlib = {
            "argparse", "hashlib", "json", "os", "posixpath", "re", "stat", "sys", "zipfile",
            "pathlib", "shutil", "datetime", "typing",
        }
        self.assertLessEqual(set(imports), allowed_stdlib, f"unexpected imports: {sorted(set(imports))}")


if __name__ == "__main__":
    unittest.main()
