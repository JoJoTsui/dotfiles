"""Ego Lite on native desktops. Check the launcher without opening a browser."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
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
