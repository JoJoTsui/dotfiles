"""Skill catalog validation and fetch behavior without network access."""
import os
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import unittest

SOURCE = Path(__file__).resolve().parents[1]


class SkillFetchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-skills-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.catalog = self.source / "deployment/skills.tsv"
        self.catalog.parent.mkdir(parents=True)
        self.cache = self.root / "cache"
        self.tmp = self.root / "tmp"
        self.tmp.mkdir()

    def run_script(self, body, env=None, home=None):
        home = home or self.root
        script = self.root / "run.sh"
        script.write_text(
            "set -e\n"
            f"DEPLOY_SOURCE='{self.source}'\n"
            f"DEPLOY_HOME='{home}'\n"
            f"export XDG_CACHE_HOME='{home}/xdg-cache' XDG_STATE_HOME='{home}/xdg-state' TMPDIR='{self.tmp}'\n"
            "fail() { echo \"$*\" >&2; exit 1; }\n"
            f"source '{SOURCE}/deployment/skills.sh'\n"
            f"source '{SOURCE}/deployment/payload.sh'\n"
            + body,
            encoding="utf-8")
        environment = dict(os.environ, **(env or {}))
        return subprocess.run(["/bin/bash", str(script)], env=environment,
                              capture_output=True, text=True, timeout=120)

    def write_catalog(self, *rows, reviewed=True):
        # The catalog carries a selection column; these rows are automatic
        # unless a test names its own selection.
        rows = [row if len(row.split('|')) >= 6 else row + '|auto' for row in rows]
        self.catalog.write_text("# name|kind|source|ref|path|selection|enabled\n" + "\n".join(rows) + "\n")
        if reviewed:
            # Fetch fixtures pin the actual local bytes. Catalog-validation and
            # hermetic-library cases do not need an upstream lock.
            pins = []
            for row in rows:
                fields = row.split('|')
                name, kind, source, ref, selection = fields[0], fields[1], fields[2], fields[3], fields[5]
                if kind == "git":
                    pin = subprocess.check_output(
                        ["git", "-C", source, "rev-parse", ref], text=True).strip()
                else:
                    self.assertTrue(source.startswith("file://"))
                    pin = hashlib.sha256(Path(source[7:]).read_bytes()).hexdigest()
                pins.append(f"{name}|{kind}|{source}|{pin}|{selection}")
            (self.catalog.parent / "skills.lock.tsv").write_text(
                "# name|kind|source|resolved|selection\n" + "\n".join(pins) + "\n")

    def make_git_repo(self, name, path="skills/demo"):
        repo = self.root / name
        skill = repo / path
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: demo\ndescription: demo\n---\nbody\n")
        (skill / "note.md").write_text("note\n")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        # Model upstreams that serve a locked ancestor after the branch advances.
        subprocess.run(["git", "-C", str(repo), "config", "uploadpack.allowReachableSHA1InWant", "true"], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "init"], check=True)
        return repo

    def make_tarball(self, name, path="."):
        root = self.root / f"{name}-src"
        skill = root / path if path != "." else root
        skill.mkdir(parents=True, exist_ok=True)
        (skill / "SKILL.md").write_text("---\nname: arc\ndescription: archive\n---\nbody\n")
        archive = self.root / f"{name}.tar.gz"
        with tarfile.open(archive, "w:gz") as handle:
            for item in sorted(skill.rglob("*")):
                handle.add(item, arcname=str(item.relative_to(skill)))
        return archive

    def test_git_and_tarball_rows_are_fetched_into_the_library(self):
        repo = self.make_git_repo("demo-repo")
        archive = self.make_tarball("arc")
        self.write_catalog(f"demo|git|{repo}|main|skills/demo",
                           f"arc|tarball|file://{archive}||")
        result = self.run_script(
            'prepare_skill_library\n'
            'test -f "$PAYLOAD_SKILLS_DIR/demo/SKILL.md"\n'
            'test -f "$PAYLOAD_SKILLS_DIR/arc/SKILL.md"\n'
            'cat "$XDG_STATE_HOME/dotfiles/skills.lock.tsv"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("demo|git|", result.stdout)
        self.assertIn("arc|tarball|", result.stdout)
        self.assertIn("|main|", self.catalog.read_text())

    def test_sibling_skills_share_an_archive_without_including_unselected_entries(self):
        repo = self.make_git_repo("siblings")
        for name in ("second", "optional"):
            skill = repo / "skills" / name
            skill.mkdir()
            (skill / "SKILL.md").write_text(name)
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c",
                        "user.email=t@example.invalid", "commit", "-qm", "siblings"], check=True)
        self.write_catalog(f"second|git|{repo}|main|skills/second",
                           f"optional|git|{repo}|main|skills/optional|optional",
                           f"demo|git|{repo}|main|skills/demo")
        result = self.run_script(
            'git() { case " $* " in *" archive "*) echo archive >> "$TMPDIR/count" ;; esac; command git "$@"; }\n'
            'prepare_skill_library\n'
            'test ! -e "$PAYLOAD_SKILLS_DIR/optional"\n'
            'test -f "$PAYLOAD_SKILLS_DIR/demo/note.md"\n'
            'test "$(cat "$PAYLOAD_SKILLS_DIR/second/SKILL.md")" = second\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.tmp / "count").read_text().splitlines().count("archive"), 1)
        state = (self.root / "xdg-state/dotfiles/skills.lock.tsv").read_text()
        self.assertEqual([line.split("|")[0] for line in state.splitlines()[1:]], ["second", "demo"])

    def test_portable_layout_keeps_upstream_bytes_and_relative_references(self):
        repo = self.make_git_repo("portable-repo", "graphify")
        skill = repo / "graphify"
        (skill / "SKILL.md").rename(skill / "skill-agents.md")
        refs = skill / "skills/agents/references"
        refs.mkdir(parents=True)
        (refs / "query.md").write_text("official reference bytes\n")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "portable layout"], check=True)
        self.write_catalog(f"graphify|git|{repo}|main|graphify")
        (self.catalog.parent / "skill-layouts.tsv").write_text(
            "graphify|skill-agents.md|SKILL.md\ngraphify|skills/agents/references|references\n")
        result = self.run_script('prepare_skill_library\n'
                                 f'cmp "{skill}/skill-agents.md" "$PAYLOAD_SKILLS_DIR/graphify/SKILL.md"\n'
                                 f'cmp "{refs}/query.md" "$PAYLOAD_SKILLS_DIR/graphify/references/query.md"\n'
                                 'test ! -e "$PAYLOAD_SKILLS_DIR/graphify/note.md"\n')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_repo_overlay_and_smoke_check_complete_a_derived_skill(self):
        repo = self.make_git_repo("figures-repo", "archify")
        package = repo / "archify"
        (package / "bin").mkdir()
        (package / "bin/core.mjs").write_text("export const core = true;\n")
        (package / "LICENSE").write_text("upstream license\n")
        (package / "note.md").write_text("do not deploy\n")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "runtime"], check=True)
        overlay = self.source / "deployment/skill-overlays/figures"
        (overlay / "bin").mkdir(parents=True)
        (overlay / "SKILL.md").write_text("---\nname: figures\ndescription: fixture\n---\nbody\n")
        (overlay / "bin/smoke.mjs").write_text(
            "import fs from 'node:fs';\n"
            "if (process.argv[2] !== 'smoke' || !fs.existsSync(new URL('./core.mjs', import.meta.url))) process.exit(1);\n"
            "console.log('ok');\n")
        (self.catalog.parent / "skill-layouts.tsv").write_text(
            "figures|SKILL.md|SKILL.md|repo\n"
            "figures|bin/smoke.mjs|bin/smoke.mjs|repo\n"
            "figures|bin/core.mjs|bin/core.mjs|upstream\n"
            "figures|LICENSE|LICENSE|upstream\n")
        (self.catalog.parent / "skill-smoke.tsv").write_text("figures|bin/smoke.mjs|smoke\n")
        self.write_catalog("figures|git|" + str(repo) + "|main|archify|optional",
                           "plain|git|" + str(repo) + "|main|archify|auto")
        result = self.run_script('prepare_skill_library && printf "%s" "$PAYLOAD_SKILLS_DIR"',
                                 env={"DOTFILES_SKILLS": "figures"})
        self.assertEqual(result.returncode, 0, result.stderr)
        copied = Path(result.stdout) / "figures"
        self.assertTrue((Path(result.stdout) / "plain/SKILL.md").is_file())
        self.assertEqual((copied / "SKILL.md").read_bytes(), (overlay / "SKILL.md").read_bytes())
        self.assertEqual((copied / "bin/core.mjs").read_bytes(), (package / "bin/core.mjs").read_bytes())
        self.assertEqual((copied / "LICENSE").read_bytes(), (package / "LICENSE").read_bytes())
        self.assertFalse((copied / "note.md").exists())

    def deploy_skill_payload(self):
        deployment = self.catalog.parent
        payload = deployment / "agent-payload"
        payload.mkdir(exist_ok=True)
        (payload / "targets.tsv").write_text("tree|skills|.agents/skills\n", encoding="utf-8")
        shutil.copy2(SOURCE / "deployment/skill_compare.py", deployment / "skill_compare.py")
        shutil.copy2(SOURCE / "deployment/codex-manual.yaml", deployment / "codex-manual.yaml")
        env = {"HOME": str(self.root), "GIT_ALLOW_PROTOCOL": "file", "DOTFILES_SKILLS": "",
               "DOTFILES_SKILLS_DIR": "", "DOTFILES_SKILLS_CACHE": str(self.cache),
               "DOTFILES_SKILLS_REFRESH": "0", "DOTFILES_SKILLS_LOCK": str(self.catalog.with_name("skills.lock.tsv"))}
        result = self.run_script("prepare_skill_library\ndeploy_agent_payload\nprune_managed_skills\n", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_poteto_help_replaces_the_old_copy_and_keeps_its_local_guides(self):
        from deployment.skill_links import skill_links

        names = ("poteto-help", "poteto-mode", "setup-pstack")
        repo = self.make_git_repo("pstack-fixture", "pstack/skills/poteto-help")
        upstream = repo / "pstack/skills"
        for name in names:
            skill = upstream / name
            (skill / "references").mkdir(parents=True)
            (skill / "SKILL.md").write_text(f"# Upstream {name}\n")
            (skill / "references/recipes.md").write_text("# Upstream recipes\n")
        mode = upstream / "poteto-mode"
        (mode / "worker.md").write_text("# Worker\n")
        for directory in ("playbooks", "scripts"):
            (mode / directory).mkdir()
            (mode / directory / "fixture.md").write_text("# Fixture\n")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "pstack fixture"], check=True)
        self.write_catalog(*(f"{name}|git|{repo}|main|pstack/skills/{name}" for name in names))
        overlays = SOURCE / "deployment/skill-overlays"
        for name in names:
            if (overlays / name).is_dir():
                shutil.copytree(overlays / name, self.catalog.parent / "skill-overlays" / name)
        layout = self.catalog.parent / "skill-layouts.tsv"
        rows = (SOURCE / "deployment/skill-layouts.tsv").read_text().splitlines()
        staged = [row for row in rows if row.split("|", 1)[0] in names]
        installed = self.root / ".agents/skills"
        help_root = installed / "poteto-help"

        layout.write_text("\n".join(row for row in staged if not row.startswith("poteto-help|")) + "\n")
        self.deploy_skill_payload()
        self.assertTrue((help_root / "references/recipes.md").is_file())

        layout.write_text("\n".join(staged) + "\n")
        self.deploy_skill_payload()
        self.assertEqual({entry.name for entry in help_root.iterdir()}, {"SKILL.md", "agents"})
        self.assertEqual((help_root / "agents/openai.yaml").read_bytes(),
                         b"policy:\n  allow_implicit_invocation: false\n")
        body = (help_root / "SKILL.md").read_bytes()
        self.assertEqual(body, (overlays / "poteto-help/SKILL.md").read_bytes())
        links = list(skill_links(".skills/poteto-help/SKILL.md", body.decode()))
        targets = {target.removeprefix(".skills/") for _, target, _, _ in links if target}
        self.assertEqual(targets, {"poteto-mode/SKILL.md", "setup-pstack/SKILL.md"})
        for target in targets:
            self.assertEqual((installed / target).read_bytes(), (overlays / target).read_bytes())

    def test_gh_deploys_the_account_rules_and_linked_cli_guides(self):
        from deployment.skill_links import skill_links

        repo = self.make_git_repo("cli", "skills/gh")
        guides = {"output-and-api", "search", "issue-relationships", "reading-files", "events"}
        references = repo / "skills/gh/references"
        references.mkdir()
        for name in guides:
            (references / f"{name}.md").write_text(f"# {name}\n")
        (repo / "LICENSE").write_text("CLI license\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "CLI resources"], check=True)
        source = SOURCE / "deployment"
        row = next(line for line in (source / "skills.tsv").read_text().splitlines() if line.startswith("gh|"))
        self.write_catalog(f"gh|git|{repo}|main|" + row.split("|", 4)[4])
        shutil.copytree(source / "skill-overlays/gh", self.catalog.parent / "skill-overlays/gh")
        rows = (source / "skill-layouts.tsv").read_text().splitlines()
        (self.catalog.parent / "skill-layouts.tsv").write_text(
            "\n".join(line for line in rows if line.startswith("gh|")) + "\n")
        self.deploy_skill_payload()

        installed = self.root / ".agents/skills/gh"
        body = (installed / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("jojotsui", body)
        self.assertIn("gh api --hostname github.com user", body)
        self.assertIn("force-push", body)
        self.assertEqual((installed / "LICENSE").read_bytes(), (repo / "LICENSE").read_bytes())
        targets = {target for _, target, _, _ in skill_links(".skills/gh/SKILL.md", body) if target}
        self.assertEqual(targets, {f".skills/gh/references/{name}.md" for name in guides})
        for target in targets:
            guide = Path(target).name
            self.assertEqual((installed / "references" / guide).read_bytes(), (references / guide).read_bytes())

    def test_worktrunk_reapply_retires_generated_help_and_keeps_authored_guides(self):
        repo = self.make_git_repo("worktrunk-fixture", "skills/worktrunk")
        skill = repo / "skills/worktrunk"
        references = skill / "reference"
        references.mkdir()
        generated = {"config", "hook", "list", "merge", "remove", "step", "switch"}
        authored = {"claude-code", "code-signing", "extending", "faq", "llm-commits", "shell-integration",
                    "tips-patterns", "troubleshooting", "worktrunk"}
        for name in generated | authored:
            (references / f"{name}.md").write_text(f"# Upstream {name}\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "worktrunk references"], check=True)
        self.write_catalog(f"worktrunk|git|{repo}|main|skills/worktrunk")
        deployment = self.catalog.parent
        installed = self.root / ".agents/skills/worktrunk"
        self.deploy_skill_payload()
        self.assertEqual({path.stem for path in (installed / "reference").iterdir()}, generated | authored)

        source = SOURCE / "deployment"
        overlay = source / "skill-overlays/worktrunk"
        if overlay.is_dir():
            shutil.copytree(overlay, deployment / "skill-overlays/worktrunk")
        rows = (source / "skill-layouts.tsv").read_text(encoding="utf-8").splitlines()
        (deployment / "skill-layouts.tsv").write_text(
            "\n".join(row for row in rows if row.startswith("worktrunk|")) + "\n", encoding="utf-8")
        self.deploy_skill_payload()
        self.assertEqual({path.stem for path in (installed / "reference").iterdir()}, authored)
        self.assertEqual((installed / "SKILL.md").read_bytes(), (overlay / "SKILL.md").read_bytes())
        for name in authored:
            relative = f"reference/{name}.md"
            self.assertEqual((installed / relative).read_bytes(), (skill / relative).read_bytes())

    def test_impeccable_inline_fallbacks_reuse_installed_role_prompts(self):
        from deployment.skill_links import skill_links

        repo = self.make_git_repo("impeccable-fixture", "skills/impeccable")
        upstream = repo / "skills/impeccable"
        deployed = self.root / ".agents/skills/impeccable"
        roles = ("asset-producer", "documenter", "finish-reviewer", "manual-edit-applier", "motion-reviewer")
        (upstream / "agents").mkdir()
        (upstream / "reference/degraded").mkdir(parents=True)
        (upstream / "scripts").mkdir()
        launcher = upstream / "scripts/impeccable"
        launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        launcher.chmod(0o755)
        source = SOURCE / "deployment"
        rows = (source / "skill-layouts.tsv").read_text(encoding="utf-8").splitlines()
        layouts = [row for row in rows if row.startswith("impeccable|")]
        for row in layouts:
            _, relative, _, origin = row.split("|")
            if origin == "upstream" and relative.startswith("reference/"):
                (upstream / relative).write_text(f"# Guide for {relative}\n", encoding="utf-8")
        for role in roles:
            name = "impeccable_" + role.replace("-", "_")
            target = upstream / f"agents/{name}.toml"
            body = f"# {role}\n\nReturn the assigned {role} artifact.\n"
            if role == "asset-producer":
                body += "\nUse the [component review](../reference/component-review.md).\n"
            target.write_text(f'name = "{name}"\ndeveloper_instructions = \'\'\'\n{body}\'\'\'\n', encoding="utf-8")
            fallback = upstream / f"reference/degraded/{role}.md"
            fallback.write_text(body.replace("../reference/", "../"), encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "impeccable roles"], check=True)
        self.write_catalog(f"impeccable|git|{repo}|main|skills/impeccable")
        deployment = self.catalog.parent
        self.deploy_skill_payload()
        self.assertEqual((deployed / "reference/degraded/asset-producer.md").read_bytes(),
                         (upstream / "reference/degraded/asset-producer.md").read_bytes())

        overlay = source / "skill-overlays/impeccable"
        if overlay.is_dir():
            shutil.copytree(overlay, deployment / "skill-overlays/impeccable")
        (deployment / "skill-layouts.tsv").write_text("\n".join(layouts) + "\n", encoding="utf-8")
        self.deploy_skill_payload()
        self.assertTrue(os.access(deployed / "scripts/impeccable", os.X_OK))
        self.assertEqual((deployed / "scripts/impeccable").read_bytes(), launcher.read_bytes())
        self.assertEqual((deployed / "SKILL.md").read_bytes(), (upstream / "SKILL.md").read_bytes())
        procedure = "reference/degraded/inline-role.md"
        self.assertEqual((deployed / procedure).read_bytes(), (overlay / procedure).read_bytes())
        for role in roles:
            with self.subTest(role=role):
                relative = f"reference/degraded/{role}.md"
                body = (deployed / relative).read_text(encoding="utf-8")
                native = f"agents/impeccable_{role.replace('-', '_')}.toml"
                targets = {target for _, target, _, _ in skill_links(f".skills/impeccable/{relative}", body)}
                self.assertEqual(targets, {f".skills/impeccable/{native}",
                                           ".skills/impeccable/reference/degraded/inline-role.md"})
                pinned = tomllib.loads((deployed / native).read_text(encoding="utf-8"))
                installed_role = pinned["developer_instructions"]
                expected = (upstream / relative).read_text(encoding="utf-8").replace("../component-review.md",
                                                                                      "../reference/component-review.md")
                self.assertEqual(installed_role, expected)
                self.assertNotIn("# " + role, body)
                for _, target, _, _ in skill_links(f".skills/impeccable/{native}", installed_role):
                    self.assertTrue((self.root / ".agents/skills" / target.removeprefix(".skills/")).is_file())

    def test_failed_derived_skill_smoke_does_not_publish_state(self):
        repo = self.make_git_repo("broken-figures", "archify")
        (repo / "archify/bin").mkdir()
        (repo / "archify/bin/core.mjs").write_text("core\n")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "runtime"], check=True)
        overlay = self.source / "deployment/skill-overlays/figures"
        (overlay / "bin").mkdir(parents=True)
        (overlay / "SKILL.md").write_text("---\nname: figures\ndescription: fixture\n---\nbody\n")
        (overlay / "bin/smoke.mjs").write_text("process.exit(1);\n")
        (self.catalog.parent / "skill-layouts.tsv").write_text(
            "figures|SKILL.md|SKILL.md|repo\n"
            "figures|bin/smoke.mjs|bin/smoke.mjs|repo\n"
            "figures|bin/core.mjs|bin/core.mjs|upstream\n")
        (self.catalog.parent / "skill-smoke.tsv").write_text("figures|bin/smoke.mjs|smoke\n")
        self.write_catalog("figures|git|" + str(repo) + "|main|archify|optional")
        result = self.run_script('prepare_skill_library', env={"DOTFILES_SKILLS": "figures"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("skill smoke check failed", result.stderr)
        self.assertFalse((self.root / "xdg-state/dotfiles/skills.lock.tsv").exists())

    def test_repo_overlay_rejects_symlinks(self):
        repo = self.make_git_repo("linked-figures", "archify")
        overlay = self.source / "deployment/skill-overlays/figures"
        overlay.mkdir(parents=True)
        outside = self.root / "outside-skill.md"
        outside.write_text("device bytes\n")
        (overlay / "SKILL.md").symlink_to(outside)
        (self.catalog.parent / "skill-layouts.tsv").write_text("figures|SKILL.md|SKILL.md|repo\n")
        self.write_catalog("figures|git|" + str(repo) + "|main|archify|optional")
        result = self.run_script('prepare_skill_library', env={"DOTFILES_SKILLS": "figures"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.assertEqual(outside.read_text(), "device bytes\n")

    def test_layout_cannot_escape_its_destination(self):
        repo = self.make_git_repo("unsafe-layout")
        self.write_catalog(f"demo|git|{repo}|main|skills/demo")
        (self.catalog.parent / "skill-layouts.tsv").write_text("demo|SKILL.md|../escaped\n")
        result = self.run_script('prepare_skill_library')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.tmp / "escaped").exists())

    def test_root_skill_layout_keeps_metadata_and_excludes_repository_tools(self):
        repo = self.make_git_repo("root-skill-repo", ".")
        metadata = repo / "agents/openai.yaml"
        metadata.parent.mkdir()
        metadata.write_text('interface:\n  display_name: "Root skill"\n')
        (repo / "LICENSE").write_text("synthetic license\n")
        (repo / "AGENTS.md").write_text("repository maintainer instructions\n")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "root layout"], check=True)
        self.write_catalog(f"demo|git|{repo}|main|.")
        (self.catalog.parent / "skill-layouts.tsv").write_text(
            "demo|SKILL.md|SKILL.md\ndemo|agents/openai.yaml|agents/openai.yaml\ndemo|LICENSE|LICENSE\n")
        result = self.run_script('prepare_skill_library\nprintf "%s" "$PAYLOAD_SKILLS_DIR"')
        self.assertEqual(result.returncode, 0, result.stderr)
        copied = Path(result.stdout) / "demo"
        self.assertEqual({p.relative_to(copied).as_posix() for p in copied.rglob("*") if p.is_file()},
                         {"SKILL.md", "agents/openai.yaml", "LICENSE"})
        for relative in ("SKILL.md", "agents/openai.yaml", "LICENSE"):
            self.assertEqual((copied / relative).read_bytes(), (repo / relative).read_bytes())

    def test_cached_library_is_reused_without_network(self):
        repo = self.make_git_repo("demo-repo")
        self.write_catalog(f"demo|git|{repo}|main|skills/demo")
        first = self.run_script('prepare_skill_library && echo "$PAYLOAD_SKILLS_DIR"')
        self.assertEqual(first.returncode, 0, first.stderr)
        marker = self.root / 'xdg-cache/dotfiles/skills/.refreshed'
        previous = str(int(time.time()) - 10800)
        marker.write_text(previous + '\n')
        second = self.run_script('prepare_skill_library && echo "$PAYLOAD_SKILLS_DIR"',
                                 env={"DOTFILES_SKILLS_REFRESH": "0"})
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(marker.read_text().strip(), previous)
        automatic = self.run_script('prepare_skill_library', env={"DOTFILES_SKILLS_REFRESH": "auto"})
        self.assertEqual(automatic.returncode, 0, automatic.stderr)
        self.assertEqual(marker.read_text().strip(), previous)

    def test_symlinked_skill_state_is_rejected_before_fetching(self):
        archive = self.make_tarball("arc")
        self.write_catalog(f"arc|tarball|file://{archive}||")
        state = self.root / "xdg-state/dotfiles/skills.lock.tsv"
        state.parent.mkdir(parents=True)
        outside = self.root / "outside"
        outside.write_text("preserve outside\n")
        state.symlink_to(outside)
        result = self.run_script("prepare_skill_library")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.assertEqual(outside.read_text(), "preserve outside\n")
        self.assertFalse((self.root / "xdg-cache").exists())

    def test_skill_cache_symlinks_are_rejected_before_writes(self):
        self.write_catalog()
        for index, relative in enumerate((
                "xdg-cache", "xdg-cache/dotfiles", "xdg-cache/dotfiles/skills",
                "xdg-cache/dotfiles/skills/git", "xdg-cache/dotfiles/skills/tarballs",
                "xdg-cache/dotfiles/skills/.refreshed")):
            with self.subTest(path=relative):
                home = self.root / f"home-{index}"
                outside = self.root / f"outside-{index}"
                outside.mkdir()
                sentinel = outside / "preserve"
                sentinel.write_text("preserve outside\n")
                target = home / relative
                target.parent.mkdir(parents=True)
                target.symlink_to(sentinel if relative.endswith(".refreshed") else outside)
                result = self.run_script("prepare_skill_library", home=home)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn("symlink", result.stderr)
                self.assertEqual(sentinel.read_text(), "preserve outside\n")
                self.assertEqual(sorted(path.name for path in outside.iterdir()), ["preserve"])
                self.assertEqual(list(self.tmp.iterdir()), [])

    def test_nested_git_cache_symlink_is_rejected_before_fetching(self):
        repo = self.make_git_repo("demo-repo")
        self.write_catalog(f"demo|git|{repo}|main|skills/demo")
        result = self.run_script("prepare_skill_library\ncleanup_skill_library")
        self.assertEqual(result.returncode, 0, result.stderr)
        cached_repo = next((self.root / "xdg-cache/dotfiles/skills/git").iterdir())
        config = cached_repo / ".git/config"
        outside = self.root / "outside-config"
        outside.write_bytes(config.read_bytes())
        config.unlink()
        config.symlink_to(outside)
        before = outside.read_bytes()
        result = self.run_script("prepare_skill_library")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.assertEqual(outside.read_bytes(), before)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_archive_cache_and_download_symlinks_are_rejected(self):
        archive = self.make_tarball("arc")
        self.write_catalog(f"arc|tarball|file://{archive}||")
        outside = self.root / "outside-archive"
        outside.write_bytes(archive.read_bytes())
        before = outside.read_bytes()
        for suffix in ("", ".part.$$"):
            with self.subTest(suffix=suffix):
                home = self.root / ("archive-home" if not suffix else "download-home")
                result = self.run_script(
                    'cache=$(skills_cache_root)\n'
                    'mkdir -p "$cache/tarballs"\n'
                    f"slug=$(skill_slug 'file://{archive}')\n"
                    f'ln -s \'{outside}\' "$cache/tarballs/$slug.tgz{suffix}"\n'
                    'prepare_skill_library', home=home)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn("symlink", result.stderr)
                self.assertEqual(outside.read_bytes(), before)
                self.assertEqual(list(self.tmp.iterdir()), [])

    def test_explicit_external_skill_cache_is_supported(self):
        archive = self.make_tarball("arc")
        self.write_catalog(f"arc|tarball|file://{archive}||")
        # /tmp is a system symlink on macOS, above this deliberately chosen
        # cache root. It does not turn the cache itself into a symlink.
        external = tempfile.TemporaryDirectory(prefix="dotfiles-skills-cache-", dir="/tmp")
        self.addCleanup(external.cleanup)
        cache = Path(external.name) / "skills"
        result = self.run_script("prepare_skill_library", env={"DOTFILES_SKILLS_CACHE": str(cache)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((cache / ".refreshed").is_file())
        self.assertEqual(len(list((cache / "tarballs").glob("*.tgz"))), 1)
        self.assertFalse((self.root / "xdg-cache").exists())

    def test_skill_state_replacement_is_regular_private_and_preserves_failed_fetch(self):
        archive = self.make_tarball("arc")
        self.write_catalog(f"arc|tarball|file://{archive}||")
        state = self.root / "xdg-state/dotfiles/skills.lock.tsv"
        state.parent.mkdir(parents=True)
        state.write_text("previous state\n")
        result = self.run_script("prepare_skill_library")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(state.is_file())
        self.assertFalse(state.is_symlink())
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        self.assertIn("arc|tarball|", state.read_text())
        before = state.read_bytes()
        self.write_catalog("broken|tarball|file:///nonexistent-skill-archive||", reviewed=False)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        (self.catalog.parent / "skills.lock.tsv").write_text(
            f"broken|tarball|file:///nonexistent-skill-archive|{digest}|auto\n")
        result = self.run_script("sleep() { :; }\nprepare_skill_library")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(state.read_bytes(), before)
        self.assertEqual(list(state.parent.glob(".skills.lock.*")), [])

    def test_public_preflight_rejects_skill_state_symlink_before_preparing_home(self):
        home = self.root / "selected"
        state = home / ".local/state/dotfiles/skills.lock.tsv"
        state.parent.mkdir(parents=True)
        outside = self.root / "outside"
        outside.write_text("preserve outside\n")
        state.symlink_to(outside)
        result = subprocess.run(
            ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(home),
             "--platform", "macos", "--apply-only"],
            env={"HOME": str(self.root / "original"), "PATH": "/usr/bin:/bin"},
            capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.assertEqual(outside.read_text(), "preserve outside\n")
        self.assertFalse((home / ".config").exists())

    def test_failed_refresh_reuses_cache_without_advancing_timestamp(self):
        archive = self.make_tarball('arc')
        self.write_catalog(f'arc|tarball|file://{archive}||')
        first = self.run_script('prepare_skill_library')
        self.assertEqual(first.returncode, 0, first.stderr)
        marker = self.root / 'xdg-cache/dotfiles/skills/.refreshed'
        marker.write_text('1\n')
        archive.rename(self.root / 'offline-archive')
        result = self.run_script('sleep() { :; }\nprepare_skill_library',
                                 env={'DOTFILES_SKILLS_REFRESH': '1'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(marker.read_text(), '1\n')

    def test_catalog_rejects_duplicates_and_unsafe_paths(self):
        self.write_catalog("demo|git|https://example.invalid/r|main|/absolute", reviewed=False)
        result = self.run_script("validate_skill_catalog")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("relative", result.stderr)
        self.write_catalog("demo|git|https://example.invalid/r|main|skills/demo",
                           "demo|git|https://example.invalid/r2|main|skills/demo", reviewed=False)
        result = self.run_script("validate_skill_catalog")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate", result.stderr)

    def test_missing_skill_lock_is_rejected_before_fetching(self):
        repo = self.make_git_repo("demo-repo")
        archive = self.make_tarball("arc")
        for kind, row in (("git", f"demo|git|{repo}|main|skills/demo"),
                          ("tarball", f"arc|tarball|file://{archive}||")):
            for override in (False, True):
                with self.subTest(kind=kind, override=override):
                    self.write_catalog(row)
                    lock = self.catalog.parent / "skills.lock.tsv"
                    env = {}
                    if override:
                        env["DOTFILES_SKILLS_LOCK"] = str(self.root / "missing.lock.tsv")
                    else:
                        lock.unlink()
                    home = self.root / f"missing-{kind}-{override}"
                    result = self.run_script("prepare_skill_library", env=env, home=home)
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn("skill lock", result.stderr)
                    self.assertFalse((home / "xdg-cache").exists())
                    self.assertFalse((home / "xdg-state").exists())
                    self.assertEqual(list(self.tmp.iterdir()), [])

    def test_invalid_skill_lock_pins_are_rejected(self):
        repo = self.make_git_repo("demo-repo")
        self.write_catalog(f"demo|git|{repo}|main|skills/demo")
        lock = self.catalog.parent / "skills.lock.tsv"
        valid = lock.read_text()
        for content, expected in (("# no matching entry\n", "missing skill pin"),
                                  (f"demo|git|{repo}|not-a-pin|auto\n", "invalid"),
                                  (valid + valid, "duplicate"),
                                  (valid.replace(str(repo), "different-source"), "source mismatch")):
            with self.subTest(content=content):
                lock.write_text(content)
                result = self.run_script("prepare_skill_library")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.assertFalse((self.root / "xdg-state").exists())

    def test_explicit_reviewed_skill_lock_is_supported(self):
        archive = self.make_tarball("arc")
        self.write_catalog(f"arc|tarball|file://{archive}||")
        lock = self.root / "reviewed.lock.tsv"
        (self.catalog.parent / "skills.lock.tsv").rename(lock)
        result = self.run_script("prepare_skill_library",
                                 env={"DOTFILES_SKILLS_LOCK": str(lock)})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_git_lock_keeps_reviewed_revision_after_upstream_changes(self):
        repo = self.make_git_repo('demo-repo')
        self.write_catalog(f'demo|git|{repo}|main|skills/demo')
        (repo / 'skills/demo/note.md').write_text('unreviewed update\n')
        subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                        'commit', '-qm', 'update'], check=True)
        result = self.run_script('prepare_skill_library\ncat "$PAYLOAD_SKILLS_DIR/demo/note.md"\n',
                                 env={"DOTFILES_SKILLS_REFRESH": "1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'note\n')

    def test_tarball_checked_once_per_apply_including_warm_cache(self):
        archive = self.make_tarball("arc")
        self.write_catalog(f"arc|tarball|file://{archive}||")
        script = """
if command -v sha256sum >/dev/null; then
    sha256sum() { echo hash >> "$TMPDIR/count"; command sha256sum "$@"; }
else
    shasum() { echo hash >> "$TMPDIR/count"; command shasum "$@"; }
fi
prepare_skill_library
"""
        state = self.root / "xdg-state/dotfiles/skills.lock.tsv"
        for count in (1, 2):
            result = self.run_script(script, env={"DOTFILES_SKILLS_REFRESH": "0"})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((self.tmp / "count").read_text().splitlines(), ["hash"] * count)
            self.assertIn(hashlib.sha256(archive.read_bytes()).hexdigest(), state.read_text())
        cache = self.root / "xdg-cache/dotfiles/skills/tarballs"
        next(cache.glob("*.tgz")).write_bytes(b"corrupt")
        result = self.run_script(script, env={"DOTFILES_SKILLS_REFRESH": "0"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum mismatch", result.stderr)

    def test_archive_rejected_when_link_inspection_fails(self):
        archive = self.make_tarball("arc")
        self.write_catalog(f"arc|tarball|file://{archive}||")
        result = self.run_script(
            'tar() { if [ "$1" = -tzvf ]; then return 23; fi; command tar "$@"; }\n'
            'prepare_skill_library\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "xdg-state/dotfiles/skills.lock.tsv").exists())

    def test_archive_checksum_mismatch_preserves_verified_cache(self):
        archive = self.make_tarball('arc')
        self.write_catalog(f'arc|tarball|file://{archive}||')
        result = self.run_script('prepare_skill_library')
        self.assertEqual(result.returncode, 0, result.stderr)
        archive.write_bytes(b'unreviewed archive')
        # Conditional requests compare timestamps at second precision.
        changed = time.time() + 5
        os.utime(archive, (changed, changed))
        result = self.run_script('prepare_skill_library', env={'DOTFILES_SKILLS_REFRESH': '1'})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('checksum mismatch', result.stderr)
        result = self.run_script('prepare_skill_library', env={'DOTFILES_SKILLS_REFRESH': '0'})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_disabled_skill_is_not_fetched_or_refreshed(self):
        disabled_repo = self.make_git_repo("impeccable-disabled", "skills/impeccable")
        enabled_repo = self.make_git_repo("demo-enabled", "skills/demo")
        launcher = disabled_repo / "skills/impeccable/scripts/impeccable"
        launcher.parent.mkdir()
        launcher.write_text("#!/bin/sh\necho old\n", encoding="utf-8")
        launcher.chmod(0o755)
        subprocess.run(["git", "-C", str(disabled_repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(disabled_repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "cli"], check=True)
        old_disabled = subprocess.check_output(["git", "-C", str(disabled_repo), "rev-parse", "HEAD"], text=True).strip()
        old_enabled = subprocess.check_output(["git", "-C", str(enabled_repo), "rev-parse", "HEAD"], text=True).strip()
        self.write_catalog(f"impeccable|git|{disabled_repo}|main|skills/impeccable|auto|no",
                           f"demo|git|{enabled_repo}|main|skills/demo|auto|yes")
        lock = self.catalog.parent / "skills.lock.tsv"
        lock.write_text(
            "# Reviewed source snapshot: name|kind|source|git commit or archive SHA-256|selection\n"
            f"impeccable|git|{disabled_repo}|{old_disabled}|auto\n"
            f"demo|git|{enabled_repo}|{old_enabled}|auto\n", encoding="utf-8")
        for repo, relative, body in ((disabled_repo, "skills/impeccable/scripts/impeccable", "echo new\n"),
                                     (enabled_repo, "skills/demo/note.md", "new\n")):
            (repo / relative).write_text(body, encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "commit", "-qm", "update"], check=True)
        new_enabled = subprocess.check_output(["git", "-C", str(enabled_repo), "rev-parse", "HEAD"], text=True).strip()
        result = subprocess.run(
            [sys.executable, str(SOURCE / "deployment/update_skills.py"), "refresh",
             "--catalog", str(self.catalog), "--lock", str(lock), "--no-drift"],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        pins = {}
        for line in lock.read_text().splitlines():
            if line and not line.startswith("#"):
                fields = line.split("|")
                pins[fields[0]] = fields
        self.assertEqual(pins["impeccable"][3], old_disabled)
        self.assertEqual(pins["demo"][3], new_enabled)
        result = self.run_script('prepare_skill_library && printf "%s" "$PAYLOAD_SKILLS_DIR"',
                                 env={"DOTFILES_SKILLS": "impeccable"})
        self.assertEqual(result.returncode, 0, result.stderr)
        library = Path(result.stdout.strip().splitlines()[-1])
        self.assertFalse((library / "impeccable").exists())
        self.assertTrue((library / "demo/SKILL.md").is_file())

    def test_disabled_skill_is_not_deployed_even_when_selected(self):
        repo = self.make_git_repo("disabled-copy", "skills/impeccable")
        self.write_catalog(f"impeccable|git|{repo}|main|skills/impeccable|auto|no")
        self.deploy_skill_payload()
        self.assertFalse((self.root / ".agents/skills/impeccable").exists())

    def test_provider_tool_switch_skips_its_skill_refresh_and_fetch(self):
        repo = self.make_git_repo("fast-tool", "skills/fast-anything")
        self.write_catalog(f"fast-anything|git|{repo}|main|skills/fast-anything|auto|yes")
        lock = self.catalog.parent / "skills.lock.tsv"
        old = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
        providers = self.catalog.parent / "agents/providers.tsv"
        providers.parent.mkdir()
        providers.write_text(
            "agent|provider|package|kind|version|policy|commands|platforms|order|selection|herdr|node|trusted|lock|diagnostic|enabled\n"
            "fast-anything|bun|@el4cteo/fast-anything|-|1.8.1|exact|fast-anything|all|1|always|-|18.0.0|-|lock|-|no\n")
        (repo / "skills/fast-anything/note.md").write_text("new\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "update"], check=True)
        result = subprocess.run(
            [sys.executable, str(SOURCE / "deployment/update_skills.py"), "refresh",
             "--catalog", str(self.catalog), "--lock", str(lock), "--no-drift"],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = next(line.split("|") for line in lock.read_text().splitlines()
                   if line.startswith("fast-anything|"))
        self.assertEqual(row[3], old)
        result = self.run_script('prepare_skill_library && printf "%s" "$PAYLOAD_SKILLS_DIR"',
                                 env={"DOTFILES_SKILLS": "fast-anything"})
        self.assertEqual(result.returncode, 0, result.stderr)
        library = Path(result.stdout.strip().splitlines()[-1])
        self.assertFalse((library / "fast-anything").exists())

    def test_common_tool_switch_skips_its_skill_fetch(self):
        repo = self.make_git_repo("graphify-tool", "skills/graphify")
        self.write_catalog(f"graphify|git|{repo}|main|skills/graphify|auto|yes")
        (self.catalog.parent / "common-tools.tsv").write_text(
            "graphify|graphifyy==0.9.130|graphify=graphify|all|yes||no|yes\n", encoding="utf-8")
        result = self.run_script('prepare_skill_library && printf "%s" "$PAYLOAD_SKILLS_DIR"',
                                 env={"DOTFILES_SKILLS": "graphify"})
        self.assertEqual(result.returncode, 0, result.stderr)
        library = Path(result.stdout.strip().splitlines()[-1])
        self.assertFalse((library / "graphify").exists())

    def test_targeted_skill_deploy_copies_only_enabled_skills(self):
        repo = self.make_git_repo("targeted-skills", "skills/demo")
        self.write_catalog(f"demo|git|{repo}|main|skills/demo|auto|yes",
                           f"impeccable|git|{repo}|main|skills/demo|auto|no")
        payload = self.catalog.parent / "agent-payload"
        payload.mkdir(exist_ok=True)
        (payload / "targets.tsv").write_text("tree|skills|.agents/skills\n", encoding="utf-8")
        shutil.copy2(SOURCE / "deployment/skill_compare.py", self.catalog.parent / "skill_compare.py")
        env = {"HOME": str(self.root), "GIT_ALLOW_PROTOCOL": "file", "DOTFILES_SKILLS": "",
               "DOTFILES_SKILLS_DIR": "", "DOTFILES_SKILLS_CACHE": str(self.cache),
               "DOTFILES_SKILLS_REFRESH": "0", "DOTFILES_SKILLS_LOCK": str(self.catalog.with_name("skills.lock.tsv"))}
        result = self.run_script("prepare_skill_library\ndeploy_agent_skills\n", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.root / ".agents/skills/demo/SKILL.md").is_file())
        self.assertFalse((self.root / ".agents/skills/impeccable").exists())

    def test_catalog_rejects_an_unknown_enabled_switch(self):
        self.write_catalog("demo|git|https://example.invalid/r|main|skills/demo|auto|maybe", reviewed=False)
        result = self.run_script("validate_skill_catalog")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid skill enabled switch 'maybe'", result.stderr)

    def test_explicit_refresh_changes_only_lock_and_fails_atomically(self):
        repo = self.make_git_repo('demo-repo')
        archive = self.make_tarball('arc')
        self.write_catalog(f'demo|git|{repo}|main|skills/demo', f'arc|tarball|file://{archive}||')
        catalog_before = self.catalog.read_bytes()
        lock = self.catalog.parent / 'skills.lock.tsv'
        # Explicit updates may create a lock; deployment must require it.
        lock.unlink()
        import sys
        command = [sys.executable, str(SOURCE / 'deployment/update_skills.py'), 'refresh',
                   '--catalog', str(self.catalog), '--lock', str(lock)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        old = lock.read_bytes()
        (repo / 'skills/demo/note.md').write_text('reviewed update\n')
        subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                        'commit', '-qm', 'update'], check=True)
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(lock.read_bytes(), old)
        revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
        self.assertIn(revision, lock.read_text())
        self.assertEqual(self.catalog.read_bytes(), catalog_before)
        old = lock.read_bytes()
        archive.write_bytes(b'broken archive')
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(lock.read_bytes(), old)

    def test_refresh_smokes_a_derived_skill_before_moving_its_pin(self):
        repo = self.make_git_repo("refresh-figures", "archify")
        (repo / "archify/bin").mkdir()
        (repo / "archify/bin/core.mjs").write_text("core\n")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "runtime"], check=True)
        overlay = self.source / "deployment/skill-overlays/figures"
        (overlay / "bin").mkdir(parents=True)
        (overlay / "SKILL.md").write_text("---\nname: figures\ndescription: fixture\n---\nbody\n")
        (overlay / "bin/smoke.mjs").write_text(
            "import fs from 'node:fs';\n"
            "fs.writeFileSync(process.env.DOTFILES_TEST_SMOKE_MARKER, 'ok');\n")
        (self.catalog.parent / "skill-layouts.tsv").write_text(
            "figures|SKILL.md|SKILL.md|repo\n"
            "figures|bin/smoke.mjs|bin/smoke.mjs|repo\n"
            "figures|bin/core.mjs|bin/core.mjs|upstream\n")
        (self.catalog.parent / "skill-smoke.tsv").write_text("figures|bin/smoke.mjs|smoke\n")
        self.write_catalog("figures|git|" + str(repo) + "|main|archify|optional")
        lock = self.catalog.parent / "skills.lock.tsv"
        marker = self.root / "smoke.marker"
        command = [sys.executable, str(SOURCE / "deployment/update_skills.py"), "refresh",
                   "--catalog", str(self.catalog), "--lock", str(lock)]
        environment = dict(os.environ, DOTFILES_TEST_SMOKE_MARKER=str(marker))
        result = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(marker.read_text(), "ok")
        before = lock.read_bytes()
        (overlay / "bin/smoke.mjs").write_text("process.exit(1);\n")
        (repo / "archify/bin/core.mjs").write_text("changed\n")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "update"], check=True)
        result = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("skill smoke check failed", result.stderr)
        self.assertEqual(lock.read_bytes(), before)

    def test_archive_with_links_or_absolute_members_is_rejected(self):
        unsafe = self.root / "unsafe.tar.gz"
        with tarfile.open(unsafe, "w:gz") as handle:
            info = tarfile.TarInfo("/etc/passwd")
            info.size = 0
            handle.addfile(info)
        result = self.run_script(f"skill_archive_is_safe '{unsafe}'")
        self.assertNotEqual(result.returncode, 0)

        linked = self.root / "linked.tar.gz"
        with tarfile.open(linked, "w:gz") as handle:
            info = tarfile.TarInfo("SKILL.md")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            handle.addfile(info)
        result = self.run_script(f"skill_archive_is_safe '{linked}'")
        self.assertNotEqual(result.returncode, 0)

    def test_tagged_skills_are_not_deployed_without_a_request(self):
        repo = self.make_git_repo("tagged-repo")
        self.write_catalog(f"demo|git|{repo}|main|skills/demo",
                           f"tagged|git|{repo}|main|skills/demo|manual")
        result = self.run_script('prepare_skill_library && ls "$PAYLOAD_SKILLS_DIR"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("demo", result.stdout)
        self.assertNotIn("tagged", result.stdout)

    def test_a_tagged_skill_is_deployed_when_the_host_asks_for_it(self):
        repo = self.make_git_repo("tagged-repo")
        self.write_catalog(f"tagged|git|{repo}|main|skills/demo|manual")
        result = self.run_script('prepare_skill_library && ls "$PAYLOAD_SKILLS_DIR"',
                                 env={"DOTFILES_SKILLS": "manual"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("tagged", result.stdout)

    def test_cleanup_preserves_override_library_and_sibling_index(self):
        self.write_catalog("demo|git|https://example.invalid/r|main|skills/demo", reviewed=False)
        for exit_code in (0, 1):
            with self.subTest(exit_code=exit_code):
                library = self.tmp / f"skills.reviewed-{exit_code}"
                library.mkdir()
                index = library.with_name(library.name + ".index")
                (library / "local").write_text("offline input")
                index.write_text("unrelated index")
                result = self.run_script(
                    f"trap cleanup_skill_library EXIT\nprepare_skill_library\nexit {exit_code}",
                    env={"DOTFILES_SKILLS_DIR": str(library)})
                self.assertEqual(result.returncode, exit_code, result.stderr)
                self.assertTrue((library / "local").is_file(), "deleted caller's library")
                self.assertEqual(index.read_text(), "unrelated index")

    def test_cleanup_removes_only_its_own_staging_even_after_fetch_failure(self):
        repo = self.make_git_repo("cleanup")
        for path, success in (("skills/demo", True), ("missing", False)):
            with self.subTest(path=path):
                self.tmp = self.root / f"scratch-{success}"
                self.tmp.mkdir()
                self.write_catalog(f"demo|git|{repo}|main|{path}")
                result = self.run_script(
                    'trap cleanup_skill_library EXIT\n'
                    'mkdir "$TMPDIR/skills.$$"\n'
                    'printf keep > "$TMPDIR/skills.$$/local"\n'
                    'prepare_skill_library\n'
                    'test -f "$PAYLOAD_SKILLS_DIR/demo/SKILL.md"\n')
                self.assertEqual(result.returncode == 0, success, result.stderr)
                entries = list(self.tmp.glob("skills.*"))
                self.assertEqual(len(entries), 1, entries)
                self.assertEqual((entries[0] / "local").read_text(), "keep")

    def test_override_library_skips_fetching(self):
        library = self.root / "override"
        (library / "demo").mkdir(parents=True)
        (library / "demo/SKILL.md").write_text("---\nname: demo\ndescription: demo\n---\n")
        self.write_catalog("demo|git|https://example.invalid/r|main|skills/demo", reviewed=False)
        result = self.run_script('prepare_skill_library && test "$PAYLOAD_SKILLS_DIR" = "' + str(library) + '"',
                                 env={"DOTFILES_SKILLS_DIR": str(library)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.catalog.parent / "skills.lock.tsv").exists())
        self.assertFalse((self.root / "xdg-cache").exists())


class SkillCollisionTests(unittest.TestCase):
    """A name in two roots of one client is a warning in that client."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-skills-collision-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.tmp = self.root / "tmp"
        self.tmp.mkdir()

    def write_skill(self, relative, name):
        directory = self.home / relative / name
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(f"---\nname: {name}\ndescription: demo\n---\nbody\n")

    def run_report(self):
        script = self.root / "report.sh"
        script.write_text(
            "set -e\n"
            f"DEPLOY_SOURCE='{SOURCE}'\n"
            f"export HOME='{self.home}' TMPDIR='{self.tmp}'\n"
            "fail() { echo \"$*\" >&2; exit 1; }\n"
            f"source '{SOURCE}/deployment/payload.sh'\n"
            "report_skill_collisions\n",
            encoding="utf-8")
        return subprocess.run(["/bin/bash", str(script)], capture_output=True,
                              text=True, timeout=120)

    def test_reports_a_name_the_shared_tree_and_the_client_root_share(self):
        self.write_skill(".agents/skills", "impeccable")
        self.write_skill(".pi/agent/skills", "impeccable")
        result = self.run_report()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("impeccable", result.stderr)
        self.assertIn(".pi/agent/skills", result.stderr)

    def test_a_name_only_one_root_provides_is_not_reported(self):
        self.write_skill(".agents/skills", "impeccable")
        self.write_skill(".pi/agent/skills", "other")
        result = self.run_report()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.strip(), "")


if __name__ == "__main__":
    unittest.main()
