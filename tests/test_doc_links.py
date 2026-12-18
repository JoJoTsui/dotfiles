"""Check Markdown pointers and completed issue checklists."""
import hashlib
import io
import re
import tarfile
import unittest
from pathlib import Path, PurePosixPath

from deployment import skill_links as skill_link_checks
from deployment.skill_links import skill_links
from deployment.update_skills import catalog_rows, layout_rows, overlay_source

SOURCE = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
TICKET_STATUS = re.compile(r"^(?:Status:|\*\*Status:\*\*)[ \t]+([a-z-]+)\b", re.M)
UNCHECKED_ITEM = re.compile(r"^[ \t]*[-+*][ \t]+\[ \][ \t]+", re.M)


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

    def test_supported_section_links_resolve(self):
        roots = [SOURCE / name for name in ("AGENTS.md", "README.md", "GLOSSARY.md",
                                            "deployment/agent-payload/AGENTS.md",
                                            "dot_local/share/dotfiles/t9k-automation/README.md")]
        roots += sorted((SOURCE / "docs").rglob("*.md"))
        prefix = ".repo/tree/"
        documents = {prefix + path.relative_to(SOURCE).as_posix(): path.read_text(encoding="utf-8")
                     for path in roots}
        self.assert_section_links_resolve(documents, prefix)

    def assert_section_links_resolve(self, documents, prefix):
        broken = [f"{source.removeprefix(prefix)}:{line} -> {target.removeprefix(prefix)}#{fragment}"
                  for source, line, target, fragment, status, _ in skill_link_checks.section_links(documents)
                  if status == "missing"]
        self.assertEqual([], broken, "broken section links:\n" + "\n".join(broken))

    def test_repo_owned_skill_links_target_published_resources(self):
        catalog = SOURCE / "deployment/skills.tsv"
        selections = {name: selection for name, _, _, _, _, selection, enabled in catalog_rows(catalog) if enabled == "yes"}
        overlays = catalog.parent / "skill-overlays"
        documents = {}
        for skill in sorted(overlays.iterdir()):
            if not skill.is_dir():
                continue
            layout = {target: (source, origin) for source, target, origin in layout_rows(catalog, skill.name)}
            prefix = f".skills/{skill.name}/"
            for target, (source, origin) in layout.items():
                if origin != "repo" or not source.endswith(".md"):
                    continue
                body = overlay_source(catalog, skill.name, source).read_text(encoding="utf-8")
                documents[prefix + target] = body
                for line, destination, _, directory in skill_links(prefix + target, body):
                    if destination is None:
                        continue
                    if not destination.startswith(prefix):
                        _, sibling, relative = destination.split("/", 2)
                        if selections.get(skill.name) == "auto" and relative == "SKILL.md":
                            with self.subTest(skill=skill.name, source=source, line=line, sibling=sibling):
                                self.assertFalse(directory, "SKILL.md must be a file")
                                self.assertEqual(selections.get(sibling), "auto",
                                                 "default help link needs a default catalog skill")
                        continue
                    relative = destination[len(prefix):]
                    mapped = next((item for item in sorted(layout, key=len, reverse=True)
                                   if relative == item or relative.startswith(item + "/")), None)
                    with self.subTest(skill=skill.name, source=source, line=line, target=relative):
                        self.assertIsNotNone(mapped, "link destination is outside the published layout")
                        mapped_source, mapped_origin = layout[mapped]
                        if mapped_origin == "repo":
                            path = overlay_source(catalog, skill.name, mapped_source + relative[len(mapped):])
                            if directory:
                                self.assertTrue(path.is_dir(), "link destination needs to be a directory")
        self.assert_section_links_resolve(documents, ".skills/")

    def test_static_skill_link_evidence_keeps_physical_lines_and_package_scope(self):
        body = "\r\n".join((
            "---", "description: [skip](frontmatter.md)", "---",
            "```markdown", "[skip](code.md)", "```",
            "<!--", "[skip](comment.md)", "-->",
            "`[skip](inline-code.md)`",
            "> [skip](quoted-example.md)",
            "    [skip](indented-example.md)",
            "`<!--` [guide](./guide.md#example)",
            "[sibling](../../other/SKILL.md)",
            "[escape](../../../.skills/other/SKILL.md)",
            "[external](https://example.invalid/result)",
            "[template]({{example}}/result.md)",
            "[encoded](foo%2Fbar.md)",
            "[query](guide.md?raw=1)",
            "[different case](Guide.md)",
            "[directory](./examples/)",
        ))
        self.assertEqual(list(skill_links(".skills/demo/references/start.md", body)), [
            (13, ".skills/demo/references/guide.md", "example", False),
            (14, ".skills/other/SKILL.md", "", False),
            (15, None, "", False),
            (16, None, "", False),
            (17, None, "", False),
            (18, None, "", False),
            (19, None, "", False),
            (20, ".skills/demo/references/Guide.md", "", False),
            (21, ".skills/demo/references/examples", "", True),
        ])

    def test_section_link_evidence_distinguishes_known_absence_and_unsupported_heading_syntax(self):
        root = ".skills/demo/"
        guide = root + "guide.md"
        source = root + "SKILL.md"
        other = root + "other.md"
        documents = {
            source: ("[Known](guide.md#same-topic-1) [Local](#quick-start)\n"
                     "[Encoded heading](guide.md#%E5%90%8D%E7%A7%B0) [Custom](guide.md#bookmark)\n"
                     "[Hidden](guide.md#not-a-heading) [Unavailable](absent.md#target)\n"
                     "[Unknown style](other.md#unresolved) [Plain anchor](guide.md#pre-flight)\n\n"
                     "## Quick Start\n"),
            guide: ("# Same Topic\n## Same Topic\n### 名称\n"
                    "Pre-flight\n----------\n\n<a name=\"bookmark\"></a>\n"
                    "```markdown\n# Not a Heading\n```\n<!--\n## Not a Heading\n-->"),
            other: "# A [linked title](guide.md)\n",
        }
        self.assertEqual(list(skill_link_checks.section_links(documents)), [
            (source, 1, guide, "same-topic-1", "matched", 2),
            (source, 1, source, "quick-start", "matched", 6),
            (source, 2, guide, "名称", "matched", 3),
            (source, 2, guide, "bookmark", "matched", 7),
            (source, 3, guide, "not-a-heading", "missing", None),
            (source, 3, root + "absent.md", "target", "target-unobserved", None),
            (source, 4, other, "unresolved", "unverified", None),
            (source, 4, guide, "pre-flight", "matched", 4),
        ])

    def test_pinned_archive_links_cover_scripts_directories_and_missing_targets(self):
        source = b"[Run](bin/show) [Resources](bin/) [Missing](bin/other)\n"
        fingerprint = hashlib.sha256(source).hexdigest()
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as archive:
            prefix = tarfile.TarInfo("skills")
            prefix.type = tarfile.DIRTYPE
            archive.addfile(prefix)
            for relative, body in (("SKILL.md", source), ("bin/show", b"exit 1\n")):
                member = tarfile.TarInfo(f"skills/demo/{relative}")
                member.size = len(body)
                archive.addfile(member, io.BytesIO(body))
        buffer.seek(0)
        with tarfile.open(fileobj=buffer) as archive:
            members = skill_link_checks.package_members(archive, PurePosixPath("skills/demo"))
        for target, status in (("bin/show", "file"), ("bin", "directory"), ("bin/other", "missing")):
            with self.subTest(target=target):
                self.assertEqual(skill_link_checks.package_link_presence(
                    members, fingerprint, source, target), status)
        self.assertEqual(skill_link_checks.package_link_presence(
            members, fingerprint, source + b"changed", "bin/other"), "source-differs")
        self.assertEqual(skill_link_checks.package_link_presence(
            members, fingerprint, None, "bin/other"), "source-unavailable")
        self.assertEqual(skill_link_checks.package_link_presence(
            members, fingerprint, source, "bin/show", directory=True), "not-a-directory")

    def test_confined_package_proof_rejects_links_and_file_directory_collisions(self):
        for invalid, kind in (("../outside", tarfile.REGTYPE), (".", tarfile.REGTYPE),
                              ("alias", tarfile.SYMTYPE), ("hard", tarfile.LNKTYPE),
                              ("bin", tarfile.REGTYPE), ("bin/show", tarfile.REGTYPE)):
            with self.subTest(invalid=invalid, kind=kind):
                buffer = io.BytesIO()
                with tarfile.open(fileobj=buffer, mode="w") as archive:
                    archive.addfile(tarfile.TarInfo("bin/show"))
                    member = tarfile.TarInfo(invalid)
                    member.type = kind
                    member.linkname = "bin/show"
                    archive.addfile(member)
                buffer.seek(0)
                with tarfile.open(fileobj=buffer) as archive:
                    with self.assertRaises(ValueError):
                        skill_link_checks.package_members(archive, PurePosixPath())


class IssueTrackerTests(unittest.TestCase):
    def test_completed_tickets_have_no_unchecked_acceptance_items(self):
        unfinished = []
        for ticket in sorted((SOURCE / ".scratch").glob("*/issues/*.md")):
            body = re.split(r"^## Comments[ \t]*$", ticket.read_text(encoding="utf-8"),
                            maxsplit=1, flags=re.M)[0]
            if TICKET_STATUS.findall(body) != ["done"]:
                continue
            unheaded, *sections = re.split(r"^#{2,6}[ \t]+", body, flags=re.M)
            checklists = [unheaded]
            for section in sections:
                heading, _, content = section.partition("\n")
                if heading.strip().casefold() in {"acceptance", "acceptance criteria", "what to build"}:
                    checklists.append(content)
            if any(UNCHECKED_ITEM.search(checklist) for checklist in checklists):
                unfinished.append(ticket.relative_to(SOURCE).as_posix())
        self.assertEqual([], unfinished,
                         "check every acceptance item before setting Status: done:\n" + "\n".join(unfinished))


if __name__ == "__main__":
    unittest.main()
