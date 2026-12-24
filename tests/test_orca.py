"""Exercise the standalone installer and worker launcher without network."""
import hashlib
import os
import platform
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def test_published_targets_and_assets(self):
        lines = (SOURCE / "deployment/orca/releases.tsv").read_text().splitlines()
        rows = (line.split("|") for line in lines if line and not line.startswith("#"))
        self.assertCountEqual(
            [(row[0], row[2], row[7].rsplit("/", 1)[-1]) for row in rows],
            [("orca", "linux-x86_64", "orca-server-linux-x64.tar.gz"),
             ("orca", "macos-aarch64", "orca-macos-arm64.dmg"),
             ("orca", "windows-x86_64", "orca-windows-setup.exe")],
        )


@unittest.skipUnless(platform.system() == "Linux" and platform.machine() in {"x86_64", "amd64"},
                     "Linux x64 server bundle")
class OrcaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.env = dict(os.environ, HOME=str(self.home), DEPLOY_HOME=str(self.home),
                        PATH=f"{self.home}:{os.environ['PATH']}")
        self.launcher = self.home / ".local/bin/orca-ide"
        curl = self.home / "curl"
        curl.write_text("""#!/bin/bash
set -eu
test ! -f "$HOME/offline"
case "$*" in
    */releases/latest) echo "https://github.com/stablyai/orca/releases/tag/v$VERSION" ;;
    */orca-server-sha256sums.txt) echo "$DIGEST  orca-server-linux-x64.tar.gz" ;;
    *"/v$VERSION/orca-server-linux-x64.tar.gz -o "*) cp "$HOME/server.tgz" "${!#}" ;;
    *) exit 22 ;;
esac
""")
        curl.chmod(0o755)
        self.bundle("1.2.3")

    def bundle(self, version, broken=False):
        program = self.home / "cli"
        program.write_text(f"""#!/bin/sh
case "$*" in
    --version) echo "orca-ide {version}" ;;
    "serve --help") exit {int(broken)} ;;
    *) exit 2 ;;
esac
""")
        program.chmod(0o755)
        package = self.home / "server.tgz"
        with tarfile.open(package, "w:gz") as archive:
            archive.add(program, arcname="server/bin/orca-ide")
        self.env.update(VERSION=version, DIGEST=hashlib.sha256(package.read_bytes()).hexdigest())

    def invoke(self, action, *args, success=True):
        result = subprocess.run(["bash", SOURCE / "deployment/orca.sh", action, *args],
                                env=self.env, text=True, capture_output=True, timeout=20, check=False)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout if success else result.stderr

    def test_unsupported_targets_stop_before_download_or_home_changes(self):
        uname = self.home / "uname"
        uname.write_text("""#!/bin/sh
case "$1" in
    -s) echo "$TEST_SYSTEM" ;;
    -m) echo "$TEST_ARCH" ;;
esac
""")
        uname.chmod(0o755)
        (self.home / "curl").write_text('#!/bin/sh\ntouch "$HOME/download"\nexit 1\n')
        for system, arch, args, error in (
            ("Linux", "aarch64", [], "unsupported target linux-aarch64"),
            ("Darwin", "x86_64", [], "unsupported target macos-x86_64"),
            ("Linux", "x86_64", ["--desktop"], "unexpected arguments"),
        ):
            with self.subTest(system=system, arch=arch, args=args):
                self.env.update(TEST_SYSTEM=system, TEST_ARCH=arch)
                self.assertIn(error, self.invoke("install", *args, success=False))
                self.assertFalse((self.home / "download").exists())
                self.assertFalse((self.home / ".local").exists())

    def test_install_offline_reuse_update_and_no_downgrade(self):
        self.invoke("install")
        offline = self.home / "offline"
        offline.touch()
        self.assertIn("1.2.3", self.invoke("install"))
        self.assertIn("1.2.3", self.invoke("status"))
        offline.unlink()
        self.bundle("1.2.4")
        self.invoke("update")
        self.assertIn("1.2.4", subprocess.check_output(
            [self.launcher, "--version"], env=self.env, text=True))
        self.bundle("1.2.2")
        self.invoke("update")
        self.assertIn("1.2.4", self.invoke("status"))

    def test_invalid_candidates_preserve_previous_installation(self):
        self.invoke("install")
        self.bundle("1.2.4")
        self.env["DIGEST"] = "0" * 64
        self.invoke("update", success=False)
        self.bundle("1.2.4", broken=True)
        self.invoke("update", success=False)
        self.assertIn("1.2.3", self.invoke("status"))

    def test_preserve_unmanaged_launcher(self):
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text("device-owned")
        self.invoke("install", success=False)
        self.assertEqual(self.launcher.read_text(), "device-owned")


class StateTests(unittest.TestCase):
    def test_project_state_is_ignored_in_another_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(["git", "init", "-q", directory], check=True)
            subprocess.run(["git", "-C", directory, "-c",
                            f"core.excludesFile={SOURCE / 'dot_config/git/ignore'}",
                            "check-ignore", "-q", ".herdr/PROJECT_STATE.md"], check=True)


