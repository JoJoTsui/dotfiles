"""Ordered subscription merging, region selection, and secret-safe refresh."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
SCRIPTS = SOURCE / "dot_local/share/dotfiles/proxy/scripts"
REFRESH = SCRIPTS / "executable_refresh-profile.sh"
MERGE = SCRIPTS / "executable_merge-subscriptions.py"

LABELS = ("良心云", "Gaom", "Fubq", "Dengx")
URLS = {label: f"https://fixture.invalid/{label}?token=synthetic-{index}"
        for index, label in enumerate(LABELS)}


def profile(*nodes):
    entries = "".join(
        f'  - {{name: "{name}", type: socks5, server: node.invalid, port: 1234}}\n'
        for name in nodes)
    references = ", ".join(f'"{name}"' for name in nodes)
    return ("mixed-port: 7890\nproxies:\n" + entries
            + "proxy-groups:\n"
            + f'  - {{name: GLOBAL, type: select, proxies: [{references}]}}\n'
            + "rules:\n  - MATCH,DIRECT\n")


CURL_STUB = r"""import json
import os
from pathlib import Path
import sys

arguments = sys.argv[1:]
url = arguments[-1]
mapping = json.loads(Path(os.environ["DOTFILES_TEST_CURL_MAP"]).read_text())
log = Path(os.environ["DOTFILES_TEST_CURL_LOG"])
requests = json.loads(log.read_text()) if log.exists() else []
requests.append(url)
log.write_text(json.dumps(requests))
if url == os.environ.get("DOTFILES_TEST_FAIL_URL"):
    print("fetch failed; URLs were " + " ".join(mapping), file=sys.stderr)
    raise SystemExit(22)
