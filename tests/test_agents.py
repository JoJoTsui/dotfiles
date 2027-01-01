"""Agent selection and observable installation through the public bootstrap."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import shutil
import sys
import tempfile
import unittest
from pins import agent_pins, common_pin, native_agent_pins

SOURCE = Path(__file__).resolve().parents[1]


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-agents-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("DOTFILES_", "XDG_", "BUN_", "PIXI_", "UV_", "NPM_", "ATUIN_", "CARGO_", "RUSTUP_", "KIMI_", "PI_", "OPENCODE_", "CODEX_", "CLAUDE_"))
                    and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL", "NODE_OPTIONS", "ENV", "BASH_ENV", "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN")}
        self.env.update(HOME=str(self.root / "original"), PATH="/usr/bin:/bin", DEPLOY_PROXY_PORTS="0",
                        DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"))

    def deploy(self, *arguments, env=None):
        return subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"),
                               "--home", str(self.home), "--platform", os.environ.get("DOTFILES_TEST_PLATFORM", "linux"),
                               "--role", os.environ.get("DOTFILES_TEST_ROLE", "workstation"), *arguments],
                              cwd=SOURCE, env=env or self.env, capture_output=True,
                              text=True, timeout=30)

    def fake_runtime(self, node_version=None, *, fast_anything_loader_warning=False):
        tools = self.root / "tools"
        tools.mkdir(exist_ok=True)
        pins = agent_pins()
        warning = "fast-anything: libc.so.6: weak version `GLIBC_2.39' not found (required by fast-anything)"
        fast_anything_prefix = f"echo {shlex.quote(warning)} >&2\n" if fast_anything_loader_warning else ""
        bun = tools / "bun"
        bun.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, pathlib, sys\n"
            f"pins = {pins!r}\n"
            "if sys.argv[1:] == ['--version']:\n"
            f"    print({common_pin('bun')!r}); raise SystemExit\n"
            "if len(sys.argv) > 1 and pathlib.Path(sys.argv[1]).is_file():\n"
            "    os.execv(sys.argv[1], sys.argv[1:])\n"
            "if sys.argv[1:2] == ['-e']:\n"
            "    rest = sys.argv[3:]\n"
            "    if len(rest) == 2:\n"
            "        try: value = (json.loads(pathlib.Path(rest[0]).read_text()).get('dependencies') or {}).get(rest[1])\n"
            "        except Exception: value = None\n"
            "        if isinstance(value, str): print(value)\n"
            "        raise SystemExit(0)\n"
            "    if len(rest) == 4:\n"
            "        source, destination, package, version = rest\n"
            "        manifest = json.loads(pathlib.Path(source).read_text())\n"
            "        manifest.setdefault('dependencies', {})[package] = version\n"
            "        pathlib.Path(destination).write_text(json.dumps(manifest, indent=2) + '\\n')\n"
            "        raise SystemExit(0)\n"
            "    raise SystemExit(1)\n"
            "project = pathlib.Path(sys.argv[sys.argv.index('--cwd') + 1])\n"
            "for command in pins[project.name]['commands'].split(','):\n"
            "    target = project / 'node_modules/.bin' / command\n"
            "    target.parent.mkdir(parents=True, exist_ok=True)\n"
            "    version = pins[project.name]['version']\n"
            "    script = '#!/bin/sh\\n'\n"
            "    if command == 'fast-anything':\n"
            f"        script += {fast_anything_prefix!r}\n"
            "        version = 'fast-anything ' + version\n"
            "    target.write_text(script + 'echo ' + version + '\\n')\n"
            "    target.chmod(0o755)\n",
            encoding="utf-8")
        bun.chmod(0o755)
        node = tools / "node"
        node.write_text(f"#!/bin/sh\necho v{node_version or common_pin('nodejs')}\n", encoding="utf-8")
        node.chmod(0o755)
        return bun, node

    def test_fast_anything_uses_a_compatible_binary_and_reuses_the_build(self):
        if os.environ.get("DOTFILES_TEST_PLATFORM", "linux") not in ("linux", "wsl"):
            self.skipTest("the glibc fallback applies to Linux and WSL")
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        builds = self.root / "cargo-builds"
        cargo = bun.parent / "cargo"
        cargo.write_text(
            "#!/usr/bin/env python3\n"
            "from pathlib import Path\n"
            "import sys\n"
            "args = sys.argv[1:]\n"
            "if args == ['--version']:\n"
            "    print('cargo 1.95.0'); raise SystemExit\n"
            "assert args[0] == 'install' and args[-1] == 'fast-anything' and '--locked' in args\n"
            "version = args[args.index('--version') + 1]\n"
            "assert version.startswith('=')\n"
            "target = Path(args[args.index('--root') + 1]) / 'bin/fast-anything'\n"
            "target.parent.mkdir(parents=True)\n"
            "target.write_text('#!/bin/sh\\necho fast-anything ' + version[1:] + '\\n')\n"
            "target.chmod(0o755)\n"
            f"with Path({str(builds)!r}).open('a') as log:\n"
            "    print(version[1:], file=log)\n",
            encoding="utf-8")
        cargo.chmod(0o755)
        env = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
                   DOTFILES_NODE_BIN=str(node))
        version = agent_pins()["fast-anything"]["version"]
        state = self.home / ".local/state/dotfiles/agents.lock.tsv"
        rustup = self.home / ".cargo/bin/rustup"
        stable_toolchain = self.home / ".cargo/stable-installed"
        launchers = [self.home / directory / "fast-anything" for directory in (".bun/bin", ".local/bin")]
        status_env = dict(env, HOME=str(self.home), PATH=f"{self.home / '.bun/bin'}:{env['PATH']}")
        for action, selection, expected_provider in (
            ("--agents-only", "none", "bun"),
            ("--agents-only", "none", "cargo"),
            ("--agent-update", "fast-anything", "cargo"),
            ("--agent-update", "fast-anything,pi,fast-anything", "cargo"),
        ):
            with self.subTest(action=action, provider=expected_provider):
                self.fake_runtime(fast_anything_loader_warning=expected_provider == "cargo")
                if expected_provider == "cargo" and not rustup.exists():
                    rustup.parent.mkdir(parents=True, exist_ok=True)
                    rustup.write_text(
                        '#!/bin/sh\n'
                        'case "$1 $2 $3" in\n'
                        '  "toolchain install stable") touch "$CARGO_HOME/stable-installed" ;;\n'
                        '  "run stable cargo")\n'
                        '    test -f "$CARGO_HOME/stable-installed" || exit 1\n'
                        '    shift 3\n'
                        '    exec cargo "$@" ;;\n'
                        '  *) exit 1 ;;\n'
                        'esac\n',
                        encoding="utf-8")
                    rustup.chmod(0o755)
                updated = self.deploy(action, "--agents", selection, env=env)
                self.assertEqual(updated.returncode, 0, updated.stdout + updated.stderr)
                if "pi" in selection.split(","):
                    pi = subprocess.check_output([self.home / ".local/bin/pi", "--version"], env=env, text=True)
                    self.assertEqual(pi.strip(), agent_pins()["pi"]["version"])
                for launcher in launchers:
                    version_probe = subprocess.run([launcher, "--version"], capture_output=True, text=True,
                                                   env=env, timeout=10)
                    self.assertEqual(version_probe.returncode, 0, version_probe.stderr)
                    self.assertEqual(version_probe.stderr, "")
                    self.assertEqual(version_probe.stdout, f"fast-anything {version}\n")
                self.assertIn(f"fast-anything|{expected_provider}|{version}|{version}",
                              state.read_text().splitlines())
                status = subprocess.run([self.home / ".local/bin/dotfiles-agents", "status", "fast-anything"],
                                        env=status_env, capture_output=True, text=True, timeout=10)
                self.assertEqual(status.returncode, 0, status.stderr)
                self.assertIn(f"live: installed | provider: {expected_provider} | version: {version} |",
                              status.stdout)
                if expected_provider == "bun":
                    self.assertFalse(builds.exists())
                else:
                    self.assertTrue(stable_toolchain.is_file())
                    self.assertEqual(builds.read_text().splitlines(), [version])

    def test_mirror_install_clears_proxy_for_one_attempt_and_restores_it_for_upstream(self):
        result = subprocess.run(["/bin/bash", "-ec", """
            source deployment/agents.sh
            export HTTP_PROXY=http://proxy.invalid PROXY=stale all_proxy=stale
            agent_retry --first-registry https://registry.npmmirror.com bash -c '
                if [ "$#" -gt 0 ]; then
                    [ -z "$HTTP_PROXY$PROXY$all_proxy" ] && echo direct
                    exit 1
                fi
                test "$HTTP_PROXY" = http://proxy.invalid && echo restored
            ' retry
        """], cwd=SOURCE, env=dict(self.env, DEPLOY_SOURCE=str(SOURCE)), text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["direct", "restored"])

    def test_frozen_registry_falls_back_and_preserves_private_configuration(self):
        bun, node = self.fake_runtime()
        log = self.root / "registries"
        bun.write_text(bun.read_text().replace(
            "for command in pins", f"with open({str(log)!r}, 'a') as out:\n"
            "    print(sys.argv[sys.argv.index('--registry') + 1] if '--registry' in sys.argv else 'default', file=out)\n"
            "if '--registry' in sys.argv: raise SystemExit(1)\nfor command in pins"))
        env = dict(self.env, DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node),
                   DOTFILES_CHEZMOI_BIN=shutil.which("chezmoi") or os.environ["DOTFILES_TEST_CHEZMOI"])
        for mirror, private in (("tuna", False), ("upstream", False), ("tuna", True)):
            if private:
                (self.home / ".npmrc").write_text("registry=https://device.invalid/\n")
            result = self.deploy("--agent-update", "--agents", "pi", env=dict(env, DOTFILES_MIRROR=mirror))
            self.assertEqual(result.returncode, 0, result.stderr)
            count = 4  # pi plus the always-installed codegraph, fast-anything, and pnpm tools
            expected = (["https://registry.npmmirror.com", "default"] * count
                        if mirror == "tuna" and not private else ["default"] * count)
            self.assertEqual(log.read_text().splitlines(), expected)
            log.unlink()

    def test_proxied_codex_terminal_keeps_the_herdr_pane(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        installed = self.deploy("--agents-only", "--agents", "codex", env=dict(
            self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
            DOTFILES_NODE_BIN=str(node)))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        client = self.home / ".bun/managed/codex/node_modules/.bin/codex"
        client.write_text('#!/bin/sh\nprintf "%s\\0" "$@" > "$RECORD"\n')
        record = self.root / "argv"
        proxy = SOURCE / "dot_local/bin/executable_with-proxy"
        helper = self.home / ".local/bin/dotfiles-codex-resume"
        helper.write_text('#!/bin/sh\nprintf "%s\\0" managed "$@" > "$RECORD"\n')
        uid = "0199abcd-1111-2222-3333-444455556666"
        master, terminal = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, terminal)
        for directory in (".bun/bin", ".local/bin"):
            for herdr, tty, arguments, expected in (
                ("1", True, [], ["--no-daemon"]),
                ("1", True, ["-C", "project one"], ["--no-daemon", "-C", "project one"]),
                ("1", True, ["resume", "id"], ["--no-daemon", "resume", "id"]),
                ("1", True, ["resume", uid], ["managed", "--no-daemon", uid]),
                ("1", True, ["resume", "-C", "my project", uid], ["managed", "--no-daemon", "-C", "my project", uid]),
                ("1", True, ["resume", uid, "--cd=my project"], ["managed", "--no-daemon", uid, "--cd=my project"]),
                ("1", True, ["resume", "--last", uid], ["--no-daemon", "resume", "--last", uid]),
                ("1", True, ["--no-daemon"], ["--no-daemon"]),
                ("1", True, ["resume", "--no-daemon", "id"], ["resume", "--no-daemon", "id"]),
                ("1", True, ["--remote=unix://"], ["--remote=unix://"]),
                ("1", True, ["--", "--no-daemon"], ["--no-daemon", "--", "--no-daemon"]),
                ("1", False, ["exec", "prompt"], ["exec", "prompt"]),
                ("0", True, ["resume", "id"], ["resume", "id"]),
            ):
                with self.subTest(directory=directory, herdr=herdr, tty=tty, arguments=arguments):
                    subprocess.run([proxy, "codex", *arguments], check=True,
                                   stdin=terminal if tty else subprocess.DEVNULL,
                                   stdout=terminal if tty else subprocess.DEVNULL,
                                   env=dict(self.env, HOME=str(self.home), PATH=f"{self.home / directory}:/usr/bin:/bin",
                                            HERDR_ENV=herdr, RECORD=str(record),
                                            PROXY_HTTP="http://127.0.0.1:1"))
                    self.assertEqual(record.read_bytes().split(b"\0")[:-1],
                                     [arg.encode() for arg in expected])

    def legacy_home(self, missing=()):
        legacy = self.root / "legacy-home"
        live = self.root / "live-tree"
        roots = (".local", ".config", ".cache", ".pixi", ".bun", ".codex", ".claude",
                 ".kimi-code", ".pi", ".qoder", ".minimax", ".minimax-code",
                 ".minimax-code-install-logs", ".cargo", ".rustup", ".agents",
                 ".opencode", ".codegraph", ".herdr", ".dsh", ".dsh-tui")
        for relative in roots:
            if relative in missing:
                continue
            target = live / relative
            target.mkdir(parents=True, exist_ok=True)
            (legacy / relative).parent.mkdir(parents=True, exist_ok=True)
            (legacy / relative).symlink_to(target, target_is_directory=True)
        return legacy, live

    def launcher_recovery(self, home):
        journals = sorted((home / ".local/state/dotfiles/agent-launchers").glob("*/restore.tsv"))
        self.assertEqual(len(journals), 1)
        return journals[0], [line.split("|") for line in journals[0].read_text().splitlines()
                             if line and not line.startswith("#")]

    def test_bun_global_launcher_is_backed_up_and_replaced(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        package = "@earendil-works/pi-coding-agent"
        target = self.home / ".bun/install/global/node_modules" / package / "dist/cli.js"
        target.parent.mkdir(parents=True)
        original = b"#!/bin/sh\necho device-global-pi\n"
        target.write_bytes(original)
        target.chmod(0o755)
        launcher = self.home / ".bun/bin/pi"
        launcher.parent.mkdir(parents=True)
        link = "../install/global/node_modules/@earendil-works/pi-coding-agent/dist/cli.js"
        launcher.symlink_to(link)

        result = self.deploy("--agents-only", "--agents", "pi", env=dict(
            self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
            DOTFILES_NODE_BIN=str(node)))

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("backed up legacy agent launcher .bun/bin/pi", result.stdout)
        self.assertTrue(launcher.is_file())
        self.assertFalse(launcher.is_symlink())
        self.assertEqual(target.read_bytes(), original)
        journal, rows = self.launcher_recovery(self.home)
        self.assertEqual([row[0] for row in rows], [".bun/bin/pi"])
        backup = Path(rows[0][1])
        self.assertTrue(backup.is_symlink())
        self.assertEqual(os.readlink(backup), link)
        self.assertEqual(journal.stat().st_mode & 0o777, 0o600)

    def test_bun_global_platform_package_launcher_is_backed_up_and_replaced(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        target = self.home / ".bun/install/global/node_modules/@anthropic-ai/claude-code-linux-x64/claude"
        target.parent.mkdir(parents=True)
        target.write_text("#!/bin/sh\necho device-global-claude\n")
        target.chmod(0o755)
        launcher = self.home / ".bun/bin/claude"
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to("../install/global/node_modules/@anthropic-ai/claude-code-linux-x64/claude")

        result = self.deploy("--agents-only", "--agents", "claude", env=dict(
            self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
            DOTFILES_NODE_BIN=str(node)))

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(launcher.is_file())
        self.assertFalse(launcher.is_symlink())
        self.assertTrue(target.is_file())
        _journal, rows = self.launcher_recovery(self.home)
        self.assertEqual([row[0] for row in rows], [".bun/bin/claude"])

    def test_foreign_launcher_symlink_is_preserved_on_a_fresh_home(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        target = self.root / "device-pi"
        target.write_text("#!/bin/sh\necho device-pi\n")
        target.chmod(0o755)
        global_target = self.home / ".bun/install/global/node_modules/@earendil-works/pi-coding-agent/dist/cli.js"
        global_target.parent.mkdir(parents=True)
        global_target.write_text("#!/bin/sh\necho global-pi\n")
        global_target.chmod(0o755)
        global_link = "../install/global/node_modules/@earendil-works/pi-coding-agent/dist/cli.js"
        bun_launcher = self.home / ".bun/bin/pi"
        bun_launcher.parent.mkdir(parents=True)
        bun_launcher.symlink_to(global_link)
        launcher = self.home / ".local/bin/pi"
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to(target)

        result = self.deploy("--agents-only", "--agents", "pi", env=dict(
            self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
            DOTFILES_NODE_BIN=str(node)))

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("agent launcher is a symlink", result.stderr)
        self.assertTrue(launcher.is_symlink())
        self.assertEqual(target.read_text(), "#!/bin/sh\necho device-pi\n")
        self.assertTrue(bun_launcher.is_symlink())
        self.assertEqual(os.readlink(bun_launcher), global_link)
        self.assertFalse((self.home / ".local/state/dotfiles/agent-launchers").exists())

    def test_dotfiles_agents_update_routes_a_legacy_home_to_its_live_tree(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent update requires Chezmoi")
        bun, node = self.fake_runtime(node_version="99.0.0")
        legacy, live = self.legacy_home(missing=(".dsh", ".dsh-tui"))
        package = "@earendil-works/pi-coding-agent"
        target = live / ".bun/install/global/node_modules" / package / "dist/cli.js"
        target.parent.mkdir(parents=True)
        target.write_text("#!/bin/sh\necho device-global-pi\n")
        launcher = live / ".bun/bin/pi"
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to("../install/global/node_modules/@earendil-works/pi-coding-agent/dist/cli.js")
        wrapper = self.root / "dotfiles-agents"
        template = (SOURCE / "dot_local/bin/executable_dotfiles-agents.tmpl").read_text()
        wrapper.write_text(template.replace("{{ .chezmoi.sourceDir }}", str(SOURCE)))
        wrapper.chmod(0o755)
        offline_python = self.root / "offline-python"
        offline_python.write_text(
            "#!/usr/bin/env python3\nimport os, pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "if args[1] == 'upgrade-homebrew': raise SystemExit\n"
            "if args[1] == 'propose-agents':\n"
            "    pathlib.Path(args[args.index('--output') + 1]).write_text('{\"agents\": {}}')\n"
            "    raise SystemExit\n"
            "os.execv(sys.executable, [sys.executable, *args])\n")
        offline_python.chmod(0o755)
        environment = dict(self.env, HOME=str(legacy), DOTFILES_SOURCE=str(SOURCE),
                           DOTFILES_PYTHON=str(offline_python), DOTFILES_CHEZMOI_BIN=chezmoi,
                           DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node),
                           PATH=os.pathsep.join((str(bun.parent), "/usr/bin", "/bin")))

        result = subprocess.run(["/bin/bash", str(wrapper), "update", "pi"], cwd=self.root,
                                env=environment, capture_output=True, text=True, timeout=60,
                                check=False)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"using legacy agent home {live}", result.stderr)
        self.assertTrue((live / ".bun/bin/pi").is_file())
        self.assertFalse((live / ".bun/bin/pi").is_symlink())
        self.assertTrue((live / ".local/bin/pi").is_file())
        self.assertIn(f"exec '{bun}' '{live / '.bun/managed/pi/node_modules/.bin/pi'}' \"$@\"",
                      (live / ".local/bin/pi").read_text(encoding="utf-8"))
        self.assertTrue((legacy / ".bun").is_symlink())
        for relative in (".dsh", ".dsh-tui"):
            self.assertTrue((live / relative).is_dir())
            self.assertTrue((legacy / relative).is_symlink())
            self.assertEqual(os.readlink(legacy / relative), str(live / relative))
        link_journals = sorted((live / ".local/state/dotfiles/legacy-agent-links").glob("*/restore.tsv"))
        self.assertEqual(len(link_journals), 1)
        link_rows = [line.split("|") for line in link_journals[0].read_text().splitlines()
                     if line and not line.startswith("#")]
        self.assertEqual({row[0]: row[1] for row in link_rows},
                         {".dsh": "NEW", ".dsh-tui": "NEW",
                          ".agents/skills": "NEW", ".claude/skills": "NEW",
                          ".minimax/skills": "NEW"})
        self.launcher_recovery(live)

    def test_legacy_agent_home_repairs_a_foreign_state_root(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        legacy, live = self.legacy_home()
        foreign = self.root / "foreign-bun"
        (foreign / ".bun").mkdir(parents=True)
        marker = foreign / ".bun/device-marker"
        marker.write_text("preserve me\n")
        (legacy / ".bun").unlink()
        (legacy / ".bun").symlink_to(foreign / ".bun", target_is_directory=True)

        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--platform", "linux",
                                 "--role", "workstation", "--agents-only", "--agents", "pi"],
                                cwd=SOURCE, env=dict(
                                    self.env, HOME=str(legacy), DOTFILES_CHEZMOI_BIN=chezmoi,
                                    DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node),
                                    PATH=os.pathsep.join((str(bun.parent), "/usr/bin", "/bin"))),
                                capture_output=True, text=True, timeout=60,
                                check=False)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("prepared legacy agent link .bun", result.stderr)
        self.assertTrue((legacy / ".bun").is_symlink())
        self.assertEqual(os.readlink(legacy / ".bun"), str(live / ".bun"))
        backups = sorted(legacy.glob(".bun.bak.*"))
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0].is_symlink())
        self.assertEqual((backups[0] / "device-marker").read_text(), "preserve me\n")
        self.assertTrue((live / ".bun/bin/pi").is_file())
        self.assertFalse((foreign / ".bun/bin/pi").exists())

    def test_explicit_home_keeps_the_strict_symlink_boundary(self):
        legacy, _live = self.legacy_home(missing=(".dsh",))
        self.home = legacy

        result = self.deploy("--agents-only", "--agents", "pi")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("target state root is a symlink", result.stderr)
        self.assertFalse((legacy / ".dsh").exists())
        self.assertFalse((legacy / ".local/state/dotfiles/legacy-agent-links").exists())

    def test_legacy_agent_home_normalizes_symlinked_skill_roots(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        legacy, live = self.legacy_home()
        shared = live / ".agents/skills"
        shared.mkdir(parents=True)
        minimax = live / ".minimax/skills"
        minimax.symlink_to("../.agents/skills", target_is_directory=True)

        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--platform", "linux",
                                 "--role", "workstation", "--agents-only", "--agents", "pi"],
                                cwd=SOURCE, env=dict(
                                    self.env, HOME=str(legacy), DOTFILES_CHEZMOI_BIN=chezmoi,
                                    DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node),
                                    PATH=os.pathsep.join((str(bun.parent), "/usr/bin", "/bin"))),
                                capture_output=True, text=True, timeout=60,
                                check=False)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("prepared legacy agent directory .minimax/skills", result.stderr)
        self.assertTrue(minimax.is_dir())
        self.assertFalse(minimax.is_symlink())
        backups = sorted(live.glob(".minimax/skills.bak.*"))
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0].is_symlink())
        self.assertEqual(os.readlink(backups[0]), "../.agents/skills")
        journals = sorted((live / ".local/state/dotfiles/legacy-agent-links").glob("*/restore.tsv"))
        rows = [line.split("|") for line in journals[0].read_text().splitlines()
                if line and not line.startswith("#")]
        self.assertIn([".minimax/skills", str(backups[0])], rows)

    def test_legacy_agent_plan_does_not_prepare_missing_roots(self):
        legacy, live = self.legacy_home(missing=(".dsh",))
        shared = live / ".agents/skills"
        shared.mkdir(parents=True)
        minimax = live / ".minimax/skills"
        minimax.symlink_to("../.agents/skills", target_is_directory=True)

        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--platform", "linux",
                                 "--role", "workstation", "--agent-update", "--agents", "pi", "--plan"],
                                cwd=SOURCE, env=dict(self.env, HOME=str(legacy)),
                                capture_output=True, text=True, timeout=60,
                                check=False)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["home"], str(live))
        self.assertFalse((legacy / ".dsh").exists())
        self.assertFalse((live / ".dsh").exists())
        self.assertTrue(minimax.is_symlink())
        self.assertFalse((live / ".local/state/dotfiles/legacy-agent-links").exists())

    def test_legacy_agent_home_backs_up_a_regular_state_root(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        legacy, live = self.legacy_home(missing=(".dsh",))
        device_root = legacy / ".dsh"
        device_root.mkdir()
        (device_root / "device-marker").write_text("preserve me\n")

        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--platform", "linux",
                                 "--role", "workstation", "--agents-only", "--agents", "pi"],
                                cwd=SOURCE, env=dict(
                                    self.env, HOME=str(legacy), DOTFILES_CHEZMOI_BIN=chezmoi,
                                    DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node),
                                    PATH=os.pathsep.join((str(bun.parent), "/usr/bin", "/bin"))),
                                capture_output=True, text=True, timeout=60,
                                check=False)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((legacy / ".dsh").is_symlink())
        backups = sorted(legacy.glob(".dsh.bak.*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "device-marker").read_text(), "preserve me\n")

    def test_legacy_agent_home_adopts_a_vendor_launcher_symlink(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        legacy, live = self.legacy_home()
        target = live / ".codex/packages/standalone/current/bin/codex"
        target.parent.mkdir(parents=True)
        target.write_text("#!/bin/sh\necho vendor-codex\n")
        target.chmod(0o755)
        launcher = live / ".local/bin/codex"
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to(target)

        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--platform", "linux",
                                 "--role", "workstation", "--agents-only", "--agents", "codex"],
                                cwd=SOURCE, env=dict(
                                    self.env, HOME=str(legacy), DOTFILES_CHEZMOI_BIN=chezmoi,
                                    DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node),
                                    PATH=os.pathsep.join((str(bun.parent), "/usr/bin", "/bin"))),
                                capture_output=True, text=True, timeout=60,
                                check=False)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"using legacy agent home {live}", result.stderr)
        self.assertTrue(launcher.is_file())
        self.assertFalse(launcher.is_symlink())
        _journal, rows = self.launcher_recovery(live)
        self.assertEqual([row[0] for row in rows], [".local/bin/codex"])
        self.assertTrue(Path(rows[0][1]).is_symlink())

    def test_batch_update_merges_selected_settings_and_preserves_shared_state(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent update requires Chezmoi")
        bun, node = self.fake_runtime()
        state = self.home / ".local/state/dotfiles"
        state.mkdir(parents=True)
        herdr = state / "herdr.tsv"
        herdr.write_text("codex|codex|current\npi|pi|old\nopencode|opencode|old\n")
        (state / "agents.lock.tsv").write_text("codex|bun|1.0.0\npnpm|bun|1.0.1\n")
        stale = self.home / ".local/bin/old-common-command"
        stale.parent.mkdir()
        stale.write_text("#!/bin/sh\n# Managed by dotfiles common installer.\n")
        (self.home / ".codex").mkdir()
        (self.home / ".codex/config.toml").write_text("unrelated invalid config\n")
        result = self.deploy("--agent-update", "--agents", "opencode,pi,pi", env=dict(
            self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
            DOTFILES_NODE_BIN=str(node), DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library")))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("skipped shared source", result.stdout)
        self.assertTrue((self.home / ".pi/agent/settings.json").is_file())
        self.assertTrue((self.home / ".config/opencode/opencode.jsonc").is_file())
        self.assertEqual((self.home / ".codex/config.toml").read_text(), "unrelated invalid config\n")
        self.assertEqual(sorted(p.name for p in (self.home / ".bun/managed").iterdir()),
                         ["codegraph", "fast-anything", "opencode", "pi", "pnpm"])
        self.assertIn("codex|bun|1.0.0", (state / "agents.lock.tsv").read_text())
        self.assertIn(f"pnpm|bun|{agent_pins()['pnpm']['version']}|{agent_pins()['pnpm']['version']}",
                      (state / "agents.lock.tsv").read_text())
        self.assertTrue(stale.is_file())
        self.assertEqual(set(herdr.read_text().splitlines()), {
            "# agent|kind|state", "codex|codex|current", "pi|pi|unavailable", "opencode|opencode|unavailable"})
        self.assertFalse((state / "generated-skills.tsv").exists())
        self.assertTrue((self.home / ".agents/skills/tdd/SKILL.md").is_file())

    def test_batch_update_checks_all_selected_state_roots_before_writes(self):
        self.home.mkdir()
        for name in (".qoder", ".minimax-code"):
            with self.subTest(name=name):
                link = self.home / name
                link.symlink_to(self.root)
                result = self.deploy("--agent-update", "--agents", "pi,qoder,minimax")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"target state root is a symlink: {link}", result.stderr)
                self.assertEqual(list(self.home.iterdir()), [link])
                link.unlink()

    def test_targeted_update_repairs_pi_and_preserves_unrelated_state(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent update requires Chezmoi")
        tools = self.root / "tools"
        tools.mkdir()
        installed = self.root / "projects.log"
        pins = agent_pins()
        bun = tools / "bun"
        bun.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\nfrom pathlib import Path\n"
            "if sys.argv[1:] == ['--version']:\n"
            f"    print({common_pin('bun')!r}); raise SystemExit\n"
            "if len(sys.argv) > 1 and Path(sys.argv[1]).is_file():\n"
            "    os.execv(sys.argv[1], sys.argv[1:])\n"
            "if '--cwd' in sys.argv:\n"
            "    project = Path(sys.argv[sys.argv.index('--cwd') + 1])\n"
            f"    with Path({str(installed)!r}).open('a') as log: log.write(project.name + (' force' if '--force' in sys.argv else '') + '\\n')\n"
            f"    for command in { {name: row['commands'].split(',') for name, row in pins.items()}!r}[project.name]:\n"
            f"        version = { {name: row['version'] for name, row in pins.items()}!r}[project.name]\n"
            "        launcher = project / 'node_modules/.bin' / command\n"
            "        if launcher.exists() and '--force' not in sys.argv: continue\n"
            "        launcher.parent.mkdir(parents=True, exist_ok=True)\n"
            "        launcher.write_text('#!/bin/sh\\necho ' + version + '\\n')\n"
            "        launcher.chmod(0o755)\n"
        )
        bun.chmod(0o755)
        node = tools / "node"
        node.write_text(f"#!/bin/sh\necho v{common_pin('nodejs')}\n")
        node.chmod(0o755)
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
                           DOTFILES_NODE_BIN=str(node))
        seeded = self.deploy("--agents-only", "--agents", "pi", env=environment)
        self.assertEqual(seeded.returncode, 0, seeded.stderr)
        installed.write_text("")
        plugins = self.root / "worktrunk.log"
        worktrunk = self.home / ".pixi/bin/wt"
        worktrunk.parent.mkdir(parents=True, exist_ok=True)
        worktrunk.write_text(
            f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
            f"with Path({str(plugins)!r}).open('a') as log: log.write(' '.join(sys.argv[1:]) + '\\n')\n"
        )
        worktrunk.chmod(0o755)

        unrelated = {
            ".codex/config.toml": b"invalid TOML left for a full apply",
            ".config/git/ignore": b"device ignore drift\n",
            ".agents/skills/herdr/SKILL.md": b"existing generated skill\n",
            ".local/state/dotfiles/generated-skills.tsv": b"herdr|.agents/skills|fixture\n",
        }
        for relative, content in unrelated.items():
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        timestamps = {relative: (self.home / relative).stat().st_mtime_ns for relative in unrelated}
        state = self.home / ".local/state/dotfiles/herdr.tsv"
        state.write_text("# agent|kind|state\ncodex|codex|current\n")
        launcher = self.home / ".local/bin/pi"
        launcher.write_text("#!/bin/sh\n# Managed by dotfiles; older launcher.\nexit 99\n")
        (self.home / ".bun/bin/pi").unlink()
        # A broken selected package bin must be checked and repaired even
        # when the catalog and lock still match.
        package_entry = self.home / ".bun/managed/pi/node_modules/.bin/pi"
        package_entry.write_text(f"#!/bin/sh\necho {pins['pi']['version']}0\n")
        settings = self.home / ".pi/agent/settings.json"
        settings.unlink()
        adjusted = tools / "replacement/node"
        adjusted.parent.mkdir()
        shutil.copy2(node, adjusted)
        updated = self.deploy("--agent-update", "--agents", "pi", env=dict(environment, DOTFILES_NODE_BIN=str(adjusted)))
        self.assertEqual(updated.returncode, 0, updated.stderr)
        self.assertEqual(installed.read_text().splitlines(),
                         ["pi", "pi force", "codegraph", "fast-anything", "pnpm"])
        self.assertIn("reconciled pi", updated.stdout)
        self.assertIn("skipped shared source", updated.stdout)
        self.assertIn("repairing the installed pi package", updated.stdout)
        self.assertIn(str(adjusted.parent), launcher.read_text())
        self.assertEqual(subprocess.check_output([str(launcher), "--version"], text=True).strip(),
                         pins["pi"]["version"])
        self.assertTrue(settings.exists())
        mcp = json.loads((self.home / ".pi/agent/mcp.json").read_text())
        self.assertEqual(mcp["mcpServers"]["codegraph"]["command"], "codegraph")
        self.assertIn("# Managed by dotfiles;", (self.home / ".local/bin/codegraph").read_text())
        self.assertIn("codex|codex|current", state.read_text())
        self.assertEqual(plugins.read_text().splitlines(), ["config plugins pi install --yes"])
        for relative, content in unrelated.items():
            path = self.home / relative
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(path.stat().st_mtime_ns, timestamps[relative])

        claude_settings = self.home / ".claude/settings.json"
        claude_settings.unlink()
        claude = self.deploy("--agent-update", "--agents", "claude-code", env=environment)
        self.assertEqual(claude.returncode, 0, claude.stderr)
        self.assertTrue(claude_settings.is_file())
        self.assertIn("reconciled claude", claude.stdout)

        renderer = self.home / ".config/chezmoi/chezmoi.toml"
        renderer_fingerprint = (renderer.read_bytes(), renderer.stat().st_mtime_ns)
        opencode = self.home / ".config/opencode/opencode.jsonc"
        self.assertNotEqual(json.loads(opencode.read_text())["watcher"]["ignore"], ["**"])
        compute = self.deploy("--agent-update", "--agents", "opencode", "--role", "remote-compute", env=environment)
        self.assertEqual(compute.returncode, 0, compute.stderr)
        self.assertEqual(json.loads(opencode.read_text())["watcher"]["ignore"], ["**"])
        self.assertEqual((renderer.read_bytes(), renderer.stat().st_mtime_ns), renderer_fingerprint)
        self.assertEqual((self.home / ".config/git/ignore").read_bytes(), unrelated[".config/git/ignore"])

    def test_default_plan_names_bun_owned_agents_and_independent_codegraph(self):
        result = self.deploy("--plan")
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan["agents"], ["pi", "opencode", "claude", "codex", "minimax", "dsh", "dsh-tui"])
        selected = {item["name"]: item for item in plan["agentPackages"]}
        for disabled in ("kimi", "qoder", "commandcode"):
            self.assertNotIn(disabled, selected)
            self.assertNotIn(disabled, plan["agents"])
        self.assertEqual(selected["codex"]["package"], "@openai/codex")
        self.assertEqual(selected["codex"]["version"], agent_pins()["codex"]["version"])
        self.assertEqual(selected["opencode"]["package"], "@opencode/cli")
        self.assertEqual(selected["opencode"]["version"], agent_pins()["opencode"]["version"])
        self.assertEqual(selected["minimax"]["package"], "@minimax-ai/code")
        self.assertEqual(selected["minimax"]["version"], agent_pins()["minimax"]["version"])
        self.assertEqual(selected["codegraph"]["version"], agent_pins()["codegraph"]["version"])
        self.assertEqual(selected["fast-anything"]["package"], "@el4cteo/fast-anything")
        self.assertEqual(selected["fast-anything"]["provider"], "bun")
        self.assertEqual(selected["fast-anything"]["version"], agent_pins()["fast-anything"]["version"])
        self.assertEqual(selected["fast-anything"]["commands"], ["fast-anything"])
        self.assertEqual(selected["pnpm"]["package"], "pnpm")
        self.assertEqual(selected["pnpm"]["provider"], "bun")
        self.assertEqual(selected["pnpm"]["version"], agent_pins()["pnpm"]["version"])
        self.assertEqual(selected["pnpm"]["commands"], ["pnpm"])
        self.assertEqual(selected["dsh"]["package"], "@deepseek-ai/dsh")
        self.assertEqual(selected["dsh"]["commands"], ["dsh"])
        self.assertEqual(selected["dsh-tui"]["package"], "@deepseek-harness-tui/dsh-tui")
        self.assertEqual(selected["dsh-tui"]["commands"], ["dsh-tui", "dst"])
        self.assertEqual(len(selected), 10)
        self.assertFalse(self.home.exists())

    def test_selected_bun_agents_launch_the_entrypoint_with_bun(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        bun, node = self.fake_runtime()
        result = self.deploy("--agents-only", "--agents", "pi,codex,claude", env=dict(
            self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
            DOTFILES_NODE_BIN=str(node)))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        pi = self.home / ".local/bin/pi"
        codex = self.home / ".local/bin/codex"
        claude = self.home / ".local/bin/claude"
        self.assertIn(f"exec '{bun}' '{self.home / '.bun/managed/pi/node_modules/.bin/pi'}' \"$@\"",
                      pi.read_text())
        self.assertIn(f"exec '{bun}' '{self.home / '.bun/managed/codex/node_modules/.bin/codex'}' \"$@\"",
                      codex.read_text())
        self.assertNotIn(str(bun), claude.read_text())
        self.assertEqual(subprocess.check_output([str(pi), "--version"], text=True).strip(),
                         agent_pins()["pi"]["version"])

    def test_dotfiles_agents_update_keeps_switched_agents_on_bun(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent update requires Chezmoi")
        bun, node = self.fake_runtime()
        selection = "codex,dsh,dsh-tui,fast-anything,kimi,pi,codegraph"
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun),
                           DOTFILES_NODE_BIN=str(node))
        seeded = self.deploy("--agents-only", "--agents", "codex,dsh,dsh-tui,kimi,pi",
                             env=environment)
        self.assertEqual(seeded.returncode, 0, seeded.stdout + seeded.stderr)

        pins = agent_pins()
        owners = {"codex": "codex", "dsh": "dsh", "dsh-tui": "dsh-tui", "dst": "dsh-tui",
                  "fast-anything": "fast-anything", "kimi": "kimi", "pi": "pi",
                  "codegraph": "codegraph"}
        versions = {"codex": pins["codex"]["version"], "dsh": pins["dsh"]["version"],
                    "dsh-tui": pins["dsh-tui"]["version"], "dst": pins["dsh-tui"]["version"],
                    "fast-anything": "fast-anything " + pins["fast-anything"]["version"],
                    "kimi": pins["kimi"]["version"], "pi": pins["pi"]["version"],
                    "codegraph": pins["codegraph"]["version"]}
        # Simulate launchers written by the pre-switch Node deployment.
        for command, owner in owners.items():
            entrypoint = self.home / f".bun/managed/{owner}/node_modules/.bin/{command}"
            launcher = ("#!/bin/sh\n# Managed by dotfiles; Bun installs the frozen project.\n"
                        f"exec '{entrypoint}' \"$@\"\n")
            for directory in (".bun/bin", ".local/bin"):
                path = self.home / directory / command
                path.write_text(launcher, encoding="utf-8")
                path.chmod(0o755)

        wrapper = self.root / "dotfiles-agents"
        template = (SOURCE / "dot_local/bin/executable_dotfiles-agents.tmpl").read_text()
        wrapper.write_text(template.replace("{{ .chezmoi.sourceDir }}", str(SOURCE)))
        wrapper.chmod(0o755)
        offline_python = self.root / "offline-python"
        offline_python.write_text(
            "#!/usr/bin/env python3\nimport os, sys\n"
            "args = sys.argv[1:]\n"
            "if len(args) > 1 and args[1] == 'upgrade-homebrew': raise SystemExit\n"
            "os.execv(sys.executable, [sys.executable, *args])\n")
        offline_python.chmod(0o755)
        wrapper_env = dict(environment, HOME=str(self.home), DOTFILES_SOURCE=str(SOURCE),
                           DOTFILES_PYTHON=str(offline_python),
                           PATH=os.pathsep.join((str(bun.parent), "/usr/bin", "/bin")))
        updated = subprocess.run(["/bin/bash", str(wrapper), "update", selection],
                                 cwd=self.root, env=wrapper_env, capture_output=True,
                                 text=True, timeout=120, check=False)
        self.assertEqual(updated.returncode, 0, updated.stdout + updated.stderr)

        for command, owner in owners.items():
            entrypoint = self.home / f".bun/managed/{owner}/node_modules/.bin/{command}"
            expected = f"exec '{bun}' '{entrypoint}' \"$@\""
            for directory in (".bun/bin", ".local/bin"):
                with self.subTest(directory=directory, command=command):
                    launcher = self.home / directory / command
                    self.assertTrue(launcher.is_file())
                    self.assertTrue(launcher.stat().st_mode & 0o111)
                    self.assertIn(expected, launcher.read_text(encoding="utf-8"))
            self.assertEqual(subprocess.check_output([str(self.home / ".local/bin" / command), "--version"],
                                                     text=True).strip(), versions[command])

    def test_the_dsh_agents_install_their_launchers(self):
        """The frozen Bun projects expose dsh, dsh-tui, and dst."""
        pins = agent_pins()
        tools = self.root / "tools"
        tools.mkdir()
        bun = tools / "bun"
        bun.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, pathlib, sys\n"
            f"pins = {pins!r}\n"
            "if sys.argv[1:2] == ['--version']:\n"
            f"    print({common_pin('bun')!r}); raise SystemExit\n"
            "if len(sys.argv) > 1 and pathlib.Path(sys.argv[1]).is_file():\n"
            "    os.execv(sys.argv[1], sys.argv[1:])\n"
            "project = pathlib.Path(sys.argv[sys.argv.index('--cwd') + 1])\n"
            "pin = pins[project.name]\n"
            "for command in pin['commands'].split(','):\n"
            "    target = project / 'node_modules/.bin' / command\n"
            "    target.parent.mkdir(parents=True, exist_ok=True)\n"
            "    target.write_text('#!/bin/sh\\necho ' + pin['version'] + '\\n')\n"
            "    target.chmod(0o755)\n",
            encoding="utf-8")
        bun.chmod(0o755)
        node = tools / "node"
        node.write_text("#!/bin/sh\necho v" + common_pin("nodejs") + "\n", encoding="utf-8")
        node.chmod(0o755)
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("the source application requires chezmoi")
        environment = dict(self.env, DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node),
                           DOTFILES_CHEZMOI_BIN=chezmoi)
        result = self.deploy("--agents-only", "--agents", "dsh,dsh-tui", env=environment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for command in ("dsh", "dsh-tui", "dst"):
            launcher = self.home / ".local/bin" / command
            self.assertTrue(launcher.is_file(), command)
            self.assertTrue(launcher.stat().st_mode & 0o111, command)
            self.assertNotIn(str(tools / "bun"), launcher.read_text(), command)
            owner = "dsh-tui" if command in ("dsh-tui", "dst") else "dsh"
            self.assertIn(f"/.bun/managed/{owner}/node_modules/.bin/{command}",
                          launcher.read_text(encoding="utf-8"))

    # A fake Bun/Node pair whose installed shims report the PATH and the first
    # dsh they discover at runtime. This exercises observable discovery through
    # the generated launchers instead of matching their literal text. The probe
    # body lives in its own file so the fake Bun only has to copy a path into
    # each shim, keeping shell quoting simple.
    def _deploy_probe_launchers(self, agents):
        self.home = self.root / "device with spaces"
        pins = agent_pins()
        tools = self.root / "tools with spaces"
        tools.mkdir()
        probe = tools / "probe.sh"
        probe.write_text(
            "#!/bin/sh\n"
            "printf 'PATH=%s\\n' \"$PATH\"\n"
            "printf 'FIRST_DSH=%s\\n' \"$(command -v dsh || true)\"\n"
            "printf 'DSH_BIN=%s\\n' \"${DSH_TUI_CLI_DSH_BIN-<unset>}\"\n",
            encoding="utf-8")
        probe.chmod(0o755)
        bun = tools / "bun"
        bun_source = (
            "#!/usr/bin/env python3\n"
            "import os, pathlib, sys\n"
            "pins = __PINS__\n"
            "if sys.argv[1:2] == ['--version']:\n"
            "    print(__BUNPIN__); raise SystemExit\n"
            "if len(sys.argv) > 1 and pathlib.Path(sys.argv[1]).is_file():\n"
            "    os.execv(sys.argv[1], sys.argv[1:])\n"
            "project = pathlib.Path(sys.argv[sys.argv.index('--cwd') + 1])\n"
            "pin = pins[project.name]\n"
            "for command in pin['commands'].split(','):\n"
            "    target = project / 'node_modules/.bin' / command\n"
            "    target.parent.mkdir(parents=True, exist_ok=True)\n"
            "    target.write_text('#!/bin/sh\\necho ' + pin['version'] + '\\n\"__TOOLS__/probe.sh\"\\n')\n"
            "    target.chmod(0o755)\n")
        bun_source = (bun_source.replace("__PINS__", repr(pins))
                                .replace("__BUNPIN__", repr(common_pin("bun")))
                                .replace("__TOOLS__", str(tools)))
        bun.write_text(bun_source, encoding="utf-8")
        bun.chmod(0o755)
        node = tools / "node"
        node.write_text("#!/bin/sh\necho v" + common_pin("nodejs") + "\n", encoding="utf-8")
        node.chmod(0o755)
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("the source application requires chezmoi")
        environment = dict(self.env, DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node),
                           DOTFILES_CHEZMOI_BIN=chezmoi)
        result = self.deploy("--agents-only", "--agents", agents, env=environment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return tools

    def _run_probe(self, command, path="/usr/bin:/bin", extra=None):
        run_env = {"HOME": str(self.home), "PATH": path}
        if extra:
            run_env.update(extra)
        result = subprocess.run([str(self.home / ".local/bin" / command)], cwd=self.home,
                                env=run_env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        fields = {}
        for line in result.stdout.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                fields[key] = value
        return fields

    def test_unix_dsh_tui_launchers_prepend_managed_dsh_bin(self):
        """dsh-tui/dst resolve the managed DSH JS entry, not the shell launcher."""
        tools = self._deploy_probe_launchers("dsh,dsh-tui")
        dsh_bin = self.home / ".bun/managed/dsh/node_modules/.bin"
        for command in ("dsh-tui", "dst"):
            with self.subTest(command=command):
                fields = self._run_probe(command)
                effective = fields["PATH"]
                self.assertTrue(effective.startswith(str(dsh_bin) + os.pathsep), effective)
                self.assertIn(str(tools), effective)  # Node/Bun tools remain resolvable
                self.assertEqual(fields["FIRST_DSH"], str(dsh_bin / "dsh"))

    def test_unix_dsh_tui_launchers_respect_explicit_dsh_bin(self):
        """An explicit DSH_TUI_CLI_DSH_BIN is never rewritten by the launcher."""
        self._deploy_probe_launchers("dsh,dsh-tui")
        explicit = "/opt/dsh/lib/bin.js"
        for command in ("dsh-tui", "dst"):
            with self.subTest(command=command):
                fields = self._run_probe(command, extra={"DSH_TUI_CLI_DSH_BIN": explicit})
                self.assertEqual(fields["DSH_BIN"], explicit)

    def test_unix_dsh_tui_launchers_keep_other_path_discovery_without_dsh(self):
        """With DSH omitted, a device-provided dsh elsewhere on PATH still wins."""
        self._deploy_probe_launchers("dsh-tui")
        device_dir = self.root / "device-bin"
        device_dir.mkdir()
        device_dsh = device_dir / "dsh"
        device_dsh.write_text("#!/bin/sh\necho device-dsh\n", encoding="utf-8")
        device_dsh.chmod(0o755)
        for command in ("dsh-tui", "dst"):
            with self.subTest(command=command):
                fields = self._run_probe(command, path=f"{device_dir}:/usr/bin:/bin")
                self.assertEqual(fields["FIRST_DSH"], str(device_dsh))

    def test_unix_dsh_launcher_does_not_prepend_managed_dsh_bin(self):
        """Only dsh-tui/dst change; the dsh launcher keeps the shared PATH."""
        tools = self._deploy_probe_launchers("dsh,dsh-tui")
        dsh_bin = self.home / ".bun/managed/dsh/node_modules/.bin"
        fields = self._run_probe("dsh")
        effective = fields["PATH"]
        self.assertFalse(effective.startswith(str(dsh_bin) + os.pathsep), effective)
        self.assertTrue(effective.startswith(str(tools) + os.pathsep), effective)

    def test_none_and_named_agents_keep_codegraph_and_reject_unknown_names(self):
        for selector, expected in (("none", []), ("codex,kimi-code,codex", ["kimi", "codex"]),
                                   ("claude-code,pi", ["pi", "claude"]),
                                   ("minimax-code,qoder", ["minimax", "qoder"]),
                                   ("all", ["pi", "opencode", "claude", "codex", "minimax", "dsh", "dsh-tui"])):
            with self.subTest(selector=selector):
                result = self.deploy("--plan", "--agents", selector)
                self.assertEqual(result.returncode, 0, result.stderr)
                plan = json.loads(result.stdout)
                self.assertEqual(plan["agents"], expected)
                self.assertEqual({item["name"] for item in plan["agentPackages"]}, set(expected) | {"codegraph", "fast-anything", "pnpm"})
                self.assertIn("codegraph", plan["tools"])
                self.assertIn("fast-anything", plan["tools"])
                self.assertIn("pnpm", plan["tools"])
                if "qoder" in expected:
                    self.assertIn("qodercli", plan["tools"])
                else:
                    self.assertNotIn("qodercli", plan["tools"])
        for selector in ("unknown", "all,codex", "none,pi", "codex,", ",pi", "pi,,codex", ""):
            with self.subTest(invalid=selector):
                result = self.deploy("--agents", selector)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("agent", result.stderr)
                self.assertFalse(self.home.exists())
        result = self.deploy("--plan", "--agents", "none", env=dict(self.env, DOTFILES_AGENTS="all"))
        self.assertEqual(json.loads(result.stdout)["agents"], [])

    def test_macos_accepts_newer_runtimes_before_the_frozen_install(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi")
        tools = self.root / "tools"
        tools.mkdir()
        bun = tools / "bun"
        bun.write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo 99.0.0; else exit 23; fi\n')
        bun.chmod(0o755)
        node = tools / "node"
        node.write_text('#!/bin/sh\necho v99.0.0\n')
        node.chmod(0o755)
        result = self.deploy("--platform", "macos", "--agents-only", "--agents", "none", env=dict(
            self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node)))
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertIn("step install-agents.codegraph.install failed", result.stderr)

    def test_plugin_settings_are_stable_on_the_first_and_second_deployment(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi")
        tools = self.root / "tools"
        tools.mkdir()
        bun = tools / "bun"
        helper = tools / "bun.py"
        helper.write_text(
            "import json, os, pathlib, sys\n"
            "if len(sys.argv) > 1 and pathlib.Path(sys.argv[1]).is_file():\n"
            "    os.execv(sys.argv[1], sys.argv[1:])\n"
            "if sys.argv[1:2] == ['-e']:\n"
            "    rest = sys.argv[3:]\n"
            "    if len(rest) == 1:\n"
            "        m = json.loads(pathlib.Path(rest[0]).read_text())\n"
            "        b = m.get('bin') or {}\n"
            "        names = [pathlib.Path(b).name] if isinstance(b, str) else list(b)\n"
            "        print(str(m.get('version', '')) + '\\t' + ' '.join(names))\n"
            "    raise SystemExit(0)\n"
            f"pins = {agent_pins()!r}\n"
            "project = pathlib.Path(sys.argv[sys.argv.index('--cwd') + 1])\n"
            "pin = pins[project.name]\n"
            "for command in pin['commands'].split(','):\n"
            "    launcher = project / 'node_modules/.bin' / command\n"
            "    launcher.parent.mkdir(parents=True, exist_ok=True)\n"
            "    launcher.write_text('#!/bin/sh\\necho ' + pin['version'] + '\\n')\n"
            "    launcher.chmod(0o755)\n")
        bun.write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo ' + common_pin("bun") +
                       '; else exec "' + sys.executable + '" "' + str(helper) + '" "$@"; fi\n')
        bun.chmod(0o755)
        node = tools / "node"
        node.write_text('#!/bin/sh\necho v' + common_pin("nodejs") + '\n')
        node.chmod(0o755)
        wt = self.home / ".pixi/bin/wt"
        wt.parent.mkdir(parents=True)
        wt.write_text('#!' + sys.executable + '\n'
                      'import json, os, pathlib\n'
                      'path = pathlib.Path(os.environ["HOME"]) / ".claude/settings.json"\n'
                      'settings = json.loads(path.read_text())\n'
                      'if "worktrunk@worktrunk" not in settings.get("enabledPlugins", {}):\n'
                      '    settings.setdefault("enabledPlugins", {})["worktrunk@worktrunk"] = True\n'
                      '    path.write_text(json.dumps(settings, indent=2) + "\\n")\n')
        wt.chmod(0o755)
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi,
                           DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node))
        settings = self.home / ".claude/settings.json"
        before = None
        for _ in range(2):
            result = self.deploy("--agents-only", "--agents", "claude", env=environment)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(settings.read_text())["enabledPlugins"]["worktrunk@worktrunk"])
            self.assertFalse(json.loads(settings.read_text())["enabledPlugins"]["serena@claude-plugins-official"])
            if before is not None:
                self.assertEqual(settings.read_bytes(), before)
            before = settings.read_bytes()

    def test_required_bun_failure_has_a_package_step_and_preserves_global_registry(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi")
        tools = self.root / "tools"
        tools.mkdir()
        bun = tools / "bun"
        bun.write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo ' + common_pin("bun") + '; else exit 23; fi\n')
        bun.chmod(0o755)
        node = tools / "node"
        node.write_text('#!/bin/sh\necho v' + common_pin("nodejs") + '\n')
        node.chmod(0o755)
        registry = self.home / ".bun/install/global/package.json"
        registry.parent.mkdir(parents=True)
        original = '{"dependencies":{"my-agent":"1.0.0"}}\n'
        registry.write_text(original)
        result = self.deploy("--agents-only", "--agents", "codex", env=dict(self.env,
            DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node)))
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertIn("step install-agents.codex.install failed (exit 23)", result.stderr)
        self.assertNotIn("dotfiles: applied", result.stdout)
        self.assertEqual(registry.read_text(), original)

    def test_deployment_reports_a_leftover_bun_global_copy(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi")
        tools = self.root / "tools"
        tools.mkdir()
        bun = tools / "bun"
        helper = tools / "bun.py"
        helper.write_text(
            "import json, os, pathlib, sys\n"
            "if len(sys.argv) > 1 and pathlib.Path(sys.argv[1]).is_file():\n"
            "    os.execv(sys.argv[1], sys.argv[1:])\n"
            "if sys.argv[1:2] == ['-e']:\n"
            "    rest = sys.argv[3:]\n"
            "    if len(rest) == 1:\n"
            "        m = json.loads(pathlib.Path(rest[0]).read_text())\n"
            "        b = m.get('bin') or {}\n"
            "        names = [pathlib.Path(b).name] if isinstance(b, str) else list(b)\n"
            "        print(str(m.get('version', '')) + '\\t' + ' '.join(names))\n"
            "    raise SystemExit(0)\n"
            f"pins = {agent_pins()!r}\n"
            "project = pathlib.Path(sys.argv[sys.argv.index('--cwd') + 1])\n"
            "pin = pins[project.name]\n"
            "for command in pin['commands'].split(','):\n"
            "    launcher = project / 'node_modules/.bin' / command\n"
            "    launcher.parent.mkdir(parents=True, exist_ok=True)\n"
            "    launcher.write_text('#!/bin/sh\\necho ' + pin['version'] + '\\n')\n"
            "    launcher.chmod(0o755)\n")
        bun.write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo ' + common_pin("bun") +
                       '; else exec "' + sys.executable + '" "' + str(helper) + '" "$@"; fi\n')
        bun.chmod(0o755)
        node = tools / "node"
        # The deployment reads a package version and its bins with Node.
        node.write_text('#!/bin/sh\nif [ "$1" = "-e" ]; then exec "' + sys.executable +
                        '" -c \'import json,sys; m=json.load(open(sys.argv[1])); b=m.get("bin") or {}; '
                        'names=[b] if isinstance(b,str) else list(b); '
                        'print(str(m.get("version",""))+chr(9)+" ".join(names))\' "$3"; fi\n'
                        'echo v' + common_pin("nodejs") + '\n')
        node.chmod(0o755)
        leftover = self.home / ".bun/install/global/node_modules/@earendil-works/pi-coding-agent/package.json"
        leftover.parent.mkdir(parents=True)
        leftover.write_text(json.dumps({"name": "@earendil-works/pi-coding-agent", "version": "9.9.9",
                                        "bin": {"pi": "dist/bundle/cli.js", "pi-extra": "dist/extra.js"}}))
        result = self.deploy("--agents-only", "--agents", "pi", env=dict(
            self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_BUN_BIN=str(bun), DOTFILES_NODE_BIN=str(node)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("@earendil-works/pi-coding-agent@9.9.9 is also installed in the Bun global registry",
                      result.stdout)
        self.assertIn("the managed launcher owns pi", result.stdout)
        self.assertIn("the global copy also provides pi-extra, which no managed launcher owns",
                      result.stdout)
        self.assertIn("bun remove -g @earendil-works/pi-coding-agent", result.stdout)
        # The device-owned package stays; the deployment only reports it.
        self.assertTrue(leftover.is_file())

    def test_selected_opencode_accepts_rendered_config_with_managed_updates(self):
        opencode = os.environ.get("DOTFILES_TEST_OPENCODE")
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI")
        if not opencode or not chezmoi:
            self.skipTest("requires the actual pinned OpenCode and chezmoi binaries")
        result = self.deploy("--apply-only", env=dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi))
        self.assertEqual(result.returncode, 0, result.stderr)
        diagnostic_env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                          "XDG_CONFIG_HOME": str(self.home / ".config"),
                          "XDG_DATA_HOME": str(self.home / ".local/share"),
                          "XDG_STATE_HOME": str(self.home / ".local/state"),
                          "XDG_CACHE_HOME": str(self.home / ".cache")}
        # 2.2.0 starts the managed service for `debug config`; standalone keeps
        # the diagnostic off a host service that may already hold the port.
        diagnostic = subprocess.run([opencode, "debug", "config", "--standalone"], cwd=self.home,
                                    env=diagnostic_env, capture_output=True, text=True, timeout=60)
        self.assertEqual(diagnostic.returncode, 0, diagnostic.stdout + diagnostic.stderr)
        sources = json.loads(diagnostic.stdout)
        configs = [item["info"] for item in sources if item["type"] == "document"]
        self.assertTrue(any(config.get("update") == "disable" for config in configs), diagnostic.stdout)
        self.assertFalse(any("headroom" in config.get("providers", {}) or "headroom" in config.get("mcp", {}).get("servers", {}) for config in configs),
                         "Headroom is removed; neither its provider nor its MCP server may render")
        self.assertTrue(any(config.get("skills") == [str(self.home / ".agents/skills")] for config in configs),
                        "OpenCode config does not register the target home skill library")
        self.assertTrue(any(config.get("providers", {}).get("opencode-go", {}).get("models", {}).get("qwen4-max", {}).get("disabled") is True
                            for config in configs),
                        "OpenCode config does not disable the native opencode-go/qwen4-max model")

    def test_selected_kimi_validates_configs_and_leaves_upgrades_to_repo(self):
        kimi = os.environ.get("DOTFILES_TEST_KIMI")
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI")
        if not kimi or not chezmoi:
            self.skipTest("requires the actual pinned Kimi and chezmoi binaries")
        result = self.deploy("--apply-only", env=dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi))
        self.assertEqual(result.returncode, 0, result.stderr)
        node = os.environ.get("DOTFILES_TEST_NODE")
        path = "/usr/bin:/bin" + (os.pathsep + os.path.dirname(node) if node else "")
        env = {"HOME": str(self.home), "PATH": path, "KIMI_CODE_HOME": str(self.home / ".kimi-code")}
        for subcommand, path in (("config", ".kimi-code/config.toml"), ("tui", ".kimi-code/tui.toml")):
            diagnostic = subprocess.run([kimi, "doctor", subcommand, str(self.home / path)],
                                        cwd=self.home, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(diagnostic.returncode, 0, diagnostic.stdout + diagnostic.stderr)
        self.assertIn("auto_install = false", (self.home / ".kimi-code/tui.toml").read_text())


@unittest.skipUnless(os.environ.get("DOTFILES_TEST_AGENT_INSTALL") == "1",
                     "requires explicit isolated network agent installation")
class AgentInstallTests(unittest.TestCase):
    def test_linux_default_suite_runs_and_opt_out_preserves_existing_installations(self):
        target = os.environ.get("DOTFILES_TEST_AGENT_HOME")
        if target:
            home = Path(target).resolve()
            self.assertTrue(str(home).startswith("/tmp/"))
        else:
            temporary = tempfile.TemporaryDirectory(prefix="dotfiles-agent-install-")
            self.addCleanup(temporary.cleanup)
            home = Path(temporary.name) / "home"
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("DOTFILES_", "XDG_", "BUN_", "PIXI_", "UV_", "NPM_", "ATUIN_", "CARGO_", "RUSTUP_", "KIMI_", "PI_", "OPENCODE_", "CODEX_", "CLAUDE_"))
               and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL", "NODE_OPTIONS", "ENV", "BASH_ENV", "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN")}
        env.update(HOME=str(home), PATH="/usr/bin:/bin",
                   DOTFILES_CHEZMOI_BIN=os.environ["DOTFILES_TEST_CHEZMOI"],
                   DOTFILES_BUN_BIN=os.environ["DOTFILES_TEST_BUN"],
                   DOTFILES_NODE_BIN=os.environ["DOTFILES_TEST_NODE"])
        registry = home / ".bun/install/global/package.json"
        registry.parent.mkdir(parents=True, exist_ok=True)
        original_registry = '{"dependencies":{"device-extra":"1.0.0"},"trustedDependencies":[]}\n'
        registry.write_text(original_registry)
        extra = home / ".bun/bin/device-extra"
        extra.parent.mkdir(parents=True, exist_ok=True)
        extra.write_text('#!/bin/sh\necho device-extra-1\n')
        extra.chmod(0o755)
        command = ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(home),
                   "--platform", "linux", "--agents-only"]
        diagnostics = dict(env, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                           XDG_DATA_HOME=str(home / ".local/share"), XDG_STATE_HOME=str(home / ".local/state"),
                           XDG_CACHE_HOME=str(home / ".cache"), BUN_INSTALL=str(home / ".bun"),
                           CODEX_HOME=str(home / ".codex"), CLAUDE_CONFIG_DIR=str(home / ".claude"))
        expected = {name: (item["version"], item["commands"].split(",")[0])
                    for name, item in agent_pins().items()
                    if name not in ("kimi", "commandcode")}
        previous = None
        for attempt, selector in enumerate((None, "none", "codex", "all"), 1):
            selected_command = command if selector is None else [*command, "--agents", selector]
            result = subprocess.run(selected_command, cwd=SOURCE, env=env,
                                    capture_output=True, text=True, timeout=1200)
            (home / f"agents-{attempt}.log").write_text(result.stdout + result.stderr)
            self.assertEqual(result.returncode, 0, result.stderr[-7000:])
            self.assertIn("applied agent files and selected packages", result.stdout)
            for tool, (version, command_name) in expected.items():
                with self.subTest(attempt=attempt, command=command_name):
                    launcher = home / f".bun/bin/{command_name}"
                    self.assertTrue(launcher.is_file())
                    self.assertFalse(launcher.is_symlink())
                    self.assertEqual((home / f".local/bin/{command_name}").read_bytes(), launcher.read_bytes())
                    diagnostic = subprocess.run([str(launcher), "--version"], cwd=home,
                                                env=diagnostics, capture_output=True, text=True, timeout=60)
                    self.assertEqual(diagnostic.returncode, 0, diagnostic.stderr)
                    self.assertIn(version, diagnostic.stdout + diagnostic.stderr)
            # qoder, kimi, and commandcode are switched off in the catalog,
            # so the default all selection never installs them.
            self.assertFalse((home / ".local/bin/qodercli").exists())
            self.assertFalse((home / ".bun/bin/kimi").exists())
            self.assertFalse((home / ".bun/bin/commandcode").exists())
            self.assertEqual(registry.read_text(), original_registry)
            self.assertEqual(subprocess.check_output([str(extra)], env=diagnostics, text=True).strip(), "device-extra-1")
            current = {tool: (home / f".bun/bin/{command_name}").read_bytes()
                       for tool, (_, command_name) in expected.items()}
            if previous:
                self.assertEqual(current, previous)
            previous = current
            self.assertFalse((SOURCE / ".codegraph").exists())
            self.assertFalse((home / ".codegraph").exists())
            self.assertFalse((home / ".codex/auth.json").exists())


if __name__ == "__main__":
    unittest.main()
