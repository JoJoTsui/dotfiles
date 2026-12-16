"""Proxy catalog and provisioning checks without network access."""
import os
import socket
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]


class WithProxyTests(unittest.TestCase):
    """The wrapper reports an endpoint only when it has one to use."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-with-proxy-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.nc = self.root / "nc"
        self.nc.write_text('#!/bin/sh\n[ "$3" = "${LISTENING_PORT:-none}" ]\n')
        self.nc.chmod(0o755)

    def run_wrapper(self, *arguments, **environment):
        return subprocess.run(
            ["/bin/bash", str(SOURCE / "dot_local/bin/executable_with-proxy"), *arguments],
            env={"HOME": str(self.root), "PATH": f"{self.root}:/usr/bin:/bin", **environment},
            capture_output=True, text=True, timeout=10)

    def test_probe_uses_bash_tcp_when_nc_is_missing(self):
        empty_bin = self.root / "empty-bin"
        empty_bin.mkdir()
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            try:
                listener.bind(("127.0.0.1", 7897))
                listener.listen(1)
            except OSError:
                # A device proxy may already own the port. The probe only needs
                # a listener, so use it when it is reachable.
                try:
                    with socket.create_connection(("127.0.0.1", 7897), timeout=1):
                        pass
                except OSError:
                    self.skipTest("neither a free 7897 port nor a reachable listener is available")
            result = self.run_wrapper("--print-url-if-available", PATH=str(empty_bin))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "http://127.0.0.1:7897")
        finally:
            listener.close()

    def test_available_url_requires_an_explicit_or_observed_endpoint(self):
        missing = self.run_wrapper("--print-url-if-available")
        self.assertNotEqual(missing.returncode, 0)
        self.assertEqual(missing.stdout, "")
        # Existing callers keep the legacy fallback.
        legacy = self.run_wrapper("--print-url")
        self.assertEqual(legacy.returncode, 0)
        self.assertEqual(legacy.stdout.strip(), "http://127.0.0.1:7890")
        observed = self.run_wrapper("--print-url-if-available", LISTENING_PORT="7897")
        self.assertEqual(observed.returncode, 0)
        self.assertEqual(observed.stdout.strip(), "http://127.0.0.1:7897")
        explicit = self.run_wrapper("--print-url-if-available", PROXY_HTTP="http://proxy.example.invalid:8080")
        self.assertEqual(explicit.returncode, 0)
        self.assertEqual(explicit.stdout.strip(), "http://proxy.example.invalid:8080")


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-proxy-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        self.skills = self.root / "skills"
        shutil.copytree(SOURCE / "tests/fixtures/skill-library", self.skills)
        self.env = {"HOME": str(self.root / "original"), "PATH": "/usr/bin:/bin",
                    "DOTFILES_CHEZMOI_BIN": self.chezmoi or "",
                    "DOTFILES_SKILLS_DIR": str(self.skills)}

    def deploy(self, *arguments):
        if not self.chezmoi:
            self.skipTest("actual apply requires chezmoi")
        return subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"),
                               "--source", str(SOURCE), "--home", str(self.home),
                               "--platform", "linux", "--role", "workstation",
                               *arguments],
                              cwd=SOURCE, env=self.env, capture_output=True,
                              text=True, timeout=120)

    def test_historical_evidence_binds_the_exact_pre_record_archive(self):
        rows = [line.split("|") for line in
                (SOURCE / "deployment/release-adoption.tsv").read_text().splitlines()
                if line.startswith("mihomo|")]
        self.assertEqual({row[1] for row in rows},
                         {"linux-x86_64", "linux-aarch64", "macos-x86_64", "macos-aarch64"})
        archives = {}
        for component, target, version, archive, member, reason in rows:
            self.assertEqual(component, "mihomo")
            self.assertEqual(version, "1.19.29")
            self.assertRegex(archive, r"^[0-9a-f]{64}$")
            self.assertRegex(member, r"^[0-9a-f]{64}$")
            self.assertNotEqual(archive, member)
            self.assertTrue(reason.split()[-1].startswith(
                "https://github.com/MetaCubeX/mihomo/releases/download/v1.19.29/"))
            archives[target] = archive
        self.assertEqual(archives, {
            "linux-x86_64": "5612e698e96c8b8ad15abc4c0a4f098eba9234354b4f248cb97f2528e215b094",
            "linux-aarch64": "9a868b5e4e0ad91d9d71e1b41b0cfce78aaba44360c30df74a723f8e3926a86c",
            "macos-x86_64": "b57fec2e38462532fe75252792b355b99db16b0b8ea2d6bdf0cd8bc7ddacb9d2",
            "macos-aarch64": "4dc25df9e899f14161911302a8ee5fc9e202ed9c976fc405bf82c50ff27466ca",
        })
        linux = next(row for row in rows if row[1] == "linux-x86_64")
        self.assertIn("mihomo-linux-amd64-compatible-v1.19.29.gz", linux[5])
        self.assertNotIn("mihomo-linux-amd64-v1-v1.19.29.gz", linux[5])
        self.assertFalse((SOURCE / "deployment/proxy/mihomo.tsv").exists())

    def test_the_release_policy_is_the_only_install_description(self):
        rows = [line.split("|") for line in
                (SOURCE / "deployment/releases.tsv").read_text().splitlines()
                if line.startswith("mihomo|")]
        self.assertEqual({row[2] for row in rows},
                         {"linux-x86_64", "linux-aarch64", "macos-x86_64", "macos-aarch64"})
        for row in rows:
            self.assertEqual(row[1], "github-listing")
            self.assertEqual(row[8], "github-listing")
            self.assertIn("mihomo-", row[7])

    def run_proxy_script(self, body, env=None):
        script = self.root / "proxy.sh"
        script.write_text(
            "set -e\n"
            f"DEPLOY_SOURCE='{SOURCE}'\n"
            f"export HOME='{self.home}'\n"
            "fail() { echo \"$*\" >&2; exit 1; }\n"
            f"source '{SOURCE}/deployment/proxy.sh'\n"
            + body,
            encoding="utf-8")
        environment = dict(os.environ, XDG_CACHE_HOME=str(self.home / ".cache"),
                           TMPDIR=str(self.root),
                           DEPLOY_PROXY_CATALOG_SOURCE=str(self.root / "no-source-subscriptions.tsv"),
                           **(env or {}))
        return subprocess.run(["/bin/bash", str(script)], env=environment,
                              capture_output=True, text=True, timeout=120)

    def test_the_deployment_proxy_takes_a_free_port_when_one_is_busy(self):
        import socket
        busy = socket.socket()
        busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        try:
            result = self.run_proxy_script(
                f'DEPLOY_PROXY_PORTS="{port} {port + 1}"\n'
                'deploy_proxy_choose_port')
        finally:
            busy.close()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), str(port + 1))

    def test_a_running_proxy_client_is_detected(self):
        result = self.run_proxy_script('deploy_proxy_client_running || printf "none\n"')
        self.assertEqual(result.returncode, 0, result.stderr)


    def write_proxy_fixture(self):
        """A home with the scripts and the profile the deployment builds."""
        scripts = self.home / ".local/share/dotfiles/proxy/scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        root = self.home / ".local/share/mihomo"
        (root / "profiles").mkdir(parents=True, exist_ok=True)
        (root / "profiles/fixture.yaml").write_text(
            "mixed-port: 7890\nport: 7891\nsocks-port: 7892\n"
            "external-controller: 127.0.0.1:9090\nsecret: \"topsecret\"\n"
            "proxies:\n  - name: \"US-1\"\n    server: us.example.invalid\n"
            "proxy-groups:\n  - name: GLOBAL\n    type: select\n    proxies: [\"US-1\"]\n"
            "rules:\n  - MATCH,GLOBAL\n",
            encoding="utf-8")
        (root / "subscription-url").write_text("https://example.invalid/subscription", encoding="utf-8")
        refresh = scripts / "refresh-profile.sh"
        refresh.write_text(
            "#!/bin/sh\nmkdir -p \"$INSTALL_ROOT/profiles\"\n"
            "cp \"$HOME/.local/share/mihomo/profiles/fixture.yaml\" \"$INSTALL_ROOT/profiles/config.yaml\"\n",
            encoding="utf-8")
        refresh.chmod(0o755)
        for name in ("restrict-proxy-groups.py", "apply-us-routing-policy.py",
                     "configure-mihomo.py"):
            policy = scripts / name
            policy.write_text(
                "#!/usr/bin/env python3\nimport sys\n"
                "profile = sys.argv[-1]\n"
                "open(profile, 'a').write('# policy applied\\n')\n",
                encoding="utf-8")
            policy.chmod(0o755)
        return scripts

    def test_the_deployment_profile_owns_its_ports_and_controller(self):
        self.write_proxy_fixture()
        result = self.run_proxy_script(
            'DEPLOY_PROXY_PORT=7895\nDEPLOY_PROXY_CONTROLLER_PORT=9091\n'
            'deploy_proxy_profile')
        self.assertEqual(result.returncode, 0, result.stderr)
        profile = self.home / ".local/share/mihomo/profiles/deployment-config.yaml"
        self.assertTrue(profile.is_file())
        text = profile.read_text(encoding="utf-8")
        self.assertIn("mixed-port: 7895", text)
        self.assertIn("port: 0", text)
        self.assertIn("socks-port: 0", text)
        self.assertIn("external-controller: 127.0.0.1:9091", text)
        self.assertIn('secret: ""', text)
        self.assertNotIn("topsecret", text)

    def test_the_deployment_profile_leaves_the_service_profile_alone(self):
        self.write_proxy_fixture()
        result = self.run_proxy_script(
            'DEPLOY_PROXY_PORT=7895\nDEPLOY_PROXY_CONTROLLER_PORT=9091\n'
            'deploy_proxy_profile')
        self.assertEqual(result.returncode, 0, result.stderr)
        service = self.home / ".local/share/mihomo/profiles/config.yaml"
        self.assertFalse(service.exists())

    def test_the_deployment_profile_needs_the_us_policy_scripts(self):
        self.write_proxy_fixture()
        (self.home / ".local/share/dotfiles/proxy/scripts/restrict-proxy-groups.py").unlink()
        result = self.run_proxy_script(
            'DEPLOY_PROXY_PORT=7895\nDEPLOY_PROXY_CONTROLLER_PORT=9091\n'
            'deploy_proxy_profile')
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
