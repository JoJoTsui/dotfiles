"""Native-verifier safety checks without installation or live device state."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import native_macos


class NativeVerifierTimeoutTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "process-group cleanup requires POSIX")
    def test_timeout_stops_a_writing_grandchild_with_redirected_output(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-verifier-timeout-") as temporary:
            root = Path(temporary)
            heartbeat = root / "heartbeat"
            child_pid = root / "child.pid"
            parent_pid = root / "parent.pid"
            grandchild = root / "writer.py"
            grandchild.write_text(
                "import os, pathlib, signal, sys, time\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "pathlib.Path(sys.argv[2]).write_text(str(os.getpid()))\n"
                "while True:\n"
                "    with open(sys.argv[1], 'ab', buffering=0) as stream:\n"
                "        stream.write(b'heartbeat\\n')\n"
                "    time.sleep(0.02)\n")
            parent = root / "parent.py"
            parent.write_text(
                "import os, pathlib, subprocess, sys, time\n"
                "pathlib.Path(sys.argv[4]).write_text(str(os.getpid()))\n"
                "subprocess.Popen([sys.executable, *sys.argv[1:4]],\n"
                "                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                "time.sleep(300)\n")

            def cleanup_processes():
                # Cleanup also runs if the timeout assertion or heartbeat check
                # fails, before TemporaryDirectory removes a writer's paths.
                for path, kill in ((parent_pid, os.killpg), (child_pid, os.kill)):
                    if path.exists():
                        try:
                            kill(int(path.read_text()), signal.SIGKILL)
                        except ProcessLookupError:
                            pass

            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    native_macos.run(
                        [sys.executable, str(parent), str(grandchild),
                         str(heartbeat), str(child_pid), str(parent_pid)],
                        env=dict(os.environ), cwd=root, timeout=1)
                self.assertTrue(child_pid.is_file(), "the grandchild must have started")
                self.assertGreater(heartbeat.stat().st_size, 0)
                # Allow pending exit handling to finish, then prove that an
                # orphan is not still writing after the verifier returns.
                time.sleep(0.1)
                stopped_size = heartbeat.stat().st_size
                time.sleep(0.2)
                self.assertEqual(heartbeat.stat().st_size, stopped_size,
                                 "timed-out descendants must stop writing")
            finally:
                cleanup_processes()

    def test_nonpositive_install_timeout_is_rejected_before_creating_fixtures(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-verifier-cli-") as temporary:
            root = Path(temporary)
            environment = dict(os.environ, RUNNER_TEMP=str(root))
            for value in ("0", "-1"):
                with self.subTest(timeout=value):
                    result = subprocess.run(
                        [sys.executable, str(Path(native_macos.__file__).resolve()),
                         "--arch", "aarch64", "--role", "workstation",
                         "--report", str(root / "report.json"),
                         "--install-timeout", value],
                        env=environment, capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("--install-timeout must be positive", result.stderr)
                    self.assertEqual(list(root.iterdir()), [])


@unittest.skipUnless(shutil.which("git"), "source identity requires Git")
class NativeVerifierSourceIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-verifier-source-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        home = self.root / "home"
        home.mkdir()
        scratch = self.root / "tmp"
        scratch.mkdir()
        # Exercise real Git while keeping device configuration/global ignores
        # outside these disposable repositories.
        environment = {
            "HOME": str(home), "PATH": os.environ.get("PATH", os.defpath),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "LC_ALL": "C", "TMPDIR": str(scratch),
        }
        isolation = patch.dict(os.environ, environment, clear=True)
        isolation.start()
        self.addCleanup(isolation.stop)
        self.git("init", "--quiet")
        self.git("config", "user.name", "Verifier Fixture")
        self.git("config", "user.email", "verifier@example.invalid")
        (self.source / ".gitignore").write_text("private/\n*.token\n")
        (self.source / "managed.txt").write_text("committed configuration\n")
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "fixture")

    def git(self, *arguments):
        return subprocess.check_output(
            ["git", "-C", str(self.source), *arguments], stderr=subprocess.PIPE,
            text=True, timeout=10)

    def test_identity_distinguishes_tracked_edits_and_untracked_source(self):
        clean = native_macos.source_state(self.source)
        self.assertEqual(clean["commit"], self.git("rev-parse", "HEAD").strip())
        self.assertFalse(clean["working_tree_dirty"])
        self.assertRegex(clean["source_sha256"], r"^[0-9a-f]{64}$")

        tracked = self.source / "managed.txt"
        original = tracked.read_bytes()
        tracked.write_text("changed configuration\n")
        edited = native_macos.source_state(self.source)
        self.assertEqual(edited["commit"], clean["commit"])
        self.assertTrue(edited["working_tree_dirty"])
        self.assertNotEqual(edited["source_sha256"], clean["source_sha256"])
        tracked.write_bytes(original)
        self.assertEqual(native_macos.source_state(self.source), clean)

        untracked = self.source / "new-source.txt"
        untracked.write_text("uncommitted source also deploys\n")
        added = native_macos.source_state(self.source)
        self.assertEqual(added["commit"], clean["commit"])
        self.assertTrue(added["working_tree_dirty"])
        self.assertNotEqual(added["source_sha256"], clean["source_sha256"])
        untracked.unlink()
        self.assertEqual(native_macos.source_state(self.source), clean)

    def test_ignored_private_files_do_not_enter_source_identity(self):
        clean = native_macos.source_state(self.source)
        secret = self.source / "device.token"
        secret.write_text("synthetic private value\n")
        secret.chmod(0)
        self.addCleanup(secret.chmod, 0o600)
        private = self.source / "private"
        private.mkdir()
        (private / "settings").write_text("synthetic private configuration\n")
        self.assertEqual(native_macos.source_state(self.source), clean)
        secret.chmod(0o600)
        secret.write_text("a different private value must not affect evidence\n")
        (private / "settings").write_text("changed private configuration\n")
        self.assertEqual(native_macos.source_state(self.source), clean)

    @unittest.skipUnless(os.name == "posix", "fixture uses POSIX symlinks")
    def test_outside_symlink_contents_are_not_read_but_link_text_is_identified(self):
        outside = self.root / "outside-device-config"
        outside.write_text("synthetic private device configuration\n")
        link = self.source / "linked-resource"
        link.symlink_to(outside)
        self.git("add", "linked-resource")
        self.git("commit", "--quiet", "-m", "linked source fixture")
        original = native_macos.source_state(self.source)
        self.assertFalse(original["working_tree_dirty"])

        outside.write_text("changed content outside the selected source\n")
        outside.chmod(0)
        self.addCleanup(outside.chmod, 0o600)
        self.assertEqual(native_macos.source_state(self.source), original)

        link.unlink()
        link.symlink_to(self.root / "different-missing-device-config")
        retargeted = native_macos.source_state(self.source)
        self.assertTrue(retargeted["working_tree_dirty"])
        self.assertEqual(retargeted["commit"], original["commit"])
        self.assertNotEqual(retargeted["source_sha256"], original["source_sha256"])


class NativeVerifierAccountIsolationTests(unittest.TestCase):
    def test_scoped_agents_and_pixi_exclusion_reach_plan_and_install(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "report.json"
            commands = []

            def run(arguments, **kwargs):
                commands.append(arguments)
                if "--plan" in arguments:
                    return subprocess.CompletedProcess(arguments, 0, json.dumps({
                        "platform": "macos", "arch": "aarch64", "role": "workstation",
                        "magpie": False, "agents": ["codex", "pi"], "skipPixiCodex": True,
                        "packages": [], "agentPackages": [{"name": "codex"}, {"name": "pi"}]}))
                raise RuntimeError("fixture stops before installation")

            with patch.object(sys, "argv", ["native_macos.py", "--arch", "aarch64",
                                            "--role", "workstation", "--agents", "codex,pi", "--skip-pixi-codex",
                                            "--report", str(report)]), \
                 patch.object(sys, "platform", "darwin"), \
                 patch.object(native_macos.platform, "machine", return_value="arm64"), \
                 patch.object(native_macos.platform, "platform", return_value="synthetic macOS"), \
                 patch.object(native_macos, "source_state", return_value={}), \
                 patch.object(native_macos.subprocess, "check_output", return_value="15.8.1"), \
                 patch.object(native_macos, "run", side_effect=run), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(native_macos.main(), 1)
            self.assertEqual(len(commands), 2)
            self.assertTrue(all(command[command.index("--agents") + 1] == "codex,pi"
                                for command in commands))
            self.assertTrue(all("--skip-pixi-codex" in command for command in commands))
            data = json.loads(report.read_text())
            self.assertEqual(data["agents"], ["codex", "pi"])
            self.assertIs(data["skip_pixi_codex"], True)

    def test_synthetic_installs_exclude_the_account_gateway_and_reject_an_enabled_plan(self):
        for gateway in (False, True):
            with self.subTest(gateway=gateway), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                report = root / "report.json"
                commands = []

                def run(arguments, **kwargs):
                    commands.append(arguments)
                    if "--plan" in arguments:
                        return subprocess.CompletedProcess(arguments, 0, json.dumps({
                            "platform": "macos", "arch": "aarch64", "role": "workstation",
                            "magpie": gateway}))
                    raise RuntimeError("fixture stops before installation")

                with patch.object(sys, "argv", ["native_macos.py", "--arch", "aarch64",
                                                "--role", "workstation", "--report", str(report)]), \
                     patch.object(sys, "platform", "darwin"), \
                     patch.object(native_macos.platform, "machine", return_value="arm64"), \
                     patch.object(native_macos.platform, "platform", return_value="synthetic macOS"), \
                     patch.object(native_macos, "source_state", return_value={}), \
                     patch.object(native_macos.subprocess, "check_output", return_value="15.8.1"), \
                     patch.object(native_macos, "run", side_effect=run), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(native_macos.main(), 1)
                self.assertTrue(all("--no-magpie" in command for command in commands))
                self.assertTrue(all("--skip-pixi-codex" not in command for command in commands))
                data = json.loads(report.read_text())
                self.assertIs(data["skip_pixi_codex"], False)
                self.assertEqual(data["account_gateway"],
                                 "excluded: synthetic homes have no operator accounts")
                self.assertEqual(data["failed_check"], "profile detection" if gateway else "default installation 1")
                self.assertEqual(len(commands), 1 if gateway else 2)


class NativeVerifierReportTests(unittest.TestCase):
    """The report names the checkout and the outcome of every scenario."""

    def test_a_foreign_runner_reports_unavailable_with_a_reason(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "report.json"
            with patch.object(sys, "argv", ["native_macos.py", "--arch", "aarch64",
                                            "--role", "workstation", "--report", str(report)]), \
                 patch.object(sys, "platform", "linux"), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(native_macos.main(), 1)
            evidence = json.loads(report.read_text())
            self.assertEqual(evidence["status"], "unavailable")
            self.assertFalse(evidence["native_execution"])
            self.assertFalse(evidence["acceptance"], "a foreign runner cannot establish acceptance")
            self.assertEqual(evidence["scenarios"][0]["outcome"], "unavailable")
            self.assertIn("Darwin", evidence["scenarios"][0]["reason"])

    def test_a_native_run_records_the_checkout_and_the_failed_scenario(self):
        revision = subprocess.check_output(["git", "-C", str(Path(native_macos.__file__).resolve().parents[1]),
                                             "rev-parse", "HEAD"], text=True).strip()
        real_check_output = subprocess.check_output

        def check_output(arguments, *positional, **keywords):
            if list(arguments[:2]) == ["/usr/bin/sw_vers", "-productVersion"]:
                return "15.8.1"
            return real_check_output(arguments, *positional, **keywords)

        def run(arguments, **keywords):
            if "--plan" in arguments:
                return subprocess.CompletedProcess(arguments, 0, json.dumps({
                    "platform": "macos", "arch": "aarch64", "role": "workstation",
                    "magpie": False, "agents": ["claude", "pi"]}))
            raise RuntimeError("fixture stops before installation")

        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "report.json"
            with patch.object(sys, "argv", ["native_macos.py", "--arch", "aarch64",
                                            "--role", "workstation", "--report", str(report)]), \
                 patch.object(sys, "platform", "darwin"), \
                 patch.object(native_macos.platform, "machine", return_value="arm64"), \
                 patch.object(native_macos.platform, "platform", return_value="synthetic macOS"), \
                 patch.object(native_macos.subprocess, "check_output", side_effect=check_output), \
                 patch.object(native_macos, "run", side_effect=run), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(native_macos.main(), 1)
            evidence = json.loads(report.read_text())
            self.assertEqual(evidence["status"], "failed")
            self.assertFalse(evidence["acceptance"])
            self.assertEqual(evidence["commit"], revision)
            self.assertRegex(evidence["source_sha256"], r"^[0-9a-f]{64}$")
            outcomes = {record["name"]: record for record in evidence["scenarios"]}
            self.assertEqual(outcomes["native runtime and architecture"]["outcome"], "passed")
            self.assertEqual(outcomes["profile detection"]["outcome"], "passed")
            failed = outcomes["default installation 1"]
            self.assertEqual(failed["outcome"], "failed")
            self.assertIn("fixture stops before installation", failed["reason"])


class NativePreviewToolTests(unittest.TestCase):
    def test_preview_commands_report_versions_with_their_own_cli_syntax(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            for relative, body in {
                ".pixi/bin/pixi": "echo pixi",
                ".cargo/bin/rustup": "echo rustup",
                ".local/bin/dotfiles-history": "echo 'pending activation'",
                ".local/bin/7z": """[ "$*" = i ] && printf '\\n7-Zip 26.06\\n'""",
                ".local/bin/ffmpeg": """[ "$*" = -version ] && echo 'ffmpeg version 9.1'""",
                ".local/bin/ffprobe": """[ "$*" = -version ] && echo 'ffprobe version 9.1'""",
                ".local/bin/pdftoppm": """[ "$*" = -v ] && echo 'pdftoppm version 26.12' >&2""",
                ".local/bin/pdftotext": """[ "$*" = -v ] && echo 'pdftotext version 26.12' >&2""",
            }.items():
                target = home / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("#!/bin/sh\n" + body + "\n")
                target.chmod(0o755)
            commands = ("7z", "ffmpeg", "ffprobe", "pdftoppm", "pdftotext")
            plan = {"packages": [{"exposed": {name: name for name in commands}}], "agentPackages": []}
            report = {}
            native_macos.check_pinned_tools(home, plan, report)
            self.assertEqual(report["versions"]["7z"], "7-Zip 26.06")
            for name in commands[1:]:
                self.assertTrue(report["versions"][name].startswith(f"{name} version "))


class NativeVerifierDshAdapterTests(unittest.TestCase):
    def test_installed_versions_report_adapter_capabilities(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-dsh-adapter-") as temporary:
            home = Path(temporary) / "device with spaces"
            scripts = {
                ".pixi/bin/pixi": "printf 'pixi 0.83.0\\n'",
                ".cargo/bin/rustup": "printf 'rustup 1.29.2\\n'",
                ".bun/bin/dsh": (
                    "if [ \"$1\" = --version ]; then printf '0.2.2-rc.1\\n'; "
                    "elif [ \"$*\" = '--profile headless --help' ]; then echo usage; else exit 2; fi"
                ),
                ".bun/bin/dsh-tui": "printf 'dsh-tui 0.20.1\\n'",
                ".bun/bin/dst": (
                    "if [ \"$1\" = --version ]; then printf 'dst 0.20.1\\n'; "
                    "elif [ \"$*\" = 'dsh --profile headless --help' ]; then echo usage; "
                    "elif [ \"$*\" = 'cli capabilities --json' ]; then "
                    "printf '%s\\n' '{\"runtimeVersion\":\"0.2.2-rc.1\",\"validated\":false}'; "
                    "else exit 2; fi"
                ),
                ".local/bin/dotfiles-history": "printf 'pending activation\\n'",
            }
            for relative, body in scripts.items():
                target = home / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("#!/bin/sh\n" + body + "\n")
                target.chmod(0o755)
            for command in ("dsh", "dsh-tui", "dst"):
                target = home / ".local/bin" / command
                target.write_bytes((home / ".bun/bin" / command).read_bytes())
                target.chmod(0o755)
            state = home / ".local/state/dotfiles/agents.lock.tsv"
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text("dsh|bun|0.2.2-rc.1|0.2.1\n"
                             "dsh-tui|bun|0.20.1|0.20.1\n")
            plan = {"packages": [], "agentPackages": [
                {"name": "dsh", "manager": "bun", "commands": ["dsh"],
                 "version": "0.2.1", "policy": "exact"},
                {"name": "dsh-tui", "manager": "bun", "commands": ["dsh-tui", "dst"],
                 "version": "0.20.1", "policy": "exact"},
            ]}
            report = {}
            native_macos.check_pinned_tools(home, plan, report)
            self.assertEqual(report["dsh_adapter"], {
                "status": "unvalidated", "runtime_version": "0.2.2-rc.1"})

            # Both commands can report their versions before profile boot fails.
            for command in ("dsh", "dst"):
                with self.subTest(profile_startup=command):
                    script = "#!/bin/sh\n" + scripts[f".bun/bin/{command}"] + "\n"
                    for folder in (".bun/bin", ".local/bin"):
                        (home / folder / command).write_text(script.replace("echo usage", "exit 9"))
                    with self.assertRaisesRegex(RuntimeError, f"command failed: {command}"):
                        native_macos.check_pinned_tools(home, plan, {})
                    for folder in (".bun/bin", ".local/bin"):
                        (home / folder / command).write_text(script)

            cases = (
                ('{"runtimeVersion":"0.2.2-rc.1","validated":true}', 0, "validated"),
                ('{"runtimeVersion":"0.2.2-rc.5","validated":true}', 0, "unknown"),
                ('{"runtimeVersion":"0.2.2-rc.5","validated":false}', 0, "unknown"),
                ('{"runtimeVersion":"0.2.2-rc.1","validated":"true"}', 0, "unknown"),
                ('{"runtimeVersion":"0.2.2-rc.1"}', 0, "unknown"),
                ('{"validated":true}', 0, "unknown"),
                ('invalid-json', 0, "unknown"),
                ('{"runtimeVersion":"0.2.2-rc.1","validated":true}', 3, "unknown"),
            )
            for output, exit_code, expected in cases:
                with self.subTest(output=output, exit_code=exit_code):
                    body = (
                        "#!/bin/sh\n"
                        "if [ \"$1\" = --version ]; then printf 'dst 0.20.1\\n'; "
                        "elif [ \"$*\" = 'dsh --profile headless --help' ]; then echo usage; "
                        "elif [ \"$*\" = 'cli capabilities --json' ]; then "
                        f"printf '%s\\n' '{output}'; exit {exit_code}; "
                        "else exit 2; fi\n"
                    )
                    for relative in (".bun/bin/dst", ".local/bin/dst"):
                        (home / relative).write_text(body)
                    report = {}
                    native_macos.check_pinned_tools(home, plan, report)
                    self.assertEqual(report["dsh_adapter"]["status"], expected)
            report = {}
            native_macos.check_pinned_tools(home, {"packages": [], "agentPackages": plan["agentPackages"][:1]}, report)
            self.assertEqual(report["dsh_adapter"], {"status": "not-selected"})


class NativeVerifierRecordedVersionTests(unittest.TestCase):
    def test_a_resolved_install_is_checked_against_the_recorded_version(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-recorded-version-") as temporary:
            home = Path(temporary) / "device with spaces"
            for relative in (".bun/bin/demo", ".local/bin/demo"):
                target = home / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("#!/bin/sh\nprintf 'demo 1.2.4\\n'\n")
                target.chmod(0o755)
            for relative, body in ((".pixi/bin/pixi", "pixi 0.83.0"),
                                   (".cargo/bin/rustup", "rustup 1.29.2")):
                target = home / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"#!/bin/sh\nprintf '{body}\\n'\n")
                target.chmod(0o755)
            history = home / ".local/bin/dotfiles-history"
            history.write_text("#!/bin/sh\nprintf 'pending activation\\n'\n")
            history.chmod(0o755)
            state = home / ".local/state/dotfiles/agents.lock.tsv"
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text("demo|bun|1.2.4|1.2.3\n")
            plan = {"packages": [], "agentPackages": [
                {"name": "demo", "manager": "bun", "commands": ["demo"],
                 "version": "1.2.3", "policy": "exact"}]}
            report = {}
            native_macos.check_pinned_tools(home, plan, report)
            self.assertEqual(report["versions"]["demo"], "demo 1.2.4")

            for relative in (".bun/bin/demo", ".local/bin/demo"):
                (home / relative).write_text("#!/bin/sh\nprintf 'demo 1.2.3\\n'\n")
            with self.assertRaisesRegex(RuntimeError, "installed agent version: demo"):
                native_macos.check_pinned_tools(home, plan, {})

            state.write_text("demo|bun|1.2.4|1.2.2\n")
            for relative in (".bun/bin/demo", ".local/bin/demo"):
                (home / relative).write_text("#!/bin/sh\nprintf 'demo 1.2.4\\n'\n")
            with self.assertRaisesRegex(RuntimeError, "recorded agent floor: demo"):
                native_macos.check_pinned_tools(home, plan, {})


if __name__ == "__main__":
    unittest.main()
