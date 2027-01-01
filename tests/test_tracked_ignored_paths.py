"""Keep paths excluded by the root .gitignore out of the Git index."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1]


def staged_credentials(root):
    # Check staged bytes, even if the working copy was already cleaned.
    # Quiet mode keeps matching lines out of test diagnostics.
    patterns = [
        r"(sk-|glmfix_|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{20,}",
        r"Bearer[[:space:]]+[A-Za-z0-9_+./=-]{16,}",
        r"(api[_-]?key|auth[_-]?token|access[_-]?token|password|client_secret)"
        r"""["']?[[:space:]]*[:=][[:space:]]*["']?[A-Za-z0-9_+/-]{12,}""",
        r"https?://[^/[:space:]:@$]+:[^/[:space:]:@$]+@",
    ]
    result = subprocess.run(
        ["git", "grep", "--cached", "--threads=1", "-IqiE", "|".join(patterns),
         "--", "deployment", "dot_*", "bootstrap.sh", "bootstrap.ps1", "system", "clash"],
        cwd=root, capture_output=True,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError("could not check staged deployment files for credentials")
    return result.returncode == 0


class TrackedIgnoredPathTests(unittest.TestCase):
    def test_staged_deployment_files_contain_no_literal_credentials(self):
        if not (SOURCE / ".git").exists():
            self.skipTest("Git index is unavailable in this source export")
        self.assertFalse(staged_credentials(SOURCE), "Review staged deployment credentials privately")

    def test_scan_checks_index_even_when_working_copy_was_cleaned(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            path = Path(root) / "dot_config/agent/settings.json"
            path.parent.mkdir(parents=True)
            for line in ('{"ANTHROPIC_AUTH_TOKEN":"synthetic-fixture"}',
                         'Authorization: Bearer synthetic-fixture', 'example = "sk-' + 'A' * 32 + '"'):
                path.write_text(line)
                subprocess.run(["git", "add", "--", path], cwd=root, check=True)
                path.write_text('{"apiKey":"$API_KEY"}')
                self.assertTrue(staged_credentials(root))
            subprocess.run(["git", "add", "--", path], cwd=root, check=True)
            self.assertFalse(staged_credentials(root))

    def test_device_history_and_authentication_paths_are_ignored(self):
        if not (SOURCE / ".git").exists():
            self.skipTest("Git index is unavailable in this source export")
        paths = [
            "dot_local/state/dotfiles/handoff/task", ".local/state/dotfiles/handoff/task",
            "nushell/nu_history.txt", "dot_bash_history", ".zsh_history", "dot_config/nushell/history.txt",
            "dot_config/nushell/history.sqlite3-wal", "dot_local/state/dotfiles/history-local/current",
            "dot_local/share/atuin/meta.db", "claude/mcp.json", "claude/glm-settings.json",
            "dot_config/dotfiles/magpie.env", "dot_config/magpie/settings.json", ".codex/history.jsonl",
            ".pi/agent/auth.json", ".claude/.credentials.json", ".env.local", ".netrc", ".npmrc",
            "dot_codex/history.jsonl", "dot_claude/dot_credentials.json", "dot_env", "dot_netrc",
        ]
        result = subprocess.run(["git", "check-ignore", "--no-index", "--stdin", "-z"], cwd=SOURCE,
                                input=("\0".join(paths) + "\0").encode(), capture_output=True, check=True)
        self.assertCountEqual(result.stdout.decode().rstrip("\0").split("\0"), paths)

    def test_ignored_paths_are_not_tracked(self):
        if not (SOURCE / ".git").exists():
            self.skipTest("Git index is unavailable in this source export")
        git = shutil.which("git")
        self.assertIsNotNone(git, "Git is required to verify an indexed checkout")
        result = subprocess.run(
            [git, "ls-files", "-z", "--cached", "--ignored", "--exclude-from=.gitignore"],
            cwd=SOURCE,
            check=True,
            capture_output=True,
        )
        count = result.stdout.count(b"\0")
        self.assertEqual(
            0, count,
            f"{count} indexed path(s) match .gitignore. Review the Git index locally "
            "and unstage any private or generated files without displaying their contents.",
        )
