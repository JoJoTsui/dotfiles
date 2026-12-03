"""The stage contract drives the plan and the dispatch of both adapters.

The contract is one table: the stage identifiers, their common order, and the
network class of every stage. The Bash adapter and the PowerShell adapter read
that table, so both resolve the same ordered stages from the same data and
each keeps its own handler.

These checks read the two public plan paths and an isolated dispatch. They
show that a change to the contract reaches both adapters, and that malformed
data fails before the deployment writes anything.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
POWERSHELL = os.environ.get("DOTFILES_TEST_POWERSHELL") or shutil.which("pwsh") or shutil.which("powershell")

# The stages of a full Unix deployment, in the order the public adapter has
# always reported them.
UNIX_FULL_STAGES = [
    "magpie-snapshot", "install-managers", "apply-source", "apply-source.skills",
    "apply-source.agent-payload", "apply-source.skills-prune", "apply-source.client-settings",
    "apply-source.macos-discovery", "install-installer-tools", "install-common",
    "install-agents", "magpie-apply", "prepare-shell",
]
# The restricted modes keep the source stages and add the stages their mode
# selects.
UNIX_SOURCE_STAGES = [
    "install-managers", "apply-source", "apply-source.skills", "apply-source.agent-payload",
    "apply-source.skills-prune", "apply-source.client-settings", "apply-source.macos-discovery",
]
UNIX_APPLY_ONLY_STAGES = list(UNIX_SOURCE_STAGES)
UNIX_AGENTS_ONLY_STAGES = UNIX_SOURCE_STAGES + ["install-agents"]
UNIX_UPDATE_STAGES = ["install-managers", "prepare-agent-update", "install-agents"]
# An explicit proxy installation runs before the gateway and the shell.
UNIX_PROXY_STAGES = [
    "magpie-snapshot", "install-managers", "apply-source", "apply-source.skills",
    "apply-source.agent-payload", "apply-source.skills-prune", "apply-source.client-settings",
    "apply-source.macos-discovery", "install-installer-tools", "install-common",
    "install-agents", "install-proxy", "magpie-apply", "prepare-shell",
]

# The native adapter keeps its own phases: it applies the source in one stage.
WINDOWS_FULL_STAGES = [
    "install-managers", "apply-source", "install-common", "install-agents",
    "install-magpie-cli", "prepare-shell",
]
WINDOWS_APPLY_ONLY_STAGES = ["install-managers", "apply-source"]
WINDOWS_AGENTS_ONLY_STAGES = ["install-managers", "apply-source", "install-agents"]
WINDOWS_UPDATE_STAGES = ["install-managers", "prepare-agent-update", "install-agents"]
WINDOWS_NO_MAGPIE_STAGES = [stage for stage in WINDOWS_FULL_STAGES if stage != "install-magpie-cli"]

# The installer fixture replaces the effectful interfaces of the Unix adapter
# and keeps the real dispatcher, so the trace shows the dispatched stages.
STUB_ADAPTER = """
installer_real_account_home() { return 0; }
deploy_proxy_ensure() { :; }
validate_proxy_destinations() { :; }
magpie_snapshot_clients() { :; }
magpie_apply() { :; }
install_managers() { DEPLOY_CHEZMOI=/usr/bin/true; }
prepare_skill_library() { :; }
deploy_agent_payload() { :; }
prune_managed_skills() { :; }
deploy_client_settings() { :; }
deploy_macos_config() { :; }
install_installer_tools() { :; }
install_common() { :; }
install_agents() { :; }
install_proxy() { :; }
prepare_shell() { :; }
"""


class ContractRecordTests(unittest.TestCase):
    """The contract records: finite keys, one order, one identifier per stage."""

    def records(self):
        rows = []
        for line in (SOURCE / "deployment/stages.tsv").read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            rows.append(line.split("|"))
        return rows

    def test_every_record_declares_the_same_columns(self):
        for fields in self.records():
            self.assertEqual(len(fields), 6, fields)

    def test_the_order_increases_and_every_stage_is_unique(self):
        previous = 0
        seen = set()
        for fields in self.records():
            stage, order = fields[0], fields[1]
            self.assertTrue(order.isdigit(), fields)
            self.assertGreater(int(order), previous, fields)
            previous = int(order)
            self.assertNotIn(stage, seen)
            seen.add(stage)

    def test_every_record_names_a_known_platform_fact_and_network_class(self):
        facts = {"source", "agents", "full", "update", "gateway", "proxy", "system", "login"}
        for fields in self.records():
            stage, platforms, requires, network = fields[0], fields[2], fields[3], fields[4]
            self.assertIn(platforms, {"all", "unix", "windows"}, stage)
            self.assertIn(network, {"proxy", "direct", "local"}, stage)
            for fact in [item for item in requires.split(",") if item]:
                self.assertIn(fact, facts, stage)

    def test_a_shared_stage_carries_one_network_class(self):
        classes = {fields[0]: fields[4] for fields in self.records()}
        self.assertEqual(classes["install-managers"], "proxy")
        self.assertEqual(classes["install-agents"], "proxy")
        self.assertEqual(classes["apply-source.skills"], "proxy")
        self.assertEqual(classes["install-common"], "direct")
        self.assertEqual(classes["apply-source"], "local")
        self.assertEqual(classes["prepare-shell"], "local")

    def test_the_native_phase_differences_stay_with_the_native_adapter(self):
        platforms = {fields[0]: fields[2] for fields in self.records()}
        self.assertEqual(platforms["apply-source"], "all")
        self.assertEqual(platforms["install-magpie-cli"], "windows")
        self.assertEqual(platforms["apply-source.skills"], "unix")
        self.assertEqual(platforms["magpie-apply"], "unix")


class PublicAdapterCase(unittest.TestCase):
    """The two public adapters, run against disposable homes."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-stage-contract-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.original = self.root / "original"
        self.original.mkdir()
        self.env = os.environ.copy()
        for name in tuple(self.env):
            if name.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "ATUIN_", "UV_")):
                self.env.pop(name)
        self.env["HOME"] = str(self.original)
        self.env["DOTFILES_SKILLS_DIR"] = str(SOURCE / "tests/fixtures/skill-library")

    def bash(self, *arguments, source=SOURCE, env=None):
        return subprocess.run(
            ["bash", str(source / "bootstrap.sh"), "--source", str(source), "--home", str(self.home),
             "--platform", "linux", *arguments],
            cwd=source, env=env or self.env, capture_output=True, text=True, timeout=180)

    def bash_plan(self, *arguments, source=SOURCE, env=None):
        result = self.bash("--plan", *arguments, source=source, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def powershell(self, *arguments, source=SOURCE, env=None):
        runtime = self.root / "powershell-runtime"
        environment = dict(self.env, HOME=str(runtime), USERPROFILE=str(runtime),
                           APPDATA=str(runtime / "roaming"), LOCALAPPDATA=str(runtime / "local"))
        environment.update(env or {})
        return subprocess.run(
            [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
             str(source / "bootstrap.ps1"), "-Source", str(source), "-TargetHome", str(self.home),
             "-Platform", "windows", "-Role", "workstation", "-Arch", "x86_64", *arguments],
            cwd=source, env=environment, capture_output=True, text=True, timeout=600)

    def powershell_plan(self, *arguments, source=SOURCE, env=None):
        result = self.powershell("-Plan", *arguments, source=source, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def working_source(self, name="working-source", stub=False):
        """A copy of the checkout the adapters can read and mutate."""
        source = self.root / name
        shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        if stub:
            with (source / "deployment/installers.sh").open("a") as adapter:
                adapter.write(STUB_ADAPTER)
        return source

    def rewrite_contract(self, source, changes):
        """Apply field changes to the contract records and keep the file ordered.

        The field indexes are the contract's columns: 1 order, 2 platforms,
        3 required facts, 4 network class.
        """
        path = source / "deployment/stages.tsv"
        records = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.split("|")
            change = changes.get(fields[0])
            if change:
                fields = list(fields)
                for index, value in change.items():
                    fields[index] = value
            records.append(fields)
        records.sort(key=lambda fields: int(fields[1]))
        path.write_text("\n".join("|".join(fields) for fields in records) + "\n", encoding="utf-8")
        return path


class PublicPlanTests(PublicAdapterCase):
    """Both public plan paths report the stages of the contract."""

    def test_the_unix_plan_reports_the_contract_stages(self):
        self.assertEqual(self.bash_plan()["steps"], UNIX_FULL_STAGES)
        self.assertEqual(self.bash_plan("--apply-only")["steps"], UNIX_APPLY_ONLY_STAGES)
        self.assertEqual(self.bash_plan("--agents-only")["steps"], UNIX_AGENTS_ONLY_STAGES)
        self.assertEqual(self.bash_plan("--agent-update", "--agents", "kimi")["steps"], UNIX_UPDATE_STAGES)
        self.assertEqual(self.bash_plan("--proxy")["steps"], UNIX_PROXY_STAGES)
        self.assertFalse(self.home.exists())

    def test_the_unix_legacy_actions_survive_the_contract(self):
        plan = self.bash_plan()
        self.assertEqual(plan["actions"], ["install-managers", "apply-source", "install-installer-tools",
                                            "install-common", "install-agents", "magpie-apply", "prepare-shell"])
        self.assertEqual(self.bash_plan("--apply-only")["actions"], ["apply-source"])
        self.assertEqual(self.bash_plan("--agents-only")["actions"],
                         ["install-managers", "apply-source", "install-agents"])

    @unittest.skipUnless(POWERSHELL, "set DOTFILES_TEST_POWERSHELL for the public Windows boundary")
    def test_the_windows_plan_reports_the_contract_stages(self):
        self.assertEqual(self.powershell_plan()["steps"], WINDOWS_FULL_STAGES)
        self.assertEqual(self.powershell_plan("-ApplyOnly")["steps"], WINDOWS_APPLY_ONLY_STAGES)
        self.assertEqual(self.powershell_plan("-AgentsOnly")["steps"], WINDOWS_AGENTS_ONLY_STAGES)
        self.assertEqual(self.powershell_plan("-AgentUpdate", "-Agents", "kimi")["steps"], WINDOWS_UPDATE_STAGES)
        self.assertEqual(self.powershell_plan("-NoMagpie")["steps"], WINDOWS_NO_MAGPIE_STAGES)
        self.assertFalse(self.home.exists())

    def test_the_unix_dispatch_traces_the_planned_stages(self):
        source = self.working_source(stub=True)
        environment = dict(self.env, DOTFILES_STEP_TRACE="1")
        planned = self.bash_plan("--plan", source=source, env=environment)
        self.assertEqual(planned["steps"], UNIX_FULL_STAGES)
        result = self.bash(source=source, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        observed = re.findall(r"^dotfiles: step ([a-z.-]+) started$", result.stderr, re.MULTILINE)
        self.assertEqual(observed, planned["steps"])

    @unittest.skipUnless(POWERSHELL, "set DOTFILES_TEST_POWERSHELL for the public Windows boundary")
    def test_the_windows_dispatch_traces_the_planned_stages(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("the native apply needs a Chezmoi binary")
        environment = {"DOTFILES_STEP_TRACE": "1", "DOTFILES_CHEZMOI_BIN": str(Path(chezmoi).resolve())}
        planned = self.powershell_plan("-ApplyOnly", env=environment)
        self.assertEqual(planned["steps"], WINDOWS_APPLY_ONLY_STAGES)
        result = self.powershell("-ApplyOnly", env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        observed = re.findall(r"^dotfiles: step ([a-z.-]+) started$", result.stderr, re.MULTILINE)
        self.assertEqual(observed, planned["steps"])


class ContractReachesBothAdaptersTests(PublicAdapterCase):
    """A change to the contract reaches the plan of both adapters."""

    def test_the_contract_order_reaches_both_plans(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-agents": {1: "45"}, "install-common": {1: "55"}})
        unix = self.bash_plan(source=source)
        self.assertLess(unix["steps"].index("install-agents"), unix["steps"].index("install-common"))

    @unittest.skipUnless(POWERSHELL, "set DOTFILES_TEST_POWERSHELL for the public Windows boundary")
    def test_the_contract_order_reaches_the_windows_plan(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-agents": {1: "45"}, "install-common": {1: "55"}})
        windows = self.powershell_plan(source=source)
        self.assertLess(windows["steps"].index("install-agents"), windows["steps"].index("install-common"))

    def test_the_contract_selection_reaches_both_plans(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-common": {3: "proxy"}})
        unix = self.bash_plan(source=source)
        self.assertNotIn("install-common", unix["steps"])
        proxied = self.bash_plan("--proxy", source=source)
        self.assertIn("install-common", proxied["steps"])

    @unittest.skipUnless(POWERSHELL, "set DOTFILES_TEST_POWERSHELL for the public Windows boundary")
    def test_the_contract_selection_reaches_the_windows_plan(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-common": {3: "proxy"}})
        windows = self.powershell_plan(source=source)
        self.assertNotIn("install-common", windows["steps"])


class MalformedContractTests(PublicAdapterCase):
    """Malformed contract data fails before the deployment writes anything."""

    def assert_unix_fails_before_writes(self, source, expected):
        result = self.bash(source=source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(expected, result.stderr)
        self.assertFalse(self.home.exists())

    def test_an_unknown_fact_fails_before_writes(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-common": {3: "full,elsewhere"}})
        self.assert_unix_fails_before_writes(source, "stage contract")

    def test_a_duplicate_stage_fails_before_writes(self):
        source = self.working_source()
        path = source / "deployment/stages.tsv"
        rows = [line for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")]
        duplicate = next(row for row in rows if row.startswith("install-agents|"))
        path.write_text("\n".join(rows + [duplicate]) + "\n", encoding="utf-8")
        self.assert_unix_fails_before_writes(source, "stage contract")

    def test_an_unknown_network_class_fails_before_writes(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-common": {4: "sometimes"}})
        self.assert_unix_fails_before_writes(source, "stage contract")

    def test_an_unknown_platform_fails_before_writes(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-common": {2: "solaris"}})
        self.assert_unix_fails_before_writes(source, "stage contract")

    def test_a_stage_without_a_unix_handler_fails_before_writes(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-magpie-cli": {2: "all"}})
        self.assert_unix_fails_before_writes(source, "without a Unix handler")

    @unittest.skipUnless(POWERSHELL, "set DOTFILES_TEST_POWERSHELL for the public Windows boundary")
    def test_a_stage_without_a_windows_handler_fails_before_writes(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-installer-tools": {2: "windows"}})
        result = self.powershell(source=source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("without a Windows handler", result.stdout + result.stderr)
        self.assertFalse(self.home.exists())

    @unittest.skipUnless(POWERSHELL, "set DOTFILES_TEST_POWERSHELL for the public Windows boundary")
    def test_an_unknown_fact_fails_the_windows_plan_before_writes(self):
        source = self.working_source()
        self.rewrite_contract(source, {"install-common": {3: "full,elsewhere"}})
        result = self.powershell("-Plan", source=source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stage contract", result.stdout + result.stderr)
        self.assertFalse(self.home.exists())
