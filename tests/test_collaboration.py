"""Windows collaboration uses only the selected account and resumes after pairing."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell.exe") or ""


@unittest.skipUnless(os.name == "nt" and POWERSHELL, "Windows PowerShell")
class CollaborationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        csc = (
            Path(os.environ["SystemRoot"])
            / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        )
        if not csc.is_file():
            raise unittest.SkipTest("Windows C# compiler required")
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        (root / "fixture.cs").write_text("""
using System;
using System.IO;
class App {
    static int Main(string[] args) {
        if (args.Length == 1 && args[0] == "--version") {
            Console.WriteLine("v26.15.0");
            return 0;
        }
        if (args.Length == 2 && args[1] == "--profile") {
            Console.WriteLine("{\\\"gmailSha256\\\":\\\"" + new string('b', 64) + "\\\"}");
            return 0;
        }
        if (args.Length < 2 || args[0] != "bot") return 2;
        if (args[1] == "set") {
            File.AppendAllText(Environment.GetEnvironmentVariable("EXAMPLE"), String.Join(" ", args) + "\\n");
            Console.WriteLine(Environment.GetEnvironmentVariable("SET_REPLY") ?? Environment.GetEnvironmentVariable("FAKE_REPLY"));
            return 0;
        }
        if (args[1] != "list") return 3;
        Console.WriteLine(Environment.GetEnvironmentVariable("FAKE_REPLY"));
        return 0;
    }
}
""")
        subprocess.run(
            [str(csc), "/nologo", "fixture.cs"], cwd=root, check=True, timeout=20
        )
        cls.fake = (root / "fixture.exe").read_bytes()

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix="collaboration "))
        root = Path(temp)
        self.home = root / "owner"
        self.bot = self.home / ".orca/bots/feishu-dispatch"
        self.plugin = self.home / ".config/opencode/plugins/orca-minimax.js"
        self.backend = (
            self.home
            / ".bun/managed/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe"
        )
        self.tools = self.bot / ".opencode"
        self.source = root / "deployment"
        (self.source / "collaboration").mkdir(parents=True)
        self.script = self.source / "collaboration.ps1"
        shutil.copyfile(ROOT / "deployment/collaboration.ps1", self.script)
        shutil.copytree(ROOT / "deployment/orca", self.source / "orca")
        self.events = root / "events.txt"
        self.ego_events = root / "ego-events.txt"
        (root / "node-fixture.exe").write_bytes(self.fake)
        self.env = dict(
            os.environ,
            HOME=str(self.home),
            USERPROFILE=str(self.home),
            LOCALAPPDATA=str(self.home / "AppData/Local"),
            APPDATA=str(self.home / "AppData/Roaming"),
            EXAMPLE=str(self.events),
            EGO_EVENTS=str(self.ego_events),
            PROCESSOR_ARCHITECTURE="AMD64",
        )
        for key in ("DEPLOY_HOME", "DOTFILES_HOME", "PROCESSOR_ARCHITEW6432"):
            self.env.pop(key, None)
        self.driver = root / "invoke.ps1"
        self.driver.write_text(
            r"""
param([string]$Action)
if (!$env:REAL_HOME_CHECK) {
    function Get-ItemPropertyValue { return $env:USERPROFILE }
}
function Get-NetTCPConnection {
    if ($env:OFFLINE) { return }
    [pscustomobject]@{ LocalAddress = if ($env:LAN) { '0.0.0.0' } else { '127.0.0.1' } }
}
function Test-Path {
    param([string]$LiteralPath, [string]$PathType = 'Any')
    if ($LiteralPath -like '*\System32\OpenSSH\ssh.exe') { return !$env:NO_SSH }
    return Microsoft.PowerShell.Management\Test-Path -LiteralPath $LiteralPath -PathType $PathType
}
function Read-Host {
    param([string]$Prompt)
    if (!$env:APPROVE) { return 'cancel' }
    switch -Regex ($Prompt + "$args") {
        'session' { return 'ses_example' }
        'ssh target' { return 'example@127.0.0.1' }
        'port' { return '2233' }
        'dot.*email' { return 'fixture@dotmail.com' }
        'windows.*computer' { return 'Work PC' }
        'mac.*computer' { return $env:MAC_NAME }
        default { return 'paired' }
    }
}
$arguments = @{}
if ($env:REQUEST_GUI) { $arguments.WithEgoLite = $true }
if ($env:ONLY_APP) { $arguments.Only = $env:ONLY_APP }
& "$PSScriptRoot/deployment/collaboration.ps1" -Action $Action @arguments
exit $LASTEXITCODE
""",
            encoding="utf-8",
        )
        (self.source / "collaboration/windows-apps.ps1").write_text(
            r"""
