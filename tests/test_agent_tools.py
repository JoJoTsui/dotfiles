"""Agent-related common tools: switches, rendering, and targeted updates."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from deployment import render_agent_tools  # noqa: E402


CATALOG = """\
# environment|exact package specifications|exposed name=executable|targets|t9kJobs|optional bundle|enabled|agent-tool
python|python==3.15.3|python=python|all|yes||yes|no
graphify|graphifyy==0.9.130|graphify=graphify|all|yes||yes|yes
worktrunk|worktrunk==0.82.0|wt=wt|unix|yes||{worktrunk_enabled}|yes
herdr|herdr==0.9.5|herdr=herdr|unix|yes||no|yes
uv|uv==0.13.15|uv=uv|all|yes||yes|no
"""


class RenderAgentToolsTests(unittest.TestCase):
    def render(self, worktrunk_enabled="yes", platform="linux", arch="x86_64"):
        with tempfile.TemporaryDirectory(prefix="dotfiles-agent-tools-") as temporary:
            root = Path(temporary)
            catalog = root / "common-tools.tsv"
            catalog.write_text(CATALOG.format(worktrunk_enabled=worktrunk_enabled), encoding="utf-8")
            result = render_agent_tools.render(catalog, platform, arch, False, set())
        return result

    def test_only_enabled_agent_tools_reach_the_targeted_manifest(self):
        text = self.render(worktrunk_enabled="no")
        self.assertIn('[envs."graphify"]', text)
        self.assertIn('"graphifyy" = "==0.9.130"', text)
        self.assertNotIn("[envs.\"worktrunk\"]", text)
        self.assertNotIn("[envs.\"herdr\"]", text)
        self.assertNotIn("[envs.\"uv\"]", text)
        self.assertNotIn("[envs.\"python\"]", text)

    def test_enabled_agent_tools_follow_the_platform(self):
        unix = self.render(worktrunk_enabled="yes", platform="linux")
        self.assertIn('[envs."graphify"]', unix)
        self.assertIn('[envs."worktrunk"]', unix)
        windows = self.render(worktrunk_enabled="yes", platform="windows", arch="x86_64")
        self.assertIn('[envs."graphify"]', windows)
        self.assertNotIn("[envs.\"worktrunk\"]", windows)
        self.assertNotIn("[envs.\"herdr\"]", windows)
        self.assertIn('platform = "win-64"', windows)

    def test_rejects_an_invalid_agent_tool_switch(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-agent-tools-") as temporary:
            catalog = Path(temporary) / "common-tools.tsv"
            catalog.write_text("graphify|graphifyy==1|graphify=graphify|all|yes||yes|maybe\n",
                               encoding="utf-8")
            with self.assertRaises(ValueError):
                render_agent_tools.render(catalog, "linux", "x86_64", False, set())


class CommonToolSwitchPlanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-common-switch-plan-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        for name in ("bootstrap.sh", ".chezmoi.toml.tmpl", ".chezmoidata.toml"):
            shutil.copy2(SOURCE / name, self.source / name)
        shutil.copytree(SOURCE / "deployment", self.source / "deployment",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.home = self.root / "device"
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "UV_", "NPM_",
                                           "CARGO_", "RUSTUP_", "KIMI_", "PI_", "OPENCODE_", "CODEX_",
                                           "CLAUDE_"))}
        self.env.update(HOME=str(self.root / "original"), PATH="/usr/bin:/bin")

    def edit_common(self, name, enabled):
        path = self.source / "deployment/common-tools.tsv"
        lines = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "|"):
                fields = line.split("|")
                fields[6] = enabled
                line = "|".join(fields)
            lines.append(line)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def plan(self, *arguments, platform="linux"):
        result = subprocess.run(
            ["/bin/bash", str(self.source / "bootstrap.sh"), "--source", str(self.source),
             "--home", str(self.home), "--platform", platform, "--plan", *arguments],
            cwd=self.source, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_disabled_common_tools_leave_plan_packages_and_installers(self):
        baseline = self.plan()
        self.assertIn("graphify", baseline["tools"])
        self.assertIn("wt", baseline["tools"])
        self.assertIn("herdr", baseline["tools"])
        self.assertIn("graphify", {row["environment"] for row in baseline["packages"]})
        self.assertIn("worktrunk", {row["environment"] for row in baseline["packages"]})
        macos = self.plan(platform="macos")
        self.assertIn("worktrunk", {row["name"] for row in macos["installerTools"]})
        self.edit_common("graphify", "no")
        self.edit_common("worktrunk", "no")
        self.edit_common("herdr", "no")
        plan = self.plan()
        for command in ("graphify", "wt", "herdr"):
            self.assertNotIn(command, plan["tools"])
        for environment in ("graphify", "worktrunk", "herdr"):
            self.assertNotIn(environment, {row["environment"] for row in plan["packages"]})
        self.assertNotIn("worktrunk", {row["name"] for row in self.plan(platform="macos")["installerTools"]})
        # The disabled rows stay in the catalog with their other plan data.
        self.edit_common("graphify", "yes")
        self.assertIn("graphify", self.plan()["tools"])


class UpdateAgentCommonToolsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-agent-tool-update-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        shutil.copytree(SOURCE / "deployment", self.source / "deployment",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.catalog = self.source / "deployment/common-tools.tsv"
        self.edit_common("worktrunk", "no")
        self.home = self.root / "home"
        self.pixi_home = self.home / ".pixi"
        self.pixi = self.pixi_home / "bin/pixi"
        self.pixi.parent.mkdir(parents=True)
        self.log = self.root / "pixi.log"
        self.registry = self.pixi_home / "manifests/pixi-global.toml"
        self.pixi.write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$*\" >> {shlex.quote(str(self.log))}\n"
            "if [ \"$1\" = exec ]; then\n"
            "  shift\n"
            "  while [ \"$#\" -gt 0 ] && [ \"$1\" != python ]; do shift; done\n"
            "  shift\n"
            f"  exec {shlex.quote(sys.executable)} \"$@\"\n"
            "fi\n"
            "if [ \"$1\" = global ] && [ \"$2\" = sync ]; then exit 0; fi\n"
            "exit 1\n", encoding="utf-8")
        self.pixi.chmod(0o755)

    def edit_common(self, name, enabled):
        lines = []
        for line in self.catalog.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "|"):
                fields = line.split("|")
                fields[6] = enabled
                line = "|".join(fields)
            lines.append(line)
        self.catalog.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_update(self):
        script = self.root / "run.sh"
        script.write_text(
            "set -e\n"
            f"DEPLOY_SOURCE={shlex.quote(str(self.source))}\n"
            f"DEPLOY_HOME={shlex.quote(str(self.home))}\n"
            f"export HOME={shlex.quote(str(self.home))}\n"
            f"export PIXI_HOME={shlex.quote(str(self.pixi_home))}\n"
            f"export TMPDIR={shlex.quote(str(self.root / 'tmp'))}\n"
            f"export XDG_STATE_HOME={shlex.quote(str(self.home / '.local/state'))}\n"
            f"export DOTFILES_PIXI_BIN={shlex.quote(str(self.pixi))}\n"
            "DEPLOY_PLATFORM=linux\nDEPLOY_ARCH=x86_64\nDEPLOY_T9K_JOBS=0\n"
            "DEPLOY_BUNDLES_CSV=none\nCLI_BUNDLES_SET=false\nCLI_AGENTS_SET=false\n"
            "DEPLOY_AGENT_UPDATE=false\nDEPLOY_PROXY=false\nDEPLOY_SYSTEM_CONFIG=false\n"
            "DEPLOY_LOGIN_SHELL=false\nDEPLOY_APPLY_ONLY=false\nDEPLOY_AGENTS_ONLY=false\n"
            "fail() { printf 'dotfiles: %s\\n' \"$*\" >&2; exit 1; }\n"
            "json_string() { printf '\"%s\"' \"$1\"; }\n"
            "json_array() { printf '['; local s=''; local v; for v in \"$@\"; do printf '%s\"%s\"' \"$s\" \"$v\"; s=,; done; printf ']'; }\n"
            f"source {shlex.quote(str(SOURCE / 'deployment/installers.sh'))}\n"
            "update_agent_common_tools\n", encoding="utf-8")
        (self.root / "tmp").mkdir(exist_ok=True)
        environment = {"HOME": str(self.home), "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin",
                       "TMPDIR": str(self.root / "tmp")}
        return subprocess.run(["/bin/bash", str(script)], env=environment,
                              capture_output=True, text=True, timeout=120)

    def test_targeted_update_merges_only_enabled_agent_tools(self):
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        registry = self.registry.read_text(encoding="utf-8")
        self.assertIn('"graphify" = {', registry)
        self.assertIn('"herdr" = {', registry)
        self.assertNotIn('"worktrunk"', registry)
        self.assertNotIn('"uv"', registry)
        log = self.log.read_text(encoding="utf-8")
        self.assertIn("python " + str(self.source / "deployment/render_agent_tools.py"), log)
        self.assertIn("global sync", log)

    def test_targeted_update_skips_sync_when_no_agent_tool_is_enabled(self):
        self.edit_common("worktrunk", "no")
        self.edit_common("graphify", "no")
        self.edit_common("herdr", "no")
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text('version = 1\n[envs."device"]\ndependencies = {}\n', encoding="utf-8")
        original = self.registry.read_bytes()
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.registry.read_bytes(), original)
        self.assertNotIn("global sync", self.log.read_text(encoding="utf-8") if self.log.exists() else "")


if __name__ == "__main__":
    unittest.main()
