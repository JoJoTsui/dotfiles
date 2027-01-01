"""Ego Lite on native desktops. Every deployment uses an offline skill library."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from fixtures.skills import STATIC_LIBRARY, assert_skill_copies

SOURCE = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == "win32"
with patch.object(
    sys, "path", [str(SOURCE / "dot_local/lib/dotfiles"), str(SOURCE), *sys.path]
):
    from dot_local.lib.dotfiles import ego_lite


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.home / ".config/dotfiles/ego-lite.json"
        self.config.parent.mkdir(parents=True)
        shutil.copyfile(
            SOURCE / "dot_config/dotfiles/create_ego-lite.json", self.config
        )
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.app = ego_lite.ego_native.App(
            self.home / "Ego Lite", self.home / "ego-browser.exe", "1.2.3.4"
        )
        self.app.cli.touch(mode=0o755)
        self.enterContext(
            patch.object(ego_lite.ego_native, "discover", return_value=self.app)
        )
        self.enterContext(
            patch.object(
                ego_lite.ego_native,
                "install",
                side_effect=AssertionError("unexpected install"),
            )
        )

    def invoke(self, *args):
        output = StringIO()
        with (
            patch.object(sys, "argv", ["dotfiles-ego-lite", *args]),
            redirect_stdout(output),
        ):
            code = ego_lite.main()
        return code, output.getvalue()

    def test_status_distinguishes_bundled_cli_and_path_without_starting_a_browser(self):
        with (
            patch.object(
                subprocess, "Popen", side_effect=AssertionError("unexpected launch")
            ),
            patch.object(shutil, "which", return_value=None),
        ):
            code, report = self.invoke()
            self.assertEqual(code, 0)
            self.assertIn("1.2.3.4", report)
            self.assertIn(str(self.app.cli), report)
            self.assertIn("onboarding", report)
            self.app.cli.unlink()
            with self.assertRaises(RuntimeError):
                self.invoke("status")

    def test_guide_uses_this_app_even_when_a_different_command_is_on_path(self):
        with (
            patch.object(shutil, "which", return_value="old/ego-browser"),
            patch.object(subprocess, "run") as command,
        ):
            command.return_value.returncode = 2
            self.assertEqual(self.invoke("guide"), (2, ""))
            command.assert_called_once_with([self.app.cli, "skill"], check=False)

    def test_reports_device_browser_skills_without_changing_them(self):
        entry = self.home / ".codex/skills/ego-browser/SKILL.md"
        companion = self.home / ".agents/skills/ego-lite/SKILL.md"
        for path in (entry, companion):
            path.parent.mkdir(parents=True)
            path.write_text("local instructions")
        code, report = self.invoke("status")
        self.assertEqual(code, 0)
        self.assertIn(str(entry), report)
        self.assertIn(str(companion), report)
        self.assertEqual(entry.read_text(), "local instructions")
        entry.unlink()
        code, report = self.invoke("status")
        self.assertEqual(code, 0)
        self.assertIn("ego-browser skill", report)
        self.assertIn("onboarding", report)
        self.assertFalse(entry.exists())

    def test_status_shows_the_companion_even_before_the_gui_is_installed(self):
        companion = self.home / ".agents/skills/ego-lite/SKILL.md"
        companion.parent.mkdir(parents=True)
        companion.write_text("installed")
        output = StringIO()
        with (
            patch.object(sys, "argv", ["dotfiles-ego-lite", "status"]),
            patch.object(ego_lite.ego_native, "discover", return_value=None),
            redirect_stdout(output),
            self.assertRaisesRegex(RuntimeError, "Ego Lite is missing"),
        ):
            ego_lite.main()
        self.assertIn(str(companion), output.getvalue())

    def test_open_respects_normal_startup_named_pages_and_device_preferences(self):
        with patch.object(subprocess, "Popen") as launch:
            self.invoke("open")
            self.assertEqual(launch.call_args.args[0], [self.app.gui])
            self.invoke("open", "settings")
            self.assertEqual(launch.call_args.args[0], [self.app.gui, "ego://settings"])
            url = "https://example.org/start?x=1&y=2"
            self.config.write_text(json.dumps({"open": url}))
            self.invoke("open")
            self.assertEqual(launch.call_args.args[0], [self.app.gui, url])
            for value in (
                None,
                "file:///private",
                "--disable-extensions",
                "https://example.org/\n",
            ):
                self.config.write_text(json.dumps({"open": value}))
                with self.subTest(value=value), self.assertRaises(ValueError):
                    self.invoke("open")
            self.assertEqual(launch.call_count, 3)


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.chezmoi = (
            os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi") or ""
        )
        if not self.chezmoi:
            self.skipTest("requires Chezmoi")
        temp = tempfile.TemporaryDirectory(prefix="ego-desktop-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "home with spaces"
        self.library = self.root / "library"
        shutil.copytree(STATIC_LIBRARY, self.library)
        shutil.copytree(
            SOURCE / "deployment/skill-overlays/ego-lite", self.library / "ego-lite"
        )

    def environment(self):
        runtime = self.root / "runtime"
        runtime.mkdir(exist_ok=True)
        env = {
            key: os.environ[key]
            for key in (
                "PATH",
                "SystemRoot",
                "ComSpec",
                "PATHEXT",
                "ProgramFiles",
                "ProgramFiles(x86)",
                "WINDIR",
                "TEMP",
                "TMP",
                "PROCESSOR_ARCHITECTURE",
            )
            if key in os.environ
        }
        env.update(
            HOME=str(runtime),
            USERPROFILE=str(runtime),
            APPDATA=str(runtime / "roaming"),
            LOCALAPPDATA=str(runtime / "local"),
            DOTFILES_CHEZMOI_BIN=self.chezmoi,
            DOTFILES_SKILLS_DIR=str(self.library),
        )
        return env

    def apply(
        self, platform, role="workstation", bundles="desktop", arch="x86_64", skills=""
    ):
        env = dict(self.environment(), DOTFILES_SKILLS=skills)
        if WINDOWS:
            cmd = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                SOURCE / "bootstrap.ps1",
                "-TargetHome",
                self.home,
                "-Role",
                role,
                "-Bundles",
                bundles,
                "-Agents",
                "none",
                "-ApplyOnly",
            ]
        else:
            cmd = [
                "bash",
                SOURCE / "bootstrap.sh",
                "--platform",
                platform,
                "--role",
                role,
                "--home",
                self.home,
                "--bundles",
                bundles,
                "--arch",
                arch,
                "--agents",
                "none",
                "--apply-only",
            ]
        result = subprocess.run(
            cmd,
            check=False,
            cwd=SOURCE,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def area(self, *options, platform=None, expected=0):
        if WINDOWS:
            cmd = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                SOURCE / "bootstrap.ps1",
                "-TargetHome",
                self.home,
                "-Area",
                "ego-lite",
                *options,
            ]
        else:
            cmd = [
                "bash",
                SOURCE / "bootstrap.sh",
                "--home",
                self.home,
                "--area",
                "ego-lite",
            ]
            if "--incremental" not in options:
                cmd.extend(("--platform", platform or "macos", "--arch", "aarch64"))
            cmd.extend(options)
        result = subprocess.run(
            cmd,
            check=False,
            cwd=SOURCE,
            env=dict(self.environment(), DOTFILES_SKILLS="tdd,desktop"),
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout

    def test_scoped_plan_and_fresh_setup_do_not_require_a_saved_profile(self):
        plan = json.loads(self.area("-Plan" if WINDOWS else "--plan"))
        self.assertEqual(plan["area"], "ego-lite")
        self.assertEqual(plan["bundles"], [])
        self.assertEqual(plan["agents"], [])
        self.assertEqual(plan["actions"], plan["steps"])
        self.assertEqual(
            plan["steps"],
            [
                "install-managers",
                "apply-agent-skills",
                "deploy-agent-skills",
                "refresh-area",
            ],
        )
        self.assertFalse(self.home.exists())
        self.area()
        launcher = self.home / ".local/bin/dotfiles-ego-lite"
        self.assertEqual(launcher.is_file(), not WINDOWS)
        self.assertEqual(launcher.with_suffix(".cmd").is_file(), WINDOWS)
        env = self.environment()
        if WINDOWS:
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
            command = [launcher.with_suffix(".cmd"), "--help"]
        else:
            (launcher.parent / "python3").symlink_to(sys.executable)
            env["PATH"] = str(self.root / "empty")
            command = [launcher, "--help"]
        help_text = subprocess.check_output(command, env=env, text=True, timeout=15)
        self.assertIn("status,install,open,guide", help_text)
        for module in ("ego_lite.py", "ego_native.py"):
            self.assertEqual(
                (self.home / ".local/lib/dotfiles" / module).read_bytes(),
                (SOURCE / "dot_local/lib/dotfiles" / module).read_bytes(),
            )
        self.assertEqual(
            json.loads((self.home / ".config/dotfiles/ego-lite.json").read_bytes())[
                "profiles"
            ],
            "ego://settings/people",
        )
        assert_skill_copies(
            self,
            self.home,
            self.library,
            ("ego-lite/SKILL.md", "ego-lite/agents/openai.yaml"),
        )
        for path in (
            ".config/chezmoi/chezmoi.toml",
            ".config/opencode/AGENTS.md",
            ".agents/skills/tdd",
            ".config/starship.toml",
            "Applications/ego lite.app",
        ):
            self.assertFalse((self.home / path).exists(), path)

    def test_scoped_reapply_preserves_unrelated_state_and_keeps_the_skill(self):
        state = self.home / ".local/state/dotfiles"
        state.mkdir(parents=True)
        inventory = state / "managed-skills.tsv"
        inventory.write_text("unrelated|.agents/skills\n")
        files = {
            ".local/state/dotfiles/skills.lock.tsv": b"unrelated|git|local|previous\n",
            ".agents/skills/unrelated/SKILL.md": b"unchanged",
            ".agents/skills/ego-browser/SKILL.md": b"app-owned",
            ".agents/skills/serena/SKILL.md": b"outside this operation",
            ".config/dotfiles/ego-lite.json": b'{"open":"https://example.org/"}',
            ".config/chezmoi/chezmoi.toml": b"device profile",
            ".config/opencode/AGENTS.md": b"my rules",
        }
        for relative, value in files.items():
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
        self.area()
        self.area()
        for relative, value in files.items():
            self.assertEqual((self.home / relative).read_bytes(), value, relative)
        rows = inventory.read_text().splitlines()
        self.assertIn("unrelated|.agents/skills", rows)
        self.assertEqual(rows.count("ego-lite|.agents/skills"), 1)
        self.assertFalse((self.home / ".agents/skills/tdd").exists())
        (self.home / ".config/chezmoi/chezmoi.toml").unlink()
        self.apply("windows" if WINDOWS else "macos", bundles="none")
        self.assertTrue((self.home / ".agents/skills/ego-lite/SKILL.md").is_file())
        self.area("-Incremental" if WINDOWS else "--incremental")
        self.assertEqual(
            (self.home / ".config/dotfiles/ego-lite.json").read_bytes(),
            files[".config/dotfiles/ego-lite.json"],
        )

    def test_scoped_setup_rejects_ineligible_targets_before_writing(self):
        options = (
            [
                ("-Role", "remote-compute"),
                ("-WithoutAgents",),
                ("-Starter", "pi"),
                ("-SkipPixiCodex",),
            ]
            if WINDOWS
            else [
                ("--role", "remote-compute"),
                ("--without-agents",),
                ("--starter", "pi"),
                ("--skip-pixi-codex",),
            ]
        )
        for args in options:
            with self.subTest(args=args):
                self.area(*args, expected=1)
                self.assertFalse(self.home.exists())
        if not WINDOWS:
            for platform in ("linux", "wsl"):
                self.area(platform=platform, expected=1)
                self.assertFalse(self.home.exists())

    def test_scoped_setup_preserves_a_different_device_companion(self):
        entry = self.home / ".minimax/skills/ego-lite/SKILL.md"
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"my own skill")
        self.area(expected=1)
        self.assertEqual(entry.read_bytes(), b"my own skill")
        self.assertFalse((self.home / ".agents/skills/ego-lite").exists())
        self.assertFalse(
            (self.home / ".local/state/dotfiles/ego-lite.enabled").exists()
        )

    def test_scoped_setup_refuses_missing_skill_and_generated_collision(self):
        state = self.home / ".local/state/dotfiles"
        state.mkdir(parents=True)
        generated = state / "generated-skills.tsv"
        row = b"ego-lite|.agents/skills|generator\n"
        generated.write_bytes(row)
        self.area(expected=1)
        self.assertEqual(generated.read_bytes(), row)
        self.assertFalse((self.home / ".agents/skills/ego-lite").exists())
        generated.unlink()
        (self.library / "ego-lite/SKILL.md").unlink()
        self.area(expected=1)
        self.assertFalse((state / "ego-lite.enabled").exists())
        self.assertFalse((self.home / ".agents/skills/ego-lite").exists())

    def test_desktop_config_and_skill_preserve_device_and_browser_files(self):
        browser = self.home / ".agents/skills/ego-browser/SKILL.md"
        browser.parent.mkdir(parents=True)
        browser.write_bytes(b"app-owned")
        platform = "windows" if WINDOWS else "macos"
        self.apply(platform)
        launcher = self.home / ".local/bin/dotfiles-ego-lite"
        self.assertEqual(launcher.is_file(), not WINDOWS)
        self.assertEqual(launcher.with_suffix(".cmd").is_file(), WINDOWS)
        for path in ("ego_native.py", "ego_lite.py"):
            self.assertTrue((self.home / ".local/lib/dotfiles" / path).is_file())
        self.assertFalse((self.home / "Applications/ego lite.app").exists())
        config = self.home / ".config/dotfiles/ego-lite.json"
        self.assertEqual(json.loads(config.read_text())["settings"], "ego://settings")
        custom = b'{"open": "https://example.org/"}'
        config.write_bytes(custom)
        self.apply(platform, arch="x86_64" if WINDOWS else "aarch64")
        assert_skill_copies(
            self,
            self.home,
            self.library,
            ("ego-lite/SKILL.md", "ego-lite/agents/openai.yaml"),
        )
        self.assertEqual(config.read_bytes(), custom)
        self.apply(platform, bundles="none")
        for root in (".agents/skills", ".claude/skills", ".minimax/skills"):
            self.assertFalse((self.home / root / "ego-lite").exists())
        self.assertEqual(browser.read_bytes(), b"app-owned")
        self.assertEqual(config.read_bytes(), custom)

    def test_skill_names_cannot_enable_the_browser_outside_native_desktops(self):
        native = "windows" if WINDOWS else "macos"
        cases = [(native, "remote-compute", "desktop"), (native, "workstation", "none")]
        if not WINDOWS:
            cases.extend(
                [("wsl", "workstation", "desktop"), ("linux", "workstation", "desktop")]
            )
        for platform, role, bundles in cases:
            with self.subTest(platform=platform, role=role, bundles=bundles):
                self.home = self.root / f"{platform}-{role}-{bundles}"
                self.apply(platform, role, bundles, skills="desktop,ego-lite")
                for path in (
                    ".local/bin/dotfiles-ego-lite",
                    ".local/bin/dotfiles-ego-lite.cmd",
                    ".local/lib/dotfiles/ego_lite.py",
                    ".local/lib/dotfiles/ego_native.py",
                    ".config/dotfiles/ego-lite.json",
                    ".agents/skills/ego-lite",
                ):
                    self.assertFalse((self.home / path).exists(), path)

    def test_agent_update_leaves_desktop_membership_unchanged(self):
        existing = self.home / ".agents/skills/ego-lite/SKILL.md"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"previous desktop version")
        inventory = self.home / ".local/state/dotfiles/managed-skills.tsv"
        inventory.parent.mkdir(parents=True)
        inventory.write_bytes(b"ego-lite|.agents/skills\n")
        env = dict(
            self.environment(), DEPLOY_HOME=str(self.home), DOTFILES_BUNDLES="desktop"
        )
        if WINDOWS:
            cmd = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                """
