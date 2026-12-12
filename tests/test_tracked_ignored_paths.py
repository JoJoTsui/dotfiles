"""Keep paths excluded by the root .gitignore out of the Git index."""

from pathlib import Path
import shutil
import subprocess
import unittest


SOURCE = Path(__file__).resolve().parents[1]


class TrackedIgnoredPathTests(unittest.TestCase):
    def test_ignored_paths_are_not_tracked(self):
        if not (SOURCE / ".git").exists():
            self.skipTest("Git index is unavailable in this source export")
        git = shutil.which("git")
        self.assertIsNotNone(git, "Git is required to verify an indexed checkout")
        result = subprocess.run(
            [git, "ls-files", "-z", "--cached", "--ignored", "--exclude-from=.gitignore"],
            cwd=SOURCE,
            check=True,
            capture_output=True,
        )
        count = result.stdout.count(b"\0")
        self.assertEqual(
            0, count,
            f"{count} indexed path(s) match .gitignore. Review the Git index locally "
            "and unstage any private or generated files without displaying their contents.",
        )
