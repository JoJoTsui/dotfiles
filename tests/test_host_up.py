"""Checks for the host bring-up command with stub daemons; no host changes."""
import os
import json
import shutil
import sys
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
SCRIPT = SOURCE / "dot_local/bin/executable_dotfiles-host-up"


class HostUpTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-host-up-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bin = self.root / "bin"
        self.home = self.root / "home"
        self.live = self.root / "live"
        self.repo = self.root / "repo"
        for directory in (self.bin, self.home, self.live, self.repo):
            directory.mkdir()
        self.magpie_engine = self.repo / "deployment/magpie.sh"
        self.magpie_engine.parent.mkdir()
        self.magpie_engine.write_text(
            "magpie_apply() { :; }\nmagpie_status() { :; }\n",
            encoding="utf-8",
        )
        payload = self.repo / "deployment/payload.sh"
        payload.write_text("payload_safe_destination() { :; }\n", encoding="utf-8")
        client_settings = self.repo / "deployment/client-settings.sh"
        client_settings.write_text(
            "client_settings_magpie_pending() { return 1; }\n"
            "deploy_client_settings() { :; }\n",
            encoding="utf-8",
        )
        (self.repo / "deployment/nu-completions.json").write_text("{}\n", encoding="utf-8")
        shell_config = self.live / ".config/nushell"
        shell_config.mkdir(parents=True)
        (shell_config / "config.nu").write_text("", encoding="utf-8")
        (shell_config / "env.nu").write_text("", encoding="utf-8")
        shell_loader = self.live / ".local/share/nushell/vendor/autoload/nu-scripts.nu"
        shell_loader.parent.mkdir(parents=True)
        shell_loader.write_text("# Managed pinned Nu completions\n", encoding="utf-8")
        config = self.home / ".config/herdr/config.toml"
        config.parent.mkdir(parents=True)
        config.write_text("[session]\nresume_agents_on_restore = true\n")
        self.write_stub("curl", """#!/bin/sh
for argument in "$@"; do
    case "$argument" in
        *9090*) echo 200; exit 0 ;;
    esac
done
echo 000
""")
        self.write_stub("with-proxy", "#!/bin/sh\nexec \"$@\"\n")
        for name in ("codex", "link-home", "mihomo", "chezmoi", "shell-prepare", "nu"):
            self.write_stub(name, "#!/bin/sh\nexit 0\n")
        self.herdr_state = self.root / "herdr-running"
        self.herdr_state.touch()
        self.herdr_log = self.root / "herdr.log"
        self.write_stub("herdr", """#!/bin/sh
printf '%s\\n' "$*" >> "$HERDR_LOG"
if [ "$1 $2" = "api snapshot" ]; then
    [ -f "$HERDR_STATE" ] && exit 0
    exit 1
fi
if [ "$1" = server ]; then
    touch "$HERDR_STATE"
    exit 0
fi
exit 0
""")
        self.write_stub("health", """#!/bin/sh
printf 'health %s\\n' "$*" >> "$HERDR_LOG"
exit ${HEALTH_EXIT:-0}
""")

    def write_stub(self, name, text):
        path = self.bin / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def environment(self):
        return {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "DOTFILES_SOURCE": str(self.repo),
            "DOTFILES_LIVE_ROOT": str(self.live),
            "DOTFILES_WITH_PROXY": str(self.bin / "with-proxy"),
            "DOTFILES_CODEX_BIN": str(self.bin / "codex"),
            "DOTFILES_HERDR_BIN": str(self.bin / "herdr"),
            "DOTFILES_CURL": str(self.bin / "curl"),
            "DOTFILES_AGENT_HEALTH": str(self.bin / "health"),
            "DOTFILES_LINK_HOME": str(self.bin / "link-home"),
            "DOTFILES_MAGPIE_ENGINE": str(self.magpie_engine),
            "DOTFILES_SHELL_PREPARE": str(self.bin / "shell-prepare"),
            "DOTFILES_NU_BIN": str(self.bin / "nu"),
            "DOTFILES_CHEZMOI_BIN": str(self.bin / "chezmoi"),
            "DOTFILES_MIHOMO_SUPERVISOR": str(self.bin / "mihomo"),
            "HERDR_STATE": str(self.herdr_state),
            "HERDR_LOG": str(self.herdr_log),
        }

    def run_host_up(self, *arguments, env=None):
        environment = self.environment()
        environment.update(env or {})
        return subprocess.run(
            ["/bin/bash", str(SCRIPT), *arguments],
            env=environment,
            cwd=SOURCE,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_status_is_read_only_and_healthy_with_stubs(self):
        result = self.run_host_up("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok   links", result.stdout)
        self.assertIn("ok   mihomo", result.stdout)
        self.assertIn("host stack ready", result.stdout)

    def test_up_with_already_running_daemons_is_idempotent(self):
        result = self.run_host_up("up")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("host stack ready", result.stdout)
        self.assertFalse((self.home / ".caveman/run").exists())

    def test_repeat_preparation_reuses_verified_steps_and_repairs_only_drift(self):
        events = self.root / "changes"
        adapter = self.repo / "deployment/legacy/agent-integrations.sh"
        adapter.parent.mkdir()
        adapter.write_text(f'''#!/bin/sh
case "$1" in
    --check) test -f "{self.root}/integrations" ;;
    --apply) echo integrations >> "{events}"; touch "{self.root}/integrations" ;;
    *) exit 2 ;;
esac
''')
        self.magpie_engine.write_text(f'''magpie_status() {{ test "$1" = --check-proxy && test -f "{self.root}/gateway"; }}
magpie_apply() {{
    echo magpie >> "{events}"
    touch "{self.root}/gateway"
}}
''')
        autoload = self.live / ".local/share/nushell/vendor/autoload"
        catalog = self.repo / "deployment/nu-completions.json"
        shutil.copy2(SOURCE / "deployment/nu-completions.json", catalog)
        module = self.repo / "dot_local/lib/dotfiles/completions.py"
        module.parent.mkdir(parents=True)
        shutil.copy2(SOURCE / "dot_local/lib/dotfiles/completions.py", module)
        pixi = self.live / ".pixi/bin"
        pixi.mkdir(parents=True)
        (pixi / "python").symlink_to(sys.executable)
        config = self.live / ".config/dotfiles"
        config.mkdir()
        for name in ("pixi-global.toml", "pixi-bundles.toml"):
            (config / name).write_text("version = 1\n")
        self.write_stub("shell-prepare", f'''#!/bin/sh
echo shell >> "{events}"
for name in starship pixi-completions fzf wt; do
    echo "# $name" > "{autoload}/$name.nu" || exit 1
done
''')

        def prepare():
            result = self.run_host_up("up")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            changes = events.read_text().splitlines()
            events.write_text("")
            return changes

        self.assertEqual(prepare(), ["shell", "integrations", "magpie"])
        self.assertEqual(prepare(), [])
        (self.root / "gateway").unlink()
        self.assertEqual(prepare(), ["magpie"])
        (autoload / "wt.nu").write_text("# stale\n")
        self.assertEqual(prepare(), ["shell"])
        catalog.write_text(catalog.read_text() + "\n")
        self.assertEqual(prepare(), ["shell"])
        (pixi / "fzf").touch(mode=0o755)
        self.assertEqual(prepare(), ["shell"])
        (self.root / "integrations").unlink()
        self.assertEqual(prepare(), ["integrations"])
        self.assertEqual(prepare(), [])

    def test_up_prepares_shell_resources_in_live_home_before_agents(self):
        events = self.root / "shell-order"
        self.write_stub("shell-prepare", f'''#!/bin/sh
[ "$HOME" = "{self.live}" ] || exit 71
[ "$XDG_CONFIG_HOME" = "{self.live}/.config" ] || exit 72
[ "$XDG_DATA_HOME" = "{self.live}/.local/share" ] || exit 73
[ "$DOTFILES_COMPLETIONS_MODULE" = "{self.repo}/dot_local/lib/dotfiles/completions.py" ] || exit 74
case "$DOTFILES_NU_COMPLETIONS_CONFIG" in
    "{self.live}/.cache/dotfiles/nu-completions."*) ;;
    *) exit 75 ;;
esac
cmp -s "$DOTFILES_NU_COMPLETIONS_CONFIG" "{self.repo}/deployment/nu-completions.json" || exit 76
printf 'shell\\n' >> "{events}"
''')
        self.magpie_engine.write_text(f'''magpie_apply() {{
    grep -q '^shell$' "{events}" || exit 76
    printf 'magpie\\n' >> "{events}"
}}
''', encoding="utf-8")
        self.write_stub("codex", f'''#!/bin/sh
case "$*" in
    "app-server daemon version") [ -f "{self.root}/codex-ready" ] ;;
    "app-server daemon start")
        grep -q '^magpie$' "{events}" || exit 77
        printf 'codex\\n' >> "{events}"
        touch "{self.root}/codex-ready" ;;
    *) exit 1 ;;
esac
''')
        self.write_stub("health", f'''#!/bin/sh
printf 'health %s\\n' "$*" >> "{events}"
''')

        result = self.run_host_up("up")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok   shell resources", result.stdout)
        self.assertEqual(events.read_text().splitlines(),
                         ["shell", "magpie", "codex", "health --before-restore"])

    def test_failed_shell_preparation_stops_before_agents(self):
        self.write_stub("shell-prepare", "#!/bin/sh\nexit 1\n")
        self.magpie_engine.write_text("magpie_apply() { echo unexpected >&2; }\n", encoding="utf-8")
        self.write_stub("codex", "#!/bin/sh\necho unexpected >&2\nexit 0\n")

        result = self.run_host_up("up")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stopped at ensure_shell", result.stderr)
        self.assertNotIn("unexpected", result.stderr)

    def test_status_validates_shell_without_preparing_it(self):
        marker = self.root / "shell-prepared"
        self.write_stub("shell-prepare", f"#!/bin/sh\ntouch '{marker}'\n")
        self.write_stub("nu", f'''#!/bin/sh
[ "$1" = --config ] || exit 78
[ "$2" = "{self.live}/.config/nushell/config.nu" ] || exit 79
[ "$3" = --env-config ] || exit 80
[ "$4" = "{self.live}/.config/nushell/env.nu" ] || exit 81
exit 0
''')
        (self.live / ".config/nushell").mkdir(parents=True, exist_ok=True)
        (self.live / ".config/nushell/config.nu").write_text("", encoding="utf-8")
        (self.live / ".config/nushell/env.nu").write_text("", encoding="utf-8")
        loader = self.live / ".local/share/nushell/vendor/autoload/nu-scripts.nu"
        loader.parent.mkdir(parents=True, exist_ok=True)
        loader.write_text("# Managed pinned Nu completions\n", encoding="utf-8")

        result = self.run_host_up("status")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok   shell resources", result.stdout)
        self.assertFalse(marker.exists())

    def test_up_sources_magpie_engine_in_live_home_before_codex(self):
        events = self.root / "magpie-order"
        proxy_log = self.root / "magpie-proxy"
        self.write_stub("with-proxy", f'''#!/bin/sh
printf '%s\\n' "$*" >> "{proxy_log}"
exec "$@"
''')
        self.magpie_engine.write_text(f'''magpie_apply() {{
    [ "$HOME" = "{self.live}" ] || exit 91
    [ "$MAGPIE_CATALOG_DIR" = "{self.repo}/deployment/magpie" ] || exit 92
    printf 'magpie apply\\n' >> "{events}"
}}
''', encoding="utf-8")
        self.magpie_engine.chmod(0o644)
        self.write_stub("codex", f'''#!/bin/sh
case "$*" in
    "app-server daemon version") [ -f "{self.root}/codex-ready" ] ;;
    "app-server daemon start")
        grep -q '^magpie apply$' "{events}" || exit 93
        printf 'codex\\n' >> "{events}"
        touch "{self.root}/codex-ready" ;;
    *) exit 1 ;;
esac
''')
        self.write_stub("health", f'''#!/bin/sh
printf 'health %s\\n' "$*" >> "{events}"
''')

        result = self.run_host_up("up")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok   magpie gateway and agent wiring", result.stdout)
        proxy_command = next(line for line in proxy_log.read_text().splitlines()
                             if "MAGPIE_CATALOG_DIR=" in line)
        self.assertIn(f"HOME={self.live}", proxy_command)
        self.assertIn(f"MAGPIE_CATALOG_DIR={self.repo}/deployment/magpie", proxy_command)
        self.assertEqual(events.read_text().splitlines(),
                         ["magpie apply", "codex", "health --before-restore"])

    def test_up_loads_the_client_settings_merger_for_magpie(self):
        log = self.root / "magpie-client-settings"
        self.magpie_engine.write_text(f'''magpie_apply() {{
    [ "$DEPLOY_SOURCE" = "{self.repo}" ] || exit 81
    [ "$DEPLOY_HOME" = "{self.live}" ] || exit 82
    [ "$DEPLOY_CHEZMOI" = "{self.bin}/chezmoi" ] || exit 83
    [ "$XDG_CONFIG_HOME" = "{self.live}/.config" ] || exit 84
    [ "$XDG_STATE_HOME" = "{self.live}/.local/state" ] || exit 85
    command -v payload_safe_destination >/dev/null || exit 86
    command -v client_settings_magpie_pending >/dev/null || exit 87
    command -v deploy_client_settings >/dev/null || exit 88
    printf 'client settings merger loaded\\n' > "{log}"
}}
''', encoding="utf-8")

        result = self.run_host_up("up")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(log.read_text().strip(), "client settings merger loaded")

    def test_magpie_client_wiring_requires_chezmoi_before_codex(self):
        self.magpie_engine.write_text("magpie_status() { return 1; }\n")
        self.write_stub("codex", "#!/bin/sh\necho unexpected >&2\nexit 0\n")

        result = self.run_host_up("up", env={"DOTFILES_CHEZMOI_BIN": str(self.root / "missing-chezmoi")})

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("chezmoi is required for Magpie client wiring", result.stderr)
        self.assertIn("stopped at ensure_magpie", result.stderr)
        self.assertNotIn("unexpected", result.stderr)

    def test_failed_magpie_stops_before_codex(self):
        self.magpie_engine.write_text("magpie_apply() { exit 1; }\n", encoding="utf-8")
        self.write_stub("codex", "#!/bin/sh\necho unexpected >&2\nexit 0\n")

        result = self.run_host_up("up")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stopped at ensure_magpie", result.stderr)
        self.assertNotIn("unexpected", result.stderr)

    def test_status_checks_magpie_without_applying(self):
        log = self.root / "magpie-status"
        self.magpie_engine.write_text(f'''magpie_apply() {{ exit 95; }}
magpie_status() {{
    printf 'status\\n' > "{log}"
}}
''', encoding="utf-8")

        result = self.run_host_up("status")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok   magpie", result.stdout)
        self.assertEqual(log.read_text().strip(), "status")

    def test_restore_does_not_restart_a_running_herdr(self):
        result = self.run_host_up("up", "--restore")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restore happens on the next server start", result.stderr)
        self.assertNotIn("server", self.herdr_log.read_text().splitlines())

    def test_link_home_retries_a_failed_service_then_repairs_only_a_cold_one(self):
        # The live root differs from the checkout parent. Host-up's own
        # link check must keep using the root chosen by the relinker.
        legacy = self.repo / "deployment/legacy"
        legacy.mkdir()
        for name in ("link-home.sh", "home-links.tsv"):
            shutil.copy2(SOURCE / "deployment/legacy" / name, legacy / name)
        helper = self.repo / "dot_local/bin/executable_dotfiles-host-up"
        helper.parent.mkdir(parents=True)
        shutil.copy2(SCRIPT, helper)
        (self.live / ".env_core").write_text("export PREPARED=1\n")
        shutil.copytree(self.home / ".config/herdr", self.live / ".config/herdr")
        environment = self.environment()
        del environment["DOTFILES_LINK_HOME"]
        starts = self.root / "starts"
        self.write_stub("codex", f'''#!/bin/sh
[ "$PREPARED" = 1 ] || exit 9
case "$*" in
    "app-server daemon version") test -f "{self.root}/codex-ready" ;;
    "app-server daemon start") echo codex >> "{starts}"; touch "{self.root}/codex-ready" ;;
    *) exit 1 ;;
esac
''')
        self.write_stub("opencode", f'''#!/bin/sh
case "$*" in
    "service status")
        if [ -f "{self.root}/opencode-ready" ]; then echo http://127.0.0.1:10000; else echo stopped; fi ;;
    "service start")
        echo opencode >> "{starts}"
        [ -f "{self.root}/allow-opencode" ] || exit 9
        touch "{self.root}/opencode-ready" ;;
    "api get /api/info") test -f "{self.root}/opencode-ready" ;;
    *) exit 1 ;;
esac
''')
        self.herdr_state.unlink()

        def relink(*options):
            return subprocess.run(["/bin/bash", str(legacy / "link-home.sh"), "--source", str(self.live), *options],
                                  env=environment, capture_output=True, text=True, timeout=60)

        failed = relink("--restore")
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("ensure_opencode", failed.stderr)
        self.assertFalse(self.herdr_state.exists())
        (self.root / "allow-opencode").touch()
        remote = relink()
        self.assertEqual(remote.returncode, 0, remote.stdout + remote.stderr)
        self.assertFalse(self.herdr_state.exists())
        (self.root / "codex-ready").unlink()
        for _ in range(2):
            result = relink("--restore")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(starts.read_text().splitlines(), ["codex", "opencode", "opencode", "codex"])
        self.assertEqual((self.home / ".local").resolve(), self.live / ".local")
        self.assertEqual(self.herdr_log.read_text().splitlines().count("server"), 1)

    def test_restore_starts_herdr_when_absent_and_up_does_not(self):
        plain = self.run_host_up("up")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("server", self.herdr_log.read_text().splitlines())
        self.herdr_state.unlink()
        restored = self.run_host_up("up", "--restore")
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertIn("server", self.herdr_log.read_text().splitlines())
        events = self.herdr_log.read_text().splitlines()
        self.assertLess(events.index("health --before-restore"), events.index("server"))
        self.assertEqual(events[-1], "health ")

    def test_failed_preflight_never_starts_herdr(self):
        self.herdr_state.unlink()
        self.write_stub("health", "#!/bin/sh\nexit 1\n")
        result = self.run_host_up("up", "--restore")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("restore withheld", result.stderr)
        self.assertFalse(self.herdr_state.exists())
        self.assertFalse(self.herdr_log.exists())

    def test_missing_health_never_starts_herdr(self):
        self.herdr_state.unlink()
        (self.bin / "health").unlink()
        result = self.run_host_up("up", "--restore")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("health preflight is missing", result.stderr)
        self.assertFalse(self.herdr_state.exists())

    def test_failed_links_stop_before_other_dependencies(self):
        self.herdr_state.unlink()
        self.write_stub("link-home", "#!/bin/sh\nexit 1\n")
        self.write_stub("curl", "#!/bin/sh\necho unexpected >&2\nexit 1\n")
        result = self.run_host_up("up", "--restore")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stopped at ensure_links", result.stderr)
        self.assertNotIn("unexpected", result.stderr)
        self.assertFalse(self.herdr_state.exists())

    def test_restore_requires_enabled_config_before_starting_herdr(self):
        self.herdr_state.unlink()
        config = self.home / ".config/herdr/config.toml"
        config.unlink()
        for content in (None, "[other]\nresume_agents_on_restore = true\n",
                        "[session]\nresume_agents_on_restore = false\n"):
            with self.subTest(content=content):
                if content:
                    config.write_text(content)
                result = self.run_host_up("up", "--restore")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("restore is not enabled", result.stderr)
                self.assertFalse(self.herdr_state.exists())

    def test_real_health_allows_cold_restore_but_keeps_dependency_checks(self):
        self.herdr_state.unlink()
        self.write_stub("health", f'#!/bin/sh\nexec /bin/bash "{SOURCE}/dot_local/bin/executable_dotfiles-agent-health" "$@"\n')
        self.write_stub("codegraph", "#!/bin/sh\necho codegraph-test\n")
        self.write_stub("graphify", "#!/bin/sh\nexit 0\n")
        self.write_stub("curl", """#!/bin/sh
for argument in "$@"; do
    case "$argument" in
        *9090*) echo 200; exit 0 ;;
        *cloudflare*) echo "loc=${TEST_EGRESS_COUNTRY:-US}"; exit 0 ;;
    esac
done
exit 1
""")
        result = self.run_host_up("up", "--restore")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Herdr check deferred", result.stdout)
        self.assertTrue(self.herdr_state.exists())

        self.herdr_state.unlink()
        self.herdr_log.unlink()
        environment = self.environment()
        environment["TEST_EGRESS_COUNTRY"] = "CN"
        failed = subprocess.run(["/bin/bash", str(SCRIPT), "up", "--restore"],
                                env=environment, cwd=SOURCE, capture_output=True,
                                text=True, timeout=60)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("proxy egress", failed.stderr)
        self.assertFalse(self.herdr_state.exists())
        self.assertFalse(self.herdr_log.exists())

    def test_cold_restore_removes_duplicate_session_but_keeps_explicit_resume(self):
        self.herdr_state.unlink()
        session = {"source": "herdr:codex", "agent": "codex", "kind": "id", "value": "conversation"}
        panes = {"1": {"cwd": "/shell", "agent_session": session},
                 "2": {"cwd": "/project", "agent_session": session,
                       "agent_resume": {"argv": ["codex-herdr", "resume", "conversation"]}}}
        path = self.home / ".config/herdr/session.json"
        original = json.dumps({"workspaces": [{"tabs": [{"panes": panes}]}]})
        path.write_text(original)
        result = self.run_host_up("up", "--restore")
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = json.loads(path.read_text())["workspaces"][0]["tabs"][0]["panes"]
        self.assertEqual(saved["1"], {"cwd": "/shell"})
        self.assertEqual(saved["2"], panes["2"])
        self.assertEqual(next(path.parent.glob("session.json.pre-restore.*.bak")).read_text(), original)

    def test_remote_preparation_normalizes_snapshot_without_starting_herdr(self):
        self.herdr_state.unlink()
        session = {"source": "herdr:codex", "agent": "codex", "kind": "id", "value": "conversation"}
        path = self.home / ".config/herdr/session.json"
        path.write_text(json.dumps({"workspaces": [{"tabs": [{"panes": {
            "1": {"agent_session": session}, "2": {"agent_session": session}}}]}]}))
        result = self.run_host_up("up")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.herdr_state.exists())
        self.assertNotIn("server", self.herdr_log.read_text().splitlines())
        self.assertIn("remote client", result.stdout)
        panes = json.loads(path.read_text())["workspaces"][0]["tabs"][0]["panes"]
        self.assertNotIn("agent_session", panes["2"])

    def test_cold_remote_preparation_starts_dependencies_in_order_and_leaves_herdr_down(self):
        self.herdr_state.unlink()
        events = self.root / "startup-order"
        self.write_stub("with-proxy", "#!/bin/sh\nexport TEST_PROXY=1\nexec \"$@\"\n")
        self.write_stub("curl", f'''#!/bin/sh
for argument in "$@"; do
    case "$argument" in
        *9090*) [ -f "{self.root}/mihomo-ready" ] && echo 200 || echo 000; exit 0 ;;
    esac
done
''')
        self.write_stub("mihomo", f'''#!/bin/sh
echo mihomo >> "{events}"
touch "{self.root}/mihomo-ready"
''')
        self.write_stub("codex", f'''#!/bin/sh
case "$*" in
    "app-server daemon version") [ -f "{self.root}/codex-ready" ] ;;
    "app-server daemon start")
        [ "$TEST_PROXY" = 1 ] || exit 1
        [ -f "{self.root}/mihomo-ready" ] || exit 1
        echo codex >> "{events}"
        touch "{self.root}/codex-ready" ;;
    *) exit 1 ;;
esac
''')
        self.write_stub("opencode", f'''#!/bin/sh
case "$*" in
    "service status")
        if [ -f "{self.root}/opencode-ready" ]; then
            echo http://127.0.0.1:10000
        else
            echo stopped
        fi ;;
    "service start")
        [ "$TEST_PROXY" = 1 ] || exit 1
        [ -f "{self.root}/codex-ready" ] || exit 1
        echo opencode >> "{events}"
        touch "{self.root}/opencode-ready" ;;
    "api get /api/info")
        [ "$TEST_PROXY" = 1 ] || exit 1
        [ -f "{self.root}/opencode-ready" ] || exit 1
        echo opencode-api >> "{events}" ;;
    *) exit 1 ;;
esac
''')
        self.write_stub("health", f'''#!/bin/sh
[ -f "{self.root}/opencode-ready" ] || exit 1
echo health >> "{events}"
''')
        result = self.run_host_up("up", "--agent-services")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events.read_text().splitlines(),
                         ["mihomo", "codex", "opencode", "opencode-api", "health"])
        self.assertFalse(self.herdr_state.exists())
        self.assertNotIn("server", self.herdr_log.read_text().splitlines())

    def test_up_without_shared_services_still_prepares_for_restore(self):
        starts = self.root / "service-starts"
        for name in ("codex", "opencode"):
            self.write_stub(name, f'''#!/bin/sh
case "$*" in
    *start*) echo {name} >> "{starts}" ;;
esac
exit 1
''')
        result = self.run_host_up("up", "--no-agent-services")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(starts.exists())
        self.assertIn("health --before-restore", self.herdr_log.read_text().splitlines())

    def test_requested_opencode_must_be_ready_before_herdr_restore(self):
        self.herdr_state.unlink()
        self.write_stub("opencode", f'''#!/bin/sh
case "$*" in
    "service start") exit 0 ;;
    "service status") echo "$TEST_SERVICE_STATUS" ;;
    "api get /api/info") touch "{self.root}/api-attempted"; exit 1 ;;
    *) exit 1 ;;
esac
''')
        for service_status in ("stopped", "http://127.0.0.1:10000"):
            with self.subTest(service_status=service_status):
                result = self.run_host_up("up", "--agent-services", "--restore",
                                          env={"TEST_SERVICE_STATUS": service_status})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("opencode shared service", result.stderr)
                self.assertIn("Herdr restore withheld", result.stderr)
                self.assertFalse(self.herdr_state.exists())
                self.assertEqual((self.root / "api-attempted").exists(), service_status != "stopped")

    def test_status_of_selected_opencode_service_does_not_start_it(self):
        starts = self.root / "opencode-starts"
        self.write_stub("opencode", f'''#!/bin/sh
case "$*" in
    "service status") echo stopped ;;
    *) echo "$*" >> "{starts}" ;;
esac
''')
        result = self.run_host_up("status", "--agent-services")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("opencode shared service", result.stderr)
        self.assertFalse(starts.exists())

    def test_link_repair_does_not_recurse_into_service_preparation(self):
        marker = self.root / "linked"
        self.write_stub("link-home", f'''#!/bin/sh
[ "$2 $3" = "--source {self.live}" ] && [ "$4 $5" = "--home {self.home}" ] || exit 3
if [ "$1" = --check ]; then [ -f "{marker}" ]; exit $?; fi
[ "$1" = --links-only ] || exit 9
touch "{marker}"
''')
        result = self.run_host_up("up")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(marker.exists())

    def test_failed_integration_policy_stops_before_agent_startup(self):
        self.herdr_state.unlink()
        adapter = self.repo / "deployment/legacy/agent-integrations.sh"
        adapter.parent.mkdir(parents=True)
        adapter.write_text("#!/bin/sh\nexit 1\n")
        result = self.run_host_up("up")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stopped at ensure_agent_integrations", result.stderr)
        self.assertFalse(self.herdr_state.exists())
        self.assertFalse(self.herdr_log.exists())

    def test_failed_history_recovery_stops_before_agent_startup(self):
        self.herdr_state.unlink()
        adapter = self.repo / "deployment/legacy/recover-history.py"
        adapter.parent.mkdir(parents=True)
        adapter.write_text("raise SystemExit(1)\n")
        result = self.run_host_up("up")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stopped at ensure_history", result.stderr)
        self.assertFalse(self.herdr_state.exists())
        self.assertFalse(self.herdr_log.exists())

    def test_local_history_restores_before_agents_and_checks_without_restore(self):
        marker = self.home / '.local/state/dotfiles/history-local/enabled.json'
        marker.parent.mkdir(parents=True)
        marker.write_text('{}')
        adapter = self.repo / 'deployment/legacy/local-history.py'
        adapter.parent.mkdir(parents=True)
        log = self.root / 'history-actions'
        adapter.write_text('import sys\nfrom pathlib import Path\n'
                           f'with Path({str(log)!r}).open("a") as stream: stream.write(sys.argv[-1] + "\\n")\n')
        result = self.run_host_up('up')
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_host_up('status')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_text().splitlines(), ['prepare', 'check'])

    def test_failed_local_history_restore_withholds_agents(self):
        marker = self.home / '.local/state/dotfiles/history-local/enabled.json'
        marker.parent.mkdir(parents=True)
        marker.write_text('{}')
        adapter = self.repo / 'deployment/legacy/local-history.py'
        adapter.parent.mkdir(parents=True)
        adapter.write_text('raise SystemExit(1)\n')
        self.herdr_state.unlink()
        result = self.run_host_up('up')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('stopped at ensure_history', result.stderr)
        self.assertFalse(self.herdr_state.exists())
        self.assertFalse(self.herdr_log.exists())

    def test_invalid_saved_session_withholds_restore(self):
        self.herdr_state.unlink()
        path = self.home / ".config/herdr/session.json"
        path.write_text("invalid JSON")
        result = self.run_host_up("up", "--restore")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("saved Herdr session validation", result.stderr)
        self.assertFalse(self.herdr_state.exists())
        self.assertEqual(path.read_text(), "invalid JSON")

    def test_failing_health_fails_the_command(self):
        environment = self.environment()
        environment["HEALTH_EXIT"] = "1"
        result = subprocess.run(
            ["/bin/bash", str(SCRIPT), "up"], env=environment, cwd=SOURCE,
            capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("health preflight", result.stderr)
        self.assertNotIn("host stack ready", result.stdout)

    def test_missing_legacy_link_home_is_not_a_failure(self):
        environment = self.environment()
        environment["DOTFILES_LINK_HOME"] = str(self.root / "missing-link-home")
        result = subprocess.run(
            ["/bin/bash", str(SCRIPT), "status"], env=environment, cwd=SOURCE,
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("links (not a legacy home)", result.stdout)

    def test_installed_legacy_helper_discovers_persistent_repo(self):
        installed = self.live / ".local/bin/dotfiles-host-up"
        installed.parent.mkdir(parents=True)
        shutil.copy2(SCRIPT, installed)
        linker = self.live / "dotfiles/deployment/legacy/link-home.sh"
        linker.parent.mkdir(parents=True)
        linker.write_text("#!/bin/sh\nexit 0\n")
        environment = self.environment()
        for name in ("DOTFILES_SOURCE", "DOTFILES_LIVE_ROOT", "DOTFILES_LINK_HOME"):
            environment.pop(name)
        result = subprocess.run(["/bin/bash", str(installed), "status"],
                                env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("not a legacy home", result.stdout)
        self.assertIn("ok   links\n", result.stdout)

    def test_help_and_syntax(self):
        result = self.run_host_up("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: dotfiles-host-up", result.stdout)
        syntax = subprocess.run(["/bin/bash", "-n", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)


if __name__ == "__main__":
    unittest.main()
