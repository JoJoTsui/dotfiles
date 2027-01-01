"""Skill selection, the managed-skill inventory, and the prune step."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
STATIC_LIBRARY = SOURCE / "tests/fixtures/skill-library"

CAVEMAN_GROUP = (
    "cavecrew", "caveman-commit", "caveman-discover", "caveman-evidence-review",
    "caveman-explore", "caveman-help", "caveman-learn", "caveman-manage",
    "caveman-optimize", "caveman-review", "caveman-setup", "caveman-stats",
    "megacave", "ultracave",
)
DEFAULT_WORKFLOWS = (
    "bro", "code-review", "diagnosing-bugs", "domain-modeling", "fast-anything",
    "gh", "grilling", "migration", "poteto-help", "poteto-mode", "safe-refactor",
)
ACADEMIC_SUITE = {
    "academic-paper", "academic-paper-reviewer", "deep-research", "sr-screener",
}
OPTIONAL_WORKFLOWS = (
    "archify-figures", "grill-me", "migrate-to-shoehorn", "scaffold-exercises", "setup-pre-commit",
    "setup-ts-deep-modules", "git-guardrails-claude-code", "chief-of-staff",
    "claude-handoff", "loop-me", "writing-fragments", "writing-shape",
    "writing-beats", "lean-build", "surgical-patch", "verify-and-stop", "reflect",
    "wt-switch-create", "make-bot-ui", "ask-matt", "grill-with-docs", "implement",
    "investigate-first", "wait-what",
)
DESIGN_GROUP = ("baoyu-diagram", "baoyu-slide-deck", "guizang-ppt-skill", "impeccable")
DEFAULT_LARK = ("lark-base", "lark-doc", "lark-drive", "lark-im", "lark-markdown",
                "lark-shared", "lark-sheets", "lark-whiteboard", "lark-wiki")
MANAGED_ROOTS = (".agents/skills", ".claude/skills", ".minimax/skills")


def catalog_selections():
    """The selection every catalog row declares."""
    rows = {}
    for line in (SOURCE / "deployment/skills.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("|")
        rows[fields[0]] = fields[5]
    return rows


def lock_selections():
    """The selection every reviewed lock row records."""
    rows = {}
    for line in (SOURCE / "deployment/skills.lock.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("|")
        rows[fields[0]] = fields[4]
    return rows


class CatalogTaggingTests(unittest.TestCase):
    """The catalog's selection column is the reviewed core and its tags."""

    def test_the_caveman_group_is_tagged_and_the_mode_stays_automatic(self):
        selections = catalog_selections()
        for name in CAVEMAN_GROUP:
            with self.subTest(name=name):
                self.assertEqual(selections[name], "caveman")
        self.assertEqual(selections["caveman"], "auto")
        self.assertEqual(selections["caveman-compress"], "caveman-compress")

    def test_specialist_and_overlapping_workflows_are_optional(self):
        selections = catalog_selections()
        self.assertEqual({name for name, tag in selections.items() if tag == "optional"},
                         set(OPTIONAL_WORKFLOWS))

    def test_the_academic_tag_covers_the_standalone_suite(self):
        self.assertEqual({name for name, tag in catalog_selections().items() if tag == "academic"},
                         ACADEMIC_SUITE)

    def test_archify_figures_is_opt_in_and_tracks_archify(self):
        from deployment.update_skills import layout_rows

        rows = {}
        for line in (SOURCE / "deployment/skills.tsv").read_text().splitlines():
            if line and not line.startswith("#"):
                fields = line.split("|")
                rows[fields[0]] = fields
        row = rows["archify-figures"]
        self.assertEqual(row[1:], ["git", "https://github.com/tt-a1i/archify", "main", ".", "optional", "yes"])
        pins = {}
        for line in (SOURCE / "deployment/skills.lock.tsv").read_text().splitlines():
            if line and not line.startswith("#"):
                fields = line.split("|")
                pins[fields[0]] = fields
        self.assertEqual(pins["archify-figures"][1:3], ["git", "https://github.com/tt-a1i/archify"])
        self.assertRegex(pins["archify-figures"][3], r"^[a-f0-9]{40}$")
        self.assertIn("archify-figures|bin/archify-figure.mjs|smoke",
                      (SOURCE / "deployment/skill-smoke.tsv").read_text())
        overlay = SOURCE / "deployment/skill-overlays/archify-figures"
        self.assertEqual((overlay / "agents/openai.yaml").read_text(),
                         "policy:\n  allow_implicit_invocation: false\n")
        self.assertIn("archify-figures|agents/openai.yaml|agents/openai.yaml|repo",
                      (SOURCE / "deployment/skill-layouts.tsv").read_text())
        references = {target for _, target, _ in layout_rows(SOURCE / "deployment/skills.tsv", "archify-figures")
                      if target.startswith("references/") and target.endswith(".md")}
        self.assertEqual(references, {"references/nature-figures.md", "references/workflow-renderer.md"})

    def test_archify_smoke_checks_millimeters_in_the_exported_svg(self):
        bun = os.environ.get("DOTFILES_TEST_BUN") or shutil.which("bun")
        if not bun:
            self.skipTest("Archify's smoke command requires Bun")
        overlay = SOURCE / "deployment/skill-overlays/archify-figures"
        self.assertTrue((overlay / "bin/archify-figure.mjs").read_text().startswith("#!/usr/bin/env bun\n"))
        self.assertIn("bun <skill>/bin/archify-figure.mjs export", (overlay / "SKILL.md").read_text())
        with tempfile.TemporaryDirectory(prefix="dotfiles-archify-smoke-") as temporary:
            skill = Path(temporary) / "skill"
            shutil.copytree(overlay, skill)
            (skill / "bin/archify.mjs").write_text('''
import { writeFileSync } from 'node:fs';
const [command, , , output] = process.argv.slice(2);
if (command === 'export-svg') {
  writeFileSync(output, '<svg viewBox="0 0 800 400" width="800" height="400"><text font-size="9">A</text></svg>');
} else if (command !== 'validate') {
  throw new Error(`Unexpected renderer command: ${command}`);
}
console.log(JSON.stringify({ok: true}));
''', encoding="utf-8")

            def package_snapshot():
                entries = {}
                for path in skill.rglob("*"):
                    self.assertFalse(path.is_symlink(), path)
                    digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
                    entries[path.relative_to(skill)] = (path.stat().st_mode, digest)
                return entries

            before = package_snapshot()
            result = subprocess.run(
                [bun, str(skill / "bin/archify-figure.mjs"), "smoke", "--json"],
                cwd=skill, env=dict(os.environ, TMPDIR=temporary), capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(package_snapshot(), before, "Smoke output belongs outside the skill package")
            receipt = json.loads(result.stdout)
            self.assertTrue(receipt["smoke"])
            self.assertEqual((receipt["widthMm"], receipt["heightMm"]), (183, 91.5))

    def test_pstack_and_fast_anything_keep_their_reviewed_selections_and_pins(self):
        rows = {}
        for line in (SOURCE / "deployment/skills.tsv").read_text().splitlines():
            if line and not line.startswith("#"):
                fields = line.split("|")
                rows[fields[0]] = fields
        pstack = {name: fields for name, fields in rows.items()
                  if fields[2] == "https://github.com/cursor/plugins"}
        self.assertEqual(len(pstack), 58)
        for name, fields in pstack.items():
            with self.subTest(name=name):
                selection = "optional" if name in OPTIONAL_WORKFLOWS else "auto"
                self.assertEqual(fields[1:],
                                 ["git", "https://github.com/cursor/plugins", "main",
                                  f"pstack/skills/{name}", selection, "yes"])
        self.assertEqual(rows["fast-anything"][1:],
                         ["git", "https://github.com/EL4CTEO/fast-anything", "main",
                          "skills/fast-anything", "auto", "yes"])
        # The catalog owns one skill name per discovery root, so the two names
        # pstack also defines stay with the reviewed rows that already hold them.
        self.assertEqual(rows["tdd"][2], "https://github.com/mattpocock/skills")
        self.assertEqual(rows["teach"][2], "https://github.com/mattpocock/skills")
        pins = {}
        for line in (SOURCE / "deployment/skills.lock.tsv").read_text().splitlines():
            if line and not line.startswith("#"):
                fields = line.split("|")
                pins[fields[0]] = fields
        for name in (*pstack, "fast-anything"):
            with self.subTest(name=name):
                self.assertEqual(pins[name][1:3], rows[name][1:3])
                self.assertRegex(pins[name][3], r"^[a-f0-9]{40}$")

    def test_fast_anything_skill_pairs_with_the_bun_cli(self):
        from deployment.update_versions import parse_bun_lock

        # The skill and its CLI ship together: the skill is automatic, and
        # the provider catalog installs the CLI from a frozen Bun project on
        # every run (selection=always, like CodeGraph), never through npm.
        self.assertEqual(catalog_selections()["fast-anything"], "auto")
        rows = {}
        for line in (SOURCE / "deployment/agents/providers.tsv").read_text().splitlines():
            if line and not line.startswith("#"):
                fields = line.split("|")
                rows[fields[0]] = fields
        row = rows["fast-anything"]
        package = "@el4cteo/fast-anything"
        project = SOURCE / "deployment/agents/fast-anything"
        manifest = json.loads((project / "package.json").read_text(encoding="utf-8"))
        version = manifest["dependencies"][package]
        self.assertEqual(row[1:7], ["bun", package, "-", version, "exact", "fast-anything"])
        self.assertEqual(row[9], "always")
        lock = parse_bun_lock(project / "bun.lock")
        self.assertEqual(lock["packages"][package][0], f"{package}@{version}")

    def test_setup_pstack_reports_the_magpie_mapping(self):
        overlay = SOURCE / "deployment/skill-overlays/setup-pstack/SKILL.md"
        text = overlay.read_text(encoding="utf-8")
        self.assertIn("setup-pstack|SKILL.md|SKILL.md|repo",
                      (SOURCE / "deployment/skill-layouts.tsv").read_text())
        # The upstream document's job is a Cursor model rule this deployment
        # does not serve; the derived one reports the gateway routes instead.
        self.assertIn("dotfiles-magpie routes <client>", text)
        self.assertIn("dotfiles-magpie status", text)
        self.assertIn("supervision|", text)
        self.assertIn("No `~/.cursor/rules/pstack-models.mdc`", text)
        self.assertNotIn("Write `~/.cursor/rules/pstack-models.mdc`", text)
        self.assertIn("never writes a model rule", text)
        sys.path.insert(0, str(SOURCE))
        from deployment.skill_review import measure_skill
        measurement = measure_skill(overlay.parent)
        self.assertLessEqual(measurement.description_length, 240)
        self.assertLessEqual(measurement.root_lines, 200)

    def test_poteto_mode_spawns_general_subagents_on_the_client_routes(self):
        overlay = SOURCE / "deployment/skill-overlays/poteto-mode/SKILL.md"
        text = overlay.read_text(encoding="utf-8")
        layouts = (SOURCE / "deployment/skill-layouts.tsv").read_text()
        for row in ("poteto-mode|SKILL.md|SKILL.md|repo",
                    "poteto-mode|worker.md|worker.md|upstream",
                    "poteto-mode|playbooks|playbooks|upstream",
                    "poteto-mode|references|references|upstream",
                    "poteto-mode|scripts|scripts|upstream"):
            self.assertIn(row, layouts)
        self.assertIn("pstack model roles section of the shared instructions", text)
        self.assertNotIn("group/advisor", text)
        self.assertNotIn("group/conductor", text)
        # A Cursor-only agent type or slug never reaches the deployed root.
        self.assertNotIn("poteto-agent", text)
        for slug in ("claude-opus-5-5", "claude-fable-5-2", "gemini-4-neon",
                     "pstack-models.mdc"):
            self.assertNotIn(slug, text)
        self.assertIn("use **unslop**", text)
        self.assertIn("Only the parent delegates", text)
        self.assertIn("never grants permission", text)
        self.assertNotIn("Use any MCP tool", text)
        self.assertIn("only when the active client", text)
        self.assertNotIn("Before commit → `/deslop` from the `cursor-team-kit`", text)

    def test_typescript_best_practices_omits_paths_from_the_frontmatter(self):
        # Upstream scopes the skill with a paths: frontmatter line. Claude
        # Code does not register a paths-scoped user skill at all (neither
        # the Skill tool nor the slash command sees it), so the derived root
        # drops only that line and keeps every rule and the references.
        overlay = SOURCE / "deployment/skill-overlays/typescript-best-practices/SKILL.md"
        text = overlay.read_text(encoding="utf-8")
        layouts = (SOURCE / "deployment/skill-layouts.tsv").read_text()
        self.assertIn("typescript-best-practices|SKILL.md|SKILL.md|repo", layouts)
        self.assertIn("typescript-best-practices|references|references|upstream", layouts)
        sys.path.insert(0, str(SOURCE))
        from deployment.skill_review import frontmatter
        metadata = "\n".join(frontmatter(text))
        self.assertNotRegex(metadata, r'''(?m)^(?:paths|"paths"|'paths')[ \t]*:''')
        self.assertIn("disable-model-invocation: true", metadata)
        self.assertIn("unknown` over `any`", text)

    def test_design_skills_and_lark_documents_and_messaging_are_automatic(self):
        selections = catalog_selections()
        for name in DESIGN_GROUP:
            with self.subTest(name=name):
                self.assertEqual(selections[name], "auto")
        for name in DEFAULT_LARK:
            with self.subTest(name=name):
                self.assertEqual(selections[name], "auto")
        lark = [name for name, selection in selections.items() if selection == "lark"]
        self.assertTrue(lark)
        for name in lark:
            self.assertTrue(name.startswith("lark-"), name)
            self.assertNotIn(name, DEFAULT_LARK)

    def test_openapi_explorer_is_optional_and_daily_skills_stay_automatic(self):
        selections = catalog_selections()
        self.assertEqual(selections["lark-openapi-explorer"], "lark")
        for name in (*DEFAULT_WORKFLOWS, "to-spec", "to-tickets", "implement-spec",
                     "improve-codebase-architecture", "humanizer", "humanizer-zh",
                     "lark-doc", "caveman"):
            with self.subTest(name=name):
                self.assertEqual(selections[name], "auto")

    def test_every_catalog_row_has_an_enabled_switch(self):
        for line in (SOURCE / "deployment/skills.tsv").read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            with self.subTest(skill=fields[0]):
                self.assertEqual(len(fields), 7)
                self.assertIn(fields[6], ("yes", "no"))

    def test_find_skills_is_disabled_and_not_in_the_catalog(self):
        self.assertNotIn("find-skills", catalog_selections())
        disabled = {
            line.split("|")[0]
            for line in (SOURCE / "deployment/disabled-skills.tsv").read_text().splitlines()
            if line and not line.startswith("#")
        }
        self.assertIn("find-skills", disabled)

    def test_meeting_minutes_and_vc_skills_are_disabled(self):
        # lark-minutes, lark-vc, and lark-vc-agent are not intended for use
        # here; upstream removed their archives, and lark-meeting is the
        # unified entry for meeting records and minutes.
        selections = catalog_selections()
        disabled = {
            line.split("|")[0]
            for line in (SOURCE / "deployment/disabled-skills.tsv").read_text().splitlines()
            if line and not line.startswith("#")
        }
        for name in ("lark-minutes", "lark-vc", "lark-vc-agent"):
            with self.subTest(name=name):
                self.assertNotIn(name, selections)
                self.assertIn(name, disabled)
        self.assertEqual(selections["lark-meeting"], "lark")

    def test_the_lock_records_the_same_selection_as_the_catalog(self):
        selections = catalog_selections()
        self.assertEqual(lock_selections(), selections)
        with tempfile.TemporaryDirectory(prefix="dotfiles-skill-pin-check-") as temporary:
            fixture = Path(temporary)
            result = subprocess.run(
                [sys.executable, str(SOURCE / "deployment/update_skills.py"), "check", "--no-drift",
                 "--library", str(fixture / "library"), "--generated-skills", str(fixture / "generated.tsv")],
                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"skill pins: checked {len(selections)} entries", result.stdout)


class SkillSelectionTests(unittest.TestCase):
    """The deployment applies the selection, records the inventory, and prunes."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-skill-selection-", dir="/tmp")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not self.chezmoi:
            self.skipTest("actual payload apply requires chezmoi")
        self.library = self.root / "skill-library"
        shutil.copytree(STATIC_LIBRARY, self.library)
        # Tagged representatives plus every optional workflow make selection
        # and pruning observable without fetching upstream resources.
        for name in ("caveman-review", "impeccable", "lark-im", "lark-openapi-explorer",
                     "worktrunk", "academic-pipeline", *DEFAULT_WORKFLOWS, *OPTIONAL_WORKFLOWS,
                     *sorted(ACADEMIC_SUITE)):
            skill = self.library / name
            skill.mkdir()
            (skill / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: fixture skill\n---\nbody\n")
        # A skill the catalog does not own is device content, not a profile
        # member.
        unknown = self.library / "uncatalogued-skill"
        unknown.mkdir()
        (unknown / "SKILL.md").write_text(
            "---\nname: uncatalogued-skill\ndescription: fixture skill\n---\nbody\n")

    def deploy(self, skills=None, *, profile="linux-workstation"):
        environment = {"HOME": str(self.root / "original"), "PATH": "/usr/bin:/bin",
                       "DOTFILES_CHEZMOI_BIN": self.chezmoi,
                       "DOTFILES_SKILLS_DIR": str(self.library)}
        if skills is not None:
            environment["DOTFILES_SKILLS"] = skills
        return subprocess.run(
            ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
             "--home", str(self.home), "--profile", profile,
             "--apply-only"],
            cwd=SOURCE, env=environment, capture_output=True, text=True, timeout=300)

    def inventory(self):
        """The managed skill inventory the deployment recorded."""
        state = self.home / ".local/state/dotfiles/managed-skills.tsv"
        if not state.is_file():
            return None
        rows = set()
        for line in state.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            rows.add(tuple(line.split("|")))
        return rows

    def managed_names(self, root=".agents/skills"):
        directory = self.home / root
        if not directory.is_dir():
            return set()
        return {path.name for path in directory.iterdir()}

    def test_the_default_set_excludes_every_tagged_group(self):
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("caveman-review", self.managed_names())
        for root in MANAGED_ROOTS:
            self.assertEqual(ACADEMIC_SUITE & self.managed_names(root), set(), root)
            self.assertIn("gh", self.managed_names(root))
            self.assertIn("lark-im", self.managed_names(root))
            self.assertIn(("lark-im", root), self.inventory())
        instructions = (self.home / ".agents/AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("jojotsui", instructions)
        self.assertIn("lark-im", instructions)
        guide = (self.home / ".agents/COLLABORATION.md").read_text(encoding="utf-8")
        self.assertIn("deployment/orca/outbound.mjs", guide)
        for name in ("tdd", "show-me", "humanizer", "humanizer-zh", "implement-spec",
                     "impeccable"):
            self.assertIn(name, self.managed_names())

    def test_the_claude_worktree_switch_skill_requires_shared_opt_in(self):
        for profile in ("linux-workstation", "t9k"):
            with self.subTest(profile=profile):
                self.home = self.root / profile
                for selection in (None, "wt-switch-create", None):
                    result = self.deploy(skills=selection, profile=profile)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    for root in MANAGED_ROOTS:
                        names = self.managed_names(root)
                        self.assertIn("worktrunk", names, root)
                        self.assertEqual("wt-switch-create" in names, selection is not None, root)
                        self.assertEqual(("wt-switch-create", root) in self.inventory(),
                                         selection is not None, root)

    def test_academic_tag_installs_the_suite_and_named_selection_prunes_the_rest(self):
        bundled = self.deploy(skills="academic")
        self.assertEqual(bundled.returncode, 0, bundled.stderr)
        for root in MANAGED_ROOTS:
            self.assertEqual(ACADEMIC_SUITE & self.managed_names(root), ACADEMIC_SUITE)
        named = self.deploy(skills="academic-paper")
        self.assertEqual(named.returncode, 0, named.stderr)
        for root in MANAGED_ROOTS:
            self.assertEqual(ACADEMIC_SUITE & self.managed_names(root), {"academic-paper"})
            self.assertIn("tdd", self.managed_names(root))

    def test_retired_academic_pipeline_preserves_the_device_copy(self):
        managed = self.home / ".agents/skills/academic-pipeline/SKILL.md"
        device = self.home / ".claude/skills/academic-pipeline/SKILL.md"
        managed.parent.mkdir(parents=True)
        managed.write_bytes((self.library / "academic-pipeline/SKILL.md").read_bytes())
        device.parent.mkdir(parents=True)
        device_bytes = b"---\nname: academic-pipeline\ndescription: device skill\n---\ncustom\n"
        device.write_bytes(device_bytes)
        inventory = self.home / ".local/state/dotfiles/managed-skills.tsv"
        inventory.parent.mkdir(parents=True)
        inventory.write_text("# name|root\nacademic-pipeline|.agents/skills\n")

        result = self.deploy(skills="academic,academic-pipeline")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(managed.parent.exists())
        self.assertEqual(device.read_bytes(), device_bytes)
        self.assertNotIn("academic-pipeline", self.managed_names(".minimax/skills"))
        self.assertTrue(all(name != "academic-pipeline" for name, _ in self.inventory()))

    def test_openapi_explorer_is_opt_in_and_pruned_after_deselection(self):
        default = self.deploy()
        self.assertEqual(default.returncode, 0, default.stderr)
        for root in MANAGED_ROOTS:
            self.assertNotIn("lark-openapi-explorer", self.managed_names(root))
        selected = self.deploy(skills="lark-openapi-explorer")
        self.assertEqual(selected.returncode, 0, selected.stderr)
        for root in MANAGED_ROOTS:
            self.assertIn("lark-openapi-explorer", self.managed_names(root))
        deselected = self.deploy()
        self.assertEqual(deselected.returncode, 0, deselected.stderr)
        for root in MANAGED_ROOTS:
            self.assertNotIn("lark-openapi-explorer", self.managed_names(root))
            self.assertNotIn(("lark-openapi-explorer", root), self.inventory())
        self.assertIn("pruned managed skill lark-openapi-explorer", deselected.stderr)

    def test_optional_workflows_install_together_and_prune_from_every_root(self):
        default = self.deploy()
        self.assertEqual(default.returncode, 0, default.stderr)
        for root in MANAGED_ROOTS:
            self.assertTrue(set(OPTIONAL_WORKFLOWS).isdisjoint(self.managed_names(root)))
        selected = self.deploy(skills="optional")
        self.assertEqual(selected.returncode, 0, selected.stderr)
        for root in MANAGED_ROOTS:
            self.assertTrue(set(OPTIONAL_WORKFLOWS) <= self.managed_names(root))
        for name in ("reflect", "make-bot-ui", "investigate-first"):
            named = self.deploy(skills=name)
            self.assertEqual(named.returncode, 0, named.stderr)
            for root in MANAGED_ROOTS:
                self.assertEqual(set(OPTIONAL_WORKFLOWS) & self.managed_names(root), {name})
                self.assertIn((name, root), self.inventory())
        deselected = self.deploy()
        self.assertEqual(deselected.returncode, 0, deselected.stderr)
        inventory = self.inventory()
        for root in MANAGED_ROOTS:
            self.assertTrue(set(OPTIONAL_WORKFLOWS).isdisjoint(self.managed_names(root)))
            for name in OPTIONAL_WORKFLOWS:
                self.assertNotIn((name, root), inventory)
            for name in (*DEFAULT_WORKFLOWS, "tdd", "implement-spec"):
                self.assertIn((name, root), inventory)
                self.assertEqual((self.home / root / name / "SKILL.md").read_bytes(),
                                 (self.library / name / "SKILL.md").read_bytes())

    def test_a_tag_deploys_only_its_own_group(self):
        result = self.deploy(skills="caveman")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("caveman-review", self.managed_names())
        # The design skills are automatic, so the tag does not gate them.
        self.assertIn("impeccable", self.managed_names())

    def test_caveman_compress_requires_its_own_selection(self):
        for name in ("caveman", "caveman-compress"):
            skill = self.library / name
            skill.mkdir()
            (skill / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Fixture.\n---\nFixture.\n")
        for selection in (None, "caveman", "caveman-compress", None):
            with self.subTest(selection=selection):
                result = self.deploy(skills=selection)
                self.assertEqual(result.returncode, 0, result.stderr)
                for root in MANAGED_ROOTS:
                    self.assertIn("caveman", self.managed_names(root))
                    expected = selection == "caveman-compress"
                    self.assertEqual("caveman-compress" in self.managed_names(root), expected, root)
                    self.assertEqual(("caveman-compress", root) in self.inventory(), expected, root)

    def test_a_skill_name_deploys_a_tagged_skill(self):
        result = self.deploy(skills="caveman-review")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("caveman-review", self.managed_names())
        self.assertIn("impeccable", self.managed_names())

    def test_a_skill_the_catalog_does_not_own_never_enters_a_managed_root(self):
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        for root in MANAGED_ROOTS:
            self.assertNotIn("uncatalogued-skill", self.managed_names(root))

    def test_the_inventory_records_the_managed_roots_the_deployment_wrote(self):
        result = self.deploy(skills="caveman")
        self.assertEqual(result.returncode, 0, result.stderr)
        inventory = self.inventory()
        self.assertIsNotNone(inventory)
        self.assertIn(("caveman-review", ".agents/skills"), inventory)
        self.assertIn(("caveman-review", ".claude/skills"), inventory)
        self.assertIn(("caveman-review", ".minimax/skills"), inventory)
        self.assertIn(("tdd", ".agents/skills"), inventory)
        # A root the deployment does not own is never recorded.
        for _, root in inventory:
            self.assertIn(root, MANAGED_ROOTS)

    def test_a_deselected_managed_skill_is_pruned_from_every_root(self):
        first = self.deploy(skills="caveman")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("caveman-review", self.managed_names())
        second = self.deploy()
        self.assertEqual(second.returncode, 0, second.stderr)
        for root in MANAGED_ROOTS:
            self.assertNotIn("caveman-review", self.managed_names(root))
        self.assertNotIn(("caveman-review", ".agents/skills"), self.inventory())
        self.assertIn("pruned managed skill caveman-review", second.stderr)

    def test_a_device_skill_is_preserved_and_reported(self):
        skill = self.home / ".agents/skills/device-skill"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: device-skill\ndescription: d\n---\nbody\n")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((skill / "SKILL.md").is_file())
        self.assertIn("device-skill", result.stderr)
        self.assertNotIn(("device-skill", ".agents/skills"), self.inventory())

    def test_a_generated_skill_is_preserved(self):
        first = self.deploy(skills="caveman")
        self.assertEqual(first.returncode, 0, first.stderr)
        state = self.home / ".local/state/dotfiles/generated-skills.tsv"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text("# name|root|generator\ncaveman-review|.agents/skills|herdr --skill\n")
        second = self.deploy()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("caveman-review", self.managed_names())
        self.assertIn("preserved generated skill caveman-review", second.stderr)

    def test_a_symlinked_managed_skill_is_preserved_and_not_followed(self):
        first = self.deploy(skills="caveman")
        self.assertEqual(first.returncode, 0, first.stderr)
        outside = self.root / "outside"
        outside.mkdir()
        sentinel = outside / "untouched"
        sentinel.write_text("device bytes\n")
        managed = self.home / ".agents/skills/caveman-review"
        shutil.rmtree(managed)
        managed.symlink_to(outside, target_is_directory=True)
        second = self.deploy()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertTrue(managed.is_symlink())
        self.assertEqual(sentinel.read_text(), "device bytes\n")
        self.assertEqual(sorted(path.name for path in outside.iterdir()), ["untouched"])
        self.assertIn("refused to follow a symlink", second.stderr)

    def test_reapplying_with_an_unchanged_selection_changes_nothing(self):
        first = self.deploy(skills="caveman")
        self.assertEqual(first.returncode, 0, first.stderr)
        before = {path.relative_to(self.home): path.read_bytes()
                  for path in self.home.rglob("*") if path.is_file() and not path.is_symlink()}
        second = self.deploy(skills="caveman")
        self.assertEqual(second.returncode, 0, second.stderr)
        after = {path.relative_to(self.home): path.read_bytes()
                 for path in self.home.rglob("*") if path.is_file() and not path.is_symlink()}
        # The chezmoi state database records the apply itself.
        before.pop(Path(".config/chezmoi/chezmoistate.boltdb"), None)
        after.pop(Path(".config/chezmoi/chezmoistate.boltdb"), None)
        self.assertEqual(before, after)
        self.assertNotIn("pruned managed skill", second.stderr)


if __name__ == "__main__":
    sys.path.insert(0, str(SOURCE))
    unittest.main()
