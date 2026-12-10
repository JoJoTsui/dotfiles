"""Relative markdown links in the instruction/docs tree must resolve.

This replaces prose upkeep ("keep pointers current") with a check: a renamed
or deleted target fails here instead of stranding a reader. Scope matches the
audit scan that found zero broken links on 2026-12-10.
"""
import re
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


class DocLinkTests(unittest.TestCase):
    def test_relative_links_resolve(self):
        roots = [SOURCE / "AGENTS.md", SOURCE / "README.md", SOURCE / "GLOSSARY.md"]
        roots += sorted((SOURCE / "docs").rglob("*.md"))
        broken = []
        for md in roots:
            for match in LINK.finditer(md.read_text(encoding="utf-8")):
                target = match.group(1).split("#")[0].strip()
                if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                if not (md.parent / target).exists():
                    broken.append(f"{md.relative_to(SOURCE)} -> {target}")
        self.assertEqual([], broken,
                         "broken relative links:\n" + "\n".join(sorted(broken)))


if __name__ == "__main__":
    unittest.main()
