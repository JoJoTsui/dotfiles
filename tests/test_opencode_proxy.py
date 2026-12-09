"""The OpenCode launcher gives the client and its service one proxied route."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
LAUNCHER = SOURCE / "dot_local/bin/executable_dotfiles-opencode"
WITH_PROXY = SOURCE / "dot_local/bin/executable_with-proxy"

CLIENT = """#!/bin/sh
printf 'args:%s\n' "$*"
printf 'HTTP_PROXY=%s\n' "${HTTP_PROXY:-}"
printf 'https_proxy=%s\n' "${https_proxy:-}"
exit "${DOTFILES_TEST_EXIT:-0}"
"""

# A launcher that answers --if-available, the way the managed one does.
AWARE = """#!/bin/sh
printf '%s\n' "$*" >> "$DOTFILES_TEST_CALLS"
if [ "$1" = "--if-available" ]; then
    shift
fi
export HTTP_PROXY="http://127.0.0.1:9999"
export https_proxy="http://127.0.0.1:9999"
exec "$@"
"""

# A launcher from before the option existed: it execs the option as a command
# and fails, which is how the managed launcher learns it is not supported.
LEGACY = """#!/bin/sh
printf '%s\n' "$*" >> "$DOTFILES_TEST_CALLS"
if [ "$1" = "--if-available" ]; then
    exit 127
fi
export HTTP_PROXY="http://127.0.0.1:9999"
export https_proxy="http://127.0.0.1:9999"
exec "$@"
"""

PGREP = """#!/bin/sh
printf '%s\n' "$DOTFILES_TEST_LAUNCHER_PID" "$DOTFILES_TEST_OTHER_PID" "$DOTFILES_TEST_SERVICE_PID"
"""


class OpenCodeLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-opencode-")
        self.root = Path(self.temporary.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.proc = self.root / "proc"
        self.proc.mkdir()
        self.client = self.bin / "opencode"
        self.client.write_text(CLIENT)
        self.client.chmod(0o755)
        self.calls = self.root / "calls"
        self.environment = {
            # A restricted PATH keeps the device's own opencode out of the
            # fixture, so "the client is missing" means exactly that.
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.root),
            "DOTFILES_TEST_CALLS": str(self.calls),
            "DOTFILES_PROC_ROOT": str(self.proc),
        }

    def tearDown(self):
        self.temporary.cleanup()

    def install(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)
        return path

    def install_real_launcher(self):
        shutil.copy(WITH_PROXY, self.bin / "with-proxy")
        (self.bin / "with-proxy").chmod(0o755)

    def recorded_calls(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def run_launcher(self, *arguments, environment=None):
        merged = dict(self.environment)
        merged.update(environment or {})
        return subprocess.run([str(LAUNCHER), *arguments], capture_output=True,
                              text=True, env=merged, timeout=30)

    def test_the_client_runs_through_the_managed_endpoint(self):
        self.install_real_launcher()
        result = self.run_launcher(
            "run", "--standalone", "task",
            environment={"PROXY_HTTP": "http://127.0.0.1:9999"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("args:run --standalone task", result.stdout)
        self.assertIn("HTTP_PROXY=http://127.0.0.1:9999", result.stdout)
        self.assertIn("https_proxy=http://127.0.0.1:9999", result.stdout)

    def test_the_launcher_asks_whether_the_option_is_answered(self):
        self.install("with-proxy", AWARE)
        self.run_launcher("run")
        self.assertIn("--if-available true", self.recorded_calls())

    def test_the_option_is_used_when_the_launcher_answers_it(self):
        self.install("with-proxy", AWARE)
        result = self.run_launcher("run", "--standalone")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--if-available opencode run --standalone", self.recorded_calls())

    def test_a_legacy_launcher_keeps_the_plain_proxied_route(self):
        self.install("with-proxy", LEGACY)
        result = self.run_launcher("run", "--standalone")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("opencode run --standalone", self.recorded_calls())
        self.assertNotIn("--if-available opencode run --standalone",
                         self.recorded_calls())
        # The client still runs through the route it had before the option.
        self.assertIn("HTTP_PROXY=http://127.0.0.1:9999", result.stdout)

    def test_a_missing_client_is_refused(self):
        self.install_real_launcher()
        self.client.unlink()
        result = self.run_launcher("run", environment={"PROXY_HTTP": "http://127.0.0.1:9999"})
        self.assertEqual(result.returncode, 127)
        self.assertIn("opencode is not installed", result.stderr)

    def test_the_exit_status_passes_through(self):
        self.install_real_launcher()
        result = self.run_launcher(
            "run", environment={"PROXY_HTTP": "http://127.0.0.1:9999",
                                "DOTFILES_TEST_EXIT": "7"})
        self.assertEqual(result.returncode, 7)

    def seed_processes(self):
        """Two matches: the launcher itself and the shared service."""
        launcher = self.proc / "4242"
        launcher.mkdir()
        # The launcher's own command line carries the service string when a
        # task names it, and it is not the service.
        (launcher / "cmdline").write_bytes(
            f"bash {LAUNCHER} run --standalone serve --service\x00".encode())
        (launcher / "environ").write_bytes(b"PATH=/usr/bin\x00HOME=/root\x00")
        other = self.proc / "6161"
        other.mkdir()
        # Another process mentions the service string without being it.
        (other / "cmdline").write_bytes(b"grep -r serve --service /home\x00")
        (other / "environ").write_bytes(b"PATH=/usr/bin\x00HOME=/root\x00")
        service = self.proc / "5151"
        service.mkdir()
        (service / "cmdline").write_bytes(
            b"/home/.bun/managed/opencode/node_modules/@opencode/cli/bin/opencode.exe serve --service\x00")
        (service / "environ").write_bytes(b"PATH=/usr/bin\x00HOME=/root\x00")

    def test_a_service_without_the_proxy_is_reported(self):
        self.install("with-proxy", AWARE)
        self.install("pgrep", PGREP)
        self.seed_processes()
        result = self.run_launcher(
            "run", environment={"DOTFILES_TEST_LAUNCHER_PID": "4242",
                                "DOTFILES_TEST_OTHER_PID": "6161",
                                "DOTFILES_TEST_SERVICE_PID": "5151"})
        self.assertIn("5151", result.stderr)
        self.assertIn("pkill", result.stderr)
        # The launcher matches its own command line, and another process
        # merely mentions the service string; neither is the service.
        self.assertNotIn("4242", result.stderr)
        self.assertNotIn("6161", result.stderr)

    def test_a_service_that_has_the_proxy_is_not_reported(self):
        self.install("with-proxy", AWARE)
        self.install("pgrep", PGREP)
        self.seed_processes()
        (self.proc / "5151" / "environ").write_bytes(
            b"HTTPS_PROXY=http://127.0.0.1:7890\x00")
        result = self.run_launcher(
            "run", environment={"DOTFILES_TEST_LAUNCHER_PID": "4242",
                                "DOTFILES_TEST_OTHER_PID": "6161",
                                "DOTFILES_TEST_SERVICE_PID": "5151"})
        self.assertNotIn("5151", result.stderr)


if __name__ == "__main__":
    unittest.main()
