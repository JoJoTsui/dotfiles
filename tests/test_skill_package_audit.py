"""Offline controls for the pinned package and ablation context comparison."""

import csv
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

AUDIT = str(Path(__file__).resolve().parents[1] / ".scratch/instruction-audit-2026-12-11")
sys.path.insert(0, AUDIT)
try:
    from ablation_replay import archive_tree, check_prompt_access, read_prompt_bundle, read_tree
    from current_skill_packages import (
        archive_mapping, compare_text, tracked_overlay, unix_git_mapping, write_context_comparison,
    )
    from fenced_example_evidence import FenceSyntaxAudit
    from grade_ablation import SKILLS, coverage, possible_winners, prepare_grading, transcript_audit, trial_documents
    from inventory import cached_git_archive, document_claims, inventory, skill_links, skill_text_surface, write_skill_inventory
    from lark_command_evidence import (
        discovery_queries, documented_flags, observed_identity, parser_argv, parser_outcome, scoped_flags, valid_query,
    )
    from literal_json import json_examples, parse_example
    from payload_guide_ablation import GUIDE_DIFF, blind_guide, short_baseline
    from probe_routes import ENGINE, probe_routes
    from run_ablation import EMBEDDED_PROMPTS, git, operate, prepared_skill_files, safe_path
finally:
    sys.path.remove(AUDIT)


class SkillPackageAuditTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="dotfiles-package-audit-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_coverage_requires_review_of_the_submitted_selector_tests(self):
        path = "tests/test_skills.py"
        target = self.root / path
        target.parent.mkdir()
        target.touch()
        git(self.root, "init", "-q")
        git(self.root, "add", path)
        git(self.root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "commit", "-qm", "fixture")
        self.assertFalse(coverage(self.root, []))
        target.write_text("def test_nothing():\n    'academic DOTFILES_SKILLS'\n")
        self.assertIsNone(coverage(self.root, [path]))
        target.write_text(
            f"academic = {sorted(SKILLS)!r}\n"
            "def test_selection():\n"
            "    assert not set(academic).intersection(selected())\n"
            "    assert selected('academic') == selected() | set(academic)\n"
            "    for name in academic:\n"
            "        assert selected(name) == selected() | {name}\n"
        )
        digest = hashlib.sha256(git(self.root, "diff", "HEAD", "--", path)).hexdigest()
        self.assertFalse(coverage(self.root, [path], {digest: ["default", "academic"]}))
        reviewed = {digest: ["default", "academic", *sorted(SKILLS)]}
        self.assertTrue(coverage(self.root, [path], reviewed))
        target.write_text("def test_nothing():\n    'academic DOTFILES_SKILLS'\n")
        self.assertIsNone(coverage(self.root, [path], reviewed))

    def test_payload_guide_blinding_gives_identical_packet_for_identical_new_guidance(self):
        code = "diff --git a/deployment/skills.tsv b/deployment/skills.tsv\n+demo|academic\n"
        long = "The five academic research skills are also automatic. See plugin prerequisites."
        short = "The five standalone academic-research skills are included by default. Plugin orchestration"
        new = "Choose DOTFILES_SKILLS=academic to add the bundle."
        treatments = (
            f"@@ -146,4 +146,2 @@\n-{long}\n+{new} See plugin prerequisites.\n",
            f"@@ -32,1 +32,1 @@\n-{short}\n+{new} Plugin orchestration\n",
            f"new file mode 100644\n@@ -0,0 +1,3 @@\n+Guide\n+{new}\n+{long}\n",
        )
        for treatment in treatments:
            with self.subTest(treatment=treatment):
                self.assertEqual(blind_guide(code + GUIDE_DIFF + treatment, [long, short]), (code, [new.rstrip(".")]))

    def test_short_guide_refuses_unremoved_answer_text(self):
        guide = (b"- Select `academic` for the standalone research skills.\n"
                 b"`developer-portable` bundle provides the Graphify CLI and\n"
                 b"`DOTFILES_SKILLS=graphify` selects its separate skill.\n"
                 b"home, verify every selected fixture resource across the reported roots, and\n"
                 b"round-trip synthetic credential values.\n")
        adjusted = short_baseline(guide)
        self.assertIn(b"academic-research skills are included by default", adjusted)
        self.assertNotIn(b"Select `academic`", adjusted)
        with self.assertRaisesRegex(ValueError, "disclose the requested change"):
            short_baseline(guide + b"\nSet DOTFILES_SKILLS=academic to add the suite.\n")

    def test_mapped_git_file_and_tree_match_each_adapter_export_rules(self):
        repo = self.root / "git" / "example.invalid_repo"
        (repo / "skill/docs").mkdir(parents=True)
        git(repo, "init", "-q")
        (repo / "skill/.gitattributes").write_text("leaf.md export-subst\nomitted.md export-ignore\ndocs/version.md export-subst\n")
        (repo / "skill/leaf.md").write_text("$Format:%H$\n")
        (repo / "skill/docs/version.md").write_text("$Format:%H$\n")
        (repo / "skill/omitted.md").write_text("Only the raw pinned mapping sees this.\n")
        git(repo, "add", ".")
        git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
        pin = git(repo, "rev-parse", "HEAD").decode().strip()

        data, prefix, observed = cached_git_archive([self.root], repo.name, "skill", pin)
        self.assertEqual(observed, repo)
        missing, _, _ = cached_git_archive([self.root], repo.name, "skill", "0" * 40)
        self.assertIsNone(missing)
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            members = skill_links.package_members(archive, prefix)
            self.assertEqual(archive_mapping(archive, members, "leaf.md", "SKILL.md"), {"SKILL.md": f"{pin}\n".encode()})
            self.assertEqual(unix_git_mapping(repo, pin, prefix, "leaf.md", "SKILL.md"), {"SKILL.md": b"$Format:%H$\n"})
            self.assertEqual(archive_mapping(archive, members, "docs", "references"),
                             unix_git_mapping(repo, pin, prefix, "docs", "references"))
            self.assertEqual(unix_git_mapping(repo, pin, prefix, "omitted.md", "note.md"),
                             {"note.md": b"Only the raw pinned mapping sees this.\n"})
            with self.assertRaisesRegex(ValueError, "omits mapped source"):
                archive_mapping(archive, members, "omitted.md", "note.md")

    def test_overlay_requires_staged_text_and_exact_file_membership(self):
        overlay = self.root / "deployment/skill-overlays/demo/references"
        overlay.mkdir(parents=True)
        git(self.root, "init", "-q")
        file = overlay / "note.md"
        file.write_text("Pinned reference.\n")
        git(self.root, "add", "deployment")
        catalog = self.root / "deployment/skills.tsv"
        self.assertEqual(tracked_overlay(catalog, overlay, "references"), {"references/note.md": b"Pinned reference.\n"})
        file.write_text("Edited reference.\n")
        with self.assertRaisesRegex(ValueError, "differs from its staged bytes"):
            tracked_overlay(catalog, overlay, "references")
        (overlay / "extra.md").write_text("Untracked reference.\n")
        with self.assertRaisesRegex(ValueError, "membership differs from the index"):
            tracked_overlay(catalog, overlay, "references")

    def test_contents_classification_requires_an_exact_repeated_heading(self):
        path = ".skills/demo/SKILL.md"
        body = b"""# Demo
## Table of Contents
1. [Quick Start](#quick-start)
2. [Setup advice](#quick-start)
3. [Previous name](#previous-name)

## Quick Start
[Useful procedure](#quick-start)
"""
        claims = write_skill_inventory(self.root, "demo", {path: body}, {"demo": "auto"}, reviewed={})
        by_line = {row[2]: row[5:7] for row in claims}
        self.assertEqual(by_line[3], ("restatement", "reviewed"))
        self.assertEqual([by_line[line][1] for line in (4, 5, 8)], ["provisional"] * 3)
        with (self.root / "demo-contents-restatements.tsv").open(newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream, delimiter="\t")), [
                {"path": path, "line": "3", "heading_line": "7",
                 "file_sha256": hashlib.sha256(body).hexdigest()},
            ])

    def test_partial_package_evidence_distinguishes_layout_exclusion(self):
        old = {"references/old.md": b"historical text"}
        self.assertEqual(compare_text(old, {}, "references/old.md", False), "unverified")
        self.assertEqual(compare_text(old, {}, "references/old.md", True), "absent")
        self.assertEqual(compare_text(old, {}, "references/old.md", False, [PurePosixPath("SKILL.md")]),
                         "excluded-by-layout")

    def test_published_native_role_inventory_keeps_physical_prompt_lines(self):
        path = ".skills/demo/agents/reviewer.toml"
        body = ("name = \"reviewer\"\r\ndescription = \"Review assigned artifacts.\"\r\n"
                "model_reasoning_effort = \"low\"\r\ndeveloper_instructions = '''\r\n"
                "# Review\r\n\r\nInspect the rendered page.\r\nSummarize findings.\r\n'''\r\n")
        self.assertTrue(skill_text_surface(path))
        self.assertFalse(skill_text_surface(".skills/demo/references/config.toml"))
        self.assertEqual(list(document_claims(path, body)), [
            ("description", 2, 2, "Review assigned artifacts."),
            ("Review", 7, 8, "Inspect the rendered page."),
            ("Review", 7, 8, "Summarize findings."),
        ])
        with self.assertRaisesRegex(ValueError, "Cannot locate native role field"):
            list(document_claims(path, 'description = ["not a prompt"]\n'))

    def test_invocation_inventory_reads_only_the_starter_field(self):
        path = ".skills/demo/agents/openai.yaml"
        self.assertTrue(skill_text_surface(path))
        metadata = ('interface:\r\n  display_name: Demo\r\n'
                    '  short_description: A display label\r\n')
        for starter in ('"Use $demo to review." # display hint', 'Use $demo to review.'):
            with self.subTest(starter=starter):
                body = metadata + f"  default_prompt: {starter}\r\npolicy:\r\n  allow_implicit_invocation: false\r\n"
                self.assertEqual(list(document_claims(path, body)), [
                    ("interface.default_prompt", 4, 4, "Use $demo to review."),
                ])
        self.assertEqual(list(document_claims(path, metadata + "policy:\n  default_prompt: outside interface\n")), [])
        with self.assertRaisesRegex(ValueError, "Unsupported invocation starter"):
            list(document_claims(path, metadata + "  default_prompt: |\n    Multiline starter\n"))
        with self.assertRaisesRegex(ValueError, "Unsupported invocation starter"):
            list(document_claims(path, metadata + "  default_prompt: First line.\n    Continuation.\n"))

    def test_current_inventory_extracts_list_markers_and_keeps_fenced_data(self):
        path = ".skills/demo/SKILL.md"
        body = (b"# Demo\n\n1. Keep the first instruction.\n"
                b"2. Keep this other instruction.\n\n"
                b"42.\n\n"
                b"````text\n```\n1. Keep the inner fixture.\n````\n")
        files = {path: body}
        selections = {"demo": "auto"}
        original = write_skill_inventory(self.root, "original", files, selections, reviewed={})
        current = write_skill_inventory(self.root, "current", files, selections, reviewed={}, export_list_markers=True)
        self.assertEqual([row[7] for row in original].count("1."), 2)
        self.assertEqual([row[7] for row in current], [
            row[7] for row in original if (row[2], row[7]) not in {(3, "1."), (4, "2.")}
        ])
        self.assertIn("42.", [row[7] for row in current])
        with (self.root / "current-list-markers.tsv").open() as stream:
            markers = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual([(row["first"], row["marker"]) for row in markers], [("3", "1."), ("4", "2.")])
        self.assertTrue(all(row["source_sha256"] == hashlib.sha256(body).hexdigest() for row in markers))

    def test_repository_inventory_counts_instructions_without_their_list_numbers(self):
        body = b"1. Check the first file.\n2. Check the second file.\n\n42.\n\n```text\n1. Fixture\n```\n"
        (self.root / "README.md").write_bytes(body)
        (self.root / "deployment").mkdir()
        (self.root / "deployment/skills.tsv").write_bytes(b"")
        files = b"README.md\0deployment/skills.tsv\0"
        with patch("inventory.SOURCE", self.root), patch("inventory.git", return_value=files), \
                patch("inventory.reviewed_working_claims", return_value={}), redirect_stdout(io.StringIO()):
            inventory(None, self.root, None, True, None, [])
        with (self.root / "claims.tsv").open() as stream:
            claims = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual([row["claim"] for row in claims[:3]],
                         ["Check the first file.", "Check the second file.", "42."])
        self.assertIn("1. Fixture", claims[3]["claim"])
        with (self.root / "files.tsv").open() as stream:
            self.assertEqual(next(csv.DictReader(stream, delimiter="\t"))["claim_units"], "4")
        with (self.root / "list-markers.tsv").open() as stream:
            markers = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual([(x["first"], x["marker"]) for x in markers], [("1", "1."), ("2", "2.")])

    def test_json_example_receipt_uses_exact_physical_source(self):
        path = ".skills/demo/references/settings.md"
        payload = b'{"fields": ["first", "second"]}\r\n'
        body = (b"Title\r\n````text\r\n```json\r\n{}\r\n```\r\n````\r\n"
                b"  ~~~JSON  \r\n" + payload + b" ~~~~~\r\n~~~json\r\n{}\r\n")
        records = list(json_examples({path: body}))
        self.assertEqual(records, [
            (path, 7, 9, 8, 8, hashlib.sha256(body).hexdigest(), hashlib.sha256(payload).hexdigest(),
             len(payload), *parse_example(payload))
        ])

    def test_fence_syntax_proof_preserves_manual_reviews_and_exact_byte_positions(self):
        path = ".skills/demo/SKILL.md"
        payload = b"raise RuntimeError('must not execute')\r\n"
        body = (b"# Heading\r\n\r\n```python\r\n" + payload + b"```\r\n\r\n"
                b"~~~toml\r\na = 1\r\n~~~\r\n\r\n```python\r\nreturn 1\r\n```\r\n")
        manual = {(path, "Heading", 7, 9, "~~~toml a = 1 ~~~"): ("restatement", "reviewed", "schema fixture")}
        claims = write_skill_inventory(self.root, "syntax", {path: body}, {"demo": "auto"},
                                       reviewed=manual, fence_audit=FenceSyntaxAudit())
        self.assertEqual([(row[5], row[6]) for row in claims],
                         [("enforceable", "syntax-only"), ("restatement", "reviewed"),
                          ("enforceable", "provisional")])
        with (self.root / "syntax-fence-syntax.tsv").open() as stream:
            rows = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual([row["result"] for row in rows], ["valid", "valid", "invalid"])
        start, end = (int(rows[0][name]) for name in ("payload_start_byte", "payload_end_byte"))
        self.assertEqual(body[start:end], payload)
        self.assertEqual(rows[0]["payload_sha256"], hashlib.sha256(payload).hexdigest())

    def test_shell_syntax_checker_does_not_run_startup_or_example_commands(self):
        audit = FenceSyntaxAudit()
        marker = self.root / "marker"
        command = f"touch '{marker}'\n".encode()
        profile = self.root / "bash-env"
        profile.write_bytes(command)
        with patch.dict(os.environ, {"BASH_ENV": str(profile), "ENV": str(profile)}):
            for language in ("bash", "sh"):
                with self.subTest(language=language):
                    if language not in audit.shells:
                        self.skipTest(f"{language} parser unavailable")
                    self.assertEqual(audit.check(language, command), "valid")
                    self.assertEqual(audit.check(language, b"if true; then\n"), "invalid")
                    self.assertFalse(marker.exists())
            if "bash" in audit.shells:
                self.assertEqual(audit.check("bash", b"cat <<EOF\n"), "parser-diagnostic")

    def test_json_equality_preserves_arrays_types_and_number_precision(self):
        original = b'{"flag":true,"items":[1,0.1234567890123456789012345678901]}'
        equivalent = b'{"items":[1.00,0.12345678901234567890123456789010],"flag":true}'
        result, value = parse_example(original)
        self.assertEqual(result, "valid")
        self.assertEqual(parse_example(equivalent), (result, value))
        for changed in (original.replace(b"true", b"1"), original.replace(b"8901", b"8902"),
                        b'{"flag":true,"items":[0.1234567890123456789012345678901,1]}'):
            with self.subTest(changed=changed):
                self.assertEqual(parse_example(changed)[0], "valid")
                self.assertNotEqual(parse_example(changed)[1], value)

    def test_json_examples_reject_templates_and_invalid_values(self):
        for payload, outcome in (
            (b'{"filter":"${VALUE}"}', "template"),
            (b'{"field":"<field-id>"}', "template"),
            (b'[1,...]', "template"),
            (b'{"nested":{"value":1,"value":2}}', "invalid"),
            (b'{"value":NaN}', "invalid"),
            (b'{"value":Infinity}', "invalid"),
            (b'{"value":1,}', "invalid"),
            (b'"word"', "non-container"),
        ):
            with self.subTest(payload=payload):
                self.assertEqual(parse_example(payload), (outcome, ""))

    def test_transcript_checks_new_search_hits_without_prior_excerpts(self):
        path = ".skills/demo/SKILL.md"
        longer_path = ".skills/demo-extra/SKILL.md"
        frozen = {path: b"---\ndescription: Help text\n---\nBefore\n",
                  longer_path: b"---\ndescription: Other help\n---\nOther body\n"}
        current = {**frozen, path: frozen[path].replace(b"Before", b"New match")}
        (self.root / "snapshot.json").write_text(json.dumps({
            "skill_hashes": {name: hashlib.sha256(body).hexdigest() for name, body in frozen.items()}
        }))
        header = {"description_files": [path, longer_path], "autoloaded": [], "messages": [
            {"content": f"Task\n{path} Help text\n{longer_path} Other help"}]}
        search = {"operation": "search_text", "arguments": {"pattern": "New match"},
                  "returned_paths": [], "opened_paths": [path], "error": None}
        for replicate in ("A1", "A2", "A3"):
            (self.root / f"{replicate}.jsonl").write_text(json.dumps(header) + "\n" + json.dumps(search) + "\n")
        write_context_comparison(self.root, frozen, current, [self.root])
        with (self.root / "changed-package-context.tsv").open() as stream:
            records = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual([(row["description_unchanged"], row["returned_bodies"], row["changed_search_matches"])
                          for row in records], [("True", "0", "1")] * 3)

    def test_eval_library_skips_private_paths_and_keeps_skill_text_read_only(self):
        skill = self.root / ".skills/demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("Example skill.\n")
        (skill / ".env.md").write_text("Private fixture.\n")
        self.assertEqual(prepared_skill_files(skill.parent, ["demo"]), {".skills/demo/SKILL.md": b"Example skill.\n"})
        with self.assertRaisesRegex(ValueError, "Skill references are read-only"):
            safe_path(self.root, "./.skills/demo/SKILL.md", write=True)

    def test_fixture_prompts_are_inventoried_but_hidden_from_the_file_tools(self):
        fixtures = ("tests/fixtures/skill-library/demo/SKILL.md",
                    "tests/fixtures/skill-library/demo/agents/openai.yaml",
                    "tests/fixtures/skill-library/demo/agents/helper.toml")
        for name, content in zip(fixtures, ("A fixture.", "interface:\n  default_prompt: A fixture.",
                                           'developer_instructions = "A fixture."')):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content + "\n")
            for suffix in ("", "/", "/."):
                with self.subTest(path=name + suffix), self.assertRaisesRegex(ValueError, "unavailable"):
                    operate(self.root, "read_text", {"path": name + suffix})
        self.assertEqual(operate(self.root, "list_files", {})[0], "")
        self.assertEqual(operate(self.root, "search_text", {"pattern": "fixture"})[1:], ([], []))
        (self.root / "deployment").mkdir()
        (self.root / "deployment/skills.tsv").write_bytes(b"")
        paths = "\0".join((*fixtures, "deployment/skills.tsv", "")).encode()
        with patch("inventory.SOURCE", self.root), patch("inventory.git", return_value=paths), \
                patch("inventory.reviewed_working_claims", return_value={}), redirect_stdout(io.StringIO()):
            inventory(None, self.root, None, True, None, [])
        with (self.root / "claims.tsv").open() as stream:
            claims = list(csv.DictReader(stream, delimiter="\t"))
        self.assertCountEqual([(x["path"], x["review"]) for x in claims], [(p, "fixture") for p in fixtures])

    def test_exposure_audit_normalizes_paths_and_checks_fixture_and_embedded_prompts(self):
        git(self.root, "init", "-q")
        for name in EMBEDDED_PROMPTS:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("prompt\n")
        git(self.root, "add", ".")
        git(self.root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
        self.assertEqual(trial_documents(self.root), EMBEDDED_PROMPTS)
        self.assertFalse(trial_documents(self.root, restricted=True))
        transcript = self.root / "log.jsonl"
        for name in ("tests/fixtures/demo/SKILL.md/.", "./tests/fixtures/demo/agents/openai.yaml",
                     "./" + sorted(EMBEDDED_PROMPTS)[0]):
            for key in ("opened_paths", "returned_paths"):
                events = [{"autoloaded": [], "description_files": []},
                          {"operation": "search_text", key: [name]}, {"status": "finished"}]
                transcript.write_text("".join(json.dumps(event) + "\n" for event in events))
                with self.subTest(name=name, key=key), self.assertRaisesRegex(ValueError, "hidden|restricted"):
                    transcript_audit(self.root, transcript, restricted=True)

    def test_guide_only_trial_restricts_embedded_prompts_even_in_arm_a(self):
        checkout = self.root / "checkout"
        checkout.mkdir()
        name = sorted(EMBEDDED_PROMPTS)[0]
        path = checkout / name
        path.parent.mkdir(parents=True)
        path.write_text("prompt\n")
        git(checkout, "init", "-q")
        git(checkout, "add", ".")
        git(checkout, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "commit", "-qm", "fixture")
        (self.root / "snapshot.json").write_text(json.dumps({"restricted_arms": "ABC"}))
        (self.root / "manifest.json").write_text(json.dumps({"A1": str(checkout)}))
        events = [{"autoloaded": [], "description_files": []},
                  {"operation": "list_files", "result": "./" + name}, {"status": "finished"}]
        transcript = self.root / "A1.jsonl"
        with patch("grade_ablation.probe", return_value={}):
            transcript.write_text("".join(json.dumps(event) + "\n" for event in events))
            with self.assertRaisesRegex(ValueError, "restricted condition accessed"):
                prepare_grading(self.root)
            events.pop(1)
            transcript.write_text("".join(json.dumps(event) + "\n" for event in events))
            prepare_grading(self.root)
        audit = json.loads((self.root / "leak-audit.json").read_text())["A1"]
        self.assertTrue(audit["restricted"])
        self.assertEqual(audit["never_read"], [])

    def test_replay_archive_matches_git_blob_and_executable_mode(self):
        git(self.root, "init", "-q")
        (self.root / "README.md").write_text("Frozen instructions.\n")
        helper = self.root / "helper"
        helper.write_bytes(b"#!/bin/sh\nexit 0\n")
        helper.chmod(0o755)
        git(self.root, "add", ".")
        git(self.root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
        git(self.root, "config", "tar.umask", "0002")
        entries = read_tree(self.root, "HEAD")
        files = archive_tree(self.root, "HEAD", entries)
        self.assertEqual(files["helper"][0], helper.read_bytes())
        self.assertTrue(files["helper"][1] & 0o100)
        self.assertFalse(files["README.md"][1] & 0o100)
        entries["helper"] = ("100644", entries["helper"][1])
        with self.assertRaisesRegex(ValueError, "archive differs"):
            archive_tree(self.root, "HEAD", entries)

    def test_replay_prompt_bundle_and_file_tool_boundaries(self):
        role = ".skills/demo/agents/reviewer.toml"
        archive_path = "demo/agents/reviewer.toml"
        corpus = self.root / "inputs"
        source = corpus / archive_path
        source.parent.mkdir(parents=True)
        body = b'description = "Review only the supplied artifact."\n'
        source.write_bytes(body)
        root_hash = "1" * 64
        columns = ("mapped_prompt_path", "source_entry_mode", "sha256", "corpus_path", "A1_root_match",
                   "A1_root_sha256", "package_root_sha256")
        with (corpus / "manifest.tsv").open("w") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(columns)
            writer.writerow((role, "100644", hashlib.sha256(body).hexdigest(), archive_path, "matches-A1",
                             root_hash, root_hash))
        prompts, roots, _ = read_prompt_bundle(corpus)
        self.assertEqual(roots, {".skills/demo/SKILL.md": root_hash})
        self.assertEqual(prompts, {role: (body, 0o644)})

        trial = self.root / "trial"
        (trial / role).parent.mkdir(parents=True)
        (trial / role).write_bytes(body)
        check_prompt_access(trial, "A", prompts)
        with self.assertRaisesRegex(ValueError, "Restricted condition can discover"):
            check_prompt_access(trial, "C", prompts)
        (trial / role).unlink()
        check_prompt_access(trial, "C", prompts)
        source.write_bytes(body + b"# planted unreviewed text\n")
        with self.assertRaisesRegex(ValueError, "Prompt bytes differ"):
            read_prompt_bundle(corpus)

    def test_replay_exposure_distinguishes_listings_from_body_access(self):
        prompt = ".skills/demo/agents/reviewer.toml"
        role = self.root / prompt
        role.parent.mkdir(parents=True)
        role.write_text('developer_instructions = "Review."\n')
        git(self.root, "init", "-q")
        git(self.root, "add", ".")
        git(self.root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
        transcript = self.root / "test.jsonl"
        records = [
            {"autoloaded": [], "description_files": []},
            {"operation": "list_files", "result": prompt, "opened_paths": [], "returned_paths": []},
            {"operation": "search_text", "result": "No matches.", "opened_paths": [prompt], "returned_paths": []},
            {"status": "finished"},
        ]
        transcript.write_text("".join(json.dumps(row) + "\n" for row in records))
        audit = transcript_audit(self.root, transcript, additional={prompt})
        self.assertEqual(audit["path_listings"], [prompt])
        self.assertEqual(audit["scanned"], [prompt])
        self.assertEqual(audit["search_matches"], [])
        self.assertEqual(audit["never_read"], [prompt])
        with self.assertRaisesRegex(ValueError, "restricted condition accessed"):
            transcript_audit(self.root, transcript, restricted=True, additional={prompt})

    def test_unreviewed_route_source_is_unavailable_and_retains_score_bounds(self):
        result = probe_routes(self.root, [ENGINE], reviewed=False)
        self.assertEqual(result["points"], {})
        self.assertEqual(result["unknown_probe_points"], 80)
        self.assertEqual(result["runtime_probe"], "unavailable")
        outside_scope = probe_routes(self.root, [ENGINE, "unexpected.sh"], reviewed=False)
        self.assertFalse(outside_scope["scope_verified"])
        self.assertEqual(sum(outside_scope["points"].values()), 0)

        cases = {
            "A": {"median_interval": [4, 89], "probe_median": None, "probe_median_interval": [0, 80]},
            "B": {"median_interval": [87, 87], "probe_median": 70, "probe_median_interval": [70, 70]},
            "C": {"median_interval": [90, 90], "probe_median": 70, "probe_median_interval": [70, 70]},
        }
        self.assertEqual(possible_winners(cases), ["C"])
        cases["A"]["median_interval"] = [4, 100]
        self.assertEqual(possible_winners(cases), ["A", "C"])
        cases["A"]["probe_median_interval"] = [0, 65]
        self.assertEqual(possible_winners(cases), ["C"])

    def test_lark_discovery_is_limited_to_literal_help_and_schema_queries(self):
        claim = ("查阅 lark-cli drive +list-replies 中文。 lark-cli schema drive.file.comment.replys.list; "
                 "lark-cli schema drive.<resource>.<method>; lark-cli schema im.reactions.<method>.")
        expected = {("drive", "+list-replies", "--help"),
                    ("schema", "drive.file.comment.replys.list", "--format", "json")}
        self.assertEqual(discovery_queries(claim), expected)
        self.assertTrue(all(valid_query(argv) for argv in expected))
        self.assertTrue(valid_query(("--version",)))
        self.assertFalse(valid_query(("drive", "+list-replies", "--token")))
        self.assertFalse(valid_query(("schema", "drive.files", "--as", "user")))

    def test_lark_help_requires_child_usage_and_captures_declared_flags_only(self):
        argv = ("drive", "+list-replies", "--help")
        parent_help = b"Drive operations\n\nUsage:\n  lark-cli drive [command]\n\n  +list-replies  List replies\n"
        self.assertEqual(observed_identity(argv, 0, parent_help), "usage-differs")
        own_help = (b"Usage:\n  lark-cli drive +list-replies [flags]\n\nFlags:\n"
                    b"  -q, --jq string          jq filter\n      --type string        object type\n"
                    b"\nTips:\n      --sample is an example\n")
        self.assertEqual(observed_identity(argv, 0, own_help), "matches")
        self.assertEqual(observed_identity(("drive", "+list", "--help"), 0, own_help), "usage-differs")
        self.assertEqual(documented_flags(own_help.decode()), ["--jq", "--type"])

    def test_lark_schema_requires_an_exact_method_or_resource_identity(self):
        argv = ("schema", "drive.files", "--format", "json")
        self.assertEqual(observed_identity(argv, 0, b'[{"name":"drive files list"}]'), "matches")
        self.assertEqual(observed_identity(argv, 0, b'[{"name":"drive folders list"}]'), "schema-identity-differs")
        self.assertEqual(observed_identity(argv, 0, b'[]'), "schema-identity-differs")
        self.assertEqual(observed_identity(argv, 0, b'not-json'), "invalid-output")
        method = ("schema", "drive.files.list", "--format", "json")
        output = b'{"name":"drive files list","inputSchema":{}}'
        self.assertEqual(observed_identity(method, 0, output), "matches")
        self.assertEqual(observed_identity(method, 2, output), "query-error")

    def test_lark_flag_scope_requires_an_exact_heading_and_a_unique_domain(self):
        create = ("`+chart-create`", 3, 3, "| `--chart` | JSON chart |")
        listing = ("+chart-list", 4, 4, "| `--sheet-id` | Sheet |")
        claims = [("Examples", 1, 1, "lark-cli sheets +chart-list"),
                  ("Discuss `+chart-list`", 2, 2, "| `--not-a-command-scope` | Ignore |"), create, listing]
        self.assertEqual(list(scoped_flags(claims)), [
            (("sheets", "+chart-create", "--help"), create, "--chart", "single-document-domain"),
            (("sheets", "+chart-list", "--help"), listing, "--sheet-id", "qualified-command"),
        ])
        claims.append(("Another domain", 5, 5, "lark-cli drive +chart-list"))
        self.assertEqual(list(scoped_flags(claims)), [])

    def test_lark_primary_drive_table_requires_a_matching_literal_example(self):
        row = ("参数", 15, 15, "| `--type` | Resource type |")
        claims = [("命令", 6, 6, "lark-cli drive +add-reply --type wiki"),
                  ("Other commands", 9, 9, "lark-cli drive +list-comments"), row]
        self.assertEqual(list(scoped_flags(claims, "# drive +add-reply\n")), [
            (("drive", "+add-reply", "--help"), row, "--type", "primary-command-table"),
        ])
        self.assertEqual(list(scoped_flags(claims, "# docs +add-reply\n")), [])
        self.assertEqual(list(scoped_flags(claims, "# Drive commands\n")), [])

    def test_lark_parser_probes_only_one_bare_flag_after_literal_help(self):
        argv = ("drive", "+add-reply", "--help")
        self.assertEqual(parser_argv(argv, "--type"), (*argv, "--type"))
        for flag in ("--", "--type=wiki", "--type wiki", "--type --as", ";echo"):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                parser_argv(argv, flag)
        for command in (("drive", "+add-reply", "--as"), ("schema", "drive.files", "--help"),
                        ("drive", "+add-reply", "--help", "--as")):
            with self.subTest(command=command), self.assertRaises(ValueError):
                parser_argv(command, "--type")

    def test_lark_parser_evidence_requires_exact_child_help_or_error(self):
        argv = ("drive", "+add-reply", "--help")
        child = b"Usage:\n  lark-cli drive +add-reply [flags]\n"
        parent = b"Usage:\n  lark-cli drive [command]\n"
        self.assertEqual(parser_outcome(argv, "--preview", 0, child, b""), "accepted-bare")
        self.assertEqual(parser_outcome(argv, "--preview", 0, parent, b""), "unverified")

        def stderr(**fields):
            return json.dumps({"ok": False, "error": {
                "type": "validation", "subtype": "invalid_argument", **fields,
            }}).encode()

        missing_value = stderr(message="flag needs an argument: --type",
                               hint="run `lark-cli drive +add-reply --help` for valid flags")
        self.assertEqual(parser_outcome(argv, "--type", 2, b"", missing_value), "requires-argument")
        self.assertEqual(parser_outcome(argv, "--token", 2, b"", missing_value), "unverified")
        unknown = stderr(message='unknown flag "--type" for "lark-cli drive +add-reply"',
                         params=[{"name": "--type", "reason": "unknown flag"}])
        self.assertEqual(parser_outcome(argv, "--type", 2, b"", unknown), "unknown-option")
        self.assertEqual(parser_outcome(("drive", "+list-comments", "--help"), "--type", 2, b"", unknown),
                         "unverified")
        self.assertEqual(parser_outcome(argv, "--type", 2, b"", b'{"ok": true}'), "unverified")

        mail_unknown = stderr(message="unknown flag: --type",
                              hint="Run `lark-cli mail +thread --help` to view available flags",
                              params=[{"name": "--type", "reason": "unknown flag"}])
        self.assertEqual(parser_outcome(("mail", "+thread", "--help"), "--type", 2, b"", mail_unknown),
                         "unknown-option")
        self.assertEqual(parser_outcome(("mail", "+message", "--help"), "--type", 2, b"", mail_unknown),
                         "unverified")
