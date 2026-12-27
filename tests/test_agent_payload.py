"""Portable payload behavior through bootstrap and offline client discovery."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import errno
from urllib.parse import unquote, urlparse
from fixtures.skill_discovery import codex_prompt, command_catalog, opencode_skills, pi_resources, resolve_skill_path
from fixtures.skills import skill_fixture_inventory, write_skill_library
from fixtures.shell_env import managed_shell_environment

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None
import unittest
from unittest import mock

SOURCE = Path(__file__).resolve().parents[1]
with mock.patch.object(sys, "path", [str(SOURCE), *sys.path]):
    from deployment.skill_review import read_clients


def skill_path_is_in_home(home, value):
    path = resolve_skill_path(value, home)
    if path is None:
        return False
    try:
        path.relative_to(home.resolve())
        return True
    except ValueError:
        return False


def verify_opencode_discovery(case, opencode, environment, expected_skills):
    data = opencode_skills(opencode, home=case.home, cwd=case.home,
                           env=dict(environment, OPENCODE_TEST_HOME=str(case.home)),
                           log=case.root / "opencode.log", expected=expected_skills)
    skills = {item["id"]: item for item in data}
    case.assertIn("tdd", skills)
    case.assertIn("implement-spec", skills)
    case.assertFalse(skills["implement-spec"]["autoinvoke"])
    case.assertFalse(skills["show-me"]["autoinvoke"])
    managed = [skill for skill in data if skill_path_is_in_home(case.home, skill["path"])]
    case.assertEqual({skill["id"] for skill in managed}, expected_skills)
    case.assertTrue(skill_path_is_in_home(case.home, skills["tdd"]["path"]))


def verify_codex_discovery(case, codex, environment):
    text = codex_prompt(codex, cwd=case.home, env=environment, log=case.root / "codex.log")
    case.assertIn("~/.agents/RTK.md", text)
    case.assertIn("<!-- DOTFILES_AGENT_START -->", text)
    case.assertIn("- tdd:", text)
    for name in ("humanizer", "humanizer-zh"):
        case.assertIn("- " + name + ":", text)
    case.assertNotIn("- clinical-trials-database:", text)
    case.assertNotIn("- show-me:", text)
    # Codex 0.174 includes descriptions. 0.177 lists just the file reference.
    case.assertRegex(text, r"(?m)^- implement-spec: (?:explicit\b|\(file: .*[/\\]implement-spec[/\\]SKILL\.md\))")
    installed = case.home / ".agents/skills/implement-spec/SKILL.md"
    fixture = SOURCE / "tests/fixtures/skill-library/implement-spec/SKILL.md"
    case.assertEqual(installed.read_bytes(), fixture.read_bytes())


def verify_pi_discovery(case, node, module, environment, expected_skills):
    data = pi_resources(node, module, cwd=case.home, env=environment, log=case.root / "pi.log")
    roots = [(case.home / relative).resolve() for relative in (".agents/skills", ".pi/agent/skills")]
    managed = [skill for skill in data["skills"]
               if (path := resolve_skill_path(skill["filePath"], case.home)) is not None
               and any(path.is_relative_to(root) for root in roots)]
    case.assertEqual((len(managed), sum(skill["disableModelInvocation"] for skill in managed)),
                     (len(expected_skills), 2), data.get("diagnostics"))
    case.assertTrue(next(skill for skill in managed if skill["name"] == "show-me")["disableModelInvocation"])
    case.assertIn("<name>tdd</name>", data["prompt"])
    for name in ("humanizer", "humanizer-zh"):
        case.assertIn("<name>" + name + "</name>", data["prompt"])
    case.assertNotIn("<name>implement-spec</name>", data["prompt"])
    case.assertNotIn("<name>show-me</name>", data["prompt"])
    case.assertTrue(any("~/.agents/RTK.md" in item["content"] for item in data["instructions"]))


def verify_command_catalogs(case, binaries, environment, expected_skills, disabled_skills):
    for client, binary in binaries.items():
        with case.subTest(client=client):
            names = command_catalog(client, binary, cwd=case.home,
                                    env=environment, log=case.root / f"{client}.log")
            case.assertIn("tdd" if client == "claude" else "skill:tdd", names)
            case.assertIn("implement-spec" if client == "claude" else "skill:implement-spec", names)
            case.assertIn("show-me" if client == "claude" else "skill:show-me", names)
            advertised = {name.removeprefix("skill:") for name in names}
            case.assertTrue(expected_skills.issubset(advertised), expected_skills - advertised)
            case.assertTrue(disabled_skills.isdisjoint(advertised),
                            disabled_skills & advertised)


class AgentPayloadTests(unittest.TestCase):
    def setUp(self):
        # Agent clients search ancestor directories for skills. Keep the fake
        # device outside the runner's HOME tree so its payload cannot shadow it.
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-agent-payload-", dir="/tmp")
        self.addCleanup(self.cleanup_temporary_home)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not self.chezmoi:
            self.skipTest("actual payload apply requires chezmoi")
        self.skills_fixture = write_skill_library(self.root / "skills-fixture")
        self.expected_skills, self.disabled_skills = skill_fixture_inventory(SOURCE, self.skills_fixture)
        self.env = {"HOME": str(self.root / "original"), "PATH": "/usr/bin:/bin",
                    "DOTFILES_CHEZMOI_BIN": self.chezmoi,
                    "DOTFILES_SKILLS_DIR": str(self.skills_fixture)}

    def cleanup_temporary_home(self):
        deadline = time.monotonic() + 5
        while True:
            try:
                self.temporary.cleanup()
                return
            except OSError as error:
                if error.errno not in (errno.ENOTEMPTY, errno.EBUSY) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)

    def deploy(self, *arguments, env=None, source=SOURCE):
        return subprocess.run(["/bin/bash", str(source / "bootstrap.sh"),
                               "--source", str(source), "--home", str(self.home),
                               "--platform", os.environ.get("DOTFILES_TEST_PLATFORM", "linux"),
                               "--role", os.environ.get("DOTFILES_TEST_ROLE", "workstation"),
                               "--apply-only", *arguments],
                              cwd=source, env=env or self.env, capture_output=True,
                              text=True, timeout=60)

    def diagnostic_env(self):
        codegraph = os.environ.get("DOTFILES_TEST_CODEGRAPH")
        node = os.environ.get("DOTFILES_TEST_NODE")
        # Bun launchers resolve `node` from PATH; keep the managed runtime
        # reachable without inheriting the host toolchain.
        extra = [Path(value).parent for value in (codegraph, node) if value]
        path = os.pathsep.join([*(str(item) for item in extra), os.defpath])
        environment = {"HOME": str(self.home), "PATH": path,
                "XDG_CONFIG_HOME": str(self.home / ".config"),
                "XDG_DATA_HOME": str(self.home / ".local/share"),
                "XDG_STATE_HOME": str(self.home / ".local/state"),
                "XDG_CACHE_HOME": str(self.home / ".cache"),
                "TMPDIR": str(self.home / ".cache/tmp"),
                "CODEX_HOME": str(self.home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(self.home / ".claude"),
                "KIMI_CODE_HOME": str(self.home / ".kimi-code"),
                "PI_CODING_AGENT_DIR": str(self.home / ".pi/agent"),
                "DOTFILES_TEST_HOME": str(self.home),
                "DOTFILES_TEST_TEMP_ROOT": str(self.root),
                "DOTFILES_TEST_SOURCE": str(SOURCE),
                "DOTFILES_TEST_RUNNER_HOME": str(Path(os.environ.get("HOME", str(self.root))).resolve()),
                "CODEGRAPH_NO_DOWNLOAD": "1", "DO_NOT_TRACK": "1"}
        managed = managed_shell_environment(self.home, environment)
        self.assertEqual(managed.get("HOME"), str(self.home),
                         "shared shell initialization changed the isolated HOME")
        return managed

    def payload_targets(self):
        """Read the payload catalog as (kind, source, destination) rows."""
        rows = []
        for line in (SOURCE / "deployment/agent-payload/targets.tsv").read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            kind, source, destination = line.split("|")
            rows.append((kind, source, destination))
        return rows

    def assert_reported_skill_projection(self):
        clients = read_clients(SOURCE / "deployment/agent-payload/skill-clients.tsv")
        shared_roots = {client.root for client in clients if client.reads_shared_tree}
        copy_roots = {client.root for client in clients if not client.reads_shared_tree}
        self.assertEqual(shared_roots, {".agents/skills"})
        self.assertTrue(copy_roots.isdisjoint(shared_roots))
        reported = shared_roots | copy_roots
        targets = {root for kind, source, root in self.payload_targets() if (kind, source) == ("tree", "skills")}
        self.assertEqual(reported, targets, "skill review roots disagree with the public copier targets")
        state = self.home / ".local/state/dotfiles/managed-skills.tsv"
        recorded = [tuple(line.split("|")) for line in state.read_text(encoding="utf-8").splitlines()
                    if line and not line.startswith("#")]
        expected = {(name, root) for name in self.expected_skills for root in reported}
        self.assertCountEqual(recorded, expected)

        selected_files = {}
        for path in self.skills_fixture.rglob("*"):
            relative = path.relative_to(self.skills_fixture)
            if relative.parts[0] in self.expected_skills and path.is_file():
                selected_files[relative] = path.read_bytes()
        required_resources = {Path(relative) for relative in (
            "tdd/SKILL.md", "show-me/SKILL.md", "show-me/agents/openai.yaml",
            "humanizer/SKILL.md", "humanizer/agents/openai.yaml", "humanizer/LICENSE",
            "humanizer-zh/SKILL.md", "humanizer-zh/LICENSE",
        )}
        expected_paths = set(selected_files)
        self.assertLessEqual(required_resources, expected_paths)
        for root in sorted(reported):
            with self.subTest(root=root):
                installed = self.home / root
                self.assertTrue(installed.is_dir())
                self.assertFalse(installed.is_symlink())
                paths = list(installed.rglob("*"))
                self.assertEqual([path for path in paths if path.is_symlink()], [])
                self.assertSetEqual({path.relative_to(installed) for path in paths if path.is_file()}, expected_paths)
                for relative, content in sorted(selected_files.items()):
                    self.assertEqual((installed / relative).read_bytes(), content, f"{root}/{relative}")

    def managed_instruction_block(self, text):
        """Return the deployed block between the managed markers."""
        start = "<!-- DOTFILES_AGENT_START -->"
        end = "<!-- DOTFILES_AGENT_END -->"
        self.assertEqual(text.count(start), 1, "the managed block must appear once")
        self.assertEqual(text.count(end), 1, "the managed block must close once")
        return text.split(start, 1)[1].split(end, 1)[0]

    def expected_instruction_block(self):
        """The block the deployment writes: the source plus the platform overlay."""
        content = (SOURCE / "deployment/agent-payload/AGENTS.md").read_text()
        platform = os.environ.get("DOTFILES_TEST_PLATFORM", "linux")
        overlay = SOURCE / f"deployment/agent-payload/overlays/{platform}.md"
        if overlay.is_file():
            content += "\n\n" + overlay.read_text()
        return "\n" + content

    def local_skill_path(self, value):
        return resolve_skill_path(value, self.home)

    def skill_path_is_in_home(self, value):
        return skill_path_is_in_home(self.home, value)

    def skill_path_kind(self, value):
        raw_value = str(value)
        if Path(raw_value).is_absolute():
            return "absolute"
        parsed = urlparse(raw_value)
        if parsed.scheme not in ("", "file"):
            return "other-uri"
        if parsed.scheme == "file":
            host = unquote(parsed.netloc)
            if host == "~":
                return "file-home-uri"
            if host not in ("", "localhost"):
                return "file-other-host"
            raw = unquote(parsed.path)
        else:
            raw = str(value)
        if raw.startswith(("~/", "/~/")):
            return "home-relative"
        return "absolute" if Path(raw).is_absolute() else "relative"

    def skill_path_scope(self, value):
        path = self.local_skill_path(value)
        if path is None:
            return "remote"
        roots = (
            ("device-home", self.home.resolve()),
            ("test-temp", self.root.resolve()),
            ("source-tree", SOURCE.resolve()),
            ("runner-home", Path(os.environ.get("HOME", str(self.root))).resolve()),
        )
        for label, root in roots:
            try:
                path.relative_to(root)
                return label
            except ValueError:
                pass
        return "outside"

    def test_skill_path_membership_resolves_home_relative_paths(self):
        self.assertTrue(self.skill_path_is_in_home("~/.agents/skills/tdd/SKILL.md"))
        self.assertTrue(self.skill_path_is_in_home("file://~/.agents/skills/tdd/SKILL.md"))
        self.assertTrue(self.skill_path_is_in_home("file:///~/.agents/skills/tdd/SKILL.md"))
        self.assertFalse(self.skill_path_is_in_home("~/../outside/SKILL.md"))
        absolute = self.home / ".agents/skills/tdd/SKILL.md"
        self.assertTrue(self.skill_path_is_in_home(str(absolute)))
        self.assertEqual(self.skill_path_kind(str(absolute)), "absolute")

    def test_graphify_skill_is_selected_by_name_and_pruned_from_managed_roots(self):
        roots = (".agents/skills", ".claude/skills", ".minimax/skills")
        default = self.deploy("--agents", "none")
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertTrue(all(not (self.home / path / "graphify").exists() for path in roots))

        selected = self.deploy("--agents", "none", env=dict(self.env, DOTFILES_SKILLS="graphify"))
        self.assertEqual(selected.returncode, 0, selected.stderr)
        for path in roots:
            for resource in ("SKILL.md", "references/query.md"):
                relative = Path("graphify") / resource
                installed = self.home / path / relative
                self.assertFalse(installed.is_symlink())
                self.assertEqual(installed.read_bytes(), (self.skills_fixture / relative).read_bytes())
        self.assertFalse((self.home / ".local/bin/graphify").exists())

        deselected = self.deploy("--agents", "none")
        self.assertEqual(deselected.returncode, 0, deselected.stderr)
        self.assertTrue(all(not (self.home / path / "graphify").exists() for path in roots))

    def test_graphify_cli_is_a_common_default_and_portable_adds_no_packages(self):
        default = self.deploy("--agents", "none", "--plan")
        self.assertEqual(default.returncode, 0, default.stderr)
        default_plan = json.loads(default.stdout)
        self.assertIn("graphify", default_plan["tools"])
        self.assertTrue(any(package["environment"] == "graphify" for package in default_plan["packages"]))
        portable = self.deploy("--agents", "none", "--bundles", "developer-portable", "--plan")
        self.assertEqual(portable.returncode, 0, portable.stderr)
        plan = json.loads(portable.stdout)
        self.assertIn("graphify", plan["tools"])
        self.assertEqual(plan["bundlePackages"], [])
        self.assertFalse(self.home.exists())

    def test_default_payload_is_usable_even_when_agent_installation_is_disabled(self):
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_reported_skill_projection()
        shared = self.home / ".agents/skills"
        self.assertIn("disable-model-invocation: true", (shared / "implement-spec/SKILL.md").read_text())
        self.assertFalse((shared / "scienceskillscommon").exists())
        self.assertFalse((shared / "clinical-trials-database").exists())
        self.assertFalse((self.home / ".kimi-code/AGENTS.md").exists(),
                         "the retired Kimi brand file must not be recreated")
        resource_probe = ".local/lib/dotfiles/resource_budget.py"
        installed_probe = self.home / resource_probe
        self.assertFalse(installed_probe.is_symlink())
        self.assertEqual(installed_probe.read_bytes(),
                         (SOURCE / "dot_local/lib/dotfiles/resource_budget.py").read_bytes())
        guides = ("BIOXAI.md", "ENGINEERING.md", "COLLABORATION.md", "CLIENTS.md")
        for guide in guides:
            copy = self.home / ".agents" / guide
            self.assertFalse(copy.is_symlink())
            self.assertEqual(copy.read_bytes(), (SOURCE / "deployment/agent-payload" / guide).read_bytes())
        model_copy = self.home / ".agents/BIOXAI_MODELS.md"
        self.assertFalse(model_copy.is_symlink())
        self.assertEqual(model_copy.read_bytes(),
                         (SOURCE / "deployment/agent-payload/BIOXAI_MODELS.md").read_bytes())
        self.assertIn("~/.agents/BIOXAI_MODELS.md", (self.home / ".agents/BIOXAI.md").read_text())
        for relative in (".agents/AGENTS.md", ".codex/AGENTS.md", ".claude/CLAUDE.md",
                         ".pi/agent/AGENTS.md", ".config/opencode/AGENTS.md",
                         ".minimax/AGENTS.md", ".qoder/AGENTS.md"):
            instructions = (self.home / relative).read_text()
            for guide in guides:
                self.assertIn(f"~/.agents/{guide}", instructions)
            routing = instructions.split("## Preferred workflows", 1)[1].split("\n## ", 1)[0]
            row, = (line for line in routing.splitlines() if "Tables and documents" in line)
            for tool in ("Polars", "DuckDB", "Perspective", "Xberg", "~/.agents/ENGINEERING.md"):
                self.assertIn(tool, row, relative)
            self.assertIn("## Tables and documents", (self.home / ".agents/ENGINEERING.md").read_text())
            self.assertIn("## Completion", instructions)
            self.assertIn("## CodeGraph", instructions)
            self.assertIn("~/.agents/RTK.md", instructions)
            self.assertNotIn("/t9k/", instructions)
            self.assertIn("Desired conflict policy", instructions)
            self.assertIn("Safety and authority", instructions)
            self.assertIn("Clean up only worktrees", instructions)
            self.assertIn(f"~/{resource_probe}", instructions)
            self.assertNotIn("commit every change", instructions)
            self.assertNotIn("PIXI_JOBS", instructions)
        self.assertNotIn("/t9k/", (self.home / ".agents/RTK.md").read_text())
        self.assertFalse((self.home / ".codegraph").exists())
        self.assertFalse((self.home / ".codex/auth.json").exists())

    def test_bioxai_guide_routes_high_volume_data_before_rewrites(self):
        guide = (SOURCE / "deployment/agent-payload/BIOXAI.md").read_text()
        self.assertIn("### High-volume data", guide)
        section = guide.split("### High-volume data", 1)[1].split("\n## ", 1)[0]
        for rule in (
            "Coordinate-sort and index BAM/CRAM",
            "bounded batches",
            "CSR for cell/row access or CSC for",
            "IDs, layers, dtypes and metadata",
            "Align HDF5 batches with chunks",
            "BGZF with the appropriate index",
            "CPU and memory budget",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, section)
        self.assertIn("expensive pure\nfunctions selected by its scan", guide)
        self.assertIn("rust-htslib", guide)
        self.assertIn("noodles", guide)
        self.assertIn("needletail", guide)

    def test_bioxai_guide_routes_formats_and_tool_installation(self):
        guide = (SOURCE / "deployment/agent-payload/BIOXAI.md").read_text()
        text = " ".join(guide.split())
        for rule in (
            "For BAM/CRAM tasks, load the `pysam` skill",
            "Load `anndata` only for annotated matrices",
            "Load `zarr-python` only for Zarr or other chunked arrays",
            "pysam for quick demos and as the Python reference route",
            "Production high-performance implementations",
            "rust-htslib with [PyO3]",
            "[maturin]",
            "semantic parity, output completeness, peak RSS and end-to-end evidence",
            "TGV 0.5.0",
            "`tgv --version`",
            "early-development software",
            "not a batch-processing replacement",
            "Project locks come first",
            "Pixi global",
            "newest compatible release",
            "Cargo with `--locked` and an exact version",
            "Cargo.lock",
            "device-owned binaries",
            "~/.agents/BIOXAI_MODELS.md",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, text)

    def test_bioxai_model_guide_covers_training_loading_and_evaluation(self):
        guide = (SOURCE / "deployment/agent-payload/BIOXAI_MODELS.md").read_text()
        text = " ".join(guide.split())
        self.assertLess(len(guide.splitlines()), 120)
        for rule in (
            "newest compatible dependency",
            "project environments",
            'layers["counts"]',
            "SCVI.setup_anndata",
            "adata.raw.X",
            "out-of-vocabulary rates",
            "disjoint splits",
            "bounded batch",
            "Transformers Trainer",
            "PEFT",
            "Lightning",
            "one-device correctness",
            "annbatch.Loader",
            "DataCollatorWithPadding",
            "DataCollatorWithFlattening",
            "pack_padded_sequence",
            "TranscriptFormer",
            "STACK",
            "Evo 2",
            "compatibility-review candidates",
            "managed skill only after",
            "scib-metrics",
            "unintegrated baseline",
            "held-out ELBO",
            "SHAP only after predictive validation",
            "split IDs",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, text)
        targets = (SOURCE / "deployment/agent-payload/targets.tsv").read_text().splitlines()
        self.assertIn("file|BIOXAI_MODELS.md|.agents/BIOXAI_MODELS.md", targets)

    def test_bioxai_guides_route_focused_high_performance_additions(self):
        guide = (SOURCE / "deployment/agent-payload/BIOXAI.md").read_text()
        self.assertIn("### Additional library routes", guide)
        section = guide.split("### Additional library routes", 1)[1].split("\n## ", 1)[0]
        text = " ".join(section.split())
        for route in ("cyvcf2", "minibwa", "moscot", "Unsloth"):
            with self.subTest(route=route):
                self.assertIn(route, section)
        self.assertIn("semantic parity", section)
        self.assertIn("peak RSS", section)
        self.assertIn("not inference serving", text)
        self.assertIn("docs/BIOXAI_LIBRARY_SCAN.md", section)
        for excluded in ("vLLM", "SGLang", "FlashInfer", "TensorRT-LLM",
                         "llama.cpp", "ONNX Runtime", "OpenVINO"):
            with self.subTest(excluded=excluded):
                self.assertNotIn(excluded, section)
        model = " ".join((SOURCE / "deployment/agent-payload/BIOXAI_MODELS.md").read_text().split())
        for rule in ("Unsloth", "moscot"):
            with self.subTest(rule=rule):
                self.assertIn(rule, model)
        for excluded in ("vLLM", "SGLang", "FlashInfer"):
            with self.subTest(excluded=excluded):
                self.assertNotIn(excluded, model)
        scan = (SOURCE / "docs/BIOXAI_LIBRARY_SCAN.md").read_text()
        self.assertIn("Evidence reviewed through **2026-12-17**", scan)
        for heading in ("## Genomics", "## Single-cell",
                        "## Transformers and deep learning: design and training",
                        "## Maintenance evidence at the cutoff",
                        "## Unresolved questions"):
            with self.subTest(heading=heading):
                self.assertIn(heading, scan)
        for name in ("cyvcf2", "minibwa", "moscot", "Unsloth"):
            with self.subTest(name=name):
                self.assertIn(name, scan)
        self.assertNotIn("vLLM", scan)
        self.assertNotIn("SGLang", scan)
        self.assertIn("docs/BIOXAI_LIBRARY_SCAN.md", (SOURCE / "README.md").read_text())

    def test_shared_instructions_name_the_preferred_workflows(self):
        block = (SOURCE / "deployment/agent-payload/AGENTS.md").read_text()
        self.assertIn("## Preferred workflows", block)
        self.assertIn("rsync -a -- source/ destination/", block)
        self.assertIn("omit `--delete` unless an exact mirror sync is required", block)
        self.assertIn("prefer over `cp`", block)
        section = block.split("## Preferred workflows", 1)[1].split("\n## ", 1)[0]
        for area, choice in (
            ("Engineering and productivity method", "mattpocock"),
            ("Pane, agent, and workspace control inside a Herdr pane", "Herdr"),
            ("Worktrees", "Worktrunk"),
            ("Shell output", "RTK"),
        ):
            with self.subTest(choice=choice):
                self.assertIn(area, section)
                self.assertIn(choice, section)
        # The section routes to the detailed rules instead of repeating them.
        for detail in ("~/.agents/RTK.md", "rtk git status", "herdr pane split", "wt switch"):
            self.assertNotIn(detail, section)
        self.assertLess(len(section.splitlines()), 20)
        for heading in ("## Skills", "## RTK", "## Worktree persistence", "## Worktree hygiene"):
            self.assertIn(heading, block)

    def test_engineering_guide_covers_language_jobs_and_memory_rules(self):
        guide = (SOURCE / "deployment/agent-payload/ENGINEERING.md").read_text()
        for rule in (
            "Apply this selection in every repository",
            "Agent procedure for combined uv and Pixi projects",
            "A sibling worktree never creates `.venv` or `.pixi`",
            "pixi_manifest",
            "preserving that interpreter",
            "uv run --locked",
            "uv sync --locked",
            "A `pyproject.toml` project uses uv",
            "UV_PROJECT_ENVIRONMENT",
            "pixi run --manifest-path",
            "DOTFILES_JOB_PIXI_MANIFEST",
            "Pixi supplies tools or system libraries",
            "Pixi binaries remain in Pixi's environment",
            "pixi shell-hook",
            "Do not add Pixi's",
            "Keep one Rust toolchain owner",
            "mixed PyO3 project",
            "DOTFILES_JOB_MAIN_ROOT",
            "DOTFILES_JOB_VENV",
            "instead of selecting a system Python",
            "Never fall back to `/opt/conda`",
            "cargo check",
            "cargo test",
            "cargo clippy",
            "warnings denied",
            "Python::detach",
            "maturin build --release",
            "dotfiles-dev-check python",
            "dotfiles-dev-check rust",
            "dotfiles-dev-check status python",
            "dotfiles-dev-check status rust",
            "dotfiles-dev-check github-actions",
            "actionlint",
            "t9k-run-job --no-wait",
            "DOTFILES_JOB_ENV_ROOT",
            "DOTFILES_JOB_LINK_HOME",
            "--skip-privileged",
            "requests small",
            "watchexec",
            "Continue independent unfinished work",
            "cgroup_memory_file_bytes",
            "cgroup_memory_headroom_bytes",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, guide)

    def test_delegation_instructions_describe_model_role_policy(self):
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        destinations = [destination for kind, _, destination in self.payload_targets()
                        if kind == "block"]
        for relative in destinations:
            path = self.home / relative
            with self.subTest(destination=relative):
                block = self.managed_instruction_block(path.read_text())
                self.assertIn("## Cross-agent delegation", block)
                section = block.split("## Cross-agent delegation", 1)[1].split("\n## ", 1)[0]
                # A workhorse takes the bounded task; the advisor keeps the
                # intelligent-heavy planning and supervision.
                self.assertIn("workhorse", section)
                self.assertIn("advisor", section)
                self.assertIn("planning", section)
                self.assertIn("supervision", section)
                self.assertIn("no stronger", section)
                self.assertIn("inheritance", section)
                self.assertIn("configured default", section)
                self.assertIn("do not delegate", section)
                self.assertNotIn("the same client with its configured default", section)
                self.assertNotIn("Use each client's configured default model", section)

    def test_supervision_policy_states_the_checkpoints_once(self):
        block = (SOURCE / "deployment/agent-payload/AGENTS.md").read_text()
        section = block.split("## Supervision", 1)[1].split("\n## ", 1)[0]
        self.assertIn("executor", section)
        for checkpoint in (
            "Before committing to a plan that touches more than one file.",
            "Before declaring a change verified.",
            "When a gate fails twice.",
        ):
            self.assertIn(checkpoint, section)
        self.assertIn("review to act on rather than a command", section)
        self.assertIn("Never\nconsult the supervisor about a supervisor answer", section)
        self.assertIn("Reuse a native advisor's verdict", section)
        self.assertIn("Handle small routine", section)
        # The policy names no client and no model: each client's own wiring
        # supplies the routes, so the sentence stays true without supervision.
        self.assertNotRegex(section, r"\b(OpenCode|Codex|Claude|Kimi|Qoder|MiniMax|Pi|DSH)\b")
        self.assertNotIn("group/", section)

    def test_supervision_policy_reaches_every_client_once(self):
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        destinations = [destination for kind, _, destination in self.payload_targets()
                        if kind == "block"]
        self.assertTrue(destinations)
        for relative in destinations:
            with self.subTest(destination=relative):
                block = self.managed_instruction_block((self.home / relative).read_text())
                self.assertEqual(block.count("## Supervision"), 1)

    def test_pstack_model_roles_reach_every_client_once(self):
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        destinations = [destination for kind, _, destination in self.payload_targets()
                        if kind == "block"]
        for relative in destinations:
            with self.subTest(destination=relative):
                block = self.managed_instruction_block((self.home / relative).read_text())
                self.assertEqual(block.count("## pstack model roles"), 1)
                roles = " ".join(block.split("## pstack model roles", 1)[1].split("\n## ", 1)[0].split())
                self.assertIn("`dotfiles-magpie routes <client>` shows declared routes", roles)
                self.assertIn("`dotfiles-magpie status` verifies live wiring", roles)
                self.assertIn("Use the parent model when the supervisor is unavailable or unverified.", roles)
                self.assertIn("Never pass a Cursor slug.", roles)
                self.assertNotIn("group/", roles)

    def test_agent_definitions_follow_the_skill_ownership_rules(self):
        # The tracked catalog is read-only in a test, so one source copy carries
        # the new kind: an enabled client and a gated one.
        source = self.root / "source"
        shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        definitions = source / "deployment/agent-payload/agent-definitions/claude"
        gated = source / "deployment/agent-payload/agent-definitions/kimi"
        definitions.mkdir(parents=True)
        gated.mkdir(parents=True)
        (definitions / "supervisor.md").write_text("---\nname: supervisor\n---\nfirst\n")
        (gated / "supervisor.md").write_text("---\nname: supervisor\n---\nfirst\n")
        with (source / "deployment/agent-payload/targets.tsv").open("a") as handle:
            handle.write("agent-def|agent-definitions/claude|.claude/agents\n"
                         "agent-def|agent-definitions/kimi|.kimi-code/agents\n")
        inventory = self.home / ".local/state/dotfiles/managed-agent-definitions.tsv"
        target = self.home / ".claude/agents/supervisor.md"

        result = self.deploy("--agents", "none", source=source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(), "---\nname: supervisor\n---\nfirst\n")
        self.assertFalse((self.home / ".kimi-code/agents/supervisor.md").exists(),
                         "a gated client gets no definition file")
        self.assertIn("supervisor.md|.claude/agents", inventory.read_text())

        # An entry the deployment recorded is replaced as a unit, and the
        # replaced bytes stay recoverable.
        (definitions / "supervisor.md").write_text("---\nname: supervisor\n---\nsecond\n")
        result = self.deploy("--agents", "none", source=source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(), "---\nname: supervisor\n---\nsecond\n")
        batch = next((self.home / ".local/state/dotfiles/agent-definitions").iterdir())
        recovered = [row.split("|")[2] for row in (batch / "restore.tsv").read_text().splitlines()
                     if not row.startswith("#")]
        self.assertEqual([Path(row).read_text() for row in recovered],
                         ["---\nname: supervisor\n---\nfirst\n"])

        # Unchanged bytes keep the file and its modification time.
        before = target.stat().st_mtime_ns
        result = self.deploy("--agents", "none", source=source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.stat().st_mtime_ns, before)

        # A device file of the same name is preserved and reported.
        inventory.unlink()
        target.write_text("device bytes\n")
        result = self.deploy("--agents", "none", source=source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(), "device bytes\n")
        self.assertIn("preserved agent definition supervisor.md in .claude/agents", result.stderr)

    def test_the_codex_workhorse_definition_is_shipped(self):
        # The shipped catalog carries the codex agent-def target, and the
        # enabled supervision row lets the copier write the definition
        # whose model is the orchestrator row's worker route.
        self.assertIn("agent-def|agent-definitions/codex|.codex/agents",
                      (SOURCE / "deployment/agent-payload/targets.tsv").read_text().splitlines())
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        target = self.home / ".codex/agents/workhorse.toml"
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(),
                         (SOURCE / "deployment/agent-payload/agent-definitions/codex/workhorse.toml").read_text())
        if tomllib is not None:
            data = tomllib.loads(target.read_text())
            self.assertEqual(data["name"], "workhorse")
            self.assertEqual(data["model"], "group/workhorse")
        inventory = self.home / ".local/state/dotfiles/managed-agent-definitions.tsv"
        self.assertIn("workhorse.toml|.codex/agents", inventory.read_text())

    def test_a_managed_codex_definition_the_source_retired_is_recovered(self):
        old = self.home / ".codex/agents/supervisor.toml"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text("previous supervisor bytes\n")
        inventory = self.home / ".local/state/dotfiles/managed-agent-definitions.tsv"
        inventory.parent.mkdir(parents=True, exist_ok=True)
        inventory.write_text("# name|root\nsupervisor.toml|.codex/agents\n")
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(old.exists())
        self.assertIn("retired managed agent definition supervisor.toml from .codex/agents",
                      result.stderr)
        recovered = list((self.home / ".local/state/dotfiles/agent-definitions").rglob(
            "supervisor.toml"))
        self.assertEqual([path.read_text() for path in recovered], ["previous supervisor bytes\n"])
        self.assertTrue((self.home / ".codex/agents/workhorse.toml").is_file())
        text = inventory.read_text()
        self.assertIn("workhorse.toml|.codex/agents", text)
        self.assertNotIn("supervisor.toml", text)

    def test_rtk_stays_instruction_only(self):
        catalog = (SOURCE / "deployment/skills.tsv").read_text().splitlines()
        names = {line.split("|")[0] for line in catalog if line and not line.startswith("#")}
        self.assertNotIn("rtk", names, "RTK is an instruction, not a catalog skill")
        self.assertIn("file|RTK.md|.agents/RTK.md",
                      (SOURCE / "deployment/agent-payload/targets.tsv").read_text().splitlines())
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rtk", (self.home / ".agents/RTK.md").read_text())
        for root in (".agents/skills", ".claude/skills", ".minimax/skills"):
            self.assertFalse((self.home / root / "rtk").exists(), root)
        block = (self.home / ".agents/AGENTS.md").read_text()
        self.assertIn("## RTK", block)
        preferred = block.split("## Preferred workflows", 1)[1].split("\n## ", 1)[0]
        self.assertIn("Shell output", preferred)
        self.assertIn("RTK", preferred)

    def test_every_client_instruction_file_carries_the_current_block(self):
        targets = self.payload_targets()
        destinations = [destination for kind, _, destination in targets if kind == "block"]
        prefix = b"# Device instructions\r\n\r\n"
        suffix = b"\n\nKeep this device note.\n\n"
        for relative in destinations:
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(prefix + b"<!-- DOTFILES_AGENT_START -->\nstale\n<!-- DOTFILES_AGENT_END -->" + suffix)
        retired = [destination for kind, _, destination in targets if kind == "retire"]
        self.assertEqual(retired, [".kimi-code/AGENTS.md"])
        stale = self.home / retired[0]
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text("<!-- DOTFILES_AGENT_START -->\nstale managed body\n<!-- DOTFILES_AGENT_END -->\n")
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(stale.exists(), "the retired Kimi instruction file must stay absent")
        for kind, source, destination in targets:
            if kind == "file":
                installed = self.home / destination
                self.assertFalse(installed.is_symlink(), destination)
                self.assertEqual(installed.read_bytes(), (SOURCE / "deployment/agent-payload" / source).read_bytes())
        expected_destinations = {
            ".agents/AGENTS.md", ".codex/AGENTS.md", ".claude/CLAUDE.md",
            ".pi/agent/AGENTS.md", ".config/opencode/AGENTS.md",
            ".minimax/AGENTS.md", ".qoder/AGENTS.md",
        }
        self.assertEqual(len(destinations), len(expected_destinations))
        self.assertEqual(set(destinations), expected_destinations)
        expected = self.expected_instruction_block()
        for relative in destinations:
            path = self.home / relative
            with self.subTest(destination=relative):
                self.assertTrue(path.is_file(), relative)
                raw = path.read_bytes()
                self.assertTrue(raw.startswith(prefix + b"<!-- DOTFILES_AGENT_START -->"), relative)
                self.assertTrue(raw.endswith(b"<!-- DOTFILES_AGENT_END -->" + suffix), relative)
                block = self.managed_instruction_block(path.read_text())
                self.assertEqual(block, expected, relative)
                self.assertIn("## Preferred workflows", block)
                for choice in ("mattpocock", "Herdr", "Worktrunk", "RTK"):
                    self.assertIn(choice, block)

    def test_malformed_instruction_markers_preserve_device_bytes(self):
        target = self.root / "rules.md"
        start = "<!-- DOTFILES_AGENT_START -->"
        end = "<!-- DOTFILES_AGENT_END -->"
        for action in ('payload_write_instruction_block "$2" new "$3" "$4"', 'payload_retire_block "$2"'):
            for markers in (start, end, end + start, start + start + end,
                            start + end + end, end + start + end):
                with self.subTest(action=action, markers=markers):
                    original = f"Local rule\n{markers}\nKeep my notes.\n".encode()
                    target.write_bytes(original)
                    result = subprocess.run(
                        ["/bin/bash", "-c", 'fail() { echo "$*" >&2; exit 1; }; source "$1"; ' + action,
                         "test", SOURCE / "deployment/payload.sh", target, start, end],
                        capture_output=True, text=True, timeout=10, env=self.env,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("managed instruction", result.stderr)
                    self.assertEqual(target.read_bytes(), original)

    def test_disabled_skills_are_quarantined_and_not_restored_from_an_override(self):
        old = self.home / ".agents/skills/pubmed-database/SKILL.md"
        old.parent.mkdir(parents=True)
        old.write_text("preserve disabled device bytes\n")
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(old.exists())
        backups = list((self.home / ".local/state/dotfiles/disabled-integrations").glob(
            "skills.*/.agents/skills/pubmed-database/SKILL.md"))
        self.assertEqual([p.read_text() for p in backups], ["preserve disabled device bytes\n"])
        self.assertTrue((self.home / ".agents/skills/tdd/SKILL.md").is_file())
        again = self.deploy("--agents", "none")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertFalse(old.exists())
        state = self.home / ".local/state/dotfiles/disabled-integrations"
        self.assertEqual(len(list(state.glob("skills.*"))), 1)

    def test_symlinked_device_discovery_root_is_preserved(self):
        outside = self.root / "outside-skills"
        linked = outside / "pubmed-database/SKILL.md"
        linked.parent.mkdir(parents=True)
        linked.write_text("linked device bytes\n")
        qoder = self.home / ".qoder/skills"
        qoder.parent.mkdir(parents=True)
        qoder.symlink_to(outside, target_is_directory=True)
        real = self.home / ".codex/skills/pubmed-database/SKILL.md"
        real.parent.mkdir(parents=True)
        real.write_text("real device bytes\n")

        result = self.deploy("--agents", "none")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(qoder.is_symlink())
        self.assertEqual(linked.read_text(), "linked device bytes\n")
        self.assertFalse(real.exists())
        backups = list((self.home / ".local/state/dotfiles/disabled-integrations").glob(
            "skills.*/.codex/skills/pubmed-database/SKILL.md"))
        self.assertEqual([p.read_text() for p in backups], ["real device bytes\n"])

    def test_platform_overlay_replaces_only_the_managed_instruction_block(self):
        target = self.home / ".claude/CLAUDE.md"
        target.parent.mkdir(parents=True)
        target.write_text("# Device prefix\n\nKeep this text.\n")
        with mock.patch.dict(os.environ, {"DOTFILES_TEST_PLATFORM": "macos"}):
            result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        macos = target.read_text()
        self.assertIn("Keep this text.", macos)
        self.assertIn("## macOS specifics", macos)
        self.assertIn("gtimeout", macos)
        self.assertNotIn("## Linux specifics", macos)
        with mock.patch.dict(os.environ, {"DOTFILES_TEST_PLATFORM": "linux"}):
            result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        linux = target.read_text()
        self.assertIn("Keep this text.", linux)
        self.assertIn("## Linux specifics", linux)
        self.assertIn("`sed -i`", linux)
        self.assertNotIn("## macOS specifics", linux)
        self.assertEqual(linux.count("<!-- DOTFILES_AGENT_START -->"), 1)
        self.assertEqual(linux.count("<!-- DOTFILES_AGENT_END -->"), 1)

    def test_repeat_deployment_preserves_unrelated_instructions_skills_and_local_state(self):
        instructions = self.home / ".claude/CLAUDE.md"
        instructions.parent.mkdir(parents=True)
        custom = "# Device rules\n\nKeep my existing instruction text.\n"
        instructions.write_text(custom)
        existing = {
            ".codex/skills/.system/skill-creator/SKILL.md": "builtin skill\n",
            ".agents/skills/device-skill/SKILL.md": "local skill\n",
            ".claude/skills/device-skill/SKILL.md": "local Claude skill\n",
            ".agents/skills/tdd/device-note.md": "my supplementary note\n",
            ".codex/auth.json": '{"synthetic-device-only":"untouched"}\n',
            ".pi/agent/trust.json": '{"synthetic-project":true}\n',
        }
        for relative, content in existing.items():
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        first = self.deploy()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertTrue(instructions.read_text().startswith(custom))
        self.assertEqual(instructions.read_text().count("<!-- DOTFILES_AGENT_START -->"), 1)
        for relative, content in existing.items():
            self.assertEqual((self.home / relative).read_text(), content)
        before = {p.relative_to(self.home): (p.read_bytes(), p.stat().st_mode & 0o777)
                  for p in self.home.rglob("*") if p.is_file()}
        second = self.deploy()
        self.assertEqual(second.returncode, 0, second.stderr)
        after = {p.relative_to(self.home): (p.read_bytes(), p.stat().st_mode & 0o777)
                 for p in self.home.rglob("*") if p.is_file()}
        before.pop(Path(".config/chezmoi/chezmoistate.boltdb"), None)
        after.pop(Path(".config/chezmoi/chezmoistate.boltdb"), None)
        self.assertEqual(before, after)

    def test_retired_kimi_block_is_removed_preserving_device_text(self):
        path = self.home / ".kimi-code/AGENTS.md"
        path.parent.mkdir(parents=True)
        path.write_text("# Device Kimi rules\n\n"
                        "<!-- DOTFILES_AGENT_START -->\nold managed body\n"
                        "<!-- DOTFILES_AGENT_END -->\n\nkeep this device line\n")
        first = self.deploy()
        self.assertEqual(first.returncode, 0, first.stderr)
        text = path.read_text()
        self.assertNotIn("old managed body", text)
        self.assertNotIn("DOTFILES_AGENT_START", text)
        self.assertIn("# Device Kimi rules", text)
        self.assertIn("keep this device line", text)
        second = self.deploy()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(path.read_text(), text)

        empty = self.home / ".kimi-code/AGENTS.md"
        empty.write_text("<!-- DOTFILES_AGENT_START -->\nonly ours\n<!-- DOTFILES_AGENT_END -->\n")
        third = self.deploy()
        self.assertEqual(third.returncode, 0, third.stderr)
        self.assertFalse(empty.exists(), "an empty retired file must be removed")

    def test_payload_refuses_a_symlinked_destination_before_writing(self):
        outside = self.root / "outside"
        outside.mkdir()
        sentinel = outside / "untouched"
        sentinel.write_text("another device\n")
        # The deployment writes to these destinations itself, so a symlink
        # there refuses the deployment.
        for relative in (".agents", ".codex/AGENTS.md"):
            with self.subTest(relative=relative):
                self.home = self.root / relative.replace("/", "-").replace(".", "")
                escape = self.home / relative
                escape.parent.mkdir(parents=True, exist_ok=True)
                escape.symlink_to(outside, target_is_directory=True)
                result = self.deploy()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("symlink", result.stderr)
                self.assertEqual(list(outside.iterdir()), [sentinel])
                self.assertEqual(sentinel.read_text(), "another device\n")

    def test_payload_never_writes_through_a_nested_destination_symlink(self):
        outside = self.root / "outside"
        outside.mkdir()
        sentinel = outside / "untouched"
        sentinel.write_text("another device\n")
        # A symlink inside a skill destination belongs to the device. The
        # deployment preserves the entry, reports the collision, and never
        # copies through the link.
        for relative in (".agents/skills/tdd/resources", ".claude/skills/tdd/SKILL.md"):
            with self.subTest(relative=relative):
                self.home = self.root / relative.replace("/", "-").replace(".", "")
                escape = self.home / relative
                escape.parent.mkdir(parents=True, exist_ok=True)
                escape.symlink_to(outside, target_is_directory=True)
                result = self.deploy()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("preserved skill tdd", result.stderr)
                self.assertEqual(list(outside.iterdir()), [sentinel])
                self.assertEqual(sentinel.read_text(), "another device\n")

    def test_rendered_agent_credentials_are_literal_data(self):
        if tomllib is None:
            self.skipTest("literal TOML verification needs Python 3.11+; the managed Python includes it")
        literal = 'synthetic "quote" \\ backslash\n$dollar `backtick` $(touch SHOULD_NOT_EXIST)\tend'
        environment = dict(self.env, GLM_API_TOKEN=literal, KIMI_API_KEY=literal,
                           GLM_BASE_URL=literal)
        result = self.deploy(env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        claude = json.loads((self.home / ".claude/settings.json").read_text())
        # The gateway wiring belongs to the magpie step's migration merge; a
        # partial apply on any platform leaves the client off the gateway.
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", claude["env"])
        self.assertNotIn("ANTHROPIC_BASE_URL", claude["env"])
        kimi = tomllib.loads((self.home / ".kimi-code/config.toml").read_text())
        self.assertEqual(kimi["providers"]["managed:kimi-code"]["api_key"], literal)
        self.assertEqual(kimi["services"]["moonshot_search"]["api_key"], literal)
        self.assertEqual(kimi["services"]["moonshot_fetch"]["api_key"], literal)
        self.assertFalse((SOURCE / "SHOULD_NOT_EXIST").exists())
        self.assertFalse((self.home / "SHOULD_NOT_EXIST").exists())

    def test_pinned_opencode_discovers_skills_without_a_model_request(self):
        opencode = os.environ.get("DOTFILES_TEST_OPENCODE")
        if not opencode:
            self.skipTest("requires the pinned OpenCode CLI")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        verify_opencode_discovery(self, opencode, self.diagnostic_env(), self.expected_skills)

    def test_pinned_codex_reads_shared_instructions_and_automatic_skills(self):
        codex = os.environ.get("DOTFILES_TEST_CODEX")
        if not codex:
            self.skipTest("requires the pinned Codex CLI")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        verify_codex_discovery(self, codex, self.diagnostic_env())

    def test_pinned_pi_resource_loader_reads_the_full_library_and_global_instructions(self):
        module = os.environ.get("DOTFILES_TEST_PI_MODULE")
        node = os.environ.get("DOTFILES_TEST_NODE")
        if not module or not node:
            self.skipTest("requires the pinned Pi SDK module and managed Node")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        verify_pi_discovery(self, node, module, self.diagnostic_env(), self.expected_skills)

    def test_skill_resource_names_are_copied_verbatim_without_hook_execution(self):
        source = self.root / "source"
        shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        resources = self.skills_fixture / "tdd/resources"
        resources.mkdir(parents=True, exist_ok=True)
        hook = resources / "run_once_payload.sh"
        hook.write_text('#!/bin/sh\nprintf executed > "$HOME/PAYLOAD_EXECUTED"\n')
        hook.chmod(0o755)
        template = resources / "dot_literal.tmpl"
        template.write_text("{{ unclosed template is literal skill reference material\n")
        result = self.deploy(source=source)
        self.assertEqual(result.returncode, 0, result.stderr)
        for root in (".agents/skills", ".claude/skills"):
            copied = self.home / root / "tdd/resources"
            self.assertEqual((copied / hook.name).read_bytes(), hook.read_bytes())
            self.assertEqual((copied / template.name).read_bytes(), template.read_bytes())
            self.assertTrue((copied / hook.name).stat().st_mode & 0o111)
        self.assertFalse((self.home / "PAYLOAD_EXECUTED").exists())

    def test_pinned_claude_and_kimi_advertise_manual_and_automatic_skill_commands(self):
        binaries = {name: os.environ.get("DOTFILES_TEST_" + name.upper()) for name in ("claude", "kimi")}
        binaries = {name: binary for name, binary in binaries.items() if binary}
        if not binaries:
            self.skipTest("requires a pinned Claude or Kimi CLI")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        verify_command_catalogs(self, binaries, self.diagnostic_env(), self.expected_skills, self.disabled_skills)


if __name__ == "__main__":
    unittest.main()
