"""Mihomo follows the verified release policy and the device receipt.

The release policy, the provider metadata, and the artifact bytes are local
fixtures here: the test replaces only the seam's three fetch functions, so the
public bootstrap adapter resolves, verifies, installs, and records exactly as
it does on a device. Nothing in this module reaches the network or changes the
host's proxy settings.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
TARGET = "linux-x86_64"
LATEST = "https://github.com/MetaCubeX/mihomo/releases/latest"
TAG_BASE = "https://github.com/MetaCubeX/mihomo/releases/tag"
ASSET_BASE = "https://github.com/MetaCubeX/mihomo/releases/download"
HISTORICAL_VERSION = "1.19.29"
HISTORICAL_ASSET = "mihomo-linux-amd64-compatible-v1.19.29.gz"
HISTORICAL_URL = f"{ASSET_BASE}/v{HISTORICAL_VERSION}/{HISTORICAL_ASSET}"
EXPANDED = "https://github.com/MetaCubeX/mihomo/releases/expanded_assets"


def cold_requests(version, asset):
    """The stable redirect is read once by the decision and once by the binder."""
    return [LATEST, LATEST, f"{EXPANDED}/v{version}", asset]


def mihomo_binary(version):
    """A fixture executable that answers the release probe."""
    return (f'#!/bin/sh\n[ "$1" = -v ] && '
            f'printf "Mihomo Meta v{version} linux amd64 with go1.24.6\\n"\nexit 0\n').encode()


def listing(tag, assets):
    """The publisher's expanded-asset page shape, one row per asset."""
    rows = []
    for name, digest in assets.items():
        path = f"MetaCubeX/mihomo/releases/download/{tag}/{name}"
        rows.append(
            '<li data-view-component="true" class="Box-row">'
            f'<a href="/{path}"><span>{name}</span></a>'
            f'<span>sha256:{digest}</span>'
            f'<clipboard-copy value="sha256:{digest}" '
            f'aria-label="Copy to clipboard digest for {name}"></clipboard-copy>'
            "</li>")
    return "<html><body><ul>" + "".join(rows) + "</ul></body></html>"


class ReleaseFixture:
    """A local provider that answers the seam's fetch functions by URL."""

    def __init__(self, root):
        self.root = Path(root)
        (self.root / "files").mkdir(parents=True)
        self.log = self.root / "requests.log"

    def key(self, url):
        return hashlib.sha256(url.encode()).hexdigest()

    def serve(self, url, data):
        if isinstance(data, str):
            data = data.encode()
        (self.root / "files" / self.key(url)).write_bytes(data)

    def release(self, version, digest=None):
        tag = f"v{version}"
        name = f"mihomo-linux-amd64-compatible-v{version}.gz"
        asset = f"{ASSET_BASE}/{tag}/{name}"
        member = mihomo_binary(version)
        archive = gzip.compress(member)
        archive_digest = hashlib.sha256(archive).hexdigest()
        self.serve(LATEST, f"{TAG_BASE}/{tag}")
        self.serve(f"{TAG_BASE.replace('/tag', '')}/expanded_assets/{tag}",
                   listing(tag, {name: digest or archive_digest}))
        self.serve(asset, archive)
        return asset, archive_digest, hashlib.sha256(member).hexdigest()

    def wrong_target(self, version):
        """A publisher page that carries only another target's asset."""
        tag = f"v{version}"
        name = f"mihomo-linux-arm64-v{version}.gz"
        archive = gzip.compress(mihomo_binary(version))
        self.serve(LATEST, f"{TAG_BASE}/{tag}")
        self.serve(f"{TAG_BASE.replace('/tag', '')}/expanded_assets/{tag}",
                   listing(tag, {name: hashlib.sha256(archive).hexdigest()}))
        self.serve(f"{ASSET_BASE}/{tag}/{name}", archive)

    def requests(self):
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()