output = Path(arguments[arguments.index("--output") + 1])
output.write_text(Path(mapping[url]).read_text())
"""

VALIDATOR_STUB = """import sys
from pathlib import Path
arguments = sys.argv[1:]
profile = Path(arguments[arguments.index('-f') + 1])
raise SystemExit(0 if 'mixed-port: 7890' in profile.read_text() else 1)
"""


class ProxySubscriptionsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-proxy-subscriptions-", dir="/tmp")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tools = self.root / "tools"
        self.tools.mkdir()
        self.fixtures = self.root / "fixtures"
        self.fixtures.mkdir()
        self.runtime = self.root / "runtime"
        self.profiles = self.runtime / "profiles"
        self.profiles.mkdir(parents=True)
        self.active = self.profiles / "config.yaml"
        self.active.write_text("last known working profile\n")
        self.active.chmod(0o600)
        self.catalog = self.root / "subscriptions.tsv"
        self.catalog.write_text("".join(f"{label}\t{URLS[label]}\n" for label in LABELS))
        self.catalog.chmod(0o600)
        self.mapping = {}
        for label in LABELS:
            fixture = self.fixtures / f"{label}.yaml"
            fixture.write_text(profile(f"US shared {label}", f"JP shared {label}"))
            self.mapping[URLS[label]] = str(fixture)
        self.mapping_file = self.root / "mapping.json"
        self.mapping_file.write_text(json.dumps(self.mapping))
        self.log = self.root / "requests.json"
        curl = self.tools / "curl"
        curl.write_text("#!" + sys.executable + "\n" + CURL_STUB)
        curl.chmod(0o755)
        validator = self.tools / "mihomo"
        validator.write_text("#!" + sys.executable + "\n" + VALIDATOR_STUB)
        validator.chmod(0o755)

    def run_refresh(self, region=None, fail_url=""):
        startup = self.root / "startup.env"
        startup.write_text("MIHOMO_PREFER_REGION=us\n")
        environment = {
            "HOME": str(self.root),
            "PATH": f"{self.tools}:/usr/bin:/bin",
            "TMPDIR": str(self.root),
            "INSTALL_ROOT": str(self.runtime),
            "SUBSCRIPTION_CATALOG_FILE": str(self.catalog),
            "MIHOMO_VALIDATOR": str(self.tools / "mihomo"),
            "STARTUP_ENV": str(startup),
            "DOTFILES_TEST_CURL_MAP": str(self.mapping_file),
            "DOTFILES_TEST_CURL_LOG": str(self.log),
            "DOTFILES_TEST_FAIL_URL": fail_url,
        }
        if region is not None:
            environment["MIHOMO_PREFER_REGION"] = region
        return subprocess.run(["/bin/bash", str(REFRESH)], env=environment,
                              capture_output=True, text=True, timeout=60)

    def test_catalog_fetch_and_node_order_put_the_primary_first(self):
        result = self.run_refresh()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.log.read_text()), [URLS[label] for label in LABELS])
        published = self.active.read_text()
        positions = [published.index(name) for name in (
            "US shared 良心云", "[Gaom] US shared Gaom",
            "[Fubq] US shared Fubq", "[Dengx] US shared Dengx")]
        self.assertEqual(positions, sorted(positions))
        for label in LABELS[1:]:
            self.assertEqual(published.count(f'[{label}] US shared {label}'), 2,
                             "the top-level leaf and explicit GLOBAL must both carry the fallback")
        self.assertNotIn("JP shared", published)
        self.assertIn("MATCH,GLOBAL", published)
        self.assertEqual(self.active.stat().st_mode & 0o777, 0o600)
        self.assertEqual([entry.name for entry in self.profiles.iterdir()], ["config.yaml"])

    def test_japan_override_beats_the_us_startup_default(self):
        result = self.run_refresh(region="jp")
        self.assertEqual(result.returncode, 0, result.stderr)
        published = self.active.read_text()
        self.assertIn("JP shared 良心云", published)
        for label in LABELS[1:]:
            self.assertIn(f"[{label}] JP shared {label}", published)
        self.assertNotIn("US shared", published)

    def test_a_selected_region_with_no_nodes_preserves_the_active_profile(self):
        for fixture in self.fixtures.iterdir():
            fixture.write_text(profile(f"US only {fixture.stem}"))
        before = self.active.read_bytes()
        result = self.run_refresh(region="jp")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no jp nodes", result.stderr)
        self.assertEqual(self.active.read_bytes(), before)
        self.assertEqual([entry.name for entry in self.profiles.iterdir()], ["config.yaml"])

    def test_a_failed_fallback_preserves_the_profile_and_redacts_every_url(self):
        before = self.active.read_bytes()
        result = self.run_refresh(fail_url=URLS["Gaom"])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.active.read_bytes(), before)
        for url in URLS.values():
            self.assertNotIn(url, result.stdout + result.stderr)
        self.assertIn("active profile is unchanged", result.stderr)

    def test_simulated_deployment_uses_the_catalog_for_both_profiles(self):
        home = self.root / "deployment-home"
        root = home / ".local/share/mihomo"
        validator = root / "bin/mihomo"
        validator.parent.mkdir(parents=True)
        validator.write_text("#!" + sys.executable + "\n" + VALIDATOR_STUB)
        validator.chmod(0o755)
        scripts = home / ".local/share/dotfiles/proxy/scripts"
        scripts.mkdir(parents=True)
        for source in SCRIPTS.glob("executable_*"):
            target = scripts / source.name[len("executable_"):]
            target.write_bytes(source.read_bytes())
            target.chmod(0o755)
        startup = scripts.parent / "config/startup.env"
        startup.parent.mkdir()
        startup.write_text("MIHOMO_PREFER_REGION=us\n")
        driver = self.root / "deploy.sh"
        driver.write_text(
            "set -euo pipefail\n"
            "fail() { printf '%s\\n' \"$*\" >&2; exit 1; }\n"
            f"DEPLOY_SOURCE={shlex.quote(str(SOURCE))}\n"
            f"export HOME={shlex.quote(str(home))}\n"
            f"source {shlex.quote(str(SOURCE / 'deployment/proxy.sh'))}\n"
            "deploy_proxy_subscription >/dev/null\n"
            "DEPLOY_PROXY_PORT=7895\nDEPLOY_PROXY_CONTROLLER_PORT=9091\n"
            "deploy_proxy_profile >/dev/null\n"
            "refresh_proxy_profile >/dev/null\n")
        environment = {
            "HOME": str(home),
            "PATH": f"{self.tools}:/usr/bin:/bin",
            "TMPDIR": str(self.root),
            "DEPLOY_PROXY_CATALOG_SOURCE": str(self.catalog),
            "MIHOMO_PREFER_REGION": "jp",
            "DOTFILES_TEST_CURL_MAP": str(self.mapping_file),
            "DOTFILES_TEST_CURL_LOG": str(self.log),
        }
        result = subprocess.run(["/bin/bash", str(driver)], env=environment,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        runtime_catalog = root / "subscriptions.tsv"
        self.assertEqual(runtime_catalog.read_bytes(), self.catalog.read_bytes())
        self.assertEqual(runtime_catalog.stat().st_mode & 0o777, 0o600)
        temporary = (root / "profiles/deployment-config.yaml").read_text()
        persistent = (root / "profiles/config.yaml").read_text()
        for published in (temporary, persistent):
            self.assertIn("JP shared 良心云", published)
            self.assertIn("[Gaom] JP shared Gaom", published)
            self.assertNotIn("US shared", published)
        self.assertNotIn("external-controller: 127.0.0.1:9091", persistent)
        self.assertEqual(json.loads(self.log.read_text()),
                         [URLS[label] for label in LABELS] * 2)

    def test_merge_refuses_a_collision_with_a_prefixed_primary_name(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-proxy-merge-", dir="/tmp") as temporary:
            root = Path(temporary)
            primary = root / "primary.yaml"
            fallback = root / "fallback.yaml"
            primary.write_text(profile("[Gaom] US duplicate"))
            fallback.write_text(profile("US duplicate"))
            result = subprocess.run(
                [sys.executable, str(MERGE), str(primary), "良心云", str(primary),
                 "Gaom", str(fallback)], capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("duplicate", result.stderr)

    def test_merge_keeps_implicit_global_leaves_and_extends_explicit_global(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-proxy-merge-", dir="/tmp") as temporary:
            root = Path(temporary)
            primary = root / "primary.yaml"
            fallback = root / "fallback.yaml"
            primary.write_text(profile("US primary"))
            fallback.write_text(profile("US primary"))
            result = subprocess.run(
                [sys.executable, str(MERGE), str(primary), "良心云", str(primary),
                 "Gaom", str(fallback)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            text = primary.read_text()
            self.assertEqual(text.count("[Gaom] US primary"), 2)
            self.assertLess(text.index("US primary"), text.index("[Gaom] US primary"))


if __name__ == "__main__":
    unittest.main()
