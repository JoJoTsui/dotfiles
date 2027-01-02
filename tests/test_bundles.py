"""Optional bundle acceptance through the public deployment boundary."""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from pins import common_pin, manager_pin

SOURCE = Path(__file__).resolve().parents[1]


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-bundles-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.environment = os.environ.copy()
        for name in tuple(self.environment):
            if name.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "ATUIN_", "UV_", "PIP_", "NPM_")) or name in (
                "GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN", "NODE_OPTIONS", "ENV", "BASH_ENV",
            ):
                self.environment.pop(name)
        self.environment["DOTFILES_SKILLS_DIR"] = str(SOURCE / "tests/fixtures/skill-library")
        self.environment.update(HOME=str(self.root / "original"))
        guards = self.root / "guards"
        guards.mkdir()
        for name in ("curl", "wget", "mysql", "ftp", "sudo", "chsh"):
            command = guards / name
            command.write_text('#!/bin/sh\nprintf "forbidden external command: %s\\n" "$0" >&2\nexit 91\n')
            command.chmod(0o755)
        self.environment["PATH"] = f"{guards}:{self.environment['PATH']}"

    def deploy(self, *arguments, environment=None):
        return subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(self.home), *arguments],
                              env=environment or self.environment, cwd=SOURCE,
                              capture_output=True, text=True, timeout=30)

    def plan(self, *arguments, environment=None):
        result = self.deploy("--plan", *arguments, environment=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_explicit_bundles_add_tools_and_override_environment_without_writes(self):
        environment = dict(self.environment, DOTFILES_BUNDLES="desktop")
        plan = self.plan("--platform", "linux", "--arch", "x86_64", "--bundles", "bio,gpu", environment=environment)
        self.assertEqual(plan["bundles"], ["bio", "gpu"])
        self.assertIn("samtools", plan["tools"])
        self.assertIn("nvtop", plan["tools"])
        self.assertNotIn("firefox", plan["tools"])
        self.assertFalse(self.home.exists())

    def test_unsupported_and_unknown_full_bundles_fail_before_any_state_is_created(self):
        for platform, architecture, bundle in (
            ("macos", "x86_64", "bio"),
            ("macos", "aarch64", "bio-extra"),
            ("windows", "x86_64", "bio-extra"),
            ("windows", "x86_64", "gpu"),
            ("linux", "aarch64", "desktop"),
            ("macos", "aarch64", "developer"),
            ("linux", "x86_64", "bio,unknown"),
            ("linux", "x86_64", "bio,,gpu"),
            ("linux", "x86_64", ""),
        ):
            with self.subTest(platform=platform, architecture=architecture, bundle=bundle):
                self.home = self.root / f"{platform}-{architecture}-{bundle}"
                result = self.deploy("--platform", platform, "--arch", architecture, "--bundles", bundle)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("dotfiles:", result.stderr)
                self.assertFalse(self.home.exists())

    def test_selected_bundle_application_renders_complete_inventory_and_gates_payloads(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual bundle application requires chezmoi")
        environment = dict(self.environment, DOTFILES_CHEZMOI_BIN=chezmoi)
        result = self.deploy("--apply-only", "--platform", "linux", "--arch", "x86_64",
                             "--bundles", "bio,bio-extra,gpu,desktop,developer,developer-portable", environment=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        desired = (self.home / ".config/dotfiles/pixi-bundles.toml").read_text()
        for tool in ("aardvark", "bcftools", "bedtools", "fastp", "gdc-client", "htslib", "kmc", "minimap2",
                     "mosdepth", "picard", "salmon", "sambamba", "samtools", "seqkit", "tgv", "vg", "nvtop", "zed",
                     "awscli", "dust", "duckdb-cli"):
            self.assertIn(f'[envs."{tool}"]', desired)
        common = (self.home / ".config/dotfiles/pixi-global.toml").read_text()
        for tool in ("shellcheck", "shfmt", "sd", "lsd", "skim", "duckdb", "zellij", "herdr", "curl"):
            self.assertIn(f'[envs."{tool}"]', common)
        for manifest in (desired, common):
            self.assertNotIn('[envs."firefox"]', manifest)
            self.assertNotIn('[envs."fnm"]', manifest)
        self.assertFalse((self.home / ".local/bin/firefox").exists())
        self.assertIn('"duckdb-python" = "python"', common)
        self.assertIn('"duckdb" = "duckdb"', desired)
        self.assertIn('"samtools" = "==1.25"', desired)
        for relative in (".config/herdr/config.toml", ".config/zellij/config.kdl",
                         ".config/lsd/config.yaml", ".config/lsd/colors.yaml", ".local/bin/fetchChromSizes"):
            payload = self.home / relative
            self.assertTrue(payload.is_file(), relative)
            self.assertFalse(payload.is_symlink(), relative)
        self.assertTrue((self.home / ".local/bin/fetchChromSizes").stat().st_mode & 0o100)
        profile = json.loads((self.home / ".config/dotfiles/profile.json").read_text())
        self.assertEqual(profile["bundles"], ["bio", "bio-extra", "gpu", "desktop", "developer", "developer-portable"])

    def test_selected_tools_merge_with_device_inventory_and_deselection_keeps_it(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual bundle application requires chezmoi")
        try:
            import tomllib
        except ImportError:
            self.skipTest("registry assertions require Python 3.11 or newer")
        registry = self.home / ".pixi/manifests/pixi-global.toml"
        registry.parent.mkdir(parents=True)
        registry.write_text('version = 1\n[envs.device-extra]\nchannels = ["conda-forge"]\ndependencies = { zoxide = "==0.10.0" }\nexposed = { device-zoxide = "zoxide" }\n')
        pixi = self.root / "controlled-pixi"
        pixi.write_text('#!/bin/sh\ncase "$1 $2" in "--version ") echo "pixi ' + manager_pin("PIXI_VERSION") + '" ;; "exec "*) shift 3; shift; exec ' + shlex.quote(sys.executable) + ' "$@" ;; "global sync") exit 37 ;; *) exit 95 ;; esac\n')
        pixi.chmod(0o755)
        environment = dict(self.environment, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_PIXI_BIN=str(pixi))
        for selection in ("bio,bio-extra", "none"):
            # The simulated home is not the account home, so the live-only
            # Magpie gateway step is out of its reach. This check measures the
            # bundle installation, so the gateway step stays out of the run.
            result = self.deploy("--platform", "linux", "--arch", "x86_64", "--bundles", selection,
                                 "--no-magpie", environment=environment)
            self.assertEqual(result.returncode, 37, result.stderr)
            self.assertIn("install-common.pixi-sync", result.stderr)
            registered = tomllib.loads(registry.read_text())
            self.assertEqual(registered["envs"]["samtools"]["dependencies"], {"samtools": "==1.25"})
            self.assertEqual(registered["envs"]["duckdb"]["exposed"], {"duckdb-python": "python"})
            self.assertEqual(registered["envs"]["duckdb-cli"]["exposed"], {"duckdb": "duckdb"})
            self.assertEqual(registered["envs"]["device-extra"]["exposed"], {"device-zoxide": "zoxide"})

    def test_bundle_plan_declares_exact_tools_channels_and_host_prerequisites(self):
        plan = self.plan("--platform", "linux", "--arch", "aarch64", "--bundles", "bio,gpu")
        packages = {item["environment"]: item for item in plan["bundlePackages"]}
        self.assertEqual(len(packages), 13)
        self.assertEqual(packages["samtools"]["dependencies"], {"samtools": "==1.25"})
        self.assertEqual(packages["samtools"]["channels"], ["conda-forge", "bioconda"])
        for environment, package, version in (
            ("aardvark", "aardvark", "==1.3.0"),
            ("fastp", "fastp", "==1.4.0"),
            ("minimap2", "minimap2", "==2.31"),
            ("mosdepth", "mosdepth", "==0.3.14"),
            ("tgv", "tgv", "==0.3.0"),
        ):
            with self.subTest(environment=environment):
                self.assertEqual(packages[environment]["dependencies"], {package: version})
        for environment in ("duckdb-cli", "gdc-client", "kmc", "salmon", "sambamba"):
            self.assertNotIn(environment, packages)
        self.assertNotIn("curl", {item["environment"] for item in plan["packages"]})
        self.assertEqual(packages["nvtop"]["exposed"], {"nvtop": "nvtop"})
        self.assertIn("driver", plan["bundlePrerequisites"]["gpu"])
        self.assertIn("Reference", plan["bundlePrerequisites"]["bio"])

    def test_bio_extra_adds_only_optional_bio_tools_and_common_curl(self):
        plan = self.plan("--platform", "linux", "--arch", "x86_64", "--bundles", "bio,bio-extra")
        packages = {item["environment"]: item for item in plan["bundlePackages"]}
        self.assertEqual(set(packages), {
            "aardvark", "bcftools", "bedtools", "fastp", "htslib", "minimap2",
            "mosdepth", "picard", "samtools", "seqkit", "tgv", "vg",
            "duckdb-cli", "gdc-client", "kmc", "salmon", "sambamba",
        })
        self.assertEqual(packages["salmon"]["dependencies"], {"salmon": "==2.13.0"})
        self.assertEqual(packages["gdc-client"]["dependencies"], {"gdc-client": "==2.7.0"})
        common = {item["environment"]: item for item in plan["packages"]}
        self.assertEqual(common["curl"]["dependencies"], {"curl": "==8.24.0"})
        self.assertIn("curl", plan["tools"])
        self.assertNotIn("fnm", plan["tools"])

    def test_bio_extra_exposes_duckdb_alongside_the_common_python_api(self):
        for platform in ("linux", "wsl"):
            for arch in ("x86_64", "aarch64"):
                with self.subTest(platform=platform, arch=arch):
                    plan = self.plan("--platform", platform, "--arch", arch, "--bundles", "bio-extra")
                    common = {item["environment"]: item for item in plan["packages"]}
                    bundles = {item["environment"]: item for item in plan["bundlePackages"]}
                    self.assertEqual(common["duckdb"]["exposed"], {"duckdb-python": "python"})
                    self.assertEqual(bundles["duckdb-cli"]["dependencies"], {"duckdb-cli": "==2.0.1"})
                    self.assertEqual(bundles["duckdb-cli"]["exposed"], {"duckdb": "duckdb"})
                    self.assertEqual(bundles["duckdb-cli"]["channels"], ["conda-forge"])
                    self.assertLessEqual({"duckdb", "duckdb-python"}, set(plan["tools"]))

    def test_bio_helper_has_a_harmless_help_boundary_and_declares_its_transport(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual bundle application requires chezmoi")
        result = self.deploy("--apply-only", "--platform", "linux", "--arch", "x86_64", "--bundles", "bio",
                             environment=dict(self.environment, DOTFILES_CHEZMOI_BIN=chezmoi))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = subprocess.run([str(self.home / ".local/bin/fetchChromSizes"), "--help"],
                                cwd=self.root, env=self.environment, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage:", result.stdout)
        self.assertNotIn("forbidden external command", result.stdout + result.stderr)
        plan = self.plan("--platform", "linux", "--arch", "x86_64", "--bundles", "bio")
        self.assertNotIn("curl", plan["tools"])
        self.assertIn("fetchChromSizes", plan["tools"])
        with_transport = self.plan("--platform", "linux", "--arch", "x86_64", "--bundles", "bio,bio-extra")
        self.assertIn("curl", with_transport["tools"])

    def test_common_defaults_leave_every_optional_bundle_unselected_for_both_roles(self):
        optional_tools = {"samtools", "nvtop", "zed", "firefox", "gdc-client", "kmc",
                          "kmc_dump", "kmc_tools", "salmon", "sambamba", "curl", "duckdb", "fnm"}
        former_portable = {"btm", "yq", "graphify", "hyperfine", "just", "lsd", "lazygit", "sd", "xh"}
        moved_linux_tools = {"coreutils", "parallel", "watchexec", "difft", "git-cliff",
                             "git-filter-repo", "gitui", "tokei", "herdr",
                             "batdiff", "duckdb-python", "gawk", "glow", "jless", "rga", "aria2c",
                             "rsync", "yazi", "wget", "dua", "grex", "zellij"}
        for platform in ("linux", "wsl", "macos", "windows"):
            for role in ("workstation", "remote-compute"):
                for architecture in (("x86_64",) if platform == "windows" else ("x86_64", "aarch64")):
                    with self.subTest(platform=platform, architecture=architecture, role=role):
                        plan = self.plan("--platform", platform, "--arch", architecture, "--role", role)
                        self.assertEqual(plan["bundles"], [])
                        self.assertEqual(plan["bundlePackages"], [])
                        self.assertTrue(optional_tools.isdisjoint(plan["tools"]))
                        self.assertLessEqual(former_portable, set(plan["tools"]))
                        packages = {item["environment"]: item for item in plan["packages"]}
                        self.assertIn("ast-grep", plan["tools"])
                        self.assertNotIn("sg", plan["tools"])
                        self.assertEqual(packages["ast-grep"]["exposed"], {"ast-grep": "ast-grep"})
                        self.assertEqual(packages["ast-grep"]["dependencies"], {"ast-grep": "==" + common_pin("ast-grep")})
                        for tool in ("shellcheck", "shfmt"):
                            self.assertEqual(tool in plan["tools"], platform != "windows")
                        self.assertLessEqual({"ya", "yazi", "7z", "pdftoppm", "ffmpeg", "ffprobe",
                                              "chafa", "resvg", "magick", "jq"}, set(plan["tools"]))
                        if platform in ("linux", "wsl"):
                            self.assertIn("file", plan["tools"])
                        self.assertEqual("herdr" in plan["tools"], platform != "windows")
                        self.assertEqual({"sk", "sk-tmux"}.issubset(plan["tools"]), platform != "windows")
                        if platform in ("linux", "wsl"):
                            self.assertLessEqual(moved_linux_tools, set(plan["tools"]))
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if chezmoi:
            for role in ("workstation", "remote-compute"):
                self.home = self.root / role
                result = self.deploy("--apply-only", "--platform", "linux", "--role", role,
                                     environment=dict(self.environment, DOTFILES_CHEZMOI_BIN=chezmoi))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((self.home / ".local/bin/fetchChromSizes").exists())
                herdr = tomllib.loads((self.home / ".config/herdr/config.toml").read_text())
                self.assertEqual(herdr["theme"]["name"], "catppuccin")
                self.assertEqual(set(herdr), {"theme"})
                zellij = (self.home / ".config/zellij/config.kdl").read_text()
                self.assertIn('theme "catppuccin-mocha"', zellij)
                self.assertNotIn("keybinds", zellij)
                self.assertNotIn("default_shell", zellij)
                for relative in (".config/lsd/config.yaml", ".config/lsd/colors.yaml", ".config/yazi/yazi.toml"):
                    self.assertTrue((self.home / relative).is_file(), relative)
                bundles = (self.home / ".config/dotfiles/pixi-bundles.toml").read_text()
                common = (self.home / ".config/dotfiles/pixi-global.toml").read_text()
                self.assertNotIn('[envs."samtools"]', bundles)
                self.assertNotIn('[envs."duckdb-cli"]', bundles)
                self.assertNotIn('[envs."curl"]', common)
                self.assertIn('[envs."zellij"]', common)

    def test_t9k_includes_structural_search_without_shadowing_sg(self):
        plan = self.plan("--profile", "t9k")
        self.assertIn("ast-grep", plan["tools"])
        self.assertNotIn("sg", plan["tools"])

    def test_desktop_does_not_deploy_firefox(self):
        for platform, architecture in (
            ("linux", "x86_64"),
            ("wsl", "x86_64"),
            ("macos", "x86_64"),
            ("macos", "aarch64"),
            ("windows", "x86_64"),
        ):
            with self.subTest(platform=platform, architecture=architecture):
                plan = self.plan("--platform", platform, "--arch", architecture, "--bundles", "desktop")
                self.assertIn("zed", plan["tools"])
                self.assertNotIn("firefox", plan["tools"])
                self.assertEqual({package["environment"] for package in plan["bundlePackages"]}, {"zed"})


if __name__ == "__main__":
    unittest.main()
