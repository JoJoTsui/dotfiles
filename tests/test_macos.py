"""macOS profile configuration through the public deployment boundary.

These checks render macOS profiles on the current runtime. Native execution is
opt-in and recorded separately by the macOS CI verification entry point.
"""
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import unittest
from pins import common_pin
from fixtures.skills import STATIC_LIBRARY, assert_skill_copies

SOURCE = Path(__file__).resolve().parents[1]


class MacOSProfileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-macos-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device with spaces"
        self.original = self.root / "original"
        self.original.mkdir()
        self.env = {"HOME": str(self.original), "PATH": "/usr/bin:/bin",
                    "DOTFILES_SKILLS_DIR": str(SOURCE / "tests/fixtures/skill-library")}
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")

    def deploy(self, *arguments):
        return subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"),
                               "--home", str(self.home), "--platform", "macos", *arguments],
                              env=dict(self.env, **({"DOTFILES_CHEZMOI_BIN": self.chezmoi} if self.chezmoi else {})),
                              cwd=SOURCE, capture_output=True, text=True, timeout=60)

    def test_agent_free_apply_leaves_existing_worktrunk_hooks_alone(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        vendor = self.home / ".local/share/nushell/vendor/autoload/wt.nu"
        native = self.home / "Library/Application Support/nushell/autoload/wt.nu"
        for path in (vendor, native):
            path.parent.mkdir(parents=True)
        vendor.write_text("# previous generation\n")
        native.write_text("# personal hook\n")
        result = self.deploy("--apply-only", "--arch", "aarch64", "--without-agents")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(native.read_text(), "# personal hook\n")
        self.assertEqual(vendor.read_text(), "# previous generation\n")
        self.assertTrue((native.parent.parent / "config.nu").is_file())

    def test_macos_apply_places_regular_canonical_files_in_native_discovery_locations(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        result = self.deploy("--apply-only", "--arch", "aarch64")
        self.assertEqual(result.returncode, 0, result.stderr)
        native = self.home / "Library/Application Support"
        for filename in ("env.nu", "config.nu", "catppuccin_mocha.nu", "proxy.nu", "rclone.nu",
                         "zoxide.nu", "micromamba.nu", "direnv.nu"):
            copied = native / "nushell" / filename
            self.assertTrue(copied.is_file(), str(copied))
            self.assertFalse(copied.is_symlink())
            self.assertEqual(copied.read_bytes(), (self.home / ".config/nushell" / filename).read_bytes())
        self.assertEqual((native / "pip/pip.conf").read_bytes(), (self.home / ".config/pip/pip.conf").read_bytes())
        self.assertFalse((self.home / ".github").exists())
        self.assertEqual(list(self.original.iterdir()), [])

    def test_native_discovery_symlinks_fail_before_any_source_application(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        for relative, stage in (
            ("Library", "client-settings"),
            ("Library/Application Support/lazygit", "client-settings"),
            ("Library/Application Support/nushell", "macos-discovery"),
            ("Library/Application Support/pip/pip.conf", "macos-discovery"),
            (".local/share/nushell/vendor", "macos-discovery"),
        ):
            with self.subTest(relative=relative):
                self.home = self.root / relative.replace("/", "-")
                target = self.home / relative
                target.parent.mkdir(parents=True)
                target.symlink_to(self.original, target_is_directory=True)
                result = self.deploy("--apply-only")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("symlink", result.stderr)
                self.assertIn(f"apply-source.{stage}", result.stderr)
                self.assertFalse((self.home / ".env_core").exists())
                self.assertEqual(list(self.original.iterdir()), [])

    def test_existing_prepared_resources_are_discovered_with_native_nu_config(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        autoload = self.home / ".local/share/nushell/vendor/autoload"
        autoload.mkdir(parents=True)
        for name in ("starship", "pixi-completions", "atuin"):
            (autoload / f"{name}.nu").write_text(f'# synthetic prepared {name}\n')
        unrelated = self.home / "Library/Application Support/nushell/autoload/device.nu"
        unrelated.parent.mkdir(parents=True)
        unrelated.write_text('# unrelated user startup\n')
        result = self.deploy("--apply-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("starship", "pixi-completions", "atuin"):
            self.assertEqual((unrelated.parent / f"{name}.nu").read_bytes(),
                             (autoload / f"{name}.nu").read_bytes())
        self.assertEqual(unrelated.read_text(), '# unrelated user startup\n')

    def test_remote_editor_uses_selected_platform_and_managed_paths_with_literal_proxy(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        proxy = 'http://127.0.0.1:17777/?quote="value\\path\n$literal`'
        self.env["HTTP_PROXY_URL"] = proxy
        for platform, suffix, bash_relative in (
            ("macos", "osx", ".pixi/bin/bash"),
            ("linux", "linux", ".pixi/bin/bash"),
            ("windows", "windows", ".local/share/dotfiles/git-bash/bin/bash.exe"),
        ):
            with self.subTest(platform=platform):
                self.home = self.root / f'{platform} "quoted" \\ home'
                result = self.deploy("--platform", platform, "--arch", "x86_64",
                                     "--role", "remote-compute", "--apply-only")
                self.assertEqual(result.returncode, 0, result.stderr)
                text = (self.home / ".vscode-server/data/Machine/settings.json").read_text()
                config = json.loads('\n'.join(line for line in text.splitlines() if not line.lstrip().startswith('//')))
                self.assertEqual(config["http.proxy"], proxy)
                self.assertEqual(config["python.condaPath"], str(self.home / ".pixi/bin/micromamba") + (".exe" if platform == "windows" else ""))
                self.assertEqual(config["python.venvPath"], str(self.home / ".local/share/micromamba/envs"))
                self.assertEqual(config[f"terminal.integrated.defaultProfile.{suffix}"], "bash")
                profiles = config[f"terminal.integrated.profiles.{suffix}"]
                self.assertEqual(profiles["bash"]["path"], str(self.home / bash_relative))
                self.assertEqual(profiles["bash"]["env"]["DOTFILES_SECONDARY_SHELL"], "1")
                for other in ({"linux", "osx", "windows"} - {suffix}):
                    self.assertNotIn(f"terminal.integrated.env.{other}", config)

    @unittest.skipIf(sys.platform == "darwin", "this check exercises refusal on a foreign runtime")
    def test_native_verifier_reports_foreign_execution_as_unavailable(self):
        report = self.root / "native-report.json"
        result = subprocess.run([sys.executable, str(SOURCE / "tests/native_macos.py"),
                                 "--arch", "x86_64", "--role", "workstation", "--report", str(report)],
                                env=self.env, cwd=SOURCE, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(report.is_file(), result.stderr)
        evidence = json.loads(report.read_text())
        self.assertEqual(evidence["status"], "unavailable")
        self.assertFalse(evidence["native_execution"])
        self.assertEqual(list(self.original.iterdir()), [])

    def test_both_architectures_and_roles_preserve_device_state_after_reapplication(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        for arch in ("x86_64", "aarch64"):
            for role in ("workstation", "remote-compute"):
                with self.subTest(arch=arch, role=role):
                    self.home = self.root / f"{arch}-{role}"
                    originals = {
                        ".codex/auth.json": '{"synthetic-only":"preserve"}\n',
                        ".bash_history": 'echo unrelated-history\n',
                        "Library/Application Support/nushell/history.txt": 'echo native-nu-history\n',
                        "Library/Application Support/nushell/autoload/device.nu": '# device startup\n',
                        ".agents/skills/device-extra/SKILL.md": '# device-only skill\n',
                    }
                    for relative, content in originals.items():
                        path = self.home / relative
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(content)
                    arguments = ("--apply-only", "--arch", arch, "--role", role)
                    result = self.deploy(*arguments)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    desired = (self.home / ".config/dotfiles/pixi-global.toml").read_text()
                    self.assertIn('"bun" = "==' + common_pin("bun") + '"', desired)
                    self.assertIn('"atuin" = "==' + common_pin("atuin") + '"', desired)
                    self.assertNotIn('[envs."nvtop"]', desired)
                    native_env = self.home / "Library/Application Support/nushell/env.nu"
                    self.assertIn(f'$env.CHOKIDAR_USEPOLLING? | default "{1 if role == "remote-compute" else 0}"', native_env.read_text())
                    before = native_env.read_bytes()
                    repeated = self.deploy(*arguments)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    self.assertEqual(native_env.read_bytes(), before)
                    assert_skill_copies(self, self.home, STATIC_LIBRARY,
                                        ("show-me/SKILL.md", "show-me/agents/openai.yaml"))
                    for relative, content in originals.items():
                        self.assertEqual((self.home / relative).read_text(), content)
                    self.assertEqual((self.home / ".vscode-server/data/Machine/settings.json").exists(), role == "remote-compute")

    def test_copied_native_startup_executes_real_generated_nu_resources(self):
        tool_home = os.environ.get("DOTFILES_TEST_TOOL_HOME")
        if not self.chezmoi or not tool_home:
            self.skipTest("requires chezmoi and read-only pinned tool prefix")
        result = self.deploy("--apply-only", "--role", "remote-compute")
        self.assertEqual(result.returncode, 0, result.stderr)
        prefix = Path(tool_home)
        tools = {"nu": "nushell", "starship": "starship", "zoxide": "zoxide",
                 "atuin": "atuin", "python": "python", "vivid": "vivid", "fzf": "fzf",
                 "wt": "worktrunk"}
        for command, environment in tools.items():
            binary = prefix / ".pixi/envs" / environment / "bin" / command
            self.assertTrue(binary.is_file(), str(binary))
            launcher = self.home / ".pixi/bin" / command
            launcher.parent.mkdir(parents=True, exist_ok=True)
            script = "#!/bin/sh\n"
            if command == "nu" and sys.platform != "darwin":
                # Preparation unsets each XDG override to ask Nu for its OS default.
                script += (
                    'export XDG_DATA_HOME="${XDG_DATA_HOME-$HOME/Library/Application Support}"\n'
                    'export XDG_CONFIG_HOME="${XDG_CONFIG_HOME-$HOME/Library/Application Support}"\n'
                )
            launcher.write_text(script + 'exec ' + shlex.quote(str(binary)) + ' "$@"\n')
            launcher.chmod(0o755)
        pixi = self.home / ".pixi/bin/pixi"
        pixi.write_text('#!/bin/sh\nexec ' + shlex.quote(str(prefix / ".pixi/bin/pixi")) + ' "$@"\n')
        pixi.chmod(0o755)
        env = dict(self.env, HOME=str(self.home), TERM="xterm-256color")
        # A launch outside the managed environment resolves Nu's data directory
        # from the operating system, which reads this copy instead of the one
        # the preparation writes.
        native = self.home / "Library/Application Support/nushell"
        native_autoload = native / "vendor/autoload"
        native_autoload.mkdir(parents=True, exist_ok=True)
        (native_autoload / "nu-scripts.nu").write_text("# earlier startup\n")
        (native_autoload / "device.nu").write_text("# device startup\n")
        for command in ("dotfiles-shell-prepare", "dotfiles-history-prepare"):
            prepared = subprocess.run([str(self.home / ".local/bin" / command)], env=env, cwd=self.home,
                                      capture_output=True, text=True, timeout=30)
            self.assertEqual(prepared.returncode, 0, prepared.stderr)
        prepared_root = self.home / ".local/share/nushell/vendor/autoload"
        for name in ("starship.nu", "pixi-completions.nu", "fzf.nu", "nu-scripts.nu", "wt.nu", "atuin.nu"):
            directory = native / "autoload" if name == "nu-scripts.nu" else native_autoload
            self.assertEqual((directory / name).read_bytes(), (prepared_root / name).read_bytes(), name)
            self.assertEqual((directory / name).stat().st_mode & 0o777, 0o600, name)
        self.assertEqual((native_autoload / "nu-scripts.nu").read_text(), "# earlier startup\n")
        self.assertEqual((native_autoload / "device.nu").read_text(), "# device startup\n")
        self.assertEqual(self.deploy("--apply-only", "--role", "remote-compute").returncode, 0)
        # On Linux this verifies copied syntax at an explicit config directory.
        # Native macOS CI separately launches with no config/XDG overrides.
        command = [str(self.home / ".pixi/bin/nu"), "--config-home", str(native), "-e",
                   'print ({polling: $env.CHOKIDAR_USEPOLLING, starship: $env.STARSHIP_SHELL?, '
                   'pixi: (scope commands | where name == "pixi" | length), '
                   'history_hooks: ($env.config.hooks.pre_execution | length)} | to json --raw); exit']
        diagnostic = subprocess.run(command, env=env, cwd=self.home, capture_output=True, text=True, timeout=30)
        self.assertEqual(diagnostic.returncode, 0, diagnostic.stderr)
        values = json.loads(diagnostic.stdout)
        self.assertEqual(values["polling"], "1")
        self.assertEqual(values["starship"], "nu")
        self.assertEqual(values["pixi"], 1)
        self.assertGreater(values["history_hooks"], 0)


if __name__ == "__main__":
    unittest.main()