@unittest.skipUnless(platform.system() in {"Linux", "Darwin"}, "Unix worker launcher")
class WorkerTests(unittest.TestCase):
    cli = "orca-ide" if platform.system() == "Linux" else "orca"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.log = self.home / "calls"
        if jq := shutil.which("jq"):
            (self.home / "jq").symlink_to(jq)
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.home),
            "CREATE_REPLY": '{"result":{"terminal":{"handle":"term_123"}}}',
            "WAIT_REPLY": '{"result":{"wait":{"handle":"term_123","condition":"tui-idle",'
                          '"satisfied":true,"status":"running"}}}',
        }
        for name in (self.cli, "dotfiles-magpie"):
            stub = self.home / name
            stub.write_text("""#!/bin/bash
{ printf '%q ' "${0##*/}" "$@"; echo; } >> "$HOME/calls"
case "$1 $2" in
    "terminal create") echo "$CREATE_REPLY" ;;
    "terminal wait") echo "$WAIT_REPLY" ;;
    "orchestration worker-start") echo '{"result":"receipt"}' ;;
esac
if [ "$FAIL" = "$1 $2" ]; then exit 1; fi
""")
            stub.chmod(0o755)

    def worker(self, *args, success=True, **env):
        self.log.write_text("")
        result = subprocess.run(
            ["/bin/bash", SOURCE / "deployment/orca/worker.sh", *args],
            env={**self.env, **env},
            text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.calls = [shlex.split(line) for line in self.log.read_text().splitlines()]
        return result.stdout

    def test_native_worker_uses_only_selected_agent_and_model(self):
        for client, model in (("pi", "magpie/group/workhorse"),
                              ("opencode", "magpie/group/workhorse"),
                              ("claude", "group/workhorse"),
                              ("codex", "gpt-6.1-terra")):
            with self.subTest(client=client):
                start = [self.cli, "orchestration", "worker-start", "--task", "task_demo",
                         "--worktree", "current", "--agent", client, "--model", model,
                         "--full", "--json"]
                self.assertEqual(shlex.split(self.worker("task_demo", client)), start)
                self.assertEqual(self.calls, [])
                self.worker("--start", "task_demo", client)
                self.assertEqual(self.calls[-1], start)
                self.assertEqual(["dotfiles-magpie", "status"] in self.calls, client != "codex")

    def test_invalid_ids_and_implicit_profiles_stop_before_preflight(self):
        for args in (("", "codex"), ("--help", "pi"), ("task;echo", "mcode"),
                     ("task_demo", "magpie"), ("task_demo", "codex", "-p", "magpie")):
            with self.subTest(args=args):
                self.assertFalse(self.worker("--start", *args, success=False))
                self.assertEqual(self.calls, [])

    @unittest.skipUnless(shutil.which("jq"), "jq required for terminal dispatch")
    def test_explicit_terminal_routes_preview_and_dispatch(self):
        wait = [self.cli, "terminal", "wait", "--terminal", "term_123", "--for", "tui-idle",
                "--timeout-ms", "30000", "--json"]
        dispatch = [self.cli, "orchestration", "worker-start", "--task", "task_demo",
                    "--terminal", "term_123", "--full", "--json"]
        for client, command in (
            ("mcode", "exec mcode --model custom_provider:magpie/group~workhorse"),
            ("codex-magpie", "exec codex -p magpie --model group/workhorse"),
        ):
            with self.subTest(client=client):
                create = [self.cli, "terminal", "create", "--worktree", "current",
                          "--command", command, "--json"]
                preview = self.worker("task_demo", client)
                self.assertEqual(self.calls, [])
                self.assertEqual(preview.count("TERMINAL_HANDLE"), 2)
                commands = preview.replace("TERMINAL_HANDLE", "term_123").splitlines()
                self.assertEqual([shlex.split(line) for line in commands],
                                 [create, wait, dispatch])
                self.assertEqual(self.worker("--start", "task_demo", client), '{"result":"receipt"}\n')
                self.assertIn(["dotfiles-magpie", "status"], self.calls)
                self.assertEqual(self.calls[-3:], [create, wait, dispatch])

    @unittest.skipUnless(shutil.which("jq"), "jq required for terminal dispatch")
    def test_terminal_failures_never_guess_a_handle_or_retry_a_dispatch(self):
        for env, expected in (
            ({"FAIL": "terminal create"}, ["create"]),
            ({"CREATE_REPLY": "{}"}, ["create"]),
            ({"CREATE_REPLY": '{"result":{"terminal":{"handle":"--help"}}}'}, ["create"]),
            ({"CREATE_REPLY": self.env["CREATE_REPLY"] * 2}, ["create"]),
            ({"FAIL": "terminal wait"}, ["create", "wait"]),
            ({"WAIT_REPLY": self.env["WAIT_REPLY"].replace("true", "false")}, ["create", "wait"]),
            ({"WAIT_REPLY": self.env["WAIT_REPLY"].replace("123", "456")}, ["create", "wait"]),
            ({"FAIL": "orchestration worker-start"}, ["create", "wait", "worker-start"]),
        ):
            with self.subTest(env=env):
                self.worker("--start", "task_demo", "codex-magpie", success=False, **env)
                actions = [call[2] for call in self.calls
                           if call[1] == "terminal" or call[1:3] == ["orchestration", "worker-start"]]
                self.assertEqual(actions, expected)