$ErrorActionPreference = 'Stop'
$Source = $PWD.Path
$TargetHome = $env:DEPLOY_HOME
$roots = @{state = (Join-Path $TargetHome '.local/state')}
$selection = @{role = 'workstation'}
$selectedBundles = @('desktop')
function Read-Catalog($Name) {
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $Source $Name))) {
        if ($line -and -not $line.StartsWith('#')) { @{columns = $line.Split('|')} }
    }
}
. ./deployment/windows.ps1
$script:TargetedUpdate = $true
Import-SkillLibrary
Copy-AgentSkills
""",
            ]
        else:
            cmd = [
                "bash",
                "-ec",
                """
export HOME="$DEPLOY_HOME" XDG_STATE_HOME="$DEPLOY_HOME/.local/state" TMPDIR="$DEPLOY_HOME"
DEPLOY_SOURCE=$PWD DEPLOY_PLATFORM=macos DEPLOY_PROFILE=macos-workstation
DEPLOY_TARGET_AGENTS=pi PAYLOAD_SKILLS_DIR=$DOTFILES_SKILLS_DIR
fail() { echo "$*" >&2; exit 1; }
bundle_selected() { [ "$1" = desktop ]; }
source deployment/skills.sh
source deployment/payload.sh
deploy_agent_skills
""",
            ]
        result = subprocess.run(
            cmd,
            check=False,
            cwd=SOURCE,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(existing.read_bytes(), b"previous desktop version")
        self.assertIn("ego-lite|.agents/skills", inventory.read_text())
        self.assertFalse((self.home / ".claude/skills/ego-lite").exists())
        self.assertTrue((self.home / ".claude/skills/tdd/SKILL.md").is_file())
