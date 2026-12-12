"""Verified release resolution and the accepted-installation record.

The release policy, the provider metadata, and the artifact bytes are local
fixtures here: the test replaces only the seam's three fetch functions, so the
public bootstrap adapter resolves, verifies, installs, and records exactly as
it does on a device. Nothing in this module reaches the network.
"""
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import unittest

SOURCE = Path(__file__).resolve().parents[1]
PIXI_TARGET = "x86_64-unknown-linux-musl"
LATEST = "https://github.com/prefix-dev/pixi/releases/latest"


def pixi_archive(version, machine="x86_64"):
    """A tar.gz whose pixi reports the given version."""
    payload = f'#!/bin/sh\n[ "$1" = --version ] && printf "pixi {version}\\n"\n'.encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        info = tarfile.TarInfo("pixi")
        info.size = len(payload)
        info.mode = 0o755
        archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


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

    def release(self, version, tag=None):
        tag = tag or f"v{version}"
        asset = (f"https://github.com/prefix-dev/pixi/releases/download/{tag}/"
                 f"pixi-{PIXI_TARGET}.tar.gz")
        archive = pixi_archive(version)
        self.serve(LATEST, f"https://github.com/prefix-dev/pixi/releases/tag/{tag}")
        self.serve(asset, archive)
        self.serve(asset + ".sha256",
                   f"{hashlib.sha256(archive).hexdigest()}  {asset.rsplit('/', 1)[1]}\n")
        return asset, hashlib.sha256(archive).hexdigest()

    def requests(self):
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()


class ReleaseHarness:
    """A public-adapter home with local provider metadata and artifacts."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-releases-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        shutil.copytree(SOURCE, self.source,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", ".scratch"))
        # The public adapter keeps its stage handlers; only the stages that
        # are not under test are replaced, as the dispatcher fixture does. A
        # replaced handler records its call, so a test can prove a step did
        # not run, and the route setup is recorded for the same reason.
        with (self.source / "deployment/installers.sh").open("a") as adapter:
            adapter.write("""
