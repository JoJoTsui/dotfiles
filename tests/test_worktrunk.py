"""Worktrunk wiring: the CLI, its skills, the shells, and the client plugins.

The deployment owns the `wt` command, the shared skill layout and the shell
integration. The per-client plugins are client state installed by the CLI.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]


def catalog_rows(path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        rows.append(line.split("|"))
    return rows


class WorktrunkCatalogTests(unittest.TestCase):
    def test_common_catalog_exposes_worktrunk_on_unix_hosts_only(self):
        rows = {row[0]: row for row in catalog_rows(SOURCE / "deployment/common-tools.tsv")}
        self.assertIn("worktrunk", rows)
        environment, specifications, exposures, targets, t9k, bundle, enabled, agent_tool = rows["worktrunk"]
        self.assertEqual(t9k, "yes")
        self.assertEqual(enabled, "yes")
        self.assertEqual(agent_tool, "yes")
        self.assertEqual(environment, "worktrunk")
        package, version = specifications.split("==")
        self.assertEqual(package, "worktrunk")
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        self.assertEqual(exposures, "wt=wt")
        # Native Windows resolves `wt` to Windows Terminal.
        self.assertEqual(targets, "unix")

    def test_skill_catalog_pins_both_worktrunk_skills(self):
        catalog = {row[0]: row for row in catalog_rows(SOURCE / "deployment/skills.tsv")}
        lock = {row[0]: row for row in catalog_rows(SOURCE / "deployment/skills.lock.tsv")}
        for name, path, selection in (("worktrunk", "skills/worktrunk", "auto"),
                                      ("wt-switch-create", "skills/wt-switch-create", "optional")):
            with self.subTest(skill=name):
                row = catalog[name]
                self.assertEqual(row[1], "git")
                self.assertEqual(row[2], "https://github.com/max-sixty/worktrunk")
                self.assertEqual(row[4], path)
                self.assertEqual(row[5], selection)
                entry = lock[name]
                self.assertEqual(entry[4], selection)
                self.assertEqual(entry[1], "git")
                self.assertEqual(entry[2], row[2])
                self.assertEqual(len(entry[3]), 40)
                int(entry[3], 16)

    def test_shells_integrate_the_worktrunk_command(self):
        for name, shell in (("dot_bashrc", "bash"), ("dot_zshrc", "zsh")):
            with self.subTest(startup=name):
                text = (SOURCE / name).read_text(encoding="utf-8")
                # The guard and scoped PATH keep native Windows Terminal's `wt`
                # out of the call while the canonical command form remains
                # detectable by `wt config show`.
                self.assertIn(
                    f'eval "$(PATH="$DOTFILES_COMMON_BIN:$PATH" command wt config shell init {shell})"',
                    text)
                self.assertNotIn("command -v wt", text)
        prepare = (SOURCE / "dot_local/bin/executable_dotfiles-shell-prepare").read_text(encoding="utf-8")
        self.assertIn('"$DOTFILES_COMMON_BIN/wt" config shell init nu', prepare)
        self.assertIn("wt.nu", prepare)
        targets = {row[0]: row for row in catalog_rows(SOURCE / "deployment/macos-targets.tsv")}
        self.assertIn(".local/share/nushell/vendor/autoload/wt.nu", targets)
        self.assertEqual(
            targets[".local/share/nushell/vendor/autoload/wt.nu"][1],
            "Library/Application Support/nushell/autoload/wt.nu")


@unittest.skipUnless(os.name == "posix", "POSIX shell execution")
class WorktrunkPluginTests(unittest.TestCase):
    def run_step(self, body, selection="claude,pi", wt_exit=0):
        with tempfile.TemporaryDirectory(prefix="dotfiles-worktrunk-") as temporary:
            root = Path(temporary)
            binary = root / "pixi" / "bin" / "wt"
            binary.parent.mkdir(parents=True)
            log = root / "wt.log"
            binary.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$WT_LOG\"\nexit " + str(wt_exit) + "\n")
            binary.chmod(0o755)
            script = root / "run.sh"
            script.write_text(
                "set -e\n"
                f"DEPLOY_SOURCE='{SOURCE}'\n"
                f"export PIXI_HOME='{root / 'pixi'}'\n"
                # The step resolves wt from the managed tool directory before
                # the Pixi one, so the directory must point at the stub. The
                # device's own wt must never run here: the stub is what
                # records the calls the assertions read.
                f"export DOTFILES_COMMON_BIN='{root / 'pixi' / 'bin'}'\n"
                f"export WT_LOG='{log}'\n"
                f"export HOME='{root / 'home'}'\n"
                # The deployment resolves the requested selection into the
                # selection the step reads, so the harness asks for the
                # clients the way the bootstrap asks for them.
                f"CLI_AGENTS='{selection}'\n"
                "CLI_AGENTS_SET=true\n"
                "fail() { echo \"$*\" >&2; exit 1; }\n"
                f"source '{SOURCE}/deployment/agents.sh'\n"
                + body,
                encoding="utf-8")
            result = subprocess.run(["/bin/bash", str(script)], capture_output=True,
                                    text=True, timeout=120)
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            return result, calls

    def test_selected_clients_receive_their_plugin(self):
        result, calls = self.run_step("install_worktrunk_plugins\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["config plugins claude install --yes",
                                  "config plugins pi install --yes"])

    def test_missing_clients_are_not_installed(self):
        result, calls = self.run_step("install_worktrunk_plugins\n", selection="codex,opencode")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["config plugins codex install --yes",
                                  "config plugins opencode install --yes"])

    def test_a_failing_plugin_install_ends_the_deployment(self):
        result, calls = self.run_step("install_worktrunk_plugins\n", wt_exit=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot install the worktrunk plugin", result.stderr)
        # Three attempts for the first client, then the deployment ends.
        self.assertEqual(len(calls), 3)


@unittest.skipUnless(os.name == "posix", "Worktrunk deployment requires a Unix host")
class WorktrunkHelpTests(unittest.TestCase):
    def test_managed_worktrunk_renders_the_replacement_help_pages(self):
        binary = shutil.which("wt")
        if binary is None:
            self.skipTest("Worktrunk is unavailable")
        with tempfile.TemporaryDirectory(prefix="dotfiles-wt-help-") as temporary:
            env = {"HOME": temporary, "XDG_CONFIG_HOME": temporary, "TERM": "dumb", "PATH": os.defpath}
            version = subprocess.run([binary, "--version"], cwd=temporary, env=env,
                                     capture_output=True, text=True, timeout=10)
            if version.returncode or not version.stdout.startswith("wt v"):
                self.skipTest("wt on PATH is a different program")
            for command in ("switch", "list", "merge", "remove", "config", "step", "hook"):
                with self.subTest(command=command):
                    help_page = subprocess.run([binary, command, "--help-page", "--plain"], cwd=temporary, env=env,
                                               capture_output=True, text=True, timeout=10)
                    self.assertEqual(help_page.returncode, 0, help_page.stderr)
                    self.assertTrue(help_page.stdout.startswith(f"# wt {command}\n"), version.stdout)