class ProxyReleaseHarness:
    """A public-adapter home with local provider metadata and artifacts."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-mihomo-releases-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        shutil.copytree(SOURCE, self.source,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", ".scratch"))
        # The public adapter keeps its stage handlers; only the stages that
        # are not under test are replaced, as the dispatcher fixture does.
        # Keep an unmodified adapter for the common-stage tests below.
        shutil.copy2(self.source / "deployment/installers.sh",
                     self.source / "deployment/installers-common.sh")
        with (self.source / "deployment/installers.sh").open("a") as adapter:
            adapter.write("""
install_managers() { :; }
apply_source() { :; }
prepare_skill_library() { :; }
deploy_agent_payload() { :; }
prune_managed_skills() { :; }
deploy_client_settings() { :; }
deploy_macos_config() { :; }
install_installer_tools() { :; }
install_common() { :; }
install_agents() { :; }
prepare_shell() { :; }
validate_skill_catalog() { :; }
validate_client_settings() { :; }
validate_agent_payload() { :; }
validate_macos_config() { :; }
validate_proxy_destinations() { :; }
deploy_proxy_ensure() { :; }
deploy_proxy_env_on() { :; }
deploy_proxy_env_off() { :; }
refresh_proxy_profile() { :; }
""")
        fixture = self.root / "fixture"
        self.fixture = ReleaseFixture(fixture)
        with (self.source / "deployment/releases.sh").open("a") as seam:
            seam.write("""
