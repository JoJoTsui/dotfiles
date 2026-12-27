"""Exercise the native bootstrap command against disposable homes, offline."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fixtures.skills import STATIC_LIBRARY

SOURCE = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
CHEZMOI = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")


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

    def test_invalid_starter_modes_write_nothing(self):
        for args in (
            ("--starter", "codex"),
            ("--starter", "pi,opencode"),
            ("--starter", "pi", "--agents", "all"),
        ):
            with self.subTest(args=args):
                self.invoke("--plan", *args, reject=True)
                self.assertFalse(self.home.exists())
