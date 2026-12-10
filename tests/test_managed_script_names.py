"""Managed scripts under dot_local/bin must carry the executable_ prefix.

Chezmoi derives a target's exec bit from the source-name attribute, not the
source file's mode: a 0755 source without the prefix renders 0644 (verified
on chezmoi 2.59.1 and 2.72.2). This lint replaces the prose invariant in
AGENTS.md; keep the two in sync by preferring this test when they disagree.
"""
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
PREFIX = "executable_"


class ManagedScriptNameTests(unittest.TestCase):
    def test_every_file_in_dot_local_bin_uses_the_executable_prefix(self):
        bin_dir = SOURCE / "dot_local" / "bin"
        self.assertTrue(bin_dir.is_dir(), "dot_local/bin is missing")
        offenders = []
        checked = 0
        for path in sorted(bin_dir.rglob("*")):
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            if path.is_dir() and not path.is_symlink():
                continue
            checked += 1
            name = path.name
            stem = name[: -len(".tmpl")] if name.endswith(".tmpl") else name
            if not stem.startswith(PREFIX) or not stem[len(PREFIX):]:
                offenders.append(
                    str(path.relative_to(SOURCE))
                    + " (must be named executable_<name>; a .tmpl suffix may follow)")
        self.assertGreater(checked, 0, "dot_local/bin holds no managed scripts")
        self.assertEqual([], offenders,
                         "managed scripts without the executable_ source prefix "
                         "would render non-executable when applied:\n"
                         + "\n".join(offenders))


if __name__ == "__main__":
    unittest.main()
