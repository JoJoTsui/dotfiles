"""Exercise the native bootstrap command against disposable homes, offline."""

import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from fixtures.skills import STATIC_LIBRARY
from pins import agent_default_pin, common_pin

SOURCE = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
CHEZMOI = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
AGENT_TOOLS = {"codex", "worktrunk", "herdr", "graphify"}


class BootstrapModes(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory(prefix="modes-"))
        root = Path(temporary)
        self.home = root / "new device"
        self.config = self.home / ".config/chezmoi/chezmoi.toml"
        runtime = root / "caller"
        runtime.mkdir()
        keep = (
            "PATH",
            "SystemRoot",
            "ComSpec",
            "PATHEXT",
            "ProgramFiles",
            "ProgramFiles(x86)",
            "WINDIR",
            "PROCESSOR_ARCHITECTURE",
        )
        self.env = {key: os.environ[key] for key in keep if key in os.environ}
        self.env.update(
            HOME=str(runtime),
            USERPROFILE=str(runtime),
            APPDATA=str(runtime / "roaming"),
            LOCALAPPDATA=str(runtime / "local"),
            TEMP=str(runtime),
            TMP=str(runtime),
            DOTFILES_CHEZMOI_BIN=CHEZMOI or "",
            DOTFILES_SKILLS_DIR=str(STATIC_LIBRARY),
            DOTFILES_PIXI_BIN=str(runtime / "unexpected-installer"),
        )

    def invoke(self, *args, reject=False):
        if WINDOWS:
            command = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                SOURCE / "bootstrap.ps1",
                "-TargetHome",
                self.home,
            ]
            args = [
                "-" + arg[2:].title().replace("-", "") if arg.startswith("--") else arg
                for arg in args
            ]
        else:
            command = ["bash", SOURCE / "bootstrap.sh", "--home", self.home]
        result = subprocess.run(
            [*command, *args],
            cwd=SOURCE,
            env=self.env,
            check=False,
            text=True,
            capture_output=True,
            timeout=180,
        )
        if reject:
            self.assertNotEqual(result.returncode, 0, args)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def plan(self, *args):
        return json.loads(self.invoke("--plan", *args))

    def test_starter_plans_one_client_and_its_runtime_without_creating_a_home(self):
        self.env["DOTFILES_AGENTS"] = "all"
        for name in ("pi", "opencode"):
            with self.subTest(starter=name):
                plan = self.plan("--starter", name)
                self.assertEqual(plan["starter"], name)
                self.assertEqual(plan["agents"], [name])
                self.assertEqual([p["name"] for p in plan["agentPackages"]], [name])
                self.assertEqual(
                    plan["steps"],
                    [
                        "install-managers",
                        "install-starter-runtime",
                        "prepare-agent-update",
                        "install-agents",
                    ],
                )
                self.assertIn(name, plan["tools"])
                unrelated = {"codex", "codegraph", "fast-anything", "pnpm", "nu"}
                self.assertFalse(unrelated.intersection(plan["tools"]))
                if WINDOWS:
                    assets = {row["name"]: row["target"] for row in plan["exceptions"]}
                    self.assertEqual(
                        assets["bun"], ".local/share/dotfiles/starter/bin/bun.exe"
                    )
                self.assertFalse(self.home.exists())

    @unittest.skipUnless(WINDOWS, "Dot mail uses the Windows app-server transport")
    def test_dot_mail_plans_only_the_frozen_transport_and_its_runtimes(self):
        self.env.update(DOTFILES_AGENTS="all", DOTFILES_BUNDLES="desktop")
        plan = self.plan("--starter", "dot-mail")
        self.assertEqual(plan["starter"], "dot-mail")
        self.assertEqual(plan["agents"], [])
        self.assertEqual(plan["bundles"], [])
        self.assertFalse(plan["magpie"]["cli"])
        self.assertCountEqual(plan["tools"], ["node", "bun", "pixi"])
        self.assertEqual([p["environment"] for p in plan["packages"]], ["nodejs"])
        self.assertEqual([p["name"] for p in plan["exceptions"]], ["bun"])
        self.assertEqual(
            [r["component"] for r in plan["releases"]["components"]], ["pixi"]
        )
        self.assertEqual(
            plan["steps"],
            ["install-managers", "install-starter-runtime", "install-agents"],
        )
        (package,) = plan["agentPackages"]
        self.assertEqual(package["name"], "codex")
        self.assertEqual(package["provider"], "bun")
        self.assertEqual(package["package"], "@openai/codex")
        self.assertEqual(package["version"], agent_default_pin("codex"))
        self.assertEqual(package["lock"], "deployment/agents/codex/bun.lock")
        self.assertEqual(
            package["entry"],
            ".bun/managed/codex/node_modules/@openai/codex/bin/codex.js",
        )
        self.assertEqual(package["commands"], [])
        self.assertIsNone(package["herdr"])
        self.assertFalse(self.home.exists())

    @unittest.skipUnless(WINDOWS, "requires native Windows command scripts")
    def test_dot_mail_repairs_the_package_without_managing_the_client(self):
        runtime = Path(self.env["HOME"])
        bun, node = runtime / "bun.cmd", runtime / "node.cmd"
        self.env.update(
            DOTFILES_BUN_BIN=str(bun),
            DOTFILES_NODE_BIN=str(node),
            DOTFILES_CHEZMOI_BIN=str(runtime / "unexpected-chezmoi"),
            DOTFILES_MIRROR="upstream",
        )
        bun.write_text(
            rf"""@echo off
if "%~1"=="--version" (echo {common_pin("bun")}& exit /b 0)
if not "%~1 %~2 %~4"=="install --cwd --frozen-lockfile" exit /b 2
if not exist "%~3\bun.lock" exit /b 3
set "packages=%~3\node_modules\@openai"
if not exist "%packages%\codex\bin" mkdir "%packages%\codex\bin"
echo {{"bin":{{"codex":"bin/codex.js"}}}}> "%packages%\codex\package.json"
echo fixture> "%packages%\codex\bin\codex.js"
if not "%~5"=="--force" exit /b 0
mkdir "%packages%\codex-win32-x64"
echo fixture> "%packages%\codex-win32-x64\package.json"
"""
        )
        node.write_text(
            rf"""@echo off
if "%~1"=="--version" (echo v{common_pin("nodejs")}& exit /b 0)
if not "%~1"=="%USERPROFILE%\.bun\managed\codex\node_modules\@openai\codex\bin\codex.js" exit /b 4
if not "%~2"=="--version" exit /b 5
if not exist "%~dp1..\..\codex-win32-x64\package.json" exit /b 6
if not exist "%CODEX_HOME%\" exit /b 7
if /i "%CODEX_HOME%"=="%USERPROFILE%\.codex" exit /b 8
echo WARNING: Codex cannot create helper binaries in a temporary directory. 1>&2
echo codex-cli %FIXTURE_CODEX_VERSION%
"""
        )
        self.env["FIXTURE_CODEX_VERSION"] = agent_default_pin("codex")
        keep = (
            ".local/bin/codex.cmd",
            ".bun/bin/codex",
            ".codex/config.toml",
            ".config/chezmoi/chezmoi.toml",
            ".local/state/dotfiles/agents.lock.tsv",
        )
        for relative in keep:
            path = self.home / relative
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"device-owned\n")
        self.assertCountEqual(
            self.plan("--starter", "dot-mail")["tools"], ["bun", "node"]
        )
        result = self.invoke("--starter", "dot-mail")
        self.assertNotIn("Launch with", result)
        project = self.home / ".bun/managed/codex"
        for filename in ("package.json", "bun.lock"):
            self.assertEqual(
                (project / filename).read_bytes(),
                (SOURCE / "deployment/agents/codex" / filename).read_bytes(),
            )
        packages = project / "node_modules/@openai"
        self.assertTrue((packages / "codex/bin/codex.js").is_file())
        self.assertTrue((packages / "codex-win32-x64/package.json").is_file())
        for relative in keep:
            self.assertEqual((self.home / relative).read_bytes(), b"device-owned\n")
        for relative in (".local/bin/codex", ".bun/bin/codex.cmd", ".agents", ".pixi"):
            self.assertFalse((self.home / relative).exists(), relative)

        self.home = self.home.parent / "wrong package"
        self.env["FIXTURE_CODEX_VERSION"] = "0.0.0"
        error = self.invoke("--starter", "dot-mail", reject=True)
        self.assertIn("pinned Codex package", error)
        for relative in (*keep, ".codex", ".local/bin", ".bun/bin"):
            self.assertFalse((self.home / relative).exists(), relative)

    @unittest.skipUnless(WINDOWS and CHEZMOI, "requires native Windows and Chezmoi")
    def test_wrong_shared_runtime_versions_request_a_private_install(self):
        # A real executable with a different version. The missing Pixi
        # override stops the install before any package download.
        tar = Path(self.env["SystemRoot"]) / "System32/tar.exe"
        if not tar.is_file():
            self.skipTest("requires Windows tar")
        files = [self.home / p for p in (".pixi/bin/node.exe", ".bun/bin/bun.exe")]
        for file in files:
            file.parent.mkdir(parents=True)
            shutil.copyfile(tar, file)
        self.assertNotIn("pixi", self.plan("--starter", "opencode")["tools"])
        error = self.invoke("--starter", "opencode", reject=True)
        self.assertIn("Pixi override", error)
        for file in files:
            self.assertEqual(file.read_bytes(), tar.read_bytes())
        self.assertFalse(self.config.exists())

    @unittest.skipUnless(WINDOWS, "Pixi uses hard-linked launchers on Windows")
    def test_starter_reuses_only_the_pixi_node_hard_link(self):
        for directory in (".pixi/bin", ".local/share/dotfiles/starter/bin"):
            with self.subTest(directory=directory):
                self.home = self.home.parent / directory.split("/")[-2]
                binary = self.home / directory / "node.exe"
                trampoline = binary.parent / "trampoline_configuration/trampoline_bin"
                trampoline.parent.mkdir(parents=True)
                trampoline.write_bytes(b"a plan must never run this file")
                binary.hardlink_to(trampoline)
                self.assertNotIn("pixi", self.plan("--starter", "opencode")["tools"])
                binary.unlink()
                other = self.home / "unrelated.exe"
                other.write_bytes(b"device file")
                binary.hardlink_to(other)
                self.invoke("--starter", "opencode", "--plan", reject=True)
                self.assertEqual(other.read_bytes(), b"device file")

    def test_agent_free_full_plan_skips_even_the_independent_agent_tools(self):
        normal = self.plan("--agents", "none")
        self.assertIn("codex", {p["environment"] for p in normal["packages"]})
        self.assertIn("codegraph", {p["name"] for p in normal["agentPackages"]})

        plan = self.plan("--without-agents")
        self.assertTrue(plan["withoutAgents"])
        self.assertEqual(plan["agents"], [])
        self.assertEqual(plan["agentPackages"], [])
        common = {p["environment"] for p in plan["packages"]}
        self.assertIn("starship", common)
        self.assertFalse(common & AGENT_TOOLS)
        self.assertIn("install-common", plan["steps"])
        self.assertIn("prepare-shell", plan["steps"])
        for step in plan["steps"]:
            self.assertNotRegex(step, "agent|skill|magpie")
        self.assertFalse(self.home.exists())

    def test_invalid_modes_and_missing_incremental_state_write_nothing(self):
        for args in (
            ("--starter", "codex"),
            ("--starter", "dot-mail", "--agents", "codex"),
            ("--starter", "dot-mail", "--incremental"),
            ("--starter", "pi,opencode"),
            ("--starter", "pi", "--agents", "all"),
            ("--starter", "pi", "--skip-pixi-codex"),
            ("--skip-pixi-codex", "--agent-update"),
            ("--without-agents", "--agents", "pi"),
            ("--area", "git"),
            ("--incremental",),
        ):
            with self.subTest(args=args):
                self.invoke("--plan", *args, reject=True)
                self.assertFalse(self.home.exists())

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_skipping_the_pixi_fallback_preserves_the_codex_client_and_payload(self):
        normal = self.plan("--agents", "codex")
        reduced = self.plan("--agents", "codex", "--skip-pixi-codex")
        self.assertTrue(reduced["skipPixiCodex"])
        self.assertFalse(reduced["withoutAgents"])
        for key in ("agents", "agentPackages", "steps"):
            self.assertEqual(reduced[key], normal[key])
        self.assertIn("codex", {row["name"] for row in reduced["agentPackages"]})
        self.assertEqual(
            reduced["packages"],
            [p for p in normal["packages"] if p["environment"] != "codex"],
        )
        self.assertFalse(self.home.exists())
        self.invoke("--agents", "codex", "--skip-pixi-codex", "--apply-only")
        manifest = self.home / ".config/dotfiles/pixi-global.toml"
        managed = tomllib.loads(manifest.read_text(encoding="utf-8-sig"))["envs"]
        self.assertNotIn("codex", managed)
        self.assertIn("graphify", managed)
        self.assertTrue((self.home / ".codex/config.toml").is_file())
        self.assertTrue((self.home / ".agents/skills/tdd/SKILL.md").is_file())
        plan = self.plan("--incremental")
        self.assertTrue(plan["skipPixiCodex"])
        self.assertEqual(plan["packages"], reduced["packages"])
        self.assertEqual(plan["agentPackages"], reduced["agentPackages"])
        self.assertIn("codex", {p["environment"] for p in self.plan()["packages"]})

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_agent_free_reapply_keeps_the_profile_and_leaves_clients_untouched(self):
        profile = "windows-remote-compute" if WINDOWS else "t9k"
        self.env["DOTFILES_MIRROR"] = "upstream"
        self.env["DOTFILES_SKILLS_DIR"] = str(self.home / "missing library")
        self.env["KIMI_API_KEY"] = "unused-synthetic-input"
        self.invoke(
            "--without-agents",
            "--apply-only",
            "--profile",
            profile,
            "--bundles",
            "developer-portable",
        )
        for relative in (
            ".agents",
            ".claude",
            ".codex",
            ".pi",
            ".config/opencode",
            ".local/bin/dotfiles-agents",
            ".local/bin/dotfiles-agents.cmd",
            ".local/bin/dotfiles-wt-archive",
            ".local/state/dotfiles/managed-skills.tsv",
        ):
            self.assertFalse((self.home / relative).exists(), relative)
        manifest = self.home / ".config/dotfiles/pixi-global.toml"
        managed = tomllib.loads(manifest.read_text(encoding="utf-8-sig"))["envs"]
        self.assertIn("starship", managed)
        self.assertFalse(AGENT_TOOLS.intersection(managed))
        self.assertNotIn(b"unused-synthetic-input", self.config.read_bytes())
        config = self.config.read_bytes() + b"\n# preserved device comment\n"
        self.config.write_bytes(config)
        self.env.update(
            DOTFILES_ROLE="workstation",
            DOTFILES_BUNDLES="none",
            DOTFILES_MIRROR="tuna",
            DOTFILES_AGENTS="all",
        )
        restored = self.plan("--incremental")
        self.assertTrue(restored["incremental"])
        self.assertTrue(restored["withoutAgents"])
        self.assertEqual(restored["role"], "remote-compute")
        self.assertEqual(restored["bundles"], ["developer-portable"])
        self.assertEqual(restored["mirror"], "upstream")
        self.assertEqual(restored["agentPackages"], [])
        if not WINDOWS:
            self.assertTrue(restored["t9kJobs"])

        sentinels = {
            ".config/opencode/opencode.jsonc": b"{}",
            ".agents/skills/manual/SKILL.md": b"keep",
            ".local/state/dotfiles/managed-skills.tsv": b"manual|.agents/skills\n",
        }
        for relative, data in sentinels.items():
            path = self.home / relative
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)
        prompt = self.home / ".config/starship.toml"
        expected = prompt.read_bytes()
        prompt.unlink()
        self.invoke("--incremental", "--apply-only")
        self.assertEqual(prompt.read_bytes(), expected)
        self.assertEqual(self.config.read_bytes(), config)
        for relative, data in sentinels.items():
            self.assertEqual((self.home / relative).read_bytes(), data)

        self.env["DOTFILES_SKILLS_DIR"] = str(STATIC_LIBRARY)
        self.invoke("--incremental", "--agents", "pi", "--apply-only")
        restored = tomllib.loads(manifest.read_text(encoding="utf-8-sig"))["envs"]
        self.assertIn("codex", restored)
        self.assertTrue((self.home / ".pi/agent/settings.json").is_file())
        self.assertTrue(self.plan("--incremental")["withoutAgents"])
        self.assertEqual(self.config.read_bytes(), config)

    def test_older_profile_loads_but_bad_or_overridden_selections_are_rejected(self):
        platform = "windows" if WINDOWS else "linux"
        self.config.parent.mkdir(parents=True)
        saved = f"""mode = "copy"
[data]
    platform = "{platform}"
    role = "remote-compute"
    arch = "x86_64"
    t9kJobs = false
    mirror = "upstream"
    bundles = ["desktop","developer-portable"]
"""
        self.config.write_text(saved)
        plan = self.plan("--incremental")
        self.assertEqual(plan["profile"], f"{platform}-remote-compute")
        self.assertCountEqual(plan["bundles"], ["desktop", "developer-portable"])
        if not WINDOWS:
            self.assertFalse(plan["t9kJobs"])
        self.invoke("--incremental", "--plan", "--role", "workstation", reject=True)
        self.invoke("--incremental", "--plan", "--area", "../git", reject=True)
        for invalid in (
            saved.replace("desktop", "no-such-bundle"),
            saved.replace("false", "unchecked"),
            saved + 'role = "workstation"\n',
            saved + 'agentSelection = "$(exit 0)"\n',
        ):
            self.config.write_text(invalid)
            self.invoke("--incremental", "--plan", reject=True)
        self.assertFalse((self.home / ".local").exists())

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_scoped_refresh_repairs_only_the_requested_area(self):
        self.invoke("--apply-only", "--agents", "pi")
        self.env["DOTFILES_AGENTS"] = "all"
        self.assertEqual(self.plan("--incremental")["agents"], ["pi"])
        config = self.config.read_bytes()
        yazi = self.home / (
            "AppData/Roaming/yazi/config" if WINDOWS else ".config/yazi"
        )
        settings = yazi / "yazi.toml"
        settings.write_text("[mgr]\nshow_hidden = true\n")
        preview = yazi / "plugins/dotfiles-office.yazi/main.lua"
        prompt = self.home / ".config/starship.toml"
        git = self.home / ".gitconfig"
        skill = self.home / ".agents/skills/tdd/SKILL.md"
        skill.write_bytes(b"leave this copy alone")
        original = {p: p.read_bytes() for p in (git, prompt, preview)}
        for path in original:
            path.unlink()
        plan = self.plan("--incremental", "--area", "starship")
        self.assertEqual(plan["area"], "starship")
        self.assertEqual(plan["steps"], ["install-managers", "refresh-area"])
        self.assertFalse(prompt.exists())
        self.invoke("--incremental", "--area", "starship")
        self.assertEqual(prompt.read_bytes(), original[prompt])
        self.assertFalse(git.exists())
        self.assertFalse(preview.exists())
        self.invoke("--incremental", "--area", "git")
        self.assertEqual(git.read_bytes(), original[git])
        self.assertFalse(preview.exists())
        self.invoke("--incremental", "--area", "yazi")
        self.assertEqual(preview.read_bytes(), original[preview])
        merged = tomllib.loads(settings.read_text(encoding="utf-8-sig"))
        self.assertTrue(merged["mgr"]["show_hidden"])
        self.assertEqual(merged["preview"]["wrap"], "yes")
        self.assertEqual(skill.read_bytes(), b"leave this copy alone")
        self.assertEqual(self.config.read_bytes(), config)

        self.invoke("--incremental", "--without-agents", "--apply-only")
        self.assertEqual(skill.read_bytes(), b"leave this copy alone")
        self.assertEqual(self.plan("--incremental")["agents"], ["pi"])
        self.assertEqual(self.config.read_bytes(), config)
