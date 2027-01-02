"""Exercise the macOS companion command without starting apps or using a network."""

import os
import platform
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deployment/collaboration.sh"
BASH = shutil.which("bash") or ""
if os.name == "nt" and BASH and Path(BASH).parent.name.lower() == "system32":
    BASH = ""  # Never invoke the WSL launcher.


@unittest.skipUnless(BASH, "requires Bash")
class CompanionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.script = SCRIPT
        self.env = {
            name: os.environ[name]
            for name in ("PATH", "SystemRoot", "TEMP", "TMP")
            if name in os.environ
        }

    def invoke(self, *args, expected=0):
        result = subprocess.run(
            [
                BASH,
                "--noprofile",
                "--norc",
                "-c",
                'export HOME="$PWD/account" PATH="$PWD/bin:/usr/bin:/bin"; exec bash "$@"',
                "test",
                self.script.as_posix(),
                *args,
            ],
            env=self.env,
            cwd=self.root,
            text=True,
            capture_output=True,
            check=False,
            timeout=20,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, expected, output)
        return output

    def test_explicit_offline_plan_in_install_order(self):
        plan = self.invoke("plan")
        steps = [
            "magpie.app",
            "Orca.app",
            "ChatGPT.app",
            "Feishu.app",
            "OpenCode",
            "orca-minimax.js",
        ]
        offsets = [plan.index(step) for step in steps]
        self.assertEqual(offsets, sorted(offsets))
        self.assertIn("Windows", plan)
        self.assertIn("Dot", plan)
        self.assertIn("Ego Lite", plan)
        self.assertIn("--with-ego-lite", plan)
        self.assertIn(
            "install or reuse", self.invoke("plan", "--with-ego-lite").lower()
        )
        for args in ((), ("update",), ("plan", "--install"), ("plan", "--only", "invalid"),
                     ("install", "--with-ego-lite", "--only", "dot")):
            self.assertIn("usage", self.invoke(*args, expected=1))
        self.assertEqual(list(self.root.iterdir()), [])

    def command(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(("#!/bin/bash\nset -eu\n" + body + "\n").encode())
        path.chmod(0o755)

    def mac(self):
        self.home = self.root / "account"
        self.home.mkdir()
        self.script = self.root / "deployment/collaboration.sh"
        self.script.parent.mkdir()
        shutil.copyfile(SCRIPT, self.script)
        for name in (
            "profile.sh",
            "installer.sh",
            "overrides.sh",
            "installer-tools.tsv",
            "common-tools.tsv",
        ):
            shutil.copyfile(SCRIPT.parent / name, self.script.parent / name)
        self.command(
            "bin/uname", "case $1 in -s) echo Darwin ;; -m) echo arm64 ;; esac"
        )
        self.command(
            "deployment/system.sh", 'native_account_value() { echo "$PWD/account"; }'
        )
        for name in ("brew", "curl", "open", "magpie", "orca"):
            self.command("bin/" + name, "touch unexpected; exit 1")
        self.command(
            "bin/lsof",
            """
[[ "$*" == "-nP -iTCP:3425 -sTCP:LISTEN -Fn" ]]
[[ ! ${OFFLINE:-} ]] || exit 1
echo p1234
echo "n${BIND:-127.0.0.1}:3425"
""",
        )

    def test_rejects_unsupported_host_before_setup(self):
        if platform.system() != "Darwin" or platform.machine() != "arm64":
            for action in ("install", "status"):
                self.assertIn("Apple silicon", self.invoke(action, expected=1))
        self.mac()
        self.command(
            "bin/uname", "case $1 in -s) echo Darwin ;; -m) echo x86_64 ;; esac"
        )
        for action in ("install", "status"):
            self.assertIn("Apple silicon", self.invoke(action, expected=1))
        self.assertFalse((self.root / "unexpected").exists())
        self.assertEqual(list(self.home.iterdir()), [])

    def app_tools(self):
        if Path("/Applications").exists() or platform.system() == "Darwin":
            self.skipTest("fixture must not see any system applications")
        self.mac()
        self.apps = self.home / "Applications"
        self.log = self.root / "installs"
        self.command(
            "bin/make-app",
            """
echo "$1" >> installs
case "$1" in
    magpie) app=magpie.app; id=com.yetone.magpie ;;
    orca) app=Orca.app; id=com.stablyai.orca ;;
    chatgpt) app=ChatGPT.app; id=com.openai.codex ;;
    tailscale-app) app=Tailscale.app; id=io.tailscale.ipn.macsys ;;
    feishu) app=Feishu.app; id=com.bytedance.lark ;;
    *) exit 1 ;;
esac
dir="${2:-$HOME/Applications}/$app/Contents"
mkdir -p "$dir/MacOS"
echo "$id" > "$dir/Info.plist"
if [[ $1 == tailscale-app ]]; then
    cp bin/ts-client "$dir/MacOS/Tailscale"
    chmod +x "$dir/MacOS/Tailscale"
    exit
fi
if [[ $1 == orca ]]; then
    mkdir -p "$dir/Resources/bin"
    printf '%s\n' '#!/bin/bash' '[[ "$*" == "--version" ]] || exit 1' 'echo "Orca 1.2.3"' > "$dir/Resources/bin/orca"
    chmod +x "$dir/Resources/bin/orca"
fi
printf '%s\n' '#!/bin/bash' 'touch unexpected' > "$dir/MacOS/gui"
chmod +x "$dir/MacOS/gui"
""",
        )
        self.command(
            "bin/brew",
            """
[[ $1 == install && $2 == --cask && $# == 3 ]]
[[ $HOMEBREW_NO_INSTALL_UPGRADE == 1 ]]
[[ $3 != "${INTERRUPT_AT:-}" ]] || exit 55
make-app "$3"
""",
        )
        self.command(
            "deployment/orca.sh",
            """
root="$HOME/.local/share/dotfiles/orca/current"
case "$1" in
    install) make-app orca "$root" ;;
    status) test -d "$root/Orca.app" ;;
    *) exit 1 ;;
esac
""",
        )
        self.command(
            "bin/plutil",
            """
case "$2" in
    CFBundleIdentifier) cat "${!#}" ;;
    CFBundleExecutable) if [[ ${!#} == */Tailscale.app/* ]]; then echo Tailscale; else echo gui; fi ;;
    BackendState)
        [[ "$*" == "-extract BackendState raw -o - -" ]]
        case "$(cat)" in
            '{"BackendState":"Running"}') echo Running ;;
            '{"BackendState":"NeedsLogin","AuthURL":"private"}') echo NeedsLogin ;;
            *) exit 1 ;;
        esac ;;
    CFBundleShortVersionString) echo 1.2.3 ;;
    *) exit 1 ;;
esac
""",
        )
        self.command("bin/codesign", '[[ $1 == --verify && ! -e "${!#}/unsigned" ]]')
        self.command("bin/file", 'echo "Mach-O executable ${ARCH:-arm64}"')
        self.command(
            "bootstrap.sh",
            r"""
if [[ "$*" == "--area ego-lite" ]]; then
    echo support >> ego-events
    [[ -z ${FAIL_SUPPORT:-} ]] || exit 1
    cd "$HOME"
    mkdir -p .local/bin .local/lib/dotfiles .config/dotfiles
    touch .config/dotfiles/ego-lite.json .local/lib/dotfiles/{ego_lite,ego_native}.py
    for root in .agents .claude .minimax; do
        mkdir -p "$root/skills/ego-lite"
        touch "$root/skills/ego-lite/SKILL.md"
    done
    cat > .local/bin/dotfiles-ego-lite <<'LAUNCHER'
#!/bin/bash
echo "$*" >> "$HOME/../ego-events"
[[ -z ${NO_GUI:-} ]]
LAUNCHER
    chmod +x .local/bin/dotfiles-ego-lite
    exit 0
fi
[[ "$*" == "--starter opencode" ]]
echo opencode >> installs
mkdir -p "$HOME/.local/bin"
printf '%s\n' '#!/bin/bash' 'touch unexpected' > "$HOME/.local/bin/opencode"
chmod +x "$HOME/.local/bin/opencode"
""",
        )
        self.original = SCRIPT.parent / "orca/orca-minimax.js"
        self.plugin = self.home / ".config/opencode/plugins/orca-minimax.js"
        (self.script.parent / "orca").mkdir()
        shutil.copyfile(self.original, self.script.parent / "orca/orca-minimax.js")
        self.command(
            "bin/curl",
            """
[[ $1 == -q && "$*" == *"--noproxy *"* && "$*" == *"--max-redirs 0"* ]]
[[ ${!#} == http://127.0.0.1:3425/v1/models ]]
cat catalog
printf '\\n%s' "${HTTP_STATUS:-200}"
""",
        )
        if jq := shutil.which("jq"):
            self.command("bin/jq", f'exec {shlex.quote(Path(jq).as_posix())} "$@"')

    def test_tailscale_alone_accepts_both_mac_variants_and_keeps_status_private(self):
        plan = self.invoke("plan", "--only", "tailscale")
        self.assertIn("tailscale-app", plan)
        self.assertNotIn("Feishu", plan)
        self.assertEqual(list(self.root.iterdir()), [])
        self.app_tools()
        self.command("bin/ts-client", r"""
[[ $TAILSCALE_BE_CLI == 1 && "$*" == "status --json --peers=false" ]]
echo probe >> probes
echo 'private diagnostic' >&2
echo "$REPORT"
""")
        self.env["REPORT"] = '{"BackendState":"NeedsLogin","AuthURL":"private"}'
        missing = self.invoke("status", "--only", "tailscale", expected=2)
        self.assertIn("install --only tailscale", missing)
        self.assertFalse(self.log.exists())
        output = self.invoke("install", "--only", "tailscale", expected=2)
        self.assertIn("sign in", output)
        self.assertNotIn("private", output)
        self.env["REPORT"] = '{"BackendState":"Running"}'
        self.assertIn("Running", self.invoke("install", "--only", "tailscale"))
        bundle = self.apps / "Tailscale.app"
        (bundle / "Contents/Info.plist").write_text("io.tailscale.ipn.macos")
        self.invoke("status", "--only", "tailscale")
        self.env["REPORT"] = "private malformed response"
        self.assertNotIn("private", self.invoke("status", "--only", "tailscale", expected=2))
        (bundle / "unsigned").touch()
        self.invoke("install", "--only", "tailscale", expected=1)
        self.assertEqual(self.log.read_text().splitlines(), ["tailscale-app"])
        self.assertEqual((self.root / "probes").read_text().splitlines(), ["probe"] * 4)
        self.assertFalse((self.root / "unexpected").exists())

    def test_mac_tailscale_stalled_during_approval_reports_pending(self):
        self.mac()
        self.command("bin/codesign", '[[ $1 == --verify ]]')
        self.command("bin/file", 'echo "Mach-O executable arm64"')
        self.command("bin/plutil", """
case $2 in
    CFBundleIdentifier) echo io.tailscale.ipn.macsys ;;
    CFBundleExecutable) echo Tailscale ;;
    BackendState) grep -q '"BackendState":"Running"' && echo Running ;;
esac
""")
        client = "account/Applications/Tailscale.app/Contents/MacOS/Tailscale"
        self.command(client, """
[[ $TAILSCALE_BE_CLI == 1 && "$*" == "status --json --peers=false" ]]
echo 'private diagnostic' >&2
echo '{"BackendState":"Running"}'
if [[ -n ${DELAY:-} ]]; then exec sleep "$DELAY"; fi
""")
        self.assertIn("Running", self.invoke("status", "--only", "tailscale"))
        self.env["DELAY"] = "8"
        result = self.invoke("status", "--only", "tailscale", expected=2)
        self.assertIn("sign in", result)
        self.assertNotIn("private diagnostic", result)
        self.assertFalse((self.root / "unexpected").exists())

    @unittest.skipUnless(Path("/usr/bin/apt-get").is_file(), "Linux with apt")
    def test_linux_tailscale_uses_the_configured_package_manager_without_joining(self):
        if shutil.which("tailscale", path="/usr/bin:/bin"):
            self.skipTest("fixture must not see any system Tailscale client")
        self.mac()
        self.command("bin/uname", """
case $1 in -s) echo Linux ;; -m) echo x86_64 ;; -r) echo "${KERNEL:-6.1}" ;; esac
""")
        self.command("deployment/system.sh", """
native_account_value() { echo "$PWD/account"; }
system_admin() {
    echo "$*" >> packages
    [[ -z ${NO_PACKAGE:-} ]] || return 1
    cp bin/ts-client bin/tailscale
}
""")
        self.command("bin/ts-client", r"""
echo "$*" >> probes
echo "private diagnostic" >&2
echo "${REPORT:-invalid}"
""")
        self.assertIn("Linux", self.invoke("plan", "--only", "tailscale"))
        self.env["KERNEL"] = "6.1-microsoft-standard-WSL2"
        self.assertIn("Windows", self.invoke("install", "--only", "tailscale", expected=1))
        del self.env["KERNEL"]
        self.invoke("status", "--only", "tailscale", expected=2)
        self.assertFalse((self.root / "packages").exists())
        self.env["NO_PACKAGE"] = "yes"
        self.invoke("install", "--only", "tailscale", expected=1)
        del self.env["NO_PACKAGE"]
        self.env["REPORT"] = '{"BackendState":"NeedsLogin","AuthURL":"private login"}'
        pending = self.invoke("install", "--only", "tailscale", expected=2)
        self.assertIn("tailscale up", pending)
        self.assertNotIn("private login", pending)
        self.assertNotIn("private diagnostic", pending)
        self.env["REPORT"] = '{"BackendState":"Running","Peer":{"name":"private"}}'
        for action in ("install", "status"):
            report = self.invoke(action, "--only", "tailscale")
            self.assertIn("Running", report)
            self.assertNotIn("private", report)
        self.assertEqual((self.root / "packages").read_text().splitlines(),
                         ["/usr/bin/apt-get install --no-upgrade tailscale"] * 2)
        self.assertEqual((self.root / "probes").read_text().splitlines(),
                         ["status --json --peers=false"] * 3)

    def test_dot_alone_plans_offline_and_reuses_the_verified_desktop_app(self):
        plan = self.invoke("plan", "--only", "dot")
        self.assertIn("ChatGPT.app", plan)
        self.assertIn("Allow access", plan)
        for other in ("magpie", "Orca", "Feishu", "Ego Lite", "OpenCode"):
            self.assertNotIn(other, plan)
        self.assertEqual(list(self.root.iterdir()), [])
        self.app_tools()
        missing = self.invoke("status", "--only", "dot", expected=2)
        self.assertIn("install --only dot", missing)
        self.assertNotIn("Allow access", missing)
        self.assertFalse(self.log.exists())
        for action in ("install", "install", "status"):
            output = self.invoke(action, "--only", "dot")
            self.assertIn("Computers", output)
            self.assertIn("unverified", output)
        self.assertEqual(self.log.read_text().splitlines(), ["chatgpt"])
        self.assertFalse((self.root / "unexpected").exists())
        self.assertFalse((self.root / "ego-events").exists())
        self.assertFalse(self.plugin.exists())

    def test_mac_keeps_a_separate_tailscale_cli_instead_of_adding_the_gui(self):
        self.app_tools()
        self.command("bin/tailscale", "touch unexpected")
        output = self.invoke("install", "--only", "tailscale", expected=1)
        self.assertIn("separate Tailscale", output)
        self.assertFalse(self.log.exists())
        self.assertFalse((self.root / "unexpected").exists())

    def test_intel_mac_can_prepare_just_the_browser_or_dot(self):
        plan = self.invoke("plan", "--only", "ego-lite")
        self.assertIn("ego-browser", plan)
        self.assertIn("skill", plan)
        self.assertNotIn("ChatGPT", plan)
        self.app_tools()
        self.command("bin/uname", "case $1 in -s) echo Darwin ;; -m) echo x86_64 ;; esac")
        self.env["ARCH"] = "x86_64"
        pending = self.invoke("status", "--only", "ego-lite", expected=2)
        self.assertIn("install --only ego-lite", pending)
        self.assertFalse((self.root / "ego-events").exists())
        self.invoke("install", "--only", "ego-lite")
        self.invoke("status", "--only", "ego-lite")
        self.assertEqual((self.root / "ego-events").read_text().splitlines(),
                         ["support", "install", "status"])
        self.assertFalse(self.log.exists())
        self.invoke("install", "--only", "dot")
        self.assertEqual(self.log.read_text().splitlines(), ["chatgpt"])
        self.assertFalse(self.plugin.exists())

    def test_ego_support_without_gui_and_explicit_gui_actions(self):
        self.app_tools()
        log = self.root / "ego-events"
        self.env["OFFLINE"] = "1"
        self.invoke("install", expected=2)
        self.invoke("status", expected=2)
        self.assertEqual(log.read_text().splitlines(), ["support"])
        self.invoke("install", "--with-ego-lite", expected=2)
        self.env["NO_GUI"] = "1"
        self.invoke("status", "--with-ego-lite", expected=2)
        self.assertEqual(
            log.read_text().splitlines(), ["support", "support", "install", "status"]
        )
        self.invoke("install", "--with-ego-lite", expected=1)
        self.env["FAIL_SUPPORT"] = "1"
        self.invoke("install", "--with-ego-lite", expected=1)
        self.assertEqual(
            log.read_text().splitlines()[-3:], ["support", "install", "support"]
        )
        self.assertFalse((self.root / "unexpected").exists())

    @unittest.skipIf(os.name == "nt", "requires native directory symlinks")
    def test_ego_status_never_runs_a_launcher_under_a_linked_directory(self):
        self.app_tools()
        self.env["OFFLINE"] = "1"
        self.invoke("install", expected=2)
        directory = self.home / ".local/bin"
        external = self.root / "external"
        directory.rename(external)
        directory.symlink_to(external, target_is_directory=True)
        report = self.invoke("status", "--with-ego-lite", expected=2)
        events = (self.root / "ego-events").read_text().splitlines()
        self.assertEqual(events, ["support"])
        self.assertIn("Ego Lite", report)
        self.assertTrue(directory.is_symlink())

    def test_interrupted_install_resumes_with_only_the_missing_casks(self):
        self.app_tools()
        self.env["INTERRUPT_AT"] = "chatgpt"
        self.assertIn("ChatGPT.app", self.invoke("install", expected=1))
        self.assertEqual(self.log.read_text().splitlines(), ["magpie", "orca"])
        del self.env["INTERRUPT_AT"]
        output = self.invoke("install", expected=2)
        self.assertIn("current/Orca.app", output)
        self.assertEqual(
            self.log.read_text().splitlines(),
            ["magpie", "orca", "chatgpt", "feishu", "opencode"],
        )
        self.assertEqual(self.plugin.read_bytes(), self.original.read_bytes())
        before = self.log.read_bytes()
        self.invoke("install", expected=2)
        self.assertEqual(self.log.read_bytes(), before)
        self.plugin.write_text("device-owned")
        self.assertIn("preserving", self.invoke("install", expected=1))
        self.assertEqual(self.plugin.read_text(), "device-owned")
        self.assertFalse((self.root / "unexpected").exists())

    def test_status_leaves_an_empty_account_empty_and_install_needs_brew(self):
        self.app_tools()
        (self.root / "bin/brew").unlink()
        status = self.invoke("status", expected=2)
        for app in ("magpie.app", "Orca.app", "ChatGPT.app", "Feishu.app", "OpenCode"):
            self.assertIn(app, status)
        self.assertIn("Homebrew", self.invoke("install", expected=1))
        self.assertFalse(self.log.exists())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_reuses_feishu_with_the_lark_bundle_name_only_after_verification(self):
        self.app_tools()
        self.invoke("install", expected=2)
        lark = self.apps / "Lark.app"
        (self.apps / "Feishu.app").rename(lark)
        (lark / "Contents/Info.plist").write_text("com.electron.lark")
        before = self.log.read_bytes()
        for action in ("status", "install"):
            self.assertIn("Lark.app", self.invoke(action, expected=2))
        (lark / "unsigned").touch()
        self.assertIn("preserving", self.invoke("install", expected=1))
        self.assertEqual(self.log.read_bytes(), before)

    def test_preserves_wrong_product_unsigned_and_intel_apps(self):
        self.app_tools()
        self.env["INTERRUPT_AT"] = "feishu"
        self.assertIn("Feishu.app", self.invoke("install", expected=1))
        before = self.log.read_bytes()
        info = self.apps / "ChatGPT.app/Contents/Info.plist"
        info.write_text("com.openai.chat")
        self.assertIn("preserving", self.invoke("install", expected=1))
        self.assertEqual(info.read_text(), "com.openai.chat")
        info.write_text("com.openai.codex")
        (self.apps / "magpie.app/unsigned").touch()
        self.assertRegex(
            self.invoke("status", expected=1), r"preserving .*/magpie\.app"
        )
        (self.apps / "magpie.app/unsigned").unlink()
        self.env["ARCH"] = "x86_64"
        self.assertRegex(
            self.invoke("install", expected=1), r"preserving .*/magpie\.app"
        )
        self.assertEqual(self.log.read_bytes(), before)
        self.assertFalse(self.plugin.exists())

    def test_standalone_orca_requires_the_matching_cli(self):
        self.app_tools()
        self.command(
            "bin/brew", 'make-app "$3"; if [[ $3 == magpie ]]; then make-app orca; fi'
        )
        self.invoke("install", expected=2)
        before = self.log.read_bytes()
        binary = "account/Applications/Orca.app/Contents/Resources/bin/orca"
        self.command(binary, 'echo "Orca 1.2.2"')
        self.assertIn("bundled CLI", self.invoke("status", expected=1))
        (self.root / binary).unlink()
        self.assertIn("bundled CLI", self.invoke("install", expected=1))
        self.assertEqual(before, self.log.read_bytes())

    def test_require_one_loopback_listener_before_activating_the_orca_plugin(self):
        self.app_tools()
        for address in ("*", "192.168.1.1", "127.0.0.1:3425\nn*"):
            self.env["BIND"] = address
            self.assertIn("127.0.0.1:3425", self.invoke("install", expected=1))
            self.assertFalse(self.plugin.exists())
        del self.env["BIND"]
        self.env["OFFLINE"] = "1"
        self.assertIn("Magpie", self.invoke("install", expected=2))
        self.assertFalse(self.plugin.exists())
        del self.env["OFFLINE"]
        self.invoke("install", expected=2)
        self.assertEqual(self.plugin.read_bytes(), self.original.read_bytes())

    @unittest.skipUnless(shutil.which("jq"), "requires jq for the model catalog")
    def test_local_readiness_preserves_standalone_orca_and_opencode(self):
        self.app_tools()
        self.command("bin/opencode", "touch unexpected")
        self.apps.mkdir()
        self.command("deployment/orca.sh", "touch unexpected; exit 1")
        self.command(
            "bin/brew",
            """
make-app "$3"
if [[ $3 == magpie ]]; then make-app orca; fi
""",
        )
        catalog = self.root / "catalog"
        row = (
            '{"id":"minimax-cn/DeepSeek-Flash","display_name":"DeepSeek V4.1 Flash 1214",'
            '"reasoning_levels":["max"],"tool_call":true}'
        )
        catalog.write_text('{"data":[' + row + "]}")
        self.assertIn("Dot", self.invoke("install"))
        before = self.log.read_bytes()
        self.assertIn("unverified", self.invoke("status"))
        self.assertEqual(self.log.read_bytes(), before)
        self.env["HTTP_STATUS"] = "302"
        self.assertIn("MiniMax", self.invoke("status", expected=2))
        del self.env["HTTP_STATUS"]
        for data in (
            "private diagnostic",
            row + "," + row,
            row.replace("1214", "other"),
            row.replace("true", "false"),
            row.replace('max"', 'low"'),
        ):
            catalog.write_text('{"data":[' + data + "]}")
            output = self.invoke("status", expected=2)
            self.assertIn("MiniMax", output)
            self.assertNotIn("private diagnostic", output)
        self.assertFalse((self.root / "unexpected").exists())

    def test_rejects_foreign_home_before_setup(self):
        self.mac()
        for action in ("status", "install"):
            self.env["DEPLOY_HOME"] = "/foreign"
            self.assertIn("account home", self.invoke(action, expected=1))
        del self.env["DEPLOY_HOME"]
        self.command(
            "deployment/system.sh", "native_account_value() { echo /foreign; }"
        )
        self.assertIn("account home", self.invoke("status", expected=1))
        self.assertFalse((self.root / "unexpected").exists())
        self.assertEqual(list(self.home.iterdir()), [])