release_fixture_key() { printf '%s' "$1" | sha256sum | cut -d' ' -f1; }
release_fixture_path() { printf '%s/files/%s' "$DOTFILES_FIXTURE_RELEASES" "$(release_fixture_key "$1")"; }
release_fixture_note() { printf '%s\\n' "$1" >> "$DOTFILES_FIXTURE_LOG"; }
release_fetch_redirect() {
    release_fixture_note "$1"
    [ -f "$(release_fixture_path "$1")" ] || return 22
    cat "$(release_fixture_path "$1")"
}
release_fetch_text() {
    release_fixture_note "$1"
    [ -f "$(release_fixture_path "$1")" ] || return 22
    cat "$(release_fixture_path "$1")"
}
release_download() {
    release_fixture_note "$1"
    [ -f "$(release_fixture_path "$1")" ] || return 22
    cp "$(release_fixture_path "$1")" "$2"
}
""")
        self.home = self.root / "home"
        self.env = os.environ.copy()
        for name in tuple(self.env):
            if name.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "ATUIN_", "UV_", "MIHOMO_")):
                self.env.pop(name)
        self.env.update(
            HOME=str(self.root / "caller"),
            DOTFILES_FIXTURE_RELEASES=str(fixture),
            DOTFILES_FIXTURE_LOG=str(self.fixture.log),
            DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"),
            DOTFILES_CHEZMOI_BIN="/bin/true",
            DEPLOY_PROXY_CATALOG_SOURCE=str(self.root / "no-source-subscriptions.tsv"),
            TMPDIR=str(self.root / "tmp"),
        )
        (self.root / "caller").mkdir()
        (self.root / "tmp").mkdir()
        # No case may fall through to the real network: the seam's fetch
        # boundary is replaced with the fixture, and an accidental curl is a
        # loud failure instead of a request to GitHub.
        guard = self.root / "guards"
        guard.mkdir()
        (guard / "curl").write_text('#!/bin/sh\nprintf "unexpected network request: %s\\n" "$*" >&2\nexit 91\n')
        (guard / "curl").chmod(0o755)
        self.env["PATH"] = f"{guard}:{self.env['PATH']}"

    def deploy(self, *arguments):
        command = ["bash", str(self.source / "bootstrap.sh"), "--home", str(self.home),
                   "--source", str(self.source), "--platform", "linux", "--arch", "x86_64",
                   "--proxy", "--no-magpie", *arguments]
        return subprocess.run(command, env=self.env, cwd=self.source,
                              capture_output=True, text=True, timeout=180)

    def plan(self, *arguments):
        result = self.deploy("--plan", *arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def record(self):
        path = self.home / ".local/state/dotfiles/installations.tsv"
        if not path.exists():
            return None
        rows = [line.split("|") for line in path.read_text().splitlines()
                if line and not line.startswith("#")]
        row = next((fields for fields in rows if fields[0] == "mihomo"), None)
        if row is None:
            return None
        self.assertEqual(len(row), 9, row)
        return dict(zip(("component", "provider", "target", "version", "artifact",
                         "evidence", "probe", "accepted", "leaf"), row))

    def installed_version(self):
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        if not binary.exists():
            return None
        result = subprocess.run([str(binary), "-v"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        match = re.search(r"\bv([0-9]+(?:\.[0-9]+)*)\b", result.stdout)
        return match.group(1) if match else None

    def run_proxy(self, body):
        script = self.root / "proxy.sh"
        script.write_text(
            "set -eo pipefail\n"
            f"DEPLOY_SOURCE='{self.source}'\n"
            "DEPLOY_PLATFORM=linux\nDEPLOY_ARCH=x86_64\n"
            f"export HOME='{self.home}'\n"
            f"export XDG_CACHE_HOME='{self.home}/.cache' TMPDIR='{self.root}/tmp'\n"
            "fail() { echo \"$*\" >&2; exit 1; }\n"
            f"source '{self.source}/deployment/installer.sh'\n"
            f"source '{self.source}/deployment/managers.sh'\n"
            f"source '{self.source}/deployment/releases.sh'\n"
            f"source '{self.source}/deployment/payload.sh'\n"
            f"source '{self.source}/deployment/proxy.sh'\n"
            + body,
            encoding="utf-8")
        return subprocess.run(["/bin/bash", str(script)], env=self.env,
                              capture_output=True, text=True, timeout=120)

    def run_common(self, body):
        # Exercise the real common-stage handler while replacing unrelated
        # package operations. The empty Pixi catalog isolates the native
        # common binary, and all release traffic stays in the local fixture.
        (self.source / "deployment/common-tools.tsv").write_text(
            "# Native common-tool fixture; no Pixi environments.\n")
        (self.source / "deployment/installer-tools.tsv").write_text(
            "# Native common-tool fixture; no installer environments.\n")
        return self.run_proxy(
            "CLI_BUNDLES_SET=false CLI_AGENTS_SET=false\n"
            f"source '{self.source}/deployment/installers-common.sh'\n"
            "DEPLOY_PIXI=/usr/bin/true\n"
            "export XDG_CONFIG_HOME=\"$HOME/.config\" XDG_STATE_HOME=\"$HOME/.local/state\"\n"
            "export PIXI_HOME=\"$HOME/.pixi\" DOTFILES_COMMON_BIN=\"$HOME/.pixi/bin\"\n"
            "prepare_pixi_concurrency() { :; }\n"
            "common_python_spec() { printf 'python==3.13.0'; }\n"
            "deploy_version_overrides() { :; }\n"
            "installer_expose_common() { :; }\n"
            "install_rustup() { :; }\n"
            "verify_bundle_exposure() { :; }\n"
            "mkdir -p \"$HOME/.local/bin\"\n" + body)

    def remove_fixture(self):
        empty = self.root / "empty"
        empty.mkdir(exist_ok=True)
        self.env["DOTFILES_FIXTURE_RELEASES"] = str(empty)
        if self.fixture.log.exists():
            self.fixture.log.unlink()

    def write_legacy(self, version=HISTORICAL_VERSION):
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        binary.parent.mkdir(parents=True, exist_ok=True)
        member = mihomo_binary(version)
        binary.write_bytes(member)
        binary.chmod(0o755)
        archive = gzip.compress(member)
        archive_digest = hashlib.sha256(archive).hexdigest()
        member_digest = hashlib.sha256(member).hexdigest()
        url = f"{ASSET_BASE}/v{version}/mihomo-linux-amd64-compatible-v{version}.gz"
        (self.source / "deployment/release-adoption.tsv").write_text(
            "# component|target|version|archive|member|reason\n"
            f"mihomo|{TARGET}|{version}|{archive_digest}|{member_digest}|"
            f"the pre-record Mihomo installation {url}\n")
        self.fixture.serve(url, archive)
        return binary, archive_digest, member_digest, url

    def write_publication_journal(self, previous, candidate, suffix="abc123"):
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        backup = binary.parent / f".mihomo-previous.{suffix}"
        journal = binary.parent / f".mihomo-publish.{suffix}"
        os.link(binary, backup)
        journal.write_text(
            f"previous={previous}\n"
            f"candidate={candidate}\n"
            f"backup={backup}\n")
        return backup, journal

    def use_v1_policy_asset(self):
        catalog = self.source / "deployment/releases.tsv"
        catalog.write_text(catalog.read_text().replace(
            "mihomo-linux-amd64-compatible-v{version}.gz",
            "mihomo-linux-amd64-v1-v{version}.gz", 1))


class CommonBinaryTests(ProxyReleaseHarness, unittest.TestCase):
    def test_common_install_exposes_the_binary_without_configuring_a_proxy(self):
        asset, _, _ = self.fixture.release("9.9.9")
        result = self.run_common("install_common\ninstaller_retire_common_launchers\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: accepted 9.9.9 (github-listing)", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        launcher = self.home / ".local/bin/mihomo"
        self.assertTrue(launcher.is_file())
        self.assertFalse(launcher.is_symlink())
        self.assertTrue(launcher.stat().st_mode & 0o111)
        launched = subprocess.run([str(launcher), "-v"], capture_output=True, text=True)
        self.assertEqual(launched.returncode, 0, launched.stderr)
        self.assertIn("v9.9.9", launched.stdout)
        self.assertEqual(self.record()["artifact"], asset)
        root = self.home / ".local/share/mihomo"
        self.assertFalse((root / "subscription-url").exists())
        self.assertFalse((root / "profiles/config.yaml").exists())
        self.assertFalse((root / "run").exists())

    def test_common_and_proxy_stages_reuse_the_accepted_release(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.run_common("install_common\n").returncode, 0)
        self.fixture.release("9.9.10")
        self.fixture.log.unlink()
        result = self.run_common(
            "install_common\n"
            "refresh_proxy_profile() { touch \"$HOME/profile-refreshed\"; }\n"
            "install_proxy\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("reusing the accepted installation 9.9.9"), 2)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.fixture.requests(), [])
        self.assertTrue((self.home / "profile-refreshed").exists())


class ColdAndWarmTests(ProxyReleaseHarness, unittest.TestCase):
    def test_cold_install_resolves_verifies_probes_and_records_the_release(self):
        self.assertEqual(self.plan()["proxy"], True)
        asset, archive_digest, member_digest = self.fixture.release("9.9.9")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: accepted 9.9.9 (github-listing)", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        row = self.record()
        self.assertEqual(row["component"], "mihomo")
        self.assertEqual(row["provider"], "github-listing")
        self.assertEqual(row["target"], TARGET)
        self.assertEqual(row["version"], "9.9.9")
        self.assertEqual(row["artifact"], asset)
        self.assertIn(f"sha256:{archive_digest}@", row["evidence"])
        self.assertEqual(row["probe"], "v9.9.9")
        self.assertRegex(row["accepted"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(row["leaf"], member_digest)
        # Two different facts: the archive the publisher signed and the
        # decompressed member that was installed.
        self.assertNotEqual(row["leaf"], archive_digest)
        self.assertEqual(sorted(self.fixture.requests()),
                         sorted(cold_requests("9.9.9", asset)))

    def test_warm_apply_reuses_the_accepted_installation_without_a_request(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        self.remove_fixture()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: reusing the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.fixture.requests(), [])
        self.assertEqual(self.record()["version"], "9.9.9")
        self.assertEqual(self.plan()["proxy"], True)

class VerificationFailureTests(ProxyReleaseHarness, unittest.TestCase):
    def test_a_wrong_publisher_digest_fails_before_publication(self):
        self.fixture.release("9.9.9", digest="0" * 64)
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("mihomo digest mismatch", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertIsNone(self.record())

    def test_missing_metadata_reports_unavailable_and_installs_nothing(self):
        # The stable tag exists, but the publisher listing carries no digest
        # for this target's exact asset.
        self.fixture.wrong_target("9.9.9")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot verify a mihomo 9.9.9 release", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertIsNone(self.record())

    def test_a_wrong_target_row_is_reported_and_installs_nothing(self):
        catalog = self.source / "deployment/releases.tsv"
        catalog.write_text("".join(
            line + "\n" for line in catalog.read_text().splitlines()
            if not line.startswith(f"mihomo|github-listing|{TARGET}|")))
        self.fixture.release("9.9.9")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"the release policy has no {TARGET} row", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertIsNone(self.record())
        self.assertEqual(self.fixture.requests(), [])

    def test_an_artifact_that_reports_another_version_is_not_published(self):
        asset = f"{ASSET_BASE}/v9.9.9/mihomo-linux-amd64-compatible-v9.9.9.gz"
        archive = gzip.compress(mihomo_binary("9.9.8"))
        tag = "v9.9.9"
        self.fixture.serve(LATEST, f"{TAG_BASE}/{tag}")
        self.fixture.serve(f"{EXPANDED}/{tag}",
                           listing(tag, {asset.rsplit("/", 1)[1]: hashlib.sha256(archive).hexdigest()}))
        self.fixture.serve(asset, archive)
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not report that version", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertIsNone(self.record())


class RepairAndUpdateTests(ProxyReleaseHarness, unittest.TestCase):
    def test_a_missing_accepted_binary_is_repaired_offline_from_its_cached_archive(self):
        asset, archive_digest, member_digest = self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        (self.home / ".local/share/mihomo/bin/mihomo").unlink()
        self.remove_fixture()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: repaired the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.fixture.requests(), [])
        row = self.record()
        self.assertEqual(row["artifact"], asset)
        self.assertEqual(row["leaf"], member_digest)
        self.assertIn(f"sha256:{archive_digest}@", row["evidence"])

    def test_a_missing_accepted_binary_is_repaired_from_its_recorded_artifact(self):
        asset, _, member_digest = self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        (self.home / ".cache/dotfiles/mihomo/mihomo-9.9.9-linux-x86_64.gz").unlink()
        (self.home / ".local/share/mihomo/bin/mihomo").unlink()
        self.fixture.log.unlink()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: repaired the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.fixture.requests(), [asset])
        self.assertEqual(self.record()["leaf"], member_digest)

    def test_an_explicit_update_advances_only_a_strictly_newer_release(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        asset, _, _ = self.fixture.release("9.9.10")
        self.fixture.log.unlink()
        result = self.deploy("--release-update", "mihomo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: accepted 9.9.10", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.10")
        self.assertEqual(self.record()["version"], "9.9.10")
        self.assertEqual(sorted(self.fixture.requests()),
                         sorted(cold_requests("9.9.10", asset)))
        # The same version is not an advance: a second explicit update
        # resolves the stable channel once and keeps the accepted bytes.
        self.fixture.log.unlink()
        result = self.deploy("--release-update", "mihomo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("reusing the accepted installation 9.9.10", result.stdout)
        self.assertEqual(self.fixture.requests(), [LATEST])

    def test_an_explicit_update_preserves_a_newer_accepted_release(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        self.fixture.release("9.9.8")
        before = self.record()
        result = self.deploy("--release-update", "mihomo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the accepted installation 9.9.9 is preserved", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.record(), before)

    def test_a_failed_update_preserves_the_previous_installation_and_record(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        self.fixture.release("9.9.10", digest="1" * 64)
        result = self.deploy("--release-update", "mihomo")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("mihomo digest mismatch", result.stderr)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.record(), before)

    def test_only_the_selected_handler_mode_advances_the_accepted_release(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        self.fixture.release("9.9.10")
        self.fixture.log.unlink()
        # The ordinary route consumer keeps the accepted identity even when
        # the process carries a Mihomo update selection.
        ordinary = self.run_proxy(
            "RELEASE_UPDATE=mihomo\n"
            "install_proxy_binary ordinary\n")
        self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
        self.assertIn("reusing the accepted installation 9.9.9", ordinary.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.fixture.requests(), [])
        # The named install stage is the one owner that may advance it.
        selected = self.run_proxy(
            "RELEASE_UPDATE=mihomo\n"
            "install_proxy_binary selected\n")
        self.assertEqual(selected.returncode, 0, selected.stderr)
        self.assertIn("accepted 9.9.10", selected.stdout)
        self.assertEqual(self.installed_version(), "9.9.10")
        self.assertEqual(self.record()["version"], "9.9.10")

    def test_the_release_update_table_dispatches_the_named_install_stage(self):
        # The table is the one owner of which components this adapter can
        # advance and of the routing an update borrows. A row that falls back
        # to pending would shadow the implementation this branch carries.
        rows = {}
        for line in (self.source / "deployment/release-updates.tsv").read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            rows[fields[0]] = fields
        row = rows["mihomo"]
        self.assertEqual(row[1], "linux,macos,wsl")
        self.assertEqual(row[2], "proxy")
        self.assertEqual(row[3], "install-proxy")
        self.assertEqual(row[4], "proxy_release_update")
        self.assertEqual(row[5], "scoped")
        self.assertTrue(row[6], "the row must explain itself")

    def test_a_failed_receipt_write_restores_the_previous_binary(self):
        if os.geteuid() == 0:
            self.skipTest("root bypasses the read-only receipt directory")
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        state = self.home / ".local/state/dotfiles"
        self.fixture.release("9.9.10")
        state.chmod(0o500)
        self.addCleanup(lambda: state.exists() and state.chmod(0o700))
        result = self.deploy("--release-update", "mihomo")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot stage the installation record", result.stderr)
        self.assertIn("the previous installation is preserved", result.stderr)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.record(), before)

    def test_an_interrupted_replacement_is_restored_from_its_journal_offline(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        row = self.record()
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        backup, journal = self.write_publication_journal(row["leaf"], "c" * 64)
        binary.unlink()
        self.remove_fixture()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: reusing the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertFalse(backup.exists())
        self.assertFalse(journal.exists())
        self.assertEqual(self.fixture.requests(), [])

    def test_an_unaccepted_candidate_is_replaced_by_its_journaled_previous_bytes(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        row = self.record()
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        backup, journal = self.write_publication_journal(row["leaf"], "c" * 64)
        # Replace the directory entry, not the inode: the backup is a hardlink
        # to the accepted bytes and must keep them.
        binary.unlink()
        binary.write_bytes(mihomo_binary("9.9.8"))
        binary.chmod(0o755)
        self.remove_fixture()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: reusing the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertFalse(backup.exists())
        self.assertFalse(journal.exists())

    def test_a_journal_that_already_names_the_candidate_only_cleans_up(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        row = self.record()
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        backup, journal = self.write_publication_journal("d" * 64, row["leaf"], "def456")
        self.remove_fixture()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: reusing the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertFalse(backup.exists())
        self.assertFalse(journal.exists())

    def test_a_personal_backup_like_file_without_a_journal_is_not_consumed(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        row = self.record()
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        personal = binary.parent / ".mihomo-previous.mine"
        os.link(binary, personal)
        binary.unlink()
        self.remove_fixture()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: repaired the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertTrue(personal.exists(), "a personal backup-like file was consumed")
        self.assertEqual(hashlib.sha256(personal.read_bytes()).hexdigest(), row["leaf"])

    def test_a_symlinked_cache_is_refused_before_it_is_read(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        cache = self.home / ".cache/dotfiles/mihomo/mihomo-9.9.9-linux-x86_64.gz"
        victim = self.root / "personal-cache.gz"
        victim.write_bytes(b"personal data")
        cache.unlink()
        cache.symlink_to(victim)
        (self.home / ".local/share/mihomo/bin/mihomo").unlink()
        self.remove_fixture()
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed proxy path is a symlink", result.stderr)
        self.assertEqual(victim.read_bytes(), b"personal data")
        self.assertIsNone(self.installed_version())


class HistoricalMigrationTests(ProxyReleaseHarness, unittest.TestCase):
    def test_a_proven_legacy_installation_is_adopted_without_a_request(self):
        binary, archive_digest, member_digest, url = self.write_legacy()
        self.remove_fixture()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: adopted the proven managed installation 1.19.29", result.stdout)
        self.assertEqual(self.fixture.requests(), [])
        row = self.record()
        self.assertEqual(row["provider"], "adopted")
        self.assertEqual(row["version"], HISTORICAL_VERSION)
        self.assertEqual(row["artifact"], url)
        self.assertEqual(row["evidence"], f"sha256:{archive_digest}@{url}")
        self.assertEqual(row["leaf"], member_digest)
        self.assertNotEqual(row["evidence"].split(":", 1)[1].split("@", 1)[0], row["leaf"])
        self.assertEqual(binary.read_bytes(), mihomo_binary(HISTORICAL_VERSION))

    def test_a_legacy_repair_uses_its_historical_archive_not_the_current_v1_asset(self):
        binary, archive_digest, member_digest, url = self.write_legacy()
        self.assertEqual(self.deploy().returncode, 0)
        self.use_v1_policy_asset()
        binary.unlink()
        if self.fixture.log.exists():
            self.fixture.log.unlink()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mihomo: repaired the accepted installation 1.19.29", result.stdout)
        self.assertEqual(self.installed_version(), HISTORICAL_VERSION)
        self.assertEqual(self.fixture.requests(), [url])
        self.assertNotIn("mihomo-linux-amd64-v1-v1.19.29.gz", "\n".join(self.fixture.requests()))
        row = self.record()
        self.assertEqual(row["provider"], "adopted")
        self.assertEqual(row["artifact"], url)
        self.assertEqual(row["evidence"], f"sha256:{archive_digest}@{url}")
        self.assertEqual(row["leaf"], member_digest)

    def test_a_receipt_with_an_arbitrary_artifact_url_is_refused(self):
        _, archive_digest, _, _ = self.write_legacy()
        self.assertEqual(self.deploy().returncode, 0)
        path = self.home / ".local/state/dotfiles/installations.tsv"
        fields = next(line.split("|") for line in path.read_text().splitlines()
                      if line.startswith("mihomo|"))
        digest = fields[5].split("@", 1)[0]
        fields[4] = "https://example.invalid/arbitrary.gz"
        fields[5] = f"{digest}@https://example.invalid/arbitrary.gz"
        path.write_text("# header\n" + "|".join(fields) + "\n")
        (self.home / ".local/share/mihomo/bin/mihomo").unlink()
        self.remove_fixture()
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no longer matches the release policy", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertEqual(self.fixture.requests(), [])
        self.assertIn(archive_digest, path.read_text())


class ManagedOwnershipTests(ProxyReleaseHarness, unittest.TestCase):
    def test_an_unproven_device_file_is_preserved_and_never_run(self):
        marker = self.root / "device-file-ran"
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text(f'#!/bin/sh\n: > {marker}\nprintf "Mihomo Meta v9.9.9\\n"\n')
        binary.chmod(0o755)
        original = binary.read_bytes()
        self.fixture.release("9.9.10")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot prove occupies the managed path", result.stderr)
        self.assertEqual(binary.read_bytes(), original)
        self.assertFalse(marker.exists(), "an unproven device file was executed")
        self.assertIsNone(self.record())

    def test_a_directory_at_the_managed_path_is_preserved(self):
        binary = self.home / ".local/share/mihomo/bin/mihomo"
        binary.mkdir(parents=True)
        (binary / "device-file").write_text("user data\n")
        self.fixture.release("9.9.9")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed destination is not a regular file", result.stderr)
        self.assertEqual((binary / "device-file").read_text(), "user data\n")
        self.assertIsNone(self.record())

    def test_the_device_owned_releases_tree_and_its_symlinks_are_untouched(self):
        releases = self.home / ".local/share/mihomo/releases/legacy/bin"
        releases.mkdir(parents=True)
        (releases / "python").symlink_to("/bin/sh")
        (self.home / ".local/share/mihomo/releases/note.txt").write_text("device data\n")
        self.fixture.release("9.9.9")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((releases / "python").is_symlink())
        self.assertEqual(os.readlink(releases / "python"), "/bin/sh")
        self.assertEqual((self.home / ".local/share/mihomo/releases/note.txt").read_text(),
                         "device data\n")

    def test_a_symlinked_managed_root_refuses_the_subscription_write(self):
        victim = self.root / "victim"
        victim.mkdir()
        (victim / "keep.txt").write_text("device data\n")
        (self.home / ".local/share").mkdir(parents=True)
        (self.home / ".local/share/mihomo").symlink_to(victim)
        self.env["MIHOMO_SUBSCRIPTION_URL"] = "https://example.invalid/subscription"
        result = self.run_proxy(
            "deploy_proxy_subscription\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed proxy path is a symlink", result.stderr)
        self.assertFalse((victim / "subscription-url").exists())
        self.assertEqual((victim / "keep.txt").read_text(), "device data\n")

    def test_a_symlinked_managed_root_refuses_the_profile_write(self):
        victim = self.root / "victim"
        (victim / "profiles").mkdir(parents=True)
        (victim / "subscription-url").write_text("https://example.invalid/subscription\n")
        (self.home / ".local/share").mkdir(parents=True)
        (self.home / ".local/share/mihomo").symlink_to(victim)
        result = self.run_proxy(
            "DEPLOY_PROXY_PORT=7895\nDEPLOY_PROXY_CONTROLLER_PORT=9091\n"
            "deploy_proxy_profile\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed proxy path is a symlink", result.stderr)
        self.assertFalse((victim / "profiles/deployment-config.yaml").exists())

    def test_reusing_an_external_proxy_is_read_only_with_a_symlinked_managed_root(self):
        victim = self.root / "victim"
        victim.mkdir()
        (victim / "keep.txt").write_text("device data\n")
        (self.home / ".local/share").mkdir(parents=True)
        (self.home / ".local/share/mihomo").symlink_to(victim)
        result = self.run_proxy(
            'DEPLOY_PROXY_PORTS="7890"\n'
            "deploy_proxy_client_running() { return 1; }\n"
            'deploy_proxy_port_free() { [ "$1" != 7890 ]; }\n'
            "deploy_proxy_answers() { return 0; }\n"
            "deploy_proxy_ensure\n"
            'printf "selected=%s\\n" "$DEPLOY_PROXY_URL"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("selected=http://127.0.0.1:7890", result.stdout)
        self.assertEqual(sorted(path.name for path in victim.iterdir()), ["keep.txt"])

    def run_proxy(self, body):
        return ProxyReleaseHarness.run_proxy(self, body)


if __name__ == "__main__":
    unittest.main()
