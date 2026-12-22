"""Exercise the public command with a disposable project and toolchain."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMMAND = (
    Path(__file__).resolve().parents[1] / "dot_local/bin/executable_dotfiles-dev-check"
)


@unittest.skipUnless(os.name == "posix", "these fixtures use Unix command launchers")
class DevChecksTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.project = self.home / "a project"
        self.project.mkdir()
        self.tools = self.home / "tools"
        self.log = self.home / "log"
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.tools),
            "LOG": str(self.log),
        }

    def tool(self, name, directory=None):
        path = (directory or self.tools) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "with open(os.environ['LOG'], 'a') as log:\n"
            "    print(json.dumps([sys.argv, os.getcwd(), os.getenv('RUSTUP_AUTO_INSTALL'),\n"
            "        os.getenv('CARGO_NET_OFFLINE'), os.getenv('CONDA_PREFIX')]), file=log)\n"
            "if os.path.basename(sys.argv[0]) == os.getenv('FAIL'):\n"
            "    sys.exit(17)\n"
        )
        path.chmod(0o755)
        return path

    def invoke(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, str(COMMAND), *args],
            cwd=self.project,
            env=self.env,
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_default_status_and_plans_never_execute_tools(self):
        ruff = self.tool("ruff", self.project / ".venv/bin")
        self.tool("ty")
        self.tool("cargo")
        self.tool("cargo-fmt")
        self.tool("cargo-clippy")
        self.tool("actionlint")
        (self.project / "Cargo.toml").touch()
        self.assertIn("shellcheck", self.invoke())
        self.assertIn("missing", self.invoke("status", "shell", code=127))
        self.assertIn(str(ruff), self.invoke("status", "python"))
        self.assertIn("clippy", self.invoke("--plan", "rust"))
        self.assertIn("format", self.invoke("--plan", "python"))
        self.assertFalse(self.log.exists())

    def test_powershell_is_excluded_even_when_installed(self):
        self.tool("pwsh")
        self.assertNotIn("pwsh", self.invoke())
        self.assertNotIn("powershell", self.invoke("--help"))
        self.invoke("status", "powershell", code=2)
        self.invoke("powershell", "example.ps1", code=2)
        self.assertFalse(self.log.exists())

    def test_missing_tool_blocks_partial_checks(self):
        self.tool("ruff")
        self.assertIn("ty", self.invoke("python", code=127))
        self.assertFalse(self.log.exists())

    def test_python_prefers_project_tools_and_disables_configured_fixes(self):
        self.tool("ruff")
        local = self.tool("ruff", self.project / ".venv/bin")
        self.tool("ty")
        self.env["CONDA_PREFIX"] = str(self.tools)
        source = self.project / "-a file.py"
        source.touch()
        self.invoke("python", "--", source.name)
        lint, fmt, types = self.calls()
        self.assertEqual(lint[0][:2], [str(local), "check"])
        self.assertIn("--no-fix", lint[0])
        self.assertIn("--no-fix-only", lint[0])
        self.assertEqual(fmt[0][:2], [str(local), "format"])
        self.assertIn("--check", fmt[0])
        self.assertEqual(types[0][:2], [str(self.tools / "ty"), "check"])
        self.assertIsNone(types[-1])
        for call in (lint, fmt, types):
            self.assertEqual(call[0][-1], str(source))

    def test_python_uses_the_project_environment_for_global_ty(self):
        self.tool("ruff")
        self.tool("ty")
        venv = self.project / ".venv"
        venv.mkdir()
        (venv / "pyvenv.cfg").touch()
        self.invoke("python")
        argv = self.calls()[-1][0]
        self.assertEqual(argv[argv.index("--python") + 1], str(venv))

    def test_rust_checks_use_the_selected_workspace_and_the_existing_lock(self):
        self.tool("cargo")
        self.tool("cargo-fmt")
        self.tool("cargo-clippy")
        workspace = self.project / "nested workspace"
        workspace.mkdir()
        (workspace / "Cargo.toml").touch()
        self.invoke("rust", workspace.name)
        fmt, check, test, lint = self.calls()
        self.assertEqual(fmt[0][1:], ["fmt", "--all", "--check"])
        self.assertEqual(check[0][1], "check")
        self.assertEqual(test[0][1], "test")
        for command in (check, test):
            self.assertTrue(
                {"--offline", "--locked", "--workspace", "--all-targets"} <= set(command[0])
            )
        self.assertEqual(lint[0][1], "clippy")
        self.assertTrue(
            {"--offline", "--locked", "--workspace", "--all-targets"} <= set(lint[0])
        )
        self.assertEqual(lint[0][-3:], ["--", "-D", "warnings"])
        for call in (fmt, check, test, lint):
            self.assertEqual(call[1:4], [str(workspace.resolve()), "0", "true"])

    def test_shell_requires_files_and_propagates_formatter_failure(self):
        self.tool("shellcheck")
        self.tool("shfmt")
        self.invoke("shell", code=2)
        self.invoke("shell", ".", code=2)
        self.assertFalse(self.log.exists())
        self.env["FAIL"] = "shfmt"
        script = self.project / "check this.sh"
        script.touch()
        self.invoke("shell", script.name, code=17)
        lint, fmt = self.calls()
        self.assertEqual(lint[0][-1], str(script))
        self.assertIn("-d", fmt[0])
        self.assertNotIn("-w", fmt[0])
        self.assertEqual(fmt[0][-1], str(script))

    def test_github_actions_runs_actionlint_for_selected_workflows(self):
        self.tool("actionlint")
        workflow = self.project / "workflow.yml"
        workflow.touch()
        self.invoke("github-actions", workflow.name)
        [call] = self.calls()
        self.assertEqual(call[0][1:], [str(workflow)])

    def test_parse_checks_validate_each_path_without_running_the_scripts(self):
        for language, binary, extension, good, bad in (
            ("nu", "nu", "nu", "exit 23", "let x = ("),
            ("javascript", "bun", "mjs", "process.exit(23)", "const x = ("),
        ):
            with self.subTest(language=language):
                tool = os.environ.get(
                    "DOTFILES_TEST_" + binary.upper()
                ) or shutil.which(binary)
                if not tool:
                    self.skipTest(f"{binary} is unavailable")
                self.env["PATH"] = str(Path(tool).parent) + os.pathsep + os.defpath
                source = self.project / f"do not run '$file'.{extension}"
                source.write_text(good + "\n")
                broken = self.project / f"broken.{extension}"
                broken.write_text(bad + "\n")
                self.invoke(language, source.name)
                self.invoke(language, source.name, broken.name, code=1)


if __name__ == "__main__":
    unittest.main()
