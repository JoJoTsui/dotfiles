"""First-use proxy preparation runs before Chezmoi or managed Python exists."""
import gzip
import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]


class ProxyBootstrapHelperTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-proxy-helpers-", dir="/tmp")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.tools = self.home / "tools"
        self.tools.mkdir()
        self.env = {"HOME": str(self.home), "PATH": str(self.tools) + ":/usr/bin:/bin",
                    "XDG_CACHE_HOME": str(self.home / ".cache"), "TMPDIR": str(self.home),
                    "DEPLOY_PROXY_CATALOG_SOURCE": str(self.home / "no-source-subscriptions.tsv")}

    def run_proxy(self, body):
        script = ("set -euo pipefail\n"
                  f"DEPLOY_SOURCE={shlex.quote(str(SOURCE))}\n"
                  f"DEPLOY_HOME={shlex.quote(str(self.home))}\n"
                  "DEPLOY_PLATFORM=linux\nDEPLOY_ARCH=x86_64\n"
                  "fail() { echo \"$*\" >&2; exit 1; }\n"
                  f"source {shlex.quote(str(SOURCE / 'deployment/installer.sh'))}\n"
                  f"source {shlex.quote(str(SOURCE / 'deployment/managers.sh'))}\n"
                  f"source {shlex.quote(str(SOURCE / 'deployment/releases.sh'))}\n"
                  f"source {shlex.quote(str(SOURCE / 'deployment/payload.sh'))}\n"
                  f"source {shlex.quote(str(SOURCE / 'deployment/proxy.sh'))}\n" + body)
        return subprocess.run(["/bin/bash", "-c", script], env=self.env,
                              capture_output=True, text=True, timeout=30)

    def test_fresh_helpers_are_regular_executable_copies_and_clean_up_without_proxy(self):
        result = self.run_proxy(
            'deploy_proxy_scripts\n'
            'scripts=$DEPLOY_PROXY_SCRIPTS\n'
            'test -x "$scripts/refresh-profile.sh"\n'
            'test -x "$scripts/configure-mihomo.py"\n'
            'test -f "$scripts/../config/startup.env"\n'
            'printf "%s\\n" "$scripts"\n'
            'stop_deployment_proxy\n'
            'test ! -e "$scripts"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.home / ".cache/dotfiles/proxy-scripts"), result.stdout)
        self.assertFalse((self.home / ".local/share/dotfiles/proxy").exists())

    def test_fresh_helpers_build_a_real_us_profile_before_source_application(self):
        root = self.home / ".local/share/mihomo"
        root.mkdir(parents=True)
        # The deployment installs the pinned Mihomo binary before it builds a
        # profile, and the refresh validates the staged profile with it.
        binary = root / "bin/mihomo"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        self.env["MIHOMO_SUBSCRIPTION_URL"] = "https://fixture.invalid/profile"
        profile = self.home / "subscription.yaml"
        profile.write_text(
            "mixed-port: 7890\nproxies:\n"
            "  - {name: US-1, type: socks5, server: us.invalid, port: 1234}\n"
            "  - {name: HK-1, type: socks5, server: hk.invalid, port: 1234}\n"
            "proxy-groups:\n  - {name: AUTO, type: select, proxies: [US-1, HK-1, DIRECT]}\n"
            "rules:\n  - MATCH,AUTO\n")
        curl = self.tools / "curl"
        curl.write_text("#!/bin/sh\nwhile [ \"$1\" != --output ]; do shift; done\n"
                        f"cp {shlex.quote(str(profile))} \"$2\"\n")
        curl.chmod(0o755)
        result = self.run_proxy(
            'deploy_proxy_subscription >/dev/null\n'
            'DEPLOY_PROXY_PORT=7895\nDEPLOY_PROXY_CONTROLLER_PORT=9091\n'
            'profile=$(deploy_proxy_profile)\n'
            'printf "%s\\n" "$profile"\n'
            'stop_deployment_proxy\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        generated = root / "profiles/deployment-config.yaml"
        self.assertEqual(result.stdout.strip(), str(generated))
        text = generated.read_text()
        self.assertIn("external-controller: 127.0.0.1:9091", text)
        self.assertIn("mixed-port: 7895", text)
        self.assertIn("MATCH,GLOBAL", text)
        group = next(line for line in text.splitlines() if "name: AUTO" in line)
        self.assertIn("US-1", group)
        self.assertNotIn("HK-1", group)
        self.assertFalse((root / "profiles/config.yaml").exists())
        self.assertEqual((root / "subscription-url").read_bytes(), b"https://fixture.invalid/profile\n")

    def test_temporary_deployment_profile_avoids_geodata_and_ruleset_downloads(self):
        profile = self.home / "profile.yaml"
        profile.write_text(
            "mixed-port: 7895\n"
            "dns:\n  enable: true\n  fallback-filter: { geoip: true, geosite: [gfw] }\n"
            "proxies:\n  - { name: US-1, type: socks5, server: us.invalid, port: 1234 }\n"
            "proxy-groups:\n  - { name: GLOBAL, type: select, proxies: [US-1] }\n"
            "rule-providers:\n"
            "  old: { type: http, url: \"https://example.invalid/rules.yaml\", path: ./ruleset/old.yaml }\n"
            "rules:\n  - RULE-SET,old,DIRECT\n  - GEOIP,CN,DIRECT\n  - MATCH,GLOBAL\n")
        result = self.run_proxy(
            f"proxy_trim_deployment_profile {shlex.quote(str(profile))}\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = profile.read_text()
        self.assertNotIn("rule-providers:", text)
        self.assertNotIn("GEOIP", text)
        self.assertNotIn("fallback-filter", text)
        self.assertIn("enhanced-mode: fake-ip", text)
        self.assertIn("proxy-server-nameserver: [223.5.5.5, 119.29.29.29]", text)
        self.assertIn("rules:\n  - MATCH,GLOBAL", text)
        self.assertIn("US-1", text)

    def test_checkout_catalog_is_implicit_only_for_the_real_account_home(self):
        source = self.home / "source"
        catalog = source / "dot_local/share/dotfiles/proxy/secrets/subscriptions.tsv"
        catalog.parent.mkdir(parents=True)
        catalog.write_text("fixture\thttps://fixture.invalid/subscription\n")
        result = self.run_proxy(
            "unset DEPLOY_PROXY_CATALOG_SOURCE\n"
            f"DEPLOY_SOURCE={shlex.quote(str(source))}\n"
            "installer_real_account_home() { return 1; }\n"
            "if deploy_proxy_catalog_source; then echo unexpected; else echo isolated; fi\n"
            "installer_real_account_home() { return 0; }\n"
            "deploy_proxy_catalog_source; printf '\\n'\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["isolated", str(catalog)])

    def test_detected_user_client_is_not_reused_by_deployment(self):
        root = self.home / ".local/share/mihomo"
        (root / "bin").mkdir(parents=True)
        binary = root / "bin/mihomo"
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        result = self.run_proxy(
            'DEPLOY_PROXY_PORTS="7890 7891"\n'
            'deploy_proxy_client_running() { return 0; }\n'
            'deploy_proxy_port_free() { [ "$1" != 7890 ] && [ ! -e "$HOME/listening" ]; }\n'
            'deploy_proxy_answers() { return 0; }\n'
            'deploy_proxy_subscription() { printf fixture; }\n'
            'install_proxy_binary() { :; }\n'
            'deploy_proxy_scripts() { DEPLOY_PROXY_SCRIPTS=fixture; }\n'
            'deploy_proxy_profile() { touch "$HOME/profile-built"; printf fixture.yaml; }\n'
            'deploy_proxy_select_region_node() { touch "$HOME/us-node-selected"; }\n'
            'sleep() { touch "$HOME/listening"; }\n'
            'deploy_proxy_ensure\n'
            'printf "selected=%s\\n" "$DEPLOY_PROXY_URL"\n'
            'stop_deployment_proxy\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("selected=http://127.0.0.1:7891", result.stdout)
        self.assertTrue((self.home / "profile-built").exists())
        self.assertTrue((self.home / "us-node-selected").exists())

    def test_detected_user_client_is_reused_only_without_a_subscription(self):
        """No subscription, no deployment instance: reuse the answering proxy.

        The detected client keeps its process and profile; the deployment
        only routes through the port that already answers, and teardown
        kills nothing because no deployment pid was ever recorded.
        """
        result = self.run_proxy(
            'DEPLOY_PROXY_PORTS="7890 7891"\n'
            'deploy_proxy_client_running() { return 0; }\n'
            'deploy_proxy_port_free() { return 1; }\n'
            'deploy_proxy_answers() { [ "$1" = 7891 ]; }\n'
            'deploy_proxy_subscription() { return 1; }\n'
            'install_proxy_binary() { touch "$HOME/binary-installed"; }\n'
            'deploy_proxy_profile() { touch "$HOME/profile-built"; printf fixture.yaml; }\n'
            'deploy_proxy_ensure\n'
            'printf "selected=%s\\n" "$DEPLOY_PROXY_URL"\n'
            'stop_deployment_proxy\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("selected=http://127.0.0.1:7891", result.stdout)
        self.assertIn("no proxy subscription; a proxy is already running on 127.0.0.1:7891",
                      result.stdout)
        self.assertFalse((self.home / "binary-installed").exists())
        self.assertFalse((self.home / "profile-built").exists())

    def test_no_subscription_and_no_answering_proxy_downloads_directly(self):
        result = self.run_proxy(
            'DEPLOY_PROXY_PORTS="7890 7891"\n'
            'deploy_proxy_client_running() { return 0; }\n'
            'deploy_proxy_port_free() { return 1; }\n'
            'deploy_proxy_answers() { return 1; }\n'
            'deploy_proxy_subscription() { return 1; }\n'
            'deploy_proxy_ensure\n'
            'printf "selected=%s\\n" "$DEPLOY_PROXY_URL"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("selected=\n", result.stdout)
        self.assertIn("no proxy subscription; the deployment downloads directly", result.stdout)

    def test_node_selection_probes_the_owned_http_port(self):
        python = self.tools / "python3"
        python.write_text('#!/bin/sh\nprintf "%s\\n%s\\n%s\\n" "$PROXY_HTTP" "$MIHOMO_CONTROLLER" "$MIHOMO_PREFER_REGION" > "$HOME/selection-env"\n')
        python.chmod(0o755)
        scripts = self.home / "fixture"
        scripts.mkdir()
        configure = scripts / "configure-mihomo.py"
        configure.write_text("#!/bin/sh\nexit 0\n")
        configure.chmod(0o755)
        self.env["PROXY_HTTP"] = "http://127.0.0.1:19999"
        self.env["MIHOMO_PREFER_REGION"] = "jp"
        result = self.run_proxy(
            'DEPLOY_PROXY_PORT=7891\nDEPLOY_PROXY_CONTROLLER_PORT=9092\n'
            'deploy_proxy_select_region_node "$HOME/fixture"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / "selection-env").read_text().splitlines(),
                         ["http://127.0.0.1:7891", "http://127.0.0.1:9092", "jp"])

    def test_node_selection_refuses_a_symlinked_configure_script(self):
        scripts = self.home / "fixture"
        scripts.mkdir()
        fake = self.home / "fake-configure"
        fake.write_text(f'#!/bin/sh\n: > "{self.home}/configure-ran"\n')
        fake.chmod(0o755)
        (scripts / "configure-mihomo.py").symlink_to(fake)
        result = self.run_proxy(
            'DEPLOY_PROXY_PORT=7891\nDEPLOY_PROXY_CONTROLLER_PORT=9092\n'
            'if deploy_proxy_select_region_node "$HOME/fixture"; then echo selected; else echo refused; fi\n'
            'printf "done\\n"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("refused", result.stdout)
        self.assertIn("done", result.stdout)
        self.assertFalse((self.home / "configure-ran").exists())

    def listing(self, tag, name, digest):
        path = f"MetaCubeX/mihomo/releases/download/{tag}/{name}"
        return ("<html><body><ul><li data-view-component=\"true\" class=\"Box-row\">"
                f'<a href="/{path}"><span>{name}</span></a>'
                f'<span>sha256:{digest}</span>'
                f'<clipboard-copy value="sha256:{digest}" '
                f'aria-label="Copy to clipboard digest for {name}"></clipboard-copy>'
                "</li></ul></body></html>")

    def write_release_fixture(self, version="9.9.9", *, command="exit 0"):
        fixture = self.home / "fixture"
        fixture.mkdir()
        member = (f'#!/bin/sh\nif [ "$1" = -v ]; then\n'
                  f'    printf "Mihomo Meta v{version} linux amd64 with go1.24.6\\n"\n'
                  f'    exit 0\nfi\n{command}\n').encode()
        archive = gzip.compress(member)
        digest = hashlib.sha256(archive).hexdigest()
        name = f"mihomo-linux-amd64-compatible-v{version}.gz"
        tag = f"v{version}"
        (fixture / "redirect").write_text(
            f"https://github.com/MetaCubeX/mihomo/releases/tag/{tag}")
        (fixture / "expanded").write_text(self.listing(tag, name, digest))
        (fixture / "asset").write_bytes(archive)
        (self.home / "releases.tsv").write_text(
            "# component|provider|target|token|channel|version|channel-url|asset|evidence|probe\n"
            "mihomo|github-listing|linux-x86_64|linux-amd64|stable|latest|"
            "https://github.com/MetaCubeX/mihomo/releases/latest|"
            "https://github.com/MetaCubeX/mihomo/releases/download/v{version}/"
            "mihomo-linux-amd64-compatible-v{version}.gz|github-listing|v{version}\n")
        return member, digest

    def release_body(self):
        return (
            'release_fetch_redirect() { cat "$HOME/fixture/redirect"; }\n'
            'release_fetch_text() { case "$1" in *expanded_assets*) cat "$HOME/fixture/expanded";; '
            '*) cat "$HOME/fixture/redirect";; esac; }\n'
            'release_download() { cp "$HOME/fixture/asset" "$2"; }\n'
            'RELEASE_CATALOG="$HOME/releases.tsv"\n')

    def test_temporary_start_installs_the_verified_binary_before_managed_python(self):
        self.write_release_fixture()
        self.env["MIHOMO_SUBSCRIPTION_URL"] = "https://example.invalid/subscription"
        # A curated PATH has every utility the cold installer needs and no
        # Python at all, which is the first Unix manager stage's condition.
        tools = self.home / "no-python-bin"
        tools.mkdir()
        for directory in (Path("/usr/bin"), Path("/bin")):
            for entry in directory.iterdir():
                if entry.name.startswith("python") or os.path.lexists(tools / entry.name):
                    continue
                (tools / entry.name).symlink_to(entry)
        self.env["PATH"] = str(tools)
        result = self.run_proxy(
            self.release_body() +
            'DEPLOY_PROXY_PORTS="7890"\nDEPLOY_PROXY_CONTROLLER_PORTS="9091"\n'
            "deploy_proxy_client_running() { return 1; }\n"
            "deploy_proxy_port_free() { return 0; }\n"
            "deploy_proxy_ensure\n"
            'command -v python3 >/dev/null 2>&1 && { echo python-present; exit 1; }\n'
            'test -x "$HOME/.local/share/mihomo/bin/mihomo"\n'
            'grep -q "^mihomo|github-listing|linux-x86_64|9.9.9|" "$HOME/.local/state/dotfiles/installations.tsv"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("cannot build a deployment profile; the deployment downloads directly",
                      result.stdout)
        receipt = self.home / ".local/state/dotfiles/installations.tsv"
        self.assertIn("mihomo|github-listing|linux-x86_64|9.9.9|", receipt.read_text())

    def test_temporary_start_reaps_only_the_process_it_owns(self):
        self.write_release_fixture(command="exec sleep 20")
        self.env["MIHOMO_SUBSCRIPTION_URL"] = "https://example.invalid/subscription"
        scripts = self.home / "fixture/scripts"
        scripts.mkdir()
        (self.home / "fixture/profile.yaml").write_text(
            "mixed-port: 7890\nport: 7891\nsocks-port: 7892\n"
            "external-controller: 127.0.0.1:9090\n"
            "proxies:\n  - {name: US-1, type: socks5, server: us.invalid, port: 1234}\n"
            "proxy-groups:\n  - {name: GLOBAL, type: select, proxies: [US-1]}\n"
            "rules:\n  - MATCH,GLOBAL\n")
        refresh = scripts / "refresh-profile.sh"
        refresh.write_text(
            "#!/bin/sh\nmkdir -p \"$INSTALL_ROOT/profiles\"\n"
            "cp \"$HOME/fixture/profile.yaml\" \"$INSTALL_ROOT/profiles/config.yaml\"\n")
        refresh.chmod(0o755)
        for name in ("restrict-proxy-groups.py", "apply-us-routing-policy.py"):
            policy = scripts / name
            policy.write_text("#!/bin/sh\nexit 0\n")
            policy.chmod(0o755)
        result = self.run_proxy(
            self.release_body() +
            'command sleep 20 &\nexternal=$!\nowned=""\n'
            'cleanup_fixture() {\n'
            '    for pid in "$owned" "$external"; do\n'
            '        [ -n "$pid" ] || continue\n'
            '        kill "$pid" 2>/dev/null || true\n'
            '        wait "$pid" 2>/dev/null || true\n'
            '    done\n'
            '}\n'
            'trap cleanup_fixture EXIT\n'
            'DEPLOY_PROXY_PORTS="7890 7891"\nDEPLOY_PROXY_CONTROLLER_PORTS="9091"\n'
            'deploy_proxy_client_running() { kill -0 "$external"; }\n'
            "deploy_proxy_scripts() { DEPLOY_PROXY_SCRIPTS=\"$HOME/fixture/scripts\"; }\n"
            "deploy_proxy_select_region_node() { touch \"$HOME/us-node-selected\"; }\n"
            'deploy_proxy_port_free() { [ ! -e "$HOME/listening" ]; }\n'
            'sleep() { touch "$HOME/listening"; }\n'
            "deploy_proxy_ensure\n"
            'printf "selected=%s\\n" "$DEPLOY_PROXY_URL"\n'
            'owned=$DEPLOY_PROXY_PID\n'
            'test "$owned" != "$external"\n'
            'kill -0 "$owned"\n'
            'stop_deployment_proxy\n'
            'if kill -0 "$owned" 2>/dev/null; then echo "owned proxy survived" >&2; exit 1; fi\n'
            'owned=""\n'
            'kill -0 "$external"\n'
            'test -z "$DEPLOY_PROXY_PID"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("selected=http://127.0.0.1:7891", result.stdout)
        self.assertTrue((self.home / "us-node-selected").exists())
        profile = self.home / ".local/share/mihomo/profiles/deployment-config.yaml"
        self.assertTrue(profile.is_file())
        self.assertIn("mixed-port: 7891", profile.read_text())
        self.assertFalse((self.home / ".local/share/mihomo/profiles/config.yaml").exists())

    def test_the_script_stage_is_resolved_once_and_removed_once(self):
        result = self.run_proxy(
            'deploy_proxy_scripts >/dev/null\n'
            'first=$DEPLOY_PROXY_STAGE\n'
            'deploy_proxy_scripts >/dev/null\n'
            'second=$DEPLOY_PROXY_STAGE\n'
            'test -n "$first"\n'
            'test "$first" = "$second"\n'
            'count=$(find "$HOME/.cache/dotfiles" -maxdepth 1 -type d -name "proxy-scripts.*" | wc -l)\n'
            'test "$count" -eq 1\n'
            'stop_deployment_proxy\n'
            'test ! -e "$first"\n'
            'test -z "$DEPLOY_PROXY_STAGE"\n')
        self.assertEqual(result.returncode, 0, result.stderr)

    def write_persistent_root(self):
        root = self.home / ".local/share/mihomo"
        (root / "bin").mkdir(parents=True)
        (root / "profiles").mkdir()
        (root / "subscription-url").write_text("https://example.invalid/subscription\n")
        (root / "bin/mihomo").write_text("#!/bin/sh\nexit 0\n")
        (root / "bin/mihomo").chmod(0o755)
        return root

    def write_persistent_scripts(self):
        scripts = self.home / ".local/share/dotfiles/proxy/scripts"
        scripts.mkdir(parents=True)
        for name in ("refresh-profile.sh", "restrict-proxy-groups.py",
                     "apply-us-routing-policy.py"):
            path = scripts / name
            path.write_text("#!/bin/sh\nexit 0\n")
            path.chmod(0o755)
        return scripts

    def write_persistent_proxy(self):
        return self.write_persistent_root(), self.write_persistent_scripts()

    def test_persistent_refresh_refuses_a_managed_script_reached_through_an_alias(self):
        victim = self.home / "victim"
        (victim / "scripts").mkdir(parents=True)
        marker = self.home / "persistent-refresh-ran"
        refresh = victim / "scripts/refresh-profile.sh"
        refresh.write_text(f'#!/bin/sh\n: > {marker}\n')
        refresh.chmod(0o755)
        (self.home / ".local/share/dotfiles").mkdir(parents=True)
        (self.home / ".local/share/dotfiles/proxy").symlink_to(victim)
        self.write_persistent_root()
        result = self.run_proxy("refresh_proxy_profile\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed proxy path is a symlink", result.stderr)
        self.assertFalse(marker.exists())

    def test_persistent_refresh_refuses_an_aliased_validator_before_running_scripts(self):
        root, scripts = self.write_persistent_proxy()
        script_marker = self.home / "refresh-ran"
        validator_marker = self.home / "validator-ran"
        refresh = scripts / "refresh-profile.sh"
        refresh.write_text(f'#!/bin/sh\n: > {script_marker}\n')
        refresh.chmod(0o755)
        fake = self.home / "fake-mihomo"
        fake.write_text(f'#!/bin/sh\n: > {validator_marker}\n')
        fake.chmod(0o755)
        (root / "bin/mihomo").unlink()
        (root / "bin/mihomo").symlink_to(fake)
        result = self.run_proxy("refresh_proxy_profile\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed proxy path is a symlink", result.stderr)
        self.assertFalse(script_marker.exists())
        self.assertFalse(validator_marker.exists())

    def test_persistent_refresh_refuses_an_aliased_transform(self):
        root, scripts = self.write_persistent_proxy()
        script_marker = self.home / "refresh-ran"
        transform_marker = self.home / "transform-ran"
        refresh = scripts / "refresh-profile.sh"
        refresh.write_text(f'#!/bin/sh\n: > {script_marker}\n')
        refresh.chmod(0o755)
        fake = self.home / "fake-transform"
        fake.write_text(f'#!/bin/sh\n: > {transform_marker}\n')
        fake.chmod(0o755)
        (scripts / "restrict-proxy-groups.py").unlink()
        (scripts / "restrict-proxy-groups.py").symlink_to(fake)
        result = self.run_proxy("refresh_proxy_profile\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed proxy path is a symlink", result.stderr)
        self.assertFalse(script_marker.exists())
        self.assertFalse(transform_marker.exists())

    def test_subscription_is_staged_in_a_private_exclusive_file(self):
        root = self.home / ".local/share/mihomo"
        root.mkdir(parents=True)
        personal = root / "subscription-url.part"
        personal.write_text("device data\n")
        personal.chmod(0o644)
        self.env["MIHOMO_SUBSCRIPTION_URL"] = "https://example.invalid/secret"
        result = self.run_proxy("deploy_proxy_subscription >/dev/null\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        secret = root / "subscription-url"
        self.assertEqual(secret.read_text(), "https://example.invalid/secret\n")
        self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
        self.assertEqual(personal.read_text(), "device data\n")
        self.assertEqual(sorted(path.name for path in root.glob(".subscription-url.*")), [])

    def test_the_temporary_route_does_not_preinstall_a_selected_mihomo_update(self):
        self.write_release_fixture()
        self.env["MIHOMO_SUBSCRIPTION_URL"] = "https://example.invalid/subscription"
        result = self.run_proxy(
            self.release_body() +
            'RELEASE_UPDATE=mihomo\n'
            'DEPLOY_PROXY_PORTS="7890"\nDEPLOY_PROXY_CONTROLLER_PORTS="9091"\n'
            "deploy_proxy_client_running() { return 1; }\n"
            "deploy_proxy_port_free() { return 0; }\n"
            "deploy_proxy_ensure\n"
            'test ! -e "$HOME/.local/share/mihomo/bin/mihomo"\n'
            'test ! -e "$HOME/.local/state/dotfiles/installations.tsv"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the selected Mihomo update owns this step; the deployment downloads directly",
                      result.stdout)
        self.assertFalse((self.home / "fixture/requests.log").exists())

    def test_a_selected_mihomo_update_still_reuses_a_healthy_external_route(self):
        self.write_release_fixture()
        self.env["MIHOMO_SUBSCRIPTION_URL"] = "https://example.invalid/subscription"
        result = self.run_proxy(
            self.release_body() +
            'RELEASE_UPDATE=mihomo\n'
            'DEPLOY_PROXY_PORTS="7890"\n'
            "deploy_proxy_client_running() { return 1; }\n"
            'deploy_proxy_port_free() { [ "$1" != 7890 ]; }\n'
            "deploy_proxy_answers() { return 0; }\n"
            "deploy_proxy_ensure\n"
            'printf "selected=%s\\n" "$DEPLOY_PROXY_URL"\n'
            'test ! -e "$HOME/.local/share/mihomo/bin/mihomo"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("selected=http://127.0.0.1:7890", result.stdout)
        self.assertFalse((self.home / "fixture/requests.log").exists())

    def test_profile_never_executes_a_managed_script_reached_through_an_alias(self):
        victim = self.home / "victim"
        (victim / "scripts").mkdir(parents=True)
        refresh = victim / "scripts/refresh-profile.sh"
        marker = self.home / "fake-refresh-ran"
        refresh.write_text(f'#!/bin/sh\n: > {marker}\n')
        refresh.chmod(0o755)
        (self.home / ".local/share/dotfiles").mkdir(parents=True)
        (self.home / ".local/share/dotfiles/proxy").symlink_to(victim)
        root = self.home / ".local/share/mihomo"
        root.mkdir(parents=True)
        (root / "subscription-url").write_text("https://example.invalid/subscription\n")
        result = self.run_proxy("deploy_proxy_profile\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed proxy path is a symlink", result.stderr)
        self.assertFalse(marker.exists())

    def test_cleanup_never_deletes_a_pre_existing_aliased_cache_stage(self):
        # The scoped router trap runs even when an external proxy was reused
        # and this process created no stage. It must not compute a deletion
        # path from an aliased cache root.
        result = self.run_proxy(
            'cache="$HOME/../${HOME##*/}-outside-cache"\n'
            'mkdir -p "$cache/dotfiles/proxy-scripts/$$"\n'
            ': > "$cache/dotfiles/proxy-scripts/$$/personal-marker"\n'
            'XDG_CACHE_HOME="$cache"\n'
            'stop_deployment_proxy\n'
            'test -f "$cache/dotfiles/proxy-scripts/$$/personal-marker"\n')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cleanup_preserves_a_private_stage_replaced_by_a_symlink(self):
        result = self.run_proxy(
            'victim="$HOME/../${HOME##*/}-victim"\n'
            'mkdir -p "$victim"\n'
            ': > "$victim/personal-marker"\n'
            'ln -s "$victim" "$HOME/replaced-stage"\n'
            'DEPLOY_PROXY_STAGE="$HOME/replaced-stage"\n'
            'stop_deployment_proxy\n'
            'test -f "$victim/personal-marker"\n')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_direct_section_clears_every_supported_proxy_variable(self):
        variables = ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
                     "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy", "PROXY", "FTP_PROXY", "ftp_proxy")
        self.env.update({name: "socks5h://127.0.0.1:19999" for name in variables})
        result = self.run_proxy('deploy_proxy_env_off\nenv\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        environment = dict(line.split("=", 1) for line in result.stdout.splitlines())
        self.assertTrue(set(variables).isdisjoint(environment), result.stdout)
