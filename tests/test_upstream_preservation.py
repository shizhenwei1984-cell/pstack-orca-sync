import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "3de9b0efd8951e3b4057fc4368d2b413f2b4b65b"


class UpstreamPreservationTests(unittest.TestCase):
    def test_tree_license_and_notice_are_unchanged_from_upstream(self):
        if shutil.which("git") is None:
            self.skipTest("git is unavailable")
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            self.skipTest("not a git work tree")

        verify = subprocess.run(
            ["git", "cat-file", "-e", f"{UPSTREAM}^{{commit}}"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(verify.returncode, 0, f"upstream commit {UPSTREAM} is missing")

        diff = subprocess.run(
            ["git", "diff", "--no-ext-diff", "--name-status", UPSTREAM, "--", "tree", "LICENSE", "NOTICE.md"],
            cwd=ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(diff.returncode, 0, diff.stderr)
        self.assertEqual(diff.stdout, "", f"upstream files differ:\n{diff.stdout}")

    def test_old_orca_release_automation_is_removed(self):
        workflow = ROOT / ".github" / "workflows" / "sync-upstream.yml"
        self.assertFalse(workflow.exists(), "the old Orca release automation must be removed or disabled outside GitHub Actions")


if __name__ == "__main__":
    unittest.main()