unrelated() { printf '%s\\n' "$1" >> "$DOTFILES_FIXTURE_STAGE_LOG"; }
apply_source() { unrelated apply_source; }
prepare_skill_library() { unrelated prepare_skill_library; }
deploy_agent_payload() { unrelated deploy_agent_payload; }
prune_managed_skills() { unrelated prune_managed_skills; }
deploy_client_settings() { unrelated deploy_client_settings; }
deploy_macos_config() { unrelated deploy_macos_config; }
install_installer_tools() { unrelated install_installer_tools; }
install_common() { unrelated install_common; }
install_agents() { unrelated install_agents; }
prepare_shell() { unrelated prepare_shell; }
validate_client_settings() { unrelated validate_client_settings; }
validate_agent_payload() { unrelated validate_agent_payload; }
validate_macos_config() { unrelated validate_macos_config; }
validate_proxy_destinations() { unrelated validate_proxy_destinations; }
deploy_proxy_ensure() { printf '%s\\n' "$DEPLOY_STEP" >> "$DOTFILES_FIXTURE_ROUTE_LOG"; }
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
# The publication window sits between the live rename and the accepted
# receipt, so the fixture can hold the publisher inside the one state an
# ordinary run could read as half-published.
eval "$(declare -f release_accept | sed '1s/^[^ ]* ()/release_accept_fixture_original ()/')"
release_accept() {
    [ -z "${DOTFILES_FIXTURE_ACCEPT_DELAY:-}" ] || sleep "$DOTFILES_FIXTURE_ACCEPT_DELAY"
    release_accept_fixture_original "$@"
}
""")
        self.home = self.root / "home"
        self.env = os.environ.copy()
        for name in tuple(self.env):
            if name.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "ATUIN_", "UV_")):
                self.env.pop(name)
        self.env.update(
            HOME=str(self.root / "caller"),
            DOTFILES_FIXTURE_RELEASES=str(fixture),
            DOTFILES_FIXTURE_LOG=str(self.fixture.log),
            DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"),
            DOTFILES_CHEZMOI_BIN="/bin/true",
            DOTFILES_FIXTURE_STAGE_LOG=str(self.root / "unrelated.log"),
            DOTFILES_FIXTURE_ROUTE_LOG=str(self.root / "route.log"),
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

    def deploy(self, *arguments, env=None):
        command = ["bash", str(self.source / "bootstrap.sh"), "--home", str(self.home),
                   "--source", str(self.source), "--platform", "linux", "--arch", "x86_64",
                   "--no-magpie", *arguments]
        return subprocess.run(command, env=env or self.env, cwd=self.source,
                              capture_output=True, text=True, timeout=180)

    def deploy_defaults(self, *arguments, env=None):
        """The same command without an opt-out of unrelated default steps."""
        command = ["bash", str(self.source / "bootstrap.sh"), "--home", str(self.home),
                   "--source", str(self.source), "--platform", "linux", "--arch", "x86_64",
                   *arguments]
        return subprocess.run(command, env=env or self.env, cwd=self.source,
                              capture_output=True, text=True, timeout=180)

    def plan(self, *arguments):
        result = self.deploy("--plan", *arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def plan_defaults(self, *arguments):
        result = self.deploy_defaults("--plan", *arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def fixture_log(self, name):
        path = self.root / name
        if not path.exists():
            return []
        return path.read_text().splitlines()

    def route_setups(self):
        return self.fixture_log("route.log")

    def unrelated_steps(self):
        return self.fixture_log("unrelated.log")

    def record(self):
        path = self.home / ".local/state/dotfiles/installations.tsv"
        if not path.exists():
            return None
        rows = [line.split("|") for line in path.read_text().splitlines()
                if line and not line.startswith("#")]
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(len(rows[0]), 9, rows[0])
        return dict(zip(("component", "provider", "target", "version", "artifact",
                         "evidence", "probe", "accepted", "leaf"), rows[0]))

    def accepted_version(self):
        """The recorded version, without asserting the record's shape."""
        path = self.home / ".local/state/dotfiles/installations.tsv"
        if not path.exists():
            return None
        rows = [line.split("|") for line in path.read_text().splitlines()
                if line and not line.startswith("#")]
        return rows[0][3] if rows else None

    def installed_version(self):
        binary = self.home / ".pixi/bin/pixi"
        if not binary.exists():
            return None
        result = subprocess.run([str(binary), "--version"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip().split()[1]

    # ------------------------------------------------------------------
    # Cold and warm
    # ------------------------------------------------------------------

    def test_cold_install_resolves_verifies_and_records_the_accepted_release(self):
        self.assertEqual(self.plan()["managers"]["pixi"], "latest")
        asset, digest = self.fixture.release("9.9.9")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed_version(), "9.9.9")
        row = self.record()
        self.assertEqual(row["component"], "pixi")
        self.assertEqual(row["provider"], "github-tag")
        self.assertEqual(row["target"], "linux-x86_64")
        self.assertEqual(row["version"], "9.9.9")
        self.assertEqual(row["artifact"], asset)
        self.assertIn(f"sha256:{digest}@", row["evidence"])
        self.assertEqual(row["probe"], "pixi 9.9.9")
        self.assertRegex(row["accepted"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(sorted(self.fixture.requests()), sorted([LATEST, asset + ".sha256", asset]))
        self.assertEqual(self.plan()["managers"]["pixi"], "9.9.9")

    def test_warm_apply_reuses_the_accepted_installation_without_a_request(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        self.fixture.log.unlink()
        empty = self.root / "no-network"
        empty.mkdir()
        self.env["DOTFILES_FIXTURE_RELEASES"] = str(empty)
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: reusing the accepted installation 9.9.9", result.stdout)
        # plan is offline as well: it reports the accepted identity only.
        self.assertEqual(self.plan()["managers"]["pixi"], "9.9.9")
        self.assertEqual(self.fixture.requests(), [])
        self.assertEqual(self.record()["version"], "9.9.9")

    # ------------------------------------------------------------------
    # Verification failures preserve the device
    # ------------------------------------------------------------------

    def test_a_wrong_digest_fails_before_anything_is_published_or_recorded(self):
        asset = (f"https://github.com/prefix-dev/pixi/releases/download/v9.9.9/"
                 f"pixi-{PIXI_TARGET}.tar.gz")
        self.fixture.serve(LATEST, "https://github.com/prefix-dev/pixi/releases/tag/v9.9.9")
        self.fixture.serve(asset, pixi_archive("9.9.9"))
        self.fixture.serve(asset + ".sha256", f"{'0' * 64}  pixi.tar.gz\n")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertIsNone(self.record())

    def test_missing_trust_evidence_reports_the_component_and_installs_nothing(self):
        asset = (f"https://github.com/prefix-dev/pixi/releases/download/v9.9.9/"
                 f"pixi-{PIXI_TARGET}.tar.gz")
        self.fixture.serve(LATEST, "https://github.com/prefix-dev/pixi/releases/tag/v9.9.9")
        self.fixture.serve(asset, pixi_archive("9.9.9"))
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot resolve or verify a pixi 9.9.9 release", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertIsNone(self.record())

    def test_an_artifact_that_reports_another_version_is_not_published(self):
        # The signed metadata is for one target; the bytes report a version
        # this policy did not select.
        asset = (f"https://github.com/prefix-dev/pixi/releases/download/v9.9.9/"
                 f"pixi-{PIXI_TARGET}.tar.gz")
        wrong = pixi_archive("9.9.8")
        self.fixture.serve(LATEST, "https://github.com/prefix-dev/pixi/releases/tag/v9.9.9")
        self.fixture.serve(asset, wrong)
        self.fixture.serve(asset + ".sha256", f"{hashlib.sha256(wrong).hexdigest()}  pixi\n")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not report 9.9.9", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertIsNone(self.record())

    def test_corrupt_platform_metadata_is_rejected_before_the_plan(self):
        catalog = self.source / "deployment/releases.tsv"
        catalog.write_text(catalog.read_text().replace(
            "pixi|github-tag|linux-x86_64|x86_64-unknown-linux-musl|stable|latest|"
            "https://github.com/prefix-dev/pixi/releases/latest|",
            "pixi|github-tag|linux-x86_64|x86_64-unknown-linux-musl|stable|latest|"
            "http://github.com/prefix-dev/pixi/releases/latest|", 1))
        result = self.deploy("--plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("release channel URL must use HTTPS", result.stderr)
        self.assertFalse(self.home.exists())

    # ------------------------------------------------------------------
    # Accepted repair and the explicit update
    # ------------------------------------------------------------------

    def test_a_missing_accepted_binary_is_repaired_from_the_recorded_artifact(self):
        asset, _ = self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        (self.home / ".pixi/bin/pixi").unlink()
        self.fixture.log.unlink()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: repaired the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.fixture.requests(), [asset])
        self.assertEqual(self.record()["version"], "9.9.9")

    def test_unavailable_accepted_bytes_ask_for_an_explicit_update_and_preserve_state(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        record_before = self.record()
        (self.home / ".pixi/bin/pixi").unlink()
        empty = self.root / "empty"
        empty.mkdir()
        self.env["DOTFILES_FIXTURE_RELEASES"] = str(empty)
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("accepted pixi bytes are unavailable; run --release-update pixi", result.stderr)
        self.assertIsNone(self.installed_version())
        self.assertEqual(self.record(), record_before)

    def test_ordinary_apply_keeps_the_accepted_release_when_upstream_moves(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        self.fixture.release("9.9.10")
        self.fixture.log.unlink()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.fixture.requests(), [])

    def test_an_explicit_update_advances_only_the_named_component(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        asset, digest = self.fixture.release("9.9.10")
        self.fixture.log.unlink()
        plan = self.plan("--release-update", "pixi")
        self.assertEqual(plan["actions"], ["release-update"])
        self.assertEqual(plan["steps"], ["install-managers"])
        self.assertEqual(plan["releases"], ["pixi"])
        self.assertEqual(plan["managers"]["pixi"], "9.9.9")
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dotfiles: release-update: pixi", result.stdout)
        self.assertNotIn("applied linux-workstation", result.stdout)
        self.assertIn("dotfiles: updated pixi", result.stdout)
        self.assertIn("pixi: accepted 9.9.10", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.10")
        row = self.record()
        self.assertEqual(row["version"], "9.9.10")
        self.assertIn(f"sha256:{digest}@", row["evidence"])
        self.assertEqual(sorted(self.fixture.requests()), sorted([LATEST, asset + ".sha256", asset]))

    def test_a_failed_update_preserves_the_previous_installation_and_record(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        # A newer release whose published digest does not match its bytes.
        asset = (f"https://github.com/prefix-dev/pixi/releases/download/v9.9.10/"
                 f"pixi-{PIXI_TARGET}.tar.gz")
        self.fixture.serve(LATEST, "https://github.com/prefix-dev/pixi/releases/tag/v9.9.10")
        self.fixture.serve(asset, pixi_archive("9.9.10"))
        self.fixture.serve(asset + ".sha256", f"{'1' * 64}  pixi\n")
        result = self.deploy("--release-update", "pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.record(), before)

    def test_an_update_does_not_move_the_accepted_installation_backward(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        # The provider's latest pointer moves to an older release.
        self.fixture.release("9.8.0")
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the accepted installation 9.9.9 is preserved", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.record(), before)

    def test_an_equal_release_with_another_spelling_does_not_advance(self):
        # 9.9.9.0 is the same numeric release as 9.9.9, so the provider's
        # pointer is not an advance and the accepted installation stays.
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        self.fixture.release("9.9.9.0")
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the provider points at 9.9.9.0; the accepted installation 9.9.9 is preserved",
                      result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.record(), before)

    def test_an_empty_update_scope_is_refused(self):
        result = self.deploy("--release-update", "")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--release-update requires at least one component", result.stderr)
        self.assertFalse(self.home.exists())

    # ------------------------------------------------------------------
    # The scoped update is its own plan and execution path
    # ------------------------------------------------------------------

    def seeded_update(self, version="9.9.10"):
        """An accepted installation, and the release that should advance it."""
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        self.fixture.release(version)

    def test_a_scoped_update_needs_no_opt_out_of_unrelated_defaults(self):
        self.seeded_update()
        plan = self.plan_defaults("--release-update", "pixi")
        self.assertEqual(plan["releases"], ["pixi"])
        self.assertFalse(plan["magpie"], plan)
        result = self.deploy_defaults("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dotfiles: release-update: pixi", result.stdout)
        self.assertIn("dotfiles: updated pixi", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.10")

    def test_a_scoped_update_plan_writes_nothing_and_starts_no_route(self):
        self.fixture.release("9.9.9")
        plan = self.plan("--release-update", "pixi")
        self.assertEqual(plan["actions"], ["release-update"])
        self.assertEqual(plan["steps"], ["install-managers"])
        self.assertEqual(plan["releases"], ["pixi"])
        self.assertEqual(plan["managers"]["pixi"], "latest")
        self.assertFalse(self.home.exists())
        self.assertEqual(self.fixture.requests(), [])
        self.assertEqual(self.route_setups(), [])

    def test_a_scoped_plan_reports_only_the_selection_its_run_makes(self):
        self.fixture.release("9.9.9")
        plan = self.plan("--release-update", "pixi")
        # The plan describes the run it announces: one command, and no
        # section the update's stage never reads.
        self.assertEqual(plan["tools"], ["pixi"])
        self.assertEqual(plan["agents"], [])
        self.assertEqual(plan["agentPackages"], [])
        self.assertEqual(plan["packages"], [])
        self.assertEqual(plan["bundles"], [])
        self.assertEqual(plan["bundlePackages"], [])
        self.assertEqual(plan["installerTools"], [])
        self.assertEqual(plan["bundlePrerequisites"], {})
        self.assertEqual(plan["overrides"], [])
        self.assertFalse(self.home.exists())

    def test_the_ordinary_plan_still_reports_its_whole_selection(self):
        plan = self.plan()
        self.assertIn("pixi", plan["tools"])
        self.assertIn("rtk", plan["tools"])
        self.assertTrue(plan["agents"])
        self.assertTrue(plan["packages"])

    def test_the_scoped_plan_and_the_step_trace_describe_the_same_run(self):
        self.seeded_update()
        plan = self.plan_defaults("--release-update", "pixi")
        result = self.deploy_defaults("--release-update", "pixi",
                                      env=dict(self.env, DOTFILES_STEP_TRACE="1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        observed = re.findall(r"^dotfiles: step ([a-z.-]+) started$", result.stderr, re.MULTILINE)
        self.assertEqual(observed, plan["steps"])
        self.assertEqual(self.installed_version(), "9.9.10")

    def test_a_scoped_update_ignores_an_unrelated_state_root_alias(self):
        self.seeded_update()
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.home / ".codex").symlink_to(elsewhere)
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed_version(), "9.9.10")
        # An ordinary deployment still refuses the same unrelated alias.
        refused = self.deploy()
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("target state root is a symlink", refused.stderr)

    def test_a_scoped_update_still_refuses_its_own_state_root_alias(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        binary = self.home / ".pixi/bin"
        real = self.home / ".pixi/bin-real"
        binary.rename(real)
        binary.symlink_to(real)
        self.fixture.release("9.9.10")
        result = self.deploy("--release-update", "pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("target state root is a symlink", result.stderr)
        self.assertEqual(self.record(), before)

    def test_a_scoped_update_does_not_read_the_tool_override_file(self):
        self.seeded_update()
        path = self.home / ".config/dotfiles/versions.tsv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("tool|hx|not-a-version|extra\n")
        plan = self.plan_defaults("--release-update", "pixi")
        self.assertEqual(plan["releases"], ["pixi"])
        result = self.deploy_defaults("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed_version(), "9.9.10")
        refused = self.deploy_defaults("--plan")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("invalid version override", refused.stderr)

    def test_a_scoped_update_takes_the_shared_route_setup(self):
        self.seeded_update()
        routes = len(self.route_setups())
        unrelated = self.unrelated_steps()
        self.fixture.log.unlink()
        self.plan("--release-update", "pixi")
        self.assertEqual(self.fixture.requests(), [])
        self.assertEqual(len(self.route_setups()), routes)
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        # The manager stage's network class is the shared routing decision: the
        # scoped update consults the same seam the ordinary install-managers
        # stage does, exactly once, and no unrelated handler runs.
        self.assertEqual(self.route_setups()[routes:], ["install-managers"])
        self.assertEqual(self.unrelated_steps(), unrelated)
        self.assertEqual(self.installed_version(), "9.9.10")

    def test_all_resolves_only_the_components_this_adapter_can_advance(self):
        self.fixture.release("9.9.9")
        plan = self.plan_defaults("--release-update", "all")
        self.assertEqual(plan["releases"], ["pixi"])
        self.assertFalse(plan["magpie"], plan)
        result = self.deploy_defaults("--release-update", "all")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dotfiles: updated pixi", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")

    def test_the_gateway_step_is_a_prerequisite_only_when_selected(self):
        # Selecting the gateway component names its own state, and never the
        # guard of a step this run does not reach.
        result = self.deploy_defaults("--release-update", "magpie")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("magpie: the scoped Magpie release update is not part of this adapter yet",
                      result.stderr)
        self.assertNotIn("simulated or foreign home", result.stderr)
        self.assertFalse(self.home.exists())

    def test_agents_only_cannot_update_the_pixi_manager(self):
        self.fixture.release("9.9.9")
        for mode in ("--agents-only", "--agent-update"):
            with self.subTest(mode=mode):
                argument = [mode] + (["--agents", "kimi"] if mode == "--agent-update" else [])
                result = self.deploy(*argument, "--release-update", "pixi")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("the release update for pixi needs a full run", result.stderr)
                self.assertFalse(self.home.exists())

    def test_a_pending_release_update_names_its_own_reason(self):
        result = self.deploy("--release-update", "chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("chezmoi: the scoped Chezmoi release update is not part of this adapter yet",
                      result.stderr)
        self.assertFalse(self.home.exists())

    def test_a_component_without_this_platform_release_is_refused(self):
        result = self.deploy("--release-update", "bun")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the release update for bun is not available on linux", result.stderr)
        self.assertFalse(self.home.exists())

    def test_an_explicit_update_needs_a_named_component(self):
        result = self.deploy("--release-update", "not-a-release")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown release component in --release-update: not-a-release", result.stderr)
        self.assertFalse(self.home.exists())
        result = self.deploy("--apply-only", "--release-update", "all")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--release-update requires a run that installs managers", result.stderr)


class ListingEvidenceTests(unittest.TestCase):
    """The publisher's expanded asset listing binds one digest to one asset."""

    def digest(self, html, asset=None):
        with tempfile.TemporaryDirectory(prefix="dotfiles-listing-") as temporary:
            root = Path(temporary)
            (root / "page.html").write_text(html)
            harness = root / "harness.sh"
            harness.write_text(
                "set -euo pipefail\n"
                f"DEPLOY_SOURCE='{SOURCE}'\n"
                "fail() { printf 'dotfiles: %s\\n' \"$*\" >&2; exit 1; }\n"
                f"source '{SOURCE}/deployment/releases.sh'\n"
                "release_fetch_text() { cat \"$LISTING_PAGE\"; }\n"
                "RELEASE_ROW_CHANNEL_URL='https://github.com/MetaCubeX/mihomo/releases/latest'\n"
                "RELEASE_RESOLVED_TAG=v1.2.3\n"
                "release_evidence_digest github-listing 1.2.3 1.2.3 linux-amd64 \"$ASSET_URL\"\n",
                encoding="utf-8")
            result = subprocess.run(
                ["/bin/bash", str(harness)],
                env={"PATH": os.environ["PATH"], "LISTING_PAGE": str(root / "page.html"),
                     "ASSET_URL": asset or (
                         "https://github.com/MetaCubeX/mihomo/releases/download/v1.2.3/"
                         "mihomo-linux-amd64-compatible-v1.2.3.gz")},
                capture_output=True, text=True, timeout=60)
        if result.returncode:
            return None, result.stderr
        return result.stdout.strip(), result.stderr

    def page(self, digest, name="mihomo-linux-amd64-compatible-v1.2.3.gz",
             path=None, extra=""):
        path = path or f"MetaCubeX/mihomo/releases/download/v1.2.3/{name}"
        return ("<html><body><ul>"
                f"<li data-view-component=\"true\" class=\"Box-row\"><a href=\"/{path}\">"
                f"<span>{name}</span></a><span>sha256:{digest}</span>"
                f"<clipboard-copy value=\"sha256:{digest}\" "
                f"aria-label=\"Copy to clipboard digest for {name}\"></clipboard-copy></li>"
                f"{extra}</ul></body></html>")

    def test_one_digest_bound_to_the_exact_asset_is_accepted(self):
        digest = "a" * 64
        value, error = self.digest(self.page(digest))
        self.assertEqual(value, digest, error)

    def test_the_exact_asset_tag_wins_over_another_tag_in_the_same_row(self):
        digest = "a" * 64
        other = (f"<clipboard-copy value=\"sha256:{'b' * 64}\" aria-label=\"Copy to clipboard digest for "
                 f"another-asset.gz\"></clipboard-copy>")
        value, error = self.digest(self.page(digest, extra=other))
        self.assertEqual(value, digest, error)

    def test_a_digest_for_another_asset_is_not_bound_to_this_one(self):
        other = self.page("b" * 64, name="other-asset.gz",
                          path="MetaCubeX/mihomo/releases/download/v1.2.3/other-asset.gz")
        value, _ = self.digest(self.page("a" * 64, extra=other))
        self.assertEqual(value, "a" * 64)

    def test_missing_or_contradictory_metadata_fails_closed(self):
        digest = "a" * 64
        cases = {
            "no row": "<html><body><ul></ul></body></html>",
            "no clipboard digest": (f"<li data-view-component=\"true\" class=\"Box-row\">"
                                    f"<a href=\"/MetaCubeX/mihomo/releases/download/v1.2.3/"
                                    f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></a></li>"),
            "two digests in one row": (
                f"<li data-view-component=\"true\" class=\"Box-row\">"
                f"<a href=\"/MetaCubeX/mihomo/releases/download/v1.2.3/"
                f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></a>"
                f"<clipboard-copy value=\"sha256:{digest}\" aria-label=\"Copy to clipboard digest for "
                f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></clipboard-copy>"
                f"<clipboard-copy value=\"sha256:{'c' * 64}\" aria-label=\"Copy to clipboard digest for "
                f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></clipboard-copy></li>"),
            "duplicate row": self.page(digest, extra=self.page(digest)),
            "another repository": self.page(
                digest, path="attacker/mihomo/releases/download/v1.2.3/"
                             "mihomo-linux-amd64-compatible-v1.2.3.gz"),
            "truncated digest": self.page("a" * 12),
            "only another tag in the same row carries a digest": (
                f"<li data-view-component=\"true\" class=\"Box-row\">"
                f"<a href=\"/MetaCubeX/mihomo/releases/download/v1.2.3/"
                f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></a>"
                f"<clipboard-copy value=\"sha256:{digest}\" aria-label=\"Copy to clipboard digest for "
                f"another-asset.gz\"></clipboard-copy>"
                f"<clipboard-copy aria-label=\"Copy to clipboard digest for "
                f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></clipboard-copy></li>"),
            "two clipboard tags for the same asset": (
                f"<li data-view-component=\"true\" class=\"Box-row\">"
                f"<a href=\"/MetaCubeX/mihomo/releases/download/v1.2.3/"
                f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></a>"
                f"<clipboard-copy value=\"sha256:{digest}\" aria-label=\"Copy to clipboard digest for "
                f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></clipboard-copy>"
                f"<clipboard-copy value=\"sha256:{digest}\" aria-label=\"Copy to clipboard digest for "
                f"mihomo-linux-amd64-compatible-v1.2.3.gz\"></clipboard-copy></li>"),
        }
        for label, html in cases.items():
            with self.subTest(case=label):
                value, _ = self.digest(html)
                self.assertIsNone(value)


class VerifiedReleaseTests(ReleaseHarness, unittest.TestCase):
    pass


class ManagedOwnershipTests(ReleaseHarness, unittest.TestCase):
    """Adoption needs proof, and a failed receipt preserves the device."""

    def write_pixi(self, version):
        binary = self.home / ".pixi/bin/pixi"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text(f'#!/bin/sh\n[ "$1" = --version ] && printf "pixi {version}\\n"\n')
        binary.chmod(0o755)
        return binary

    def adoption_row(self, archive, member, version):
        (self.source / "deployment/release-adoption.tsv").write_text(
            "# component|target|version|archive|member|reason\n"
            f"pixi|linux-x86_64|{version}|{archive}|{member}|the pre-record Pixi installation\n")
        return member

    def test_an_unproven_file_at_the_managed_path_is_preserved_and_never_run(self):
        marker = self.root / "device-file-ran"
        binary = self.home / ".pixi/bin/pixi"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text(f'#!/bin/sh\n: > {marker}\nprintf "pixi 9.9.9\\n"\n')
        binary.chmod(0o755)
        original = binary.read_bytes()
        self.fixture.release("9.9.10")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("an installation the deployment cannot prove occupies the managed path", result.stderr)
        self.assertEqual(binary.read_bytes(), original)
        self.assertFalse(marker.exists(), "an unproven device file was executed")
        self.assertIsNone(self.record())

    def test_a_proven_legacy_installation_is_adopted_and_its_first_update_advances(self):
        binary = self.write_pixi("9.9.9")
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        self.adoption_row("a" * 64, digest, "9.9.9")
        empty = self.root / "offline"
        empty.mkdir()
        self.env["DOTFILES_FIXTURE_RELEASES"] = str(empty)
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: adopted the proven managed installation 9.9.9", result.stdout)
        row = self.record()
        self.assertEqual(row["provider"], "adopted")
        self.assertEqual(row["version"], "9.9.9")
        # The receipt carries the archive digest as evidence and the member
        # digest as the installed leaf: two different facts.
        self.assertIn("a" * 64, row["evidence"])
        self.assertNotIn(digest, row["evidence"])
        self.assertEqual(row["leaf"], digest)
        # The first explicit update advances the proven legacy install.
        self.env["DOTFILES_FIXTURE_RELEASES"] = str(self.root / "fixture")
        self.fixture.release("9.9.10")
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed_version(), "9.9.10")
        self.assertEqual(self.record()["provider"], "github-tag")

    def test_an_adopted_release_repairs_from_its_archive_and_then_reuses_offline(self):
        # The full legacy lifecycle: adopt the proven installation, delete it,
        # repair it from the archive its receipt names, then reuse it without
        # a request. A repair that compared the archive with the installed
        # member checksum fails here, which is the defect this covers.
        version = "9.9.9"
        asset = (f"https://github.com/prefix-dev/pixi/releases/download/v{version}/"
                 f"pixi-{PIXI_TARGET}.tar.gz")
        archive = pixi_archive(version)
        archive_digest = hashlib.sha256(archive).hexdigest()
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
            member = package.extractfile("pixi").read()
        member_digest = hashlib.sha256(member).hexdigest()
        self.fixture.serve(asset, archive)
        binary = self.write_pixi(version)
        self.assertEqual(binary.read_bytes(), member)
        self.adoption_row(archive_digest, member_digest, version)
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: adopted the proven managed installation 9.9.9", result.stdout)
        row = self.record()
        self.assertEqual(row["evidence"], f"sha256:{archive_digest}@{asset}")
        self.assertEqual(row["leaf"], member_digest)
        # A fresh binary at the managed path, and the accepted bytes fetched
        # again from the receipt's archive.
        binary.unlink()
        if self.fixture.log.exists():
            self.fixture.log.unlink()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: repaired the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.fixture.requests(), [asset])
        repaired = self.record()
        self.assertEqual(repaired["evidence"], row["evidence"])
        self.assertEqual(repaired["leaf"], member_digest)
        # The repaired installation is reused with no request at all.
        self.fixture.log.unlink()
        empty = self.root / "offline"
        empty.mkdir()
        self.env["DOTFILES_FIXTURE_RELEASES"] = str(empty)
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: reusing the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.fixture.requests(), [])

    def test_a_same_version_replacement_is_repaired_not_reused(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        marker = self.root / "replacement-ran"
        binary = self.home / ".pixi/bin/pixi"
        binary.write_text(
            f'#!/bin/sh\n: > {marker}\n[ "$1" = --version ] && printf "pixi 9.9.9\\n"\n')
        binary.chmod(0o755)
        self.assertNotEqual(hashlib.sha256(binary.read_bytes()).hexdigest(), before["leaf"])
        self.fixture.log.unlink()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: repaired the accepted installation 9.9.9", result.stdout)
        self.assertEqual(hashlib.sha256(binary.read_bytes()).hexdigest(), before["leaf"])
        self.assertEqual(self.record()["leaf"], before["leaf"])
        self.assertFalse(marker.exists(), "the same-version replacement was executed")

    def test_adoption_compares_the_installed_member_not_the_release_archive(self):
        # The archive digest and the extracted member digest differ. The
        # historical table carries both, and only the member digest proves the
        # installed executable.
        archive = pixi_archive("9.9.9")
        archive_digest = hashlib.sha256(archive).hexdigest()
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
            member = package.extractfile("pixi").read()
        member_digest = hashlib.sha256(member).hexdigest()
        self.assertNotEqual(archive_digest, member_digest)
        binary = self.write_pixi("9.9.9")
        self.assertEqual(binary.read_bytes(), member)
        # The archive digest as the member does not prove the installed file.
        self.adoption_row(archive_digest, archive_digest, "9.9.9")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot prove occupies the managed path", result.stderr)
        self.assertIsNone(self.record())
        # The member digest does.
        self.adoption_row(archive_digest, member_digest, "9.9.9")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: adopted the proven managed installation 9.9.9", result.stdout)
        self.assertEqual(self.record()["version"], "9.9.9")
        self.assertEqual(self.record()["evidence"],
                         f"sha256:{archive_digest}@https://github.com/prefix-dev/pixi/"
                         f"releases/download/v9.9.9/pixi-{PIXI_TARGET}.tar.gz")

    def test_the_plan_refuses_a_malformed_receipt(self):
        state = self.home / ".local/state/dotfiles"
        state.mkdir(parents=True)
        (state / "installations.tsv").write_text(
            "# header\npixi|github-tag\n", encoding="utf-8")
        result = self.deploy("--plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("invalid installation record", result.stderr)

    def test_the_plan_refuses_a_receipt_reached_through_a_symlinked_parent(self):
        outside = self.root / "outside"
        outside.mkdir()
        asset = "https://example.invalid/pixi.tar.gz"
        (outside / "installations.tsv").write_text(
            "# header\n"
            f"pixi|github-tag|linux-x86_64|9.9.9|{asset}|"
            f"sha256:{'a' * 64}@{asset}|pixi 9.9.9|2026-01-01T00:00:00Z|{'b' * 64}\n",
            encoding="utf-8")
        (self.home / ".local").mkdir(parents=True)
        (self.home / ".local/state").symlink_to(outside)
        result = self.deploy("--plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("installation state path is a symlink", result.stderr)
        self.assertIn("9.9.9", (outside / "installations.tsv").read_text())

    def test_a_directory_at_the_managed_path_is_never_replaced(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        binary = self.home / ".pixi/bin/pixi"
        binary.unlink()
        binary.mkdir()
        (binary / "device-file").write_text("user data\n")
        self.fixture.release("9.9.10")
        result = self.deploy("--release-update", "pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the managed destination is not a regular file", result.stderr)
        self.assertEqual((binary / "device-file").read_text(), "user data\n")
        self.assertEqual(self.record(), before)

    def receipt_row(self, overrides=None):
        asset = "https://github.com/prefix-dev/pixi/releases/download/v9.9.9/pixi.tar.gz"
        fields = ["pixi", "github-tag", "linux-x86_64", "9.9.9", asset,
                  f"sha256:{'a' * 64}@{asset}", "pixi 9.9.9",
                  "2026-01-01T00:00:00Z", "b" * 64]
        for index, value in (overrides or {}).items():
            fields[index] = value
        return "|".join(fields)

    def write_receipt(self, path, row):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# header\n" + row + "\n", encoding="utf-8")

    def test_the_plan_refuses_a_symlinked_target_home(self):
        real = self.root / "real-home"
        self.write_receipt(real / ".local/state/dotfiles/installations.tsv", self.receipt_row())
        self.home.symlink_to(real)
        result = self.deploy("--plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("the installation record home is a symlink", result.stderr)

    def test_the_plan_refuses_a_receipt_row_with_an_invalid_field(self):
        cases = {
            "version": {3: "wrong version"},
            "evidence": {5: "not-a-digest"},
            "artifact": {4: "http://example.invalid/pixi.tar.gz"},
            "leaf": {8: "not-a-digest"},
            "accepted": {7: "yesterday"},
        }
        for label, overrides in cases.items():
            with self.subTest(case=label):
                path = self.home / ".local/state/dotfiles/installations.tsv"
                self.write_receipt(path, self.receipt_row(overrides))
                result = self.deploy("--plan")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn("invalid installation record", result.stderr)
                path.unlink()

    def test_an_eight_column_receipt_still_reports_its_version(self):
        path = self.home / ".local/state/dotfiles/installations.tsv"
        row = self.receipt_row()
        self.write_receipt(path, "|".join(row.split("|")[:8]))
        result = self.deploy("--plan")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["managers"]["pixi"], "9.9.9")

    # ------------------------------------------------------------------
    # An interrupted publication is finished offline
    # ------------------------------------------------------------------

    def accepted_binary(self):
        return self.home / ".pixi/bin/pixi"

    def go_offline(self):
        empty = self.root / "offline"
        if not empty.exists():
            empty.mkdir()
        self.env["DOTFILES_FIXTURE_RELEASES"] = str(empty)
        if self.fixture.log.exists():
            self.fixture.log.unlink()

    def historical_member(self, version="9.9.9"):
        """The bytes the historical table says were installed once."""
        archive = pixi_archive(version)
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
            member = package.extractfile("pixi").read()
        self.adoption_row(hashlib.sha256(archive).hexdigest(),
                          hashlib.sha256(member).hexdigest(), version)
        return member

    def test_historical_evidence_never_claims_a_live_file_without_a_receipt(self):
        # No accepted receipt exists, so the deployment published nothing here:
        # the live file is the device's, even when a hidden copy matches the
        # historical installation table.
        historical = self.historical_member("9.9.9")
        live = self.write_pixi("9.9.10")
        original = live.read_bytes()
        backup = self.home / ".pixi/bin/.pixi-previous.4242"
        backup.write_bytes(historical)
        backup.chmod(0o755)
        self.go_offline()
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("an installation the deployment cannot prove occupies the managed path",
                      result.stderr)
        self.assertEqual(live.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), historical)
        self.assertIsNone(self.record())

    def test_a_receipt_without_a_leaf_keeps_a_different_accepted_live_release(self):
        # The eight-column receipt names 9.9.10. The historical table names
        # 9.9.9, and a hidden copy matches it, but the recorded version is what
        # the fallback digest has to prove.
        historical = self.historical_member("9.9.9")
        live = self.write_pixi("9.9.10")
        original = live.read_bytes()
        asset = (f"https://github.com/prefix-dev/pixi/releases/download/v9.9.10/"
                 f"pixi-{PIXI_TARGET}.tar.gz")
        self.write_receipt(self.home / ".local/state/dotfiles/installations.tsv",
                           "|".join(["pixi", "github-tag", "linux-x86_64", "9.9.10", asset,
                                     f"sha256:{'a' * 64}@{asset}", "pixi 9.9.10",
                                     "2026-01-01T00:00:00Z"]))
        backup = self.home / ".pixi/bin/.pixi-accepted"
        backup.write_bytes(historical)
        backup.chmod(0o755)
        self.go_offline()
        result = self.deploy()
        # The record proves no leaf, so the deployment cannot call the live
        # file healthy; it asks for its own bytes offline and keeps them both.
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the accepted pixi bytes are unavailable", result.stderr)
        self.assertEqual(live.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), historical)

    def test_recovery_refuses_an_unreadable_record_before_it_writes(self):
        # The receipt path is an alias, so this run cannot read what it
        # recorded. It must stop before recovery can act on a half-read record:
        # the personal live file and the hidden copy both stay as they are.
        historical = self.historical_member("9.9.9")
        live = self.write_pixi("9.9.10")
        original = live.read_bytes()
        backup = self.home / ".pixi/bin/.pixi-previous.4242"
        backup.write_bytes(historical)
        backup.chmod(0o755)
        state = self.home / ".local/state/dotfiles"
        state.mkdir(parents=True)
        (state / "installations.tsv").write_text("# header\n", encoding="utf-8")
        state.rename(self.home / ".local/state/dotfiles.real")
        state.symlink_to(self.home / ".local/state/dotfiles.real")
        self.go_offline()
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installation state path is a symlink", result.stderr)
        self.assertEqual(live.read_bytes(), original,
                         "recovery wrote the live name before the record was read")
        self.assertEqual(backup.read_bytes(), historical)

    # ------------------------------------------------------------------
    # One publication at a time
    # ------------------------------------------------------------------

    def claim_path(self):
        return self.home / ".pixi/bin/.pixi-publish"

    def lock_path(self):
        return self.home / ".pixi/bin/.pixi-publish.flock"

    def wait_for_path(self, path, process, message, timeout=60):
        """Wait for a path a live process is expected to create."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.exists():
                return
            if process.poll() is not None:
                break
            time.sleep(0.05)
        self.fail(message)

    def test_a_publication_and_an_ordinary_run_cannot_overlap(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        self.fixture.release("9.9.10")
        # The fixture holds the publisher between the replacement and its
        # receipt: the window in which a second run could read a half-published
        # installation and write the older bytes back over it.
        publisher = subprocess.Popen(
            ["bash", str(self.source / "bootstrap.sh"), "--home", str(self.home),
             "--source", str(self.source), "--platform", "linux", "--arch", "x86_64",
             "--no-magpie", "--release-update", "pixi"],
            env=dict(self.env, DOTFILES_FIXTURE_ACCEPT_DELAY="3"),
            cwd=self.source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if self.installed_version() == "9.9.10" and self.accepted_version() == "9.9.9":
                    break
                time.sleep(0.1)
            else:
                self.fail("the publisher never reached the publication window")
            result = self.deploy()
        finally:
            output, errors = publisher.communicate(timeout=180)
        self.assertEqual(publisher.returncode, 0, errors)
        self.assertIn("pixi: accepted 9.9.10", output)
        # Both runs report success only when the state they leave agrees.
        self.assertEqual(self.installed_version(), "9.9.10")
        self.assertEqual(self.accepted_version(), "9.9.10")
        row = self.record()
        self.assertEqual(hashlib.sha256(self.accepted_binary().read_bytes()).hexdigest(),
                         row["leaf"])
        # The ordinary run waited for the claim and then reused what the
        # publisher recorded, instead of writing the older bytes back.
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("waiting for another run to finish publishing", result.stderr)
        self.assertIn("pixi: reusing the accepted installation 9.9.10", result.stdout)
        leftovers = sorted(path.name for path in (self.home / ".pixi/bin").iterdir()
                           if path.name.startswith(".pixi-"))
        # The advisory lock file beside the destination is the one entry that
        # stays: a contender that opened a recreated path would lock a
        # different inode and exclude nothing.
        self.assertEqual(leftovers, [".pixi-publish.flock"])

    def test_a_claim_held_by_a_live_run_refuses_the_second_run(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        self.fixture.release("9.9.10")
        # This process holds the destination's advisory lock exactly as a live
        # publication does, so the run has no way to decide the claim is stale.
        with open(self.lock_path(), "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.deploy("--release-update", "pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("waiting for another run to finish publishing", result.stderr)
        self.assertIn("cannot take the managed pixi publication claim", result.stderr)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.record(), before)
        self.assertFalse(self.claim_path().exists(),
                         "a refused run recorded itself as the holder")

    def test_a_claim_left_by_a_killed_run_does_not_block_the_next_publication(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        # A killed run leaves no claim: the kernel releases the advisory lock
        # when the process dies. The holder blocks in a shell builtin, so no
        # surviving child keeps the descriptor open.
        holder = subprocess.Popen(
            ["bash", "-c",
             'exec 9>>"$1" && flock -n 9 && printf "%s\\n" "$$" > "$2" && read -r _',
             "holder", str(self.lock_path()), str(self.claim_path())],
            stdin=subprocess.PIPE)
        try:
            self.wait_for_path(self.claim_path(), holder, "the holder never took the claim")
            holder.kill()
            holder.wait(timeout=60)
        finally:
            if holder.poll() is None:
                holder.kill()
            if holder.stdin is not None:
                holder.stdin.close()
        self.fixture.release("9.9.10")
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed_version(), "9.9.10")
        self.assertFalse(self.claim_path().exists())

    def test_a_contender_delayed_inside_its_attempt_cannot_take_a_live_claim(self):
        """The interleaving that let two runs publish.

        The design this replaces read the record of a dead run and then retired
        it by renaming it, so two contenders that had both read the same dead
        record could retire it twice: the second rename removed the live claim
        the first contender had acquired in between, and both runs published.
        Exclusion is the kernel's now, so a delayed contender waits instead.
        """
        source = self.source / "deployment/releases.sh"
        claim = self.root / "contended"
        gates = self.root / "gates"
        gates.mkdir()
        claim.with_name("contended.flock").write_text("")
        # The record a killed run leaves behind. Nothing reads it to decide.
        claim.write_text("999999\n")
        gate = r'''
set -e
source "$RELEASE_SOURCE"
if [ "$1" = delayed ]; then
    flock() {
        if [ ! -e "$GATES/delayed-ready" ]; then
            : > "$GATES/delayed-ready"
            while [ ! -e "$GATES/proceed" ]; do sleep 0.05; done
        fi
        command flock "$@"
    }
fi
release_lock_acquire "$CLAIM" 30 || exit 3
printf '%s\n' "$$" > "$GATES/$1-acquired"
while [ ! -e "$GATES/done-$1" ]; do sleep 0.05; done
release_lock_release "$CLAIM"
'''
        env = dict(os.environ, RELEASE_SOURCE=str(source), CLAIM=str(claim), GATES=str(gates))
        delayed = subprocess.Popen(["bash", "-c", gate, "gate", "delayed"], env=env)
        first = subprocess.Popen(["bash", "-c", gate, "gate", "first"], env=env)
        try:
            self.wait_for_path(gates / "first-acquired", first,
                               "the first contender never acquired the claim")
            self.wait_for_path(gates / "delayed-ready", delayed,
                               "the delayed contender never reached its attempt")
            (gates / "proceed").touch()
            # The delayed contender now attempts the claim the first one holds.
            time.sleep(1.0)
            self.assertFalse((gates / "delayed-acquired").exists(),
                             "a delayed contender took a live claim")
            self.assertEqual(claim.read_text().strip(), str(first.pid),
                             "a delayed contender replaced the live record")
            (gates / "done-first").touch()
            self.wait_for_path(gates / "delayed-acquired", delayed,
                               "the delayed contender never acquired the freed claim")
        finally:
            for name in ("done-first", "done-delayed"):
                (gates / name).touch()
            for process in (delayed, first):
                try:
                    process.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    process.kill()
        self.assertEqual(first.returncode, 0)
        self.assertEqual(delayed.returncode, 0)

    def test_concurrent_runs_never_overlap_a_publication(self):
        """Six runs that publish at once take the claim one at a time."""
        source = self.source / "deployment/releases.sh"
        claim = self.root / "stress"
        events = self.root / "events.log"
        claim.with_name("stress.flock").write_text("")
        gate = r'''
set -e
source "$RELEASE_SOURCE"
release_lock_acquire "$CLAIM" 60 || exit 3
printf 'start %s\n' "$$" >> "$EVENTS"
sleep 0.2
printf 'end %s\n' "$$" >> "$EVENTS"
release_lock_release "$CLAIM"
'''
        env = dict(os.environ, RELEASE_SOURCE=str(source), CLAIM=str(claim), EVENTS=str(events))
        runs = [subprocess.Popen(["bash", "-c", gate, "gate"], env=env) for _ in range(6)]
        for run in runs:
            self.assertEqual(run.wait(timeout=180), 0)
        holder = None
        for line in events.read_text().splitlines():
            kind, pid = line.split()
            if kind == "start":
                self.assertIsNone(holder, f"two runs held the claim at once: {holder} and {pid}")
                holder = pid
            else:
                self.assertEqual(holder, pid, "a run released a claim it did not hold")
                holder = None
        self.assertIsNone(holder, "a run never released its claim")

    def test_the_zsh_helper_holds_the_claim_for_its_run(self):
        """A host without flock holds the same lock through a zsh helper."""
        if shutil.which("zsh") is None:
            self.skipTest("this host has no zsh")
        module = subprocess.run(["zsh", "-c", "zmodload zsh/system"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if module.returncode != 0:
            self.skipTest("this host has no zsh/system module")
        source = self.source / "deployment/releases.sh"
        claim = self.root / "helper"
        gates = self.root / "helper-gates"
        gates.mkdir()
        claim.with_name("helper.flock").write_text("")
        gate = r'''
set -e
source "$RELEASE_SOURCE"
release_lock_acquire_zsh "$CLAIM" 2 || exit 3
printf '%s\n' "$$" > "$GATES/$1-acquired"
while [ ! -e "$GATES/done-$1" ]; do sleep 0.05; done
release_lock_release "$CLAIM"
'''
        env = dict(os.environ, RELEASE_SOURCE=str(source), CLAIM=str(claim), GATES=str(gates))
        holder = subprocess.Popen(["bash", "-c", gate, "gate", "holder"], env=env)
        try:
            self.wait_for_path(gates / "holder-acquired", holder,
                               "the helper never held the claim")
            refused = subprocess.run(["bash", "-c", gate, "gate", "second"], env=env, timeout=120)
            self.assertEqual(refused.returncode, 3, "a second run took a held claim")
        finally:
            (gates / "done-holder").touch()
            holder.wait(timeout=120)
        self.assertEqual(holder.returncode, 0)
        # A killed run releases the lock: the helper notices its run is gone.
        killed = subprocess.Popen(["bash", "-c", gate, "gate", "killed"], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.wait_for_path(gates / "killed-acquired", killed,
                           "the helper never held the claim")
        killed.kill()
        try:
            killed.communicate(timeout=5)
        finally:
            killed.wait(timeout=5)
        after = subprocess.Popen(["bash", "-c", gate, "gate", "after"], env=env)
        try:
            self.wait_for_path(gates / "after-acquired", after, "a killed run kept the claim")
        finally:
            (gates / "done-after").touch()
            after.wait(timeout=120)
        self.assertEqual(after.returncode, 0)

    def test_a_publication_that_lost_its_live_name_is_restored_offline(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        # The state a killed publication leaves behind: the live command is
        # gone and the accepted bytes survive under a transaction name.
        backup = self.home / ".pixi/bin/.pixi-previous.4242"
        self.accepted_binary().rename(backup)
        self.go_offline()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restored the accepted installation 9.9.9 after an interrupted publication",
                      result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(hashlib.sha256(self.accepted_binary().read_bytes()).hexdigest(),
                         before["leaf"])
        self.assertEqual(self.record(), before)
        # The digest restores bytes; it never takes the file that carries them.
        self.assertTrue(backup.exists(), "recovery moved the source file away")
        self.assertEqual(self.fixture.requests(), [])

    def test_a_replacement_that_died_before_its_receipt_rolls_back_offline(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        accepted = self.accepted_binary()
        # The killed transaction renamed the replacement over the live name
        # and never wrote its receipt; the accepted bytes wait beside it.
        backup = self.home / ".pixi/bin/.pixi-accepted"
        backup.write_bytes(accepted.read_bytes())
        backup.chmod(0o755)
        accepted.write_text('#!/bin/sh\n[ "$1" = --version ] && printf "pixi 9.9.10\\n"\n')
        accepted.chmod(0o755)
        self.go_offline()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restored the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(hashlib.sha256(accepted.read_bytes()).hexdigest(), before["leaf"])
        self.assertEqual(self.record(), before)
        self.assertTrue(backup.exists(), "recovery moved the source file away")
        self.assertEqual(self.fixture.requests(), [])

    def test_a_backup_the_receipt_does_not_prove_is_preserved_and_never_run(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        marker = self.root / "device-backup-ran"
        backup = self.home / ".pixi/bin/.pixi-accepted"
        backup.write_text(f'#!/bin/sh\n: > {marker}\nprintf "pixi 9.9.9\\n"\n')
        backup.chmod(0o755)
        self.accepted_binary().unlink()
        self.go_offline()
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("accepted pixi bytes are unavailable", result.stderr)
        self.assertTrue(backup.exists(), "a device file at the backup name was removed")
        self.assertFalse(marker.exists(), "an unproven backup was executed")
        self.assertIsNone(self.installed_version())

    def test_an_ordinary_apply_keeps_a_device_file_at_a_backup_name(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        device_files = [self.home / ".pixi/bin/.pixi-accepted",
                        self.home / ".pixi/bin/.pixi-previous.4242"]
        for path in device_files:
            path.write_text("device data\n")
            path.chmod(0o644)
        self.go_offline()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pixi: reusing the accepted installation 9.9.9", result.stdout)
        for path in device_files:
            self.assertEqual(path.read_text(), "device data\n", f"{path.name} was touched")
        self.assertEqual(self.installed_version(), "9.9.9")
        self.assertEqual(self.record(), before)

    def test_a_stale_name_does_not_block_the_next_publication(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        stale = self.home / ".pixi/bin/.pixi-accepted"
        stale.write_text("device data\n")
        stale.chmod(0o644)
        self.fixture.release("9.9.10")
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed_version(), "9.9.10")
        self.assertEqual(stale.read_text(), "device data\n")

    def test_a_successful_publication_leaves_no_transaction_backup(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        self.fixture.release("9.9.10")
        result = self.deploy("--release-update", "pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed_version(), "9.9.10")
        leftovers = sorted(path.name for path in (self.home / ".pixi/bin").iterdir()
                           if path.name.startswith(".pixi-"))
        # The advisory lock file beside the destination is the one entry that
        # stays: a contender that opened a recreated path would lock a
        # different inode and exclude nothing.
        self.assertEqual(leftovers, [".pixi-publish.flock"])

    def test_a_symlinked_receipt_parent_preserves_the_previous_installation(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        before = self.record()
        state = self.home / ".local/state/dotfiles"
        real = self.home / ".local/state/dotfiles.real"
        state.rename(real)
        state.symlink_to(real)
        self.fixture.release("9.9.10")
        result = self.deploy("--release-update", "pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installation state path is a symlink", result.stderr)
        self.assertEqual(self.installed_version(), "9.9.9")
        rows = [line.split("|") for line in (real / "installations.tsv").read_text().splitlines()
                if line and not line.startswith("#")]
        self.assertEqual(rows[0][3], before["version"])
        self.assertEqual(rows[0][5], before["evidence"])
        self.assertEqual(rows[0][8], before["leaf"])

    def test_a_receipt_artifact_outside_the_release_policy_is_refused(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        path = self.home / ".local/state/dotfiles/installations.tsv"
        fields = path.read_text().splitlines()[1].split("|")
        fields[4] = "https://example.invalid/pixi.tar.gz"
        path.write_text("# header\n" + "|".join(fields) + "\n")
        (self.home / ".pixi/bin/pixi").unlink()
        self.fixture.log.unlink()
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no longer matches the release policy", result.stderr)
        self.assertEqual(self.fixture.requests(), [])

    def test_a_receipt_digest_that_is_not_a_sha256_is_refused(self):
        self.fixture.release("9.9.9")
        self.assertEqual(self.deploy().returncode, 0)
        path = self.home / ".local/state/dotfiles/installations.tsv"
        fields = path.read_text().splitlines()[1].split("|")
        fields[5] = "sha256:https://example.invalid/checksums@x"
        path.write_text("# header\n" + "|".join(fields) + "\n")
        (self.home / ".pixi/bin/pixi").unlink()
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid installation record digest", result.stderr)

    def test_policy_checks_each_platform_and_the_shared_probe_before_install(self):
        catalog = self.source / "deployment/releases.tsv"
        original = catalog.read_text().splitlines()
        for field, value, message in ((5, "floor:1.0.0", "version of pixi"),
                                      (9, "wrong {version}", "probe of pixi")):
            with self.subTest(field=field):
                rows = original.copy()
                i = next(i for i, line in enumerate(rows) if line.startswith("pixi|github-tag|linux-aarch64|"))
                fields = rows[i].split("|")
                fields[field] = value
                rows[i] = "|".join(fields)
                catalog.write_text("\n".join(rows) + "\n")
                result = self.deploy("--plan")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.fixture.requests(), [])

    def test_a_plaintext_artifact_url_is_rejected_by_the_policy(self):
        catalog = self.source / "deployment/releases.tsv"
        catalog.write_text(catalog.read_text().replace(
            "https://github.com/prefix-dev/pixi/releases/download/v{version}/pixi-{token}.tar.gz",
            "http://github.com/prefix-dev/pixi/releases/download/v{version}/pixi-{token}.tar.gz", 1))
        result = self.deploy("--plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("release asset must use HTTPS", result.stderr)


if __name__ == "__main__":
    unittest.main()