function Invoke-CollaborationApps([switch]$Install) {
    if ($Install) { Add-Content $env:EXAMPLE 'apps' }
}
function Invoke-CollaborationChatGPT([switch]$Install) {
    Add-Content $env:EXAMPLE "ChatGPT $Install"
}
function Invoke-CollaborationTailscale([switch]$Install) {
    Add-Content $env:EXAMPLE "Tailscale $Install"
}
function Invoke-CollaborationLarkCli([switch]$Install) {
    Add-Content $env:EXAMPLE "Lark $Install"
}
""",
            encoding="utf-8",
        )
        for name in ("opencode.jsonc", "dispatch.md"):
            source = ROOT / "deployment/collaboration" / name
            shutil.copyfile(source, self.source / "collaboration" / name)
        (self.source / "orca.ps1").write_text(
            r"""
param($Action)
if ($Action -ne 'dispatch-check') { throw 'unexpected Orca action' }
if ($env:BAD_GATEWAY) { throw 'model missing' }
Write-Output 'Local model available.'
""",
            encoding="utf-8",
        )
        (root / "bootstrap.ps1").write_text(
            r"""
param($Starter, $Area)
if ($Area -eq 'ego-lite' -and !$Starter) {
    Add-Content $env:EGO_EVENTS 'support'
    if ($env:FAIL_SUPPORT) { exit 1 }
    foreach ($file in '.local/bin/dotfiles-ego-lite.cmd', '.config/dotfiles/ego-lite.json',
        '.local/lib/dotfiles/ego_lite.py', '.local/lib/dotfiles/ego_native.py',
        '.agents/skills/ego-lite/SKILL.md', '.claude/skills/ego-lite/SKILL.md',
        '.minimax/skills/ego-lite/SKILL.md') {
        $dst = Join-Path $env:USERPROFILE $file
        if (Test-Path -LiteralPath $dst) { continue }
        New-Item -Force -ItemType File $dst | Out-Null
        if ($file.EndsWith('.cmd')) {
            Set-Content $dst @('@echo off', 'echo %*>>"%EGO_EVENTS%"', 'if defined NO_GUI exit /b 1', 'exit /b 0')
        }
    }
    exit 0
}
Add-Content $env:EXAMPLE $Starter
if ($Starter -eq 'opencode') {
    $paths = @('.local/bin/opencode.cmd')
} elseif ($Starter -eq 'dot-mail') {
    $paths = @('.local/share/dotfiles/starter/bin/node.exe',
               '.bun/managed/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe',
               '.bun/managed/codex/node_modules/@openai/codex/bin/codex.js')
} else { exit 1 }
foreach ($p in $paths) {
    $f = Join-Path $env:USERPROFILE $p
    New-Item -Force -ItemType File $f | Out-Null
    if ($p.EndsWith('/node.exe')) { [IO.File]::Copy("$PSScriptRoot/node-fixture.exe", $f, $true) }
}
""",
            encoding="utf-8",
        )
        self.bin = root / "bin"
        self.bin.mkdir()
        self.env["PATH"] = os.pathsep.join(
            [
                str(self.bin),
                str(Path(os.environ["SystemRoot"]) / "System32"),
                str(Path(POWERSHELL).parent),
            ]
        )
        self.env["FAKE_REPLY"] = json.dumps(
            {
                "ok": True,
                "result": {
                    "bots": [
                        {
                            "name": "Feishu Dispatch",
                            "id": "local",
                            "agent": "opencode",
                            "linked": ["Feishu personal"],
                            "paused": False,
                        },
                    ]
                },
            }
        )

    def run_action(self, action, expected=0, **env):
        result = subprocess.run(
            [
                POWERSHELL,
                "-NoProfile",
                "-NonInteractive",
                "-File",
                str(self.driver),
                action,
            ],
            check=False,
            capture_output=True,
            cwd=self.source,
            env=dict(self.env, **env),
            timeout=30,
            text=True,
            errors="replace",
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, expected, output)
        self.assertNotIn("fixture@dotmail.com", output)
        self.assertNotIn("example@127.0.0.1", output)
        return output

    def put(self, relative, value=b""):
        path = self.home / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(value)
        return path

    def snapshot(self):
        cache = (
            self.home
            / "AppData/Local/Microsoft/Windows/PowerShell/StartupProfileData-NonInteractive"
        )
        return {
            p: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in self.home.rglob("*")
            if p.is_file() and p != cache
        }

    def local(self):
        self.put(".local/bin/opencode.cmd")
        self.put(".pixi/bin/node.exe", self.fake)
        self.put("AppData/Local/Programs/Orca/resources/bin/orca.exe", self.fake)
        self.put(".bun/managed/codex/node_modules/@openai/codex/bin/codex.js")
        self.put(self.backend)
        self.put(
            self.bot / "bot.json",
            b'{"name":"Feishu Dispatch","id":"local","agent":"opencode"}',
        )
        self.put(
            self.bot / "SOUL.md",
            b"my rules dispatch_prompt herdr_sessions dot_mail orca_status",
        )
        self.put(self.bot / ".opencode/opencode.jsonc", b'{"instructions":["device"]}')
        self.put(".config/chezmoi/chezmoi.toml", b"device")
        self.put(self.tools / "dispatch-receipts/old", b"do not replay")

    def wire(self):
        self.local()
        for path in (
            ".local/bin/dotfiles-ego-lite.cmd",
            ".config/dotfiles/ego-lite.json",
            ".local/lib/dotfiles/ego_lite.py",
            ".local/lib/dotfiles/ego_native.py",
            ".agents/skills/ego-lite/SKILL.md",
            ".claude/skills/ego-lite/SKILL.md",
            ".minimax/skills/ego-lite/SKILL.md",
        ):
            self.put(path)
        self.put(
            self.bot / "opencode.jsonc",
            (self.source / "orca/feishu-dispatch.opencode.jsonc").read_bytes(),
        )
        self.put(self.plugin, (self.source / "orca/orca-minimax.js").read_bytes())
        for rel in [
            "plugins/owner-dispatch.js",
            "herdr-sessions.py",
            "herdr-prompt.sh",
            "dot-mail.mjs",
        ]:
            self.put(
                self.tools / rel, (self.source / "orca" / Path(rel).name).read_bytes()
            )

        def digest(name):
            return hashlib.sha256((self.tools / name).read_bytes()).hexdigest()

        self.put(
            self.tools / "owner-dispatch.json",
            json.dumps(
                {
                    "ownerSessionSha256": "a" * 64,
                    "sshTarget": "example@127.0.0.1",
                    "sshPort": 2233,
                    "herdrPromptSha256": digest("herdr-prompt.sh"),
                    "herdrSessionsSha256": digest("herdr-sessions.py"),
                }
            ).encode(),
        )
        self.put(
            self.tools / "dot-mail.json",
            json.dumps(
                {
                    "recipient": "fixture@dotmail.com",
                    "computer": "PC",
                    "ownerSessionSha256": "a" * 64,
                    "helperSha256": digest("dot-mail.mjs"),
                    "gmailSha256": "b" * 64,
                }
            ).encode(),
        )

    def test_plan_needs_no_account_and_performs_no_probes(self):
        output = self.run_action("plan", REAL_HOME_CHECK="yes", OFFLINE="1")
        self.assertRegex(output, r"(?s)Magpie.*Orca.*ChatGPT.*Feishu.*OpenCode.*Dot")
        self.assertIn("Ego Lite", output)
        self.assertIn("-WithEgoLite", output)
        self.assertNotIn("lark-cli", output)
        self.assertIn(
            "install or reuse", self.run_action("plan", REQUEST_GUI="1").lower()
        )
        self.assertFalse(self.ego_events.exists())
        self.assertEqual(self.snapshot(), {})
        self.assertFalse(self.events.exists())

    def test_dot_alone_keeps_pairing_and_access_manual(self):
        plan = self.run_action("plan", ONLY_APP="dot", REAL_HOME_CHECK="yes")
        self.assertIn("9PLM9XGG6VKS", plan)
        self.assertIn("Allow access", plan)
        for name in ("Magpie", "Orca", "Feishu", "Ego Lite", "OpenCode"):
            self.assertNotIn(name, plan)
        self.run_action("bind", 1, ONLY_APP="dot")
        self.run_action("install", 1, ONLY_APP="dot", REQUEST_GUI="yes")
        self.assertFalse(self.events.exists())
        self.home.mkdir(exist_ok=True)
        for action in ("install", "status"):
            output = self.run_action(action, ONLY_APP="dot")
            self.assertIn("Computers", output)
            self.assertIn("unverified", output)
        self.assertEqual(self.events.read_text().splitlines(), ["ChatGPT True", "ChatGPT False"])
        self.assertFalse(self.ego_events.exists())
        self.assertEqual(self.snapshot(), {})

    def test_foreign_account_and_architecture_fail_before_any_installer(self):
        self.home.mkdir()
        for args in (
            {"REAL_HOME_CHECK": "1"},
            {"HOME": str(self.bin)},
            {"DEPLOY_HOME": str(self.bin)},
            {"APPDATA": str(self.bin)},
            {"PROCESSOR_ARCHITECTURE": "ARM64"},
        ):
            with self.subTest(args=args):
                output = self.run_action("install", 1, **args)
                self.assertIn(
                    "native Windows x64"
                    if "PROCESSOR_ARCHITECTURE" in args
                    else "signed-in Windows account",
                    output,
                )
                self.assertFalse(self.events.exists())
                self.assertFalse(self.ego_events.exists())
                self.assertEqual(self.snapshot(), {})

    def test_tailscale_alone_requires_the_real_account_before_probing(self):
        plan = self.run_action("plan", ONLY_APP="tailscale", REAL_HOME_CHECK="yes")
        self.assertIn("Tailscale.Tailscale", plan)
        self.assertNotIn("ChatGPT", plan)
        self.run_action("install", 1, ONLY_APP="tailscale", DEPLOY_HOME=str(self.bin))
        self.assertFalse(self.events.exists())
        self.home.mkdir(exist_ok=True)
        for action in ("install", "status"):
            self.run_action(action, ONLY_APP="tailscale")
        self.assertEqual(self.events.read_text().splitlines(), ["Tailscale True", "Tailscale False"])
        self.assertFalse(self.ego_events.exists())

    def test_lark_cli_is_explicit_and_requires_the_current_account(self):
        plan = self.run_action("plan", ONLY_APP="lark-cli", REAL_HOME_CHECK="yes")
        self.assertIn("lark-cli", plan)
        self.assertIn("SHA-256", plan)
        self.assertNotIn("ChatGPT", plan)
        self.run_action("bind", 1, ONLY_APP="lark-cli")
        self.run_action("install", 1, ONLY_APP="lark-cli", DEPLOY_HOME=str(self.bin))
        self.assertFalse(self.events.exists())
        self.home.mkdir(exist_ok=True)
        for action in ("install", "status"):
            self.run_action(action, ONLY_APP="lark-cli")
        self.assertEqual(self.events.read_text().splitlines(), ["Lark True", "Lark False"])
        self.assertFalse(self.ego_events.exists())

    def test_ego_alone_sets_up_the_gui_and_skill_without_dispatch(self):
        plan = self.run_action("plan", ONLY_APP="ego-lite")
        self.assertIn("ego-browser", plan)
        self.assertIn("skill", plan)
        self.assertNotIn("Feishu", plan)
        self.home.mkdir(exist_ok=True)
        pending = self.run_action("status", 2, ONLY_APP="ego-lite")
        self.assertIn("-Action install -Only ego-lite", pending)
        self.assertFalse(self.ego_events.exists())
        self.run_action("install", ONLY_APP="ego-lite")
        before = self.snapshot()
        self.run_action("status", ONLY_APP="ego-lite")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.ego_events.read_text().splitlines(), ["support", "install", "status"])
        self.assertFalse(self.events.exists())

    def test_ego_support_precedes_pairing_and_only_explicit_install_invokes_gui_setup(
        self,
    ):
        self.home.mkdir()
        self.run_action("install", 2, OFFLINE="1")
        self.assertEqual(self.ego_events.read_text().splitlines(), ["support"])
        self.run_action("status", 2, OFFLINE="1")
        self.assertEqual(self.ego_events.read_text().splitlines(), ["support"])
        self.run_action("install", 2, REQUEST_GUI="1", OFFLINE="1")
        self.run_action("status", 2, REQUEST_GUI="1", NO_GUI="1")
        self.assertEqual(
            self.ego_events.read_text().splitlines(),
            ["support", "support", "install", "status"],
        )
        self.run_action("bind", 1, REQUEST_GUI="1")
        self.run_action("install", 1, REQUEST_GUI="1", FAIL_SUPPORT="1")
        self.assertEqual(self.ego_events.read_text().splitlines()[-1], "support")
        self.run_action("install", 1, REQUEST_GUI="1", NO_GUI="1")
        self.assertEqual(self.ego_events.read_text().splitlines().count("install"), 2)

    def test_fresh_install_resumes_without_reinstalling_runtime(self):
        self.home.mkdir()
        self.run_action("install", 2)
        self.assertEqual(
            self.events.read_text().splitlines(), ["apps", "opencode", "dot-mail"]
        )
        self.assertFalse(self.bot.exists())
        self.local()
        before = self.snapshot()
        self.run_action("install", 2)
        self.assertTrue(self.plugin.is_file())
        self.assertEqual(
            (self.bot / "opencode.jsonc").read_bytes(),
            (self.source / "orca/feishu-dispatch.opencode.jsonc").read_bytes(),
        )
        after = self.snapshot()
        self.assertEqual({p: after[p] for p in before}, before)
        self.run_action("install", 2)
        self.assertEqual(after, self.snapshot())
        self.assertEqual(
            self.events.read_text().splitlines(),
            ["apps", "opencode", "dot-mail", "apps", "apps"],
        )

    def test_status_never_installs_or_writes(self):
        self.local()
        before = self.snapshot()
        self.run_action("status", 2)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.events.exists())

    def test_missing_native_mail_backend_requires_only_the_transport(self):
        self.wire()
        self.backend.unlink()
        self.run_action("status", 2)
        self.assertFalse(self.events.exists())
        self.run_action("install")
        self.assertEqual(self.events.read_text().splitlines(), ["apps", "dot-mail"])
        self.assertTrue(self.backend.is_file())

    def test_unusable_shared_node_resumes_with_working_private_node(self):
        self.wire()
        shared = self.home / ".pixi/bin/node.exe"
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32/tar.exe", shared)
        before = shared.read_bytes()
        self.run_action("status", 2)
        self.run_action("install")
        self.assertEqual(self.events.read_text().splitlines(), ["apps", "dot-mail"])
        self.assertEqual(shared.read_bytes(), before)
        self.run_action("status")

    def test_device_policy_and_foreign_plugins_are_preserved(self):
        for path in [
            self.bot / "opencode.jsonc",
            self.bot / "opencode.json",
            self.plugin,
        ]:
            with self.subTest(path=path):
                self.local()
                self.put(path, b"device rules")
                self.run_action("install", 1)
                self.assertEqual(path.read_bytes(), b"device rules")
                path.unlink()

    def test_unsafe_gateway_never_activates_the_plugin(self):
        self.local()
        self.run_action("install", 1, LAN="1")
        self.assertFalse(self.plugin.exists())

    def test_clean_bot_gets_draft_and_routing_without_changing_soul(self):
        self.local()
        (self.tools / "opencode.jsonc").unlink()
        soul = self.put(self.bot / "SOUL.md", b"personal style")
        self.run_action("install", 2)
        config = json.loads((self.tools / "opencode.jsonc").read_bytes())
        self.assertIn("dot", config["commands"])
        for rel in config["instructions"]:
            self.assertTrue((self.bot / rel).is_file())
        rules = (self.tools / "dispatch.md").read_text(encoding="utf8")
        for tool in ("dot_mail", "dispatch_prompt", "herdr_sessions", "orca_status"):
            self.assertIn(tool, rules)
        self.assertIn("/dot", (self.tools / "dot.md").read_text(encoding="utf8"))
        self.assertEqual(soul.read_bytes(), b"personal style")
        self.run_action("bind", APPROVE="1")
        self.run_action("status")
        self.assertEqual(soul.read_bytes(), b"personal style")

    def test_binding_can_add_one_mac_without_replacing_the_owner_or_windows(self):
        self.local()
        self.run_action("install", 2)
        self.run_action("bind", APPROVE="1")
        before = self.snapshot()
        calls = self.events.read_bytes()
        path = self.tools / "dot-mail.json"
        current = json.loads(path.read_bytes())
        self.run_action("bind", APPROVE="1", MAC_NAME="Studio")
        self.assertEqual(calls, self.events.read_bytes())
        self.assertEqual(
            json.loads(path.read_bytes()), dict(current, macComputer="Studio")
        )
        after = self.snapshot()
        self.assertNotEqual(before.pop(path), after.pop(path))
        self.assertEqual(after, before)
        self.assertIn("Mac configured", self.run_action("status"))

    def test_incomplete_and_unpaired_accounts_never_set_a_model(self):
        self.wire()
        (self.tools / "owner-dispatch.json").unlink()
        self.run_action("bind", 2, APPROVE="1", BAD_GATEWAY="1")
        self.run_action("bind", 2, APPROVE="1", OFFLINE="1")
        self.assertIn("OpenSSH", self.run_action("bind", 2, APPROVE="1", NO_SSH="1"))
        for links in ([], ["Slack"], ["Feishu", "Lark"], ["Feishu", "Slack"], "Feishu"):
            group = json.loads(self.env["FAKE_REPLY"])
            group["result"]["bots"][0]["linked"] = links
            self.run_action("bind", 2, APPROVE="1", FAKE_REPLY=json.dumps(group))
        self.assertFalse(self.events.exists())

    def test_wrong_local_identity_does_not_allow_binding(self):
        self.wire()
        (self.tools / "owner-dispatch.json").unlink()
        before = self.snapshot()
        valid = json.loads(self.env["FAKE_REPLY"])["result"]["bots"][0]
        for bots in ([], [dict(valid, id="foreign")], [valid, valid]):
            reply = {"ok": True, "result": {"bots": bots}}
            self.run_action("bind", 2, APPROVE="1", FAKE_REPLY=json.dumps(reply))
            self.assertFalse(self.events.exists())
            self.assertEqual(before, self.snapshot())

    def test_reply_with_non_boolean_status_cannot_authorize_binding(self):
        self.wire()
        (self.tools / "owner-dispatch.json").unlink()
        for field in ("ok", "paused"):
            reply = json.loads(self.env["FAKE_REPLY"])
            if field == "ok":
                reply["ok"] = "true"
            else:
                reply["result"]["bots"][0]["paused"] = "False"
            self.run_action("bind", 2, APPROVE="1", FAKE_REPLY=json.dumps(reply))
            self.assertFalse(self.events.exists())
        self.run_action("bind", 1, APPROVE="1", SET_REPLY='{"ok":"true"}')
        self.assertFalse((self.tools / "owner-dispatch.json").exists())

    def test_bound_install_and_status_preserve_receipts_and_all_device_files(self):
        self.wire()
        before = self.snapshot()
        for action in ["status", "install", "status"]:
            out = self.run_action(action)
            self.assertIn("Windows", out)
            self.assertIn("Mac", out)
            self.assertIn("unverified", out)
            self.assertEqual(before, self.snapshot())
        self.assertEqual(self.events.read_text().splitlines(), ["apps"])

    def test_status_catches_stale_bindings_and_scripts(self):
        self.wire()
        for name in ("owner-dispatch.json", "dot-mail.json"):
            file = self.tools / name
            contents = file.read_bytes()
            file.write_bytes(contents.replace(b"a" * 64, b"c" * 64))
            self.run_action("status", 1)
            file.write_bytes(contents)
        self.put(self.tools / "herdr-prompt.sh", b"device edits")
        self.run_action("status", 1)

    def test_explicit_bind_uses_the_reviewed_binders_and_requires_confirmation(self):
        self.local()
        self.run_action("install", 2)
        before = self.snapshot()
        self.run_action("bind", 2)
        self.assertEqual(self.snapshot(), before)
        self.run_action("bind", APPROVE="1")
        self.run_action("status")
        self.assertTrue((self.tools / "plugins/owner-dispatch.js").is_file())
        self.assertEqual(
            json.loads((self.tools / "dot-mail.json").read_bytes())["computer"],
            "Work PC",
        )
        changes = self.events.read_text().splitlines()
        self.assertEqual(len(changes), 2)
        self.assertIn(
            "--model orca-minimax/minimax-cn/DeepSeek-Flash --effort max", changes[-1]
        )
        self.assertIn("--environment local", changes[-1])
        self.assertNotIn("--all-bots", changes[-1])


if __name__ == "__main__":
    unittest.main()
