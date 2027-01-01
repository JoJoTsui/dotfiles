import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "deployment/orca"
POWERSHELL = os.environ.get("DOTFILES_TEST_POWERSHELL") or "powershell.exe"
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


@unittest.skipUnless(os.name == "nt" and shutil.which(POWERSHELL) and CSC.exists(), "native Windows Dot binding")
class DotBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = tempfile.TemporaryDirectory(prefix="dot binding ")
        cls.addClassCleanup(tools.cleanup)
        cls.source = Path(tools.name)
        shutil.copyfile(SOURCE / "bind-dot-mail.ps1", cls.source / "bind-dot-mail.ps1")
        shutil.copyfile(SOURCE / "dot-node.ps1", cls.source / "dot-node.ps1")
        (cls.source / "dot-mail.mjs").write_bytes(b"offline helper")
        (cls.source / "owner-dispatch.js").write_bytes(b"current plugin")
        fake = cls.source / "node.cs"
        fake.write_text("""using System;
class Node {
    static int Main(string[] args) {
        if (args.Length == 1 && args[0] == "--version") {
            Console.WriteLine("v26.15.0");
            return 0;
        }
        if (args.Length != 2 || args[0] != Environment.GetEnvironmentVariable("HELPER")
            || args[1] != "--profile") return 2;
        Console.WriteLine(Environment.GetEnvironmentVariable("REPLY"));
        if (Environment.GetEnvironmentVariable("FAIL_PROFILE") == "1") {
            Console.Error.WriteLine("private-account");
            return 1;
        }
        return 0;
    }
}
""")
        subprocess.run([str(CSC), "/nologo", "/out:node.exe", str(fake)],
                       cwd=cls.source, check=True, timeout=30)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dot home ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.script = self.source / "bind-dot-mail.ps1"
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        APPDATA=str(self.home), LOCALAPPDATA=str(self.home),
                        HELPER=str(self.source / "dot-mail.mjs"), REPLY=json.dumps({"gmailSha256": "b" * 64}))
        tools = self.home / ".pixi/bin"
        tools.mkdir(parents=True)
        shutil.copyfile(self.source / "node.exe", tools / "node.exe")
        bot = self.home / ".orca/bots/feishu-dispatch"
        self.config = bot / ".opencode"
        (self.config / "plugins").mkdir(parents=True)
        self.plugin = self.config / "plugins/owner-dispatch.js"
        self.plugin.write_bytes(b"current plugin")
        self.owner = self.config / "owner-dispatch.json"
        self.owner.write_text(json.dumps({"ownerSessionSha256": "a" * 64, "sshPort": 2222}))
        self.binding = self.config / "dot-mail.json"
        self.helper = self.config / "dot-mail.mjs"
        self.soul = bot / "SOUL.md"
        for path in (self.soul, bot / "opencode.jsonc", self.config / "opencode.jsonc",
                     self.config / "dot.md", self.config / "plugins/local.js", self.config / "herdr-prompt.sh"):
            path.write_bytes(b"device-owned")

    def bind(self, address="User+box@team.DotMail.com", computer="PC 1.local", mac=None, **env):
        args = [POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(self.script),
                "-DotAddress", address, "-ComputerName", computer]
        if mac is not None:
            args.extend(["-MacComputerName", mac])
        return subprocess.run(
            args,
            cwd=self.home, capture_output=True, text=True, timeout=20, check=False,
            env=dict(self.env, **env),
        )

    def installed(self):
        return {p: (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.config.parent.rglob("*") if p.is_file()}

    def previous_install(self):
        self.helper.write_bytes(b"previous helper")
        self.plugin.write_bytes(b"previous plugin")
        helper_hash = hashlib.sha256(self.helper.read_bytes()).hexdigest()
        plugin_hash = hashlib.sha256(self.plugin.read_bytes()).hexdigest()
        script = self.script.read_text(encoding="utf-8").replace(
            "11315f79c6c8941ddbf04dd5f6db5aa9a0a176e485f2b2d7d58262fe175dd097", helper_hash
        ).replace(
            "793e7ce52139a75f54033e9b2d8790f8df78a360c76a187732a71c53e317b2c7", plugin_hash
        )
        self.script = self.source / "upgrade.ps1"
        self.script.write_text(script, encoding="utf-8")
        original = json.dumps({
            "recipient": "user+box@team.dotmail.com", "computer": "PC 1.local",
            "gmailSha256": "b" * 64, "ownerSessionSha256": "a" * 64,
            "helperSha256": helper_hash,
        }, separators=(",", ":")).encode()
        self.binding.write_bytes(original)
        return original

    def test_bind_preserves_device_files_and_replay_is_a_no_op(self):
        prior = self.installed()
        result = self.bind()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.helper.read_bytes(), b"offline helper")
        self.assertEqual(json.loads(self.binding.read_text(encoding="utf-8")), {
            "recipient": "user+box@team.dotmail.com", "computer": "PC 1.local",
            "gmailSha256": "b" * 64, "ownerSessionSha256": "a" * 64,
            "helperSha256": hashlib.sha256(b"offline helper").hexdigest(),
        })
        installed = self.installed()
        self.assertEqual(installed.keys() - prior.keys(), {self.binding, self.helper})
        self.assertEqual({path: installed[path] for path in prior}, prior)
        rerun = self.bind()
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        self.assertEqual(self.installed(), installed)

    def test_bind_with_only_the_starter_node(self):
        starter = self.home / ".local/share/dotfiles/starter/bin/node.exe"
        starter.parent.mkdir(parents=True)
        (self.home / ".pixi/bin/node.exe").rename(starter)
        result = self.bind()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.binding.read_bytes())["gmailSha256"], "b" * 64)
        self.assertFalse((self.home / ".pixi/bin/node.exe").exists())

    def test_unusable_shared_node_does_not_hide_the_working_starter(self):
        shared = self.home / ".pixi/bin/node.exe"
        starter = self.home / ".local/share/dotfiles/starter/bin/node.exe"
        starter.parent.mkdir(parents=True)
        shared.rename(starter)
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32/tar.exe", shared)
        before = shared.read_bytes()
        result = self.bind()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(shared.read_bytes(), before)
        self.assertTrue(self.binding.is_file())

    def assert_refused(self, **params):
        before = self.installed()
        result = self.bind(**params)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.installed(), before)
        self.assertNotIn("private-account", result.stdout + result.stderr)

    def test_add_mac_once_and_keep_it_when_omitted(self):
        result = self.bind()
        self.assertEqual(result.returncode, 0, result.stderr)
        windows = json.loads(self.binding.read_bytes())
        mac = "我的 Mac-1.local"
        result = self.bind(mac=mac)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.binding.read_bytes()), dict(windows, macComputer=mac))
        bound = self.installed()
        for name in (None, mac):
            result = self.bind(mac=name)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.installed(), bound)
        self.assert_refused(mac="Other Mac")
        self.assert_refused(mac=mac.lower())

    def test_requires_a_safe_distinct_mac_on_first_bind_and_replay(self):
        for mac in ("pc 1.LOCAL", " PC 1.local ", "Mac ", "", "Mac\r\nother", 'Mac"other', "m" * 129):
            with self.subTest(mac=mac):
                self.assert_refused(mac=mac)
        result = self.bind(mac="Studio")
        self.assertEqual(result.returncode, 0, result.stderr)
        settings = json.loads(self.binding.read_bytes())
        self.assertEqual(settings["computer"], "PC 1.local")
        self.assertEqual(settings["macComputer"], "Studio")
        self.assertNotIn("legacyWindowsSha256", settings)
        for invalid in ("pc 1.local", "", "Bad\nMac", ["Studio"], None):
            with self.subTest(stored=invalid):
                self.binding.write_bytes(json.dumps(dict(settings, macComputer=invalid), separators=(",", ":")).encode())
                self.assert_refused()

    def test_upgrade_keeps_windows_receipts_and_can_add_mac_later(self):
        original = self.previous_install()
        before = self.installed()
        result = self.bind()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.helper.read_bytes(), b"offline helper")
        self.assertEqual(self.plugin.read_bytes(), b"current plugin")
        expected = dict(json.loads(original), helperSha256=hashlib.sha256(b"offline helper").hexdigest(),
                        legacyWindowsSha256=hashlib.sha256(original).hexdigest())
        self.assertEqual(json.loads(self.binding.read_bytes()), expected)
        after = self.installed()
        self.assertEqual({path for path in before if before[path] != after[path]},
                         {self.helper, self.plugin, self.binding})
        result = self.bind(mac="Studio")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.binding.read_bytes()), dict(expected, macComputer="Studio"))
        after = self.installed()
        result = self.bind()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed(), after)

    def test_resume_upgrade_when_helper_or_both_tools_already_published(self):
        original = self.previous_install()
        self.helper.write_bytes(b"offline helper")
        for plugin in (b"previous plugin", b"current plugin"):
            with self.subTest(plugin=plugin):
                self.plugin.write_bytes(plugin)
                self.binding.write_bytes(original)
                result = self.bind(mac="Studio")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.plugin.read_bytes(), b"current plugin")
                self.assertEqual(json.loads(self.binding.read_bytes()), dict(
                    json.loads(original), helperSha256=hashlib.sha256(b"offline helper").hexdigest(),
                    legacyWindowsSha256=hashlib.sha256(original).hexdigest(), macComputer="Studio",
                ))
                self.assert_refused(mac="Another Mac")

    def test_upgrade_requires_an_exact_matching_windows_binding_before_writing(self):
        original = self.previous_install()
        old = json.loads(original)
        for field, value in (
            ("recipient", "other@dotmail.com"), ("computer", "Other PC"), ("macComputer", "Studio"),
            ("gmailSha256", "c" * 64), ("ownerSessionSha256", "d" * 64), ("helperSha256", "e" * 64),
            ("legacyWindowsSha256", "f" * 64), ("unknown", True),
        ):
            with self.subTest(field=field):
                changed = dict(old, **{field: value})
                self.binding.write_bytes(json.dumps(changed, separators=(",", ":")).encode())
                self.assert_refused(mac="Studio")
        self.binding.write_bytes(original + b"\n")
        self.assert_refused()
        self.binding.write_bytes(original)
        self.assert_refused(FAIL_PROFILE="1")
        self.helper.write_bytes(b"local helper")
        self.assert_refused(mac="Studio")

    def test_upgraded_binding_rejects_a_forged_receipt_hash(self):
        self.previous_install()
        result = self.bind(mac="Studio")
        self.assertEqual(result.returncode, 0, result.stderr)
        changed = dict(json.loads(self.binding.read_bytes()), legacyWindowsSha256="c" * 64)
        self.binding.write_bytes(json.dumps(changed, separators=(",", ":")).encode())
        self.assert_refused()

    def test_upgrade_refuses_hard_linked_binding_and_helper(self):
        self.previous_install()
        for path in (self.binding, self.helper):
            with self.subTest(path=path.name):
                link = self.home / path.name
                os.link(path, link)
                self.assert_refused(mac="Studio")
                link.unlink()

    def test_requires_one_dot_recipient_and_a_safe_computer_name(self):
        for address in ("a@dotmail.com,b@dotmail.com", "a@dotmail.com.invalid", "a..b@dotmail.com",
                        "a@-team.dotmail.com", "a@dotmail.com\n"):
            with self.subTest(address=address):
                self.assert_refused(address=address)
        for computer in ("pc\r\nother", 'pc"other', "  "):
            with self.subTest(computer=computer):
                self.assert_refused(computer=computer)
        result = self.bind(address="a@dotmail.com", computer="我的 PC-2_3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.binding.read_text(encoding="utf-8"))["computer"], "我的 PC-2_3")

    def test_needs_an_existing_owner_and_unmodified_tools(self):
        for path, change in ((self.soul, None), (self.owner, b'{"ownerSessionSha256":"short"}'),
                             (self.plugin, None), (self.plugin, b"custom plugin"),
                             (self.helper, b"custom helper"), (self.binding, b"device config")):
            with self.subTest(path=path.name, change=change):
                original = path.read_bytes() if path.exists() else None
                if change is None:
                    path.unlink()
                else:
                    path.write_bytes(change)
                try:
                    self.assert_refused()
                finally:
                    if original is None:
                        path.unlink()
                    else:
                        path.write_bytes(original)

    def test_refuses_links_to_local_files_and_directories(self):
        link = self.home / "other.js"
        os.link(self.plugin, link)
        self.assert_refused()
        link.unlink()
        plugins = self.plugin.parent
        target = self.home / "elsewhere"
        plugins.rename(target)
        subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                        "New-Item -ItemType Junction -Path $env:PLUGINS -Target $env:TARGET | Out-Null"],
                       env=dict(self.env, PLUGINS=str(plugins), TARGET=str(target)),
                       cwd=self.home, check=True, timeout=20)
        self.assertTrue(plugins.is_dir())
        self.assert_refused()

    def test_profile_failures_are_private_and_cannot_change_the_bot(self):
        self.assert_refused(FAIL_PROFILE="1")
        for reply in ("private-account", json.dumps({"gmailSha256": "private-account"}),
                      json.dumps({"gmailSha256": "a" * 64, "email": "private-account"})):
            with self.subTest(reply=reply):
                self.assert_refused(REPLY=reply)

    def test_cannot_retarget_an_existing_binding(self):
        result = self.bind()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_refused(address="another@dotmail.com")
        self.assert_refused(computer="Another PC")
        self.assert_refused(REPLY=json.dumps({"gmailSha256": "c" * 64}))
        self.owner.write_text(json.dumps({"ownerSessionSha256": "d" * 64}))
        self.assert_refused()


if __name__ == "__main__":
    unittest.main()
