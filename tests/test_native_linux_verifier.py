"""Linux gate evidence cannot hide missing runtimes or unbounded children."""
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import native_linux


@unittest.skipUnless(os.name == "posix", "Unix plans; the native Windows boundary has its own suite")
class LinuxDefaultAgentSelectionTests(unittest.TestCase):
    """The native verifier checks the public all-agent selection, DSH agents included."""

    def public_plan(self, agents=None, profile="linux-remote-compute"):
        with tempfile.TemporaryDirectory(prefix="dotfiles-linux-plan-") as temporary:
            home = Path(temporary) / "not-created"
            command = [
                "/bin/bash", str(native_linux.SOURCE / "bootstrap.sh"), "--home", str(home),
                "--plan", "--profile", profile, "--arch", "x86_64",
            ]
            if agents is not None:
                command += ["--agents", ",".join(agents)]
            result = subprocess.run(command, check=False, env={"HOME": temporary, "PATH": "/usr/bin:/bin"},
                capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(home.exists())
            return json.loads(result.stdout)

    def test_the_native_gate_accepts_only_the_ordinary_remote_compute_plan(self):
        native_linux.require_remote_compute_plan(self.public_plan())
        with self.assertRaisesRegex(RuntimeError, "excludes the T9K job surface"):
            native_linux.require_remote_compute_plan(self.public_plan(profile="t9k"))
        for profile in ("linux-workstation", "wsl-remote-compute", "macos-remote-compute"):
            with self.subTest(profile=profile), self.assertRaisesRegex(
                    RuntimeError, "does not target Linux x86_64 remote compute"):
                native_linux.require_remote_compute_plan(self.public_plan(profile=profile))

    def test_the_native_verifier_expects_every_public_default_agent(self):
        plan = self.public_plan()
        self.assertIn("dsh", plan["agents"])
        self.assertIn("dsh-tui", plan["agents"])
        self.assertEqual(set(plan["agents"]), native_linux.DEFAULT_AGENTS)
        self.assertEqual(len(plan["agents"]), len(native_linux.DEFAULT_AGENTS))
        self.assertEqual({package["name"] for package in plan["agentPackages"]},
                         native_linux.DEFAULT_AGENTS | {"codegraph", "fast-anything", "pnpm"})

    def test_scoped_plan_and_install_select_the_requested_eight_agents(self):
        selected = ("kimi", "pi", "opencode", "claude", "codex", "minimax", "qoder", "commandcode")
        plan = self.public_plan(selected)
        native_linux.require_selected_agents(plan, selected)
        native_linux.require_public_magpie_enabled(plan)
        command = native_linux.bootstrap_execution_command(["bootstrap"], "linux-remote-compute", selected)
        self.assertEqual(command, ["bootstrap", "--profile", "linux-remote-compute",
                                   "--agents", ",".join(selected), "--no-magpie"])
        self.assertNotIn("dsh", plan["agents"])
        self.assertNotIn("dsh-tui", plan["agents"])
        for broken in (
            {**plan, "agents": plan["agents"][:-1]},
            {**plan, "agents": plan["agents"] + [plan["agents"][0]]},
            {**plan, "agentPackages": [item for item in plan["agentPackages"] if item["name"] != "codegraph"]},
        ):
            with self.subTest(broken=broken), self.assertRaisesRegex(RuntimeError, "requested agent selection"):
                native_linux.require_selected_agents(broken, selected)

    def test_scoped_cli_records_selection_before_runtime_preflight(self):
        selected = ("kimi", "pi", "opencode", "claude", "codex", "minimax", "qoder", "commandcode")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            artifacts = root / "artifacts"
            arguments = ["native_linux.py", "--home", str(root / "home"), "--artifacts", str(artifacts),
                         "--ubuntu-release", "24.04", "--execution", "native", "--agents", ",".join(selected)]
            with mock.patch.object(sys, "argv", arguments), mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch("sys.stdout", new_callable=io.StringIO), mock.patch("sys.stderr", new_callable=io.StringIO):
                result = native_linux.main()
            self.assertEqual(result, 1)
            report = json.loads((artifacts / "report.json").read_text())
            self.assertEqual(report["agents"], list(selected))
            self.assertIn("selected public plan", report["magpie"]["public_plan"])
            self.assertIn("Linux x86_64 execution is required", report["reason"])

    def test_invalid_scoped_selection_fails_before_creating_artifacts(self):
        for agents in ("kimi,pi", "kimi,pi,opencode,claude,codex,minimax,qoder,commandcode,dsh",
                       "kimi,kimi,opencode,claude,codex,minimax,qoder,commandcode", ""):
            with self.subTest(agents=agents), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                artifacts = root / "artifacts"
                result = subprocess.run([
                    sys.executable, str(native_linux.SOURCE / "tests/native_linux.py"),
                    "--home", str(root / "home"), "--artifacts", str(artifacts),
                    "--ubuntu-release", "24.04", "--execution", "native", "--agents", agents,
                ], capture_output=True, text=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--agents must name", result.stderr)
                self.assertFalse(artifacts.exists())

    def test_a_plan_without_a_dsh_agent_is_rejected(self):
        plan = self.public_plan()
        native_linux.require_default_agents(plan)
        for missing in ("dsh", "dsh-tui"):
            with self.subTest(missing=missing):
                narrowed = {**plan, "agents": [name for name in plan["agents"] if name != missing]}
                with self.assertRaisesRegex(RuntimeError, "default agents"):
                    native_linux.require_default_agents(narrowed)


class LinuxDshAdapterProbeTests(unittest.TestCase):
    def test_omitted_dsh_does_not_probe_an_adapter(self):
        command = mock.Mock()
        result = native_linux.probe_dsh_adapter(Path("/synthetic-home"), None, command)
        self.assertEqual(result, {"status": "not-selected"})
        command.assert_not_called()

    def test_the_gate_reports_an_unvalidated_installed_adapter(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-linux-dsh-") as temporary:
            home = Path(temporary)
            launcher = home / ".local/bin/dst"
            launcher.parent.mkdir(parents=True)
            launcher.write_text(
                "#!/bin/sh\n"
                "[ \"$*\" = 'cli capabilities --json' ] || exit 2\n"
                "printf '%s\\n' '{\"runtimeVersion\":\"0.2.2-rc.1\",\"validated\":false}'\n")
            launcher.chmod(0o755)
            records = []
            def run_probe(arguments):
                return native_linux.run(arguments, env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                                        cwd=home, timeout=10, log=home / "probe.log", records=records)
            result = native_linux.probe_dsh_adapter(home, "0.2.2-rc.1", run_probe)
            self.assertEqual(result, {"status": "unvalidated", "runtime_version": "0.2.2-rc.1"})
            self.assertEqual(records[0]["command"][1:], ["cli", "capabilities", "--json"])
            cases = (
                ('{"runtimeVersion":"0.2.2-rc.1","validated":true}', 0, "validated"),
                ('{"runtimeVersion":"0.2.2-rc.5","validated":false}', 0, "unknown"),
                ('{"runtimeVersion":"0.2.2-rc.1","validated":"false"}', 0, "unknown"),
                ('invalid-json', 0, "unknown"),
                ('{"runtimeVersion":"0.2.2-rc.1","validated":true}', 3, "unknown"),
            )
            for output, exit_code, expected in cases:
                with self.subTest(output=output, exit_code=exit_code):
                    launcher.write_text(f"#!/bin/sh\nprintf '%s\\n' '{output}'\nexit {exit_code}\n")
                    self.assertEqual(native_linux.probe_dsh_adapter(
                        home, "0.2.2-rc.1", run_probe)["status"], expected)


class LinuxGitIgnoreEvidenceTests(unittest.TestCase):
    def test_first_mutation_remains_visible_when_reapply_restores_the_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            relative = ".config/git/ignore"
            evidence = {"path": relative, "checkpoints": [], "first_divergence": None}
            file = home / relative
            native_linux.record_git_ignore(home, evidence, "before-fresh-apply")
            file.parent.mkdir(parents=True)
            file.write_bytes(b"synthetic source")
            file.chmod(0o600)
            native_linux.record_git_ignore(home, evidence, "after-fresh-apply")
            native_linux.record_git_ignore(home, evidence, "before-fresh-discovery")
            file.write_bytes(b"synthetic mutation")
            native_linux.record_git_ignore(home, evidence, "after-fresh-discovery")
            file.write_bytes(b"synthetic source")
            native_linux.record_git_ignore(home, evidence, "after-reapply")

            self.assertEqual(evidence["first_divergence"],
                             {"after": "before-fresh-discovery", "at": "after-fresh-discovery"})
            states = [point["file"] for point in evidence["checkpoints"]]
            self.assertFalse(states[0]["exists"])
            self.assertEqual(states[1], {"exists": True, "mode": 0o600,
                                         "sha256": hashlib.sha256(b"synthetic source").hexdigest()})
            self.assertNotEqual(states[3]["sha256"], states[1]["sha256"])
            self.assertEqual(states[-1], states[1])
            self.assertNotIn("synthetic mutation", json.dumps(evidence))


class LinuxMiniMaxSqliteProbeTests(unittest.TestCase):
    def test_only_the_selected_affected_client_is_probed(self):
        command = mock.Mock()
        result = native_linux.probe_minimax_sqlite(
            Path("/device"), {"dsh", "dsh-tui"}, Path("/scratch"), command
        )
        self.assertEqual(result, {"selected_clients": [], "clients": {}})
        command.assert_not_called()

    def test_a_missing_installation_leaves_the_operation_unverified(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def command(arguments, **kwargs):
                return native_linux.run(arguments, log=root / "minimax-acp.log", records=[],
                                        timeout=10, **kwargs)

            report = native_linux.probe_minimax_sqlite(root / "absent", {"minimax"}, root, command)
        self.assertEqual(report["clients"]["minimax"], {
            "operation": "acp.initialize", "package_present": False, "native_binding_present": False,
            "status": "unverified", "reason": "ACP command could not start or complete",
        })

    def test_package_presence_and_acp_behavior_are_independent(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-linux-minimax-") as temporary:
            root = Path(temporary).resolve()
            home = root / "device"
            package = home / ".bun/managed/minimax/node_modules/better-sqlite3"
            package.mkdir(parents=True)
            (package / "package.json").write_text('{"name": "better-sqlite3"}')
            launcher = home / ".local/bin/mcode"
            launcher.parent.mkdir(parents=True)
            records = []

            def command(arguments, **kwargs):
                return native_linux.run(arguments, log=root / "minimax-acp.log", records=records,
                                        timeout=10, **kwargs)

            cases = (
                ("current_local_runtime_v2_migration_failed:sqlite:runtime-state:open:"
                 "Could not locate the bindings file", 1, "degraded", False),
                ("unexpected startup failure", 1, "unverified", False),
                ('{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":1}}', 0, "healthy", True),
                ('{"jsonrpc":"2.0","id":1,"error":{"code":-32603}}', 0, "unverified", True),
            )
            binding = package / "better_sqlite3.node"
            for output, exit_code, expected, has_binding in cases:
                with self.subTest(status=expected, exit_code=exit_code, binding=has_binding):
                    if has_binding:
                        binding.touch()
                    launcher.write_text(
                        f"#!{sys.executable}\n"
                        "import json, os, sys\n"
                        "assert sys.argv[1:] == ['acp']\n"
                        "assert os.environ['HOME'] == os.getcwd()\n"
                        "assert os.environ['XDG_CONFIG_HOME'].startswith(os.getcwd() + '/')\n"
                        "assert json.loads(sys.stdin.readline()) == {"
                        "'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', "
                        "'params': {'protocolVersion': 1, 'clientCapabilities': {}}}\n"
                        f"print({output!r})\n"
                        f"raise SystemExit({exit_code})\n"
                    )
                    launcher.chmod(0o755)
                    report = native_linux.probe_minimax_sqlite(home, {"minimax", "dsh"}, root, command)
                    self.assertEqual(report["selected_clients"], ["minimax"])
                    result = report["clients"]["minimax"]
                    self.assertEqual(result["operation"], "acp.initialize")
                    self.assertTrue(result["package_present"])
                    self.assertIs(result["native_binding_present"], has_binding)
                    self.assertEqual(result["status"], expected)
                    self.assertTrue(result["reason"])
                    self.assertEqual(records[-1]["exit_code"], exit_code)


class LinuxSuiteAuditTests(unittest.TestCase):
    def test_only_explicitly_unselected_standalone_profiles_are_outside_bootstrap(self):
        for suite, variable in (("test_table_tools_runtime", "DOTFILES_TEST_TABLE_VENVS"),
                                ("test_bioxai_runtime", "DOTFILES_TEST_BIOXAI_VENVS")):
            with self.subTest(suite=suite):
                skipped = {"test": suite + ".Checks.test_example",
                           "reason": f"set {variable} to the installed venv root"}
                summary = {"tests_run": 1, "successful": True, "skipped": [skipped]}
                self.assertEqual(native_linux.audit_suite(summary)["skipped"][0]["classification"],
                                 "unselected-scope")
                skipped["reason"] = "supplied Python environment is broken"
                with self.assertRaisesRegex(RuntimeError, "unexpected acceptance skips"):
                    native_linux.audit_suite(summary)

    def test_native_history_exclusions_are_named_and_other_required_skips_fail(self):
        summary = {"tests_run": 8, "successful": True, "skipped": [{
            "test": "test_portable_history_import.PortableHistoryImportTests.test_macos_nu_defaults_import_the_only_native_history",
            "reason": "native macOS history discovery"}]}
        audited = native_linux.audit_suite(summary)
        self.assertEqual(audited["skipped"][0]["classification"], "foreign-platform")
        self.assertEqual(audited["unexpected_skips"], 0)
        for identifier, reason in (
            ("test_codegraph.CodeGraphTests.test_managed_mcp_command_explores_only_an_explicitly_indexed_temporary_fixture",
             "requires the actual pinned CodeGraph CLI"),
            ("test_agent_payload.AgentPayloadTests.test_pinned_pi_resource_loader_reads_the_full_library_and_global_instructions",
             "requires the pinned Pi SDK module and managed Node"),
            ("test_portable_history_import.PortableHistoryImportTests.test_explicit_nu_text_uses_only_selected_file_and_filters_before_activation",
             "native macOS history discovery"),
        ):
            with self.subTest(test=identifier):
                with self.assertRaisesRegex(RuntimeError, "unexpected acceptance skips"):
                    native_linux.audit_suite({**summary, "skipped": [{"test": identifier, "reason": reason}]})

    def test_empty_failed_and_expected_failure_suites_cannot_pass(self):
        for summary in ({"tests_run": 0, "successful": True},
                        {"tests_run": 1, "successful": False},
                        {"tests_run": 1, "successful": True, "expected_failures": ["case"]}):
            with self.subTest(summary=summary), self.assertRaises(RuntimeError):
                native_linux.audit_suite(summary)

    def test_foreign_and_opt_in_scope_are_distinct(self):
        self.assertEqual(native_linux.classify_skip(
            "test_windows_deployment.WindowsBoundaryTests.test_plan",
            "set DOTFILES_TEST_POWERSHELL for the public Windows boundary"), "foreign-platform")
        self.assertEqual(native_linux.classify_skip(
            "test_package_resolution.PackageResolutionTests.test_resolve",
            "requires explicit isolated Pixi resolution for all supported targets"), "unselected-scope")
        self.assertEqual(native_linux.classify_skip(
            "test_shell_behavior.ShellBehaviorTests.test_shell", "missing borrowed shell: bash"), "unexpected")
        self.assertEqual(native_linux.classify_skip(
            "test_macos.MacOSProfileTests.test_native_verifier_reports_foreign_execution_as_unavailable",
            "this check exercises refusal on a foreign runtime"), "foreign-platform")
        self.assertEqual(native_linux.classify_skip(
            "test_wsl.WSLNativeBoundaryTests.test_disposable_distro_plan_pins_rootfs_and_never_provisions",
            "PowerShell parser/planning check requires DOTFILES_TEST_PWSH"), "foreign-platform")
        self.assertEqual(native_linux.classify_skip(
            "test_windows_deployment.WindowsBoundaryTests.test_normal_nu_startup_loads_the_rendered_environment_without_config_flags",
            "this local regression borrows the pinned Linux Nu executable"), "unexpected")

    def test_direct_suite_discovery_can_import_a_module_from_the_source_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "tests").mkdir()
            (root / "linux_gate_import_fixture.py").write_text("VALUE = 41\n")
            (root / "tests/test_linux_gate_import_scope.py").write_text(
                "import unittest\nfrom linux_gate_import_fixture import VALUE\n"
                "class SourceImportTests(unittest.TestCase):\n"
                "    def test_import(self): self.assertEqual(VALUE, 41)\n")
            destination = root / "suite.json"
            original_path = sys.path[:]
            try:
                with mock.patch.object(native_linux, "SOURCE", root), \
                        mock.patch.object(unittest, "defaultTestLoader", unittest.TestLoader()), \
                        mock.patch.object(sys, "stderr", io.StringIO()):
                    status = native_linux.suite_main("test_linux_gate_import_scope.py", destination)
                self.assertEqual(status, 0)
                self.assertEqual(json.loads(destination.read_text())["tests_run"], 1)
            finally:
                sys.path[:] = original_path
                sys.modules.pop("linux_gate_import_fixture", None)
                sys.modules.pop("test_linux_gate_import_scope", None)


class LinuxSnapshotAndVersionTests(unittest.TestCase):
    def test_exact_first_line_version_tokens_reject_extensions_and_later_lines(self):
        for output in ("chezmoi version v2.73.3, commit abc", "2.73.3 (Client)"):
            self.assertTrue(native_linux.first_line_version_matches(output, "2.73.3"))
        for output in ("client 2.73.30", "client 2.73.3.1", "client 2.73.3-beta.1",
                       "client 2.73.3+build.1", "client v2.73.3rc1", "client unknown\n2.73.3"):
            with self.subTest(output=output):
                self.assertFalse(native_linux.first_line_version_matches(output, "2.73.3"))

    def test_jsonc_configs_and_generated_metadata_fingerprints_retain_exact_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            settings = home / "settings.json"
            contents = b'{\n// managed JSONC\n"value": 1\n}\n'
            settings.write_bytes(contents)
            self.assertEqual(native_linux.snapshot_fingerprint(settings, home)["sha256"],
                             hashlib.sha256(contents).hexdigest())
            settings.write_text('{"a":1,"b":2}')
            first = native_linux.snapshot_fingerprint(settings, home)
            settings.write_text('{"b":2,"a":1}')
            self.assertNotEqual(first, native_linux.snapshot_fingerprint(settings, home))
            trampoline = home / ".pixi/bin/trampoline_configuration/nu.json"
            trampoline.parent.mkdir(parents=True)
            trampoline.write_text('{"a":1,"b":2}')
            first = native_linux.snapshot_fingerprint(trampoline, home)
            trampoline.write_text('{"b":2, "a":1}\n')
            self.assertNotEqual(first, native_linux.snapshot_fingerprint(trampoline, home))

    def test_strict_snapshot_keeps_executable_bytes_and_skills_but_excludes_generated_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            metadata = home / ".pixi/bin/trampoline_configuration/nu.json"
            skill = home / ".minimax/skills/example/SKILL.md"
            for path in (metadata, skill):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture")
            with mock.patch.object(native_linux, "source_managed_paths", return_value=set()), \
                    mock.patch.object(native_linux, "snapshot_fingerprint", return_value={"sha256": "fixture"}):
                snapshot = native_linux.snapshot(home, {"packages": [{"exposed": {"nu": "nu"}}], "agentPackages": []})
            self.assertNotIn(str(metadata.relative_to(home)), snapshot)
            self.assertIn(".pixi/bin/nu", snapshot)
            self.assertIn(str(skill.relative_to(home)), snapshot)
            executable = home / ".pixi/bin/nu"
            executable.write_bytes(b"first executable bytes")
            first = native_linux.snapshot_fingerprint(executable, home)
            executable.write_bytes(b"changed executable bytes")
            self.assertNotEqual(first, native_linux.snapshot_fingerprint(executable, home))

    def trampoline_fixture(self, home):
        registry = home / ".pixi/manifests/pixi-global.toml"
        registry.parent.mkdir(parents=True)
        registry.write_text('version = 1\n[envs.nushell]\nexposed = { nu = "nu" }\n')
        executable = home / ".pixi/envs/nushell/bin/nu"
        executable.parent.mkdir(parents=True)
        executable.write_text("synthetic executable")
        executable.chmod(0o755)
        metadata = home / ".pixi/bin/trampoline_configuration/nu.json"
        metadata.parent.mkdir(parents=True)
        values = {"exe": str(executable), "env": {"NU_LIB_DIRS": "initial"}, "path_diff": "initial-path"}
        metadata.write_text(json.dumps(values))
        plan = {"packages": [{"environment": "nushell", "exposed": {"nu": "nu"}}]}
        return metadata, values, plan

    def test_generated_activation_changes_are_captured_without_requiring_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            metadata, values, plan = self.trampoline_fixture(home)
            key = str(metadata.relative_to(home))
            before = native_linux.trampoline_metadata(home, plan)
            values["env"]["NU_LIB_DIRS"] = "reapplied"
            values["path_diff"] = "reapplied-path"
            metadata.write_text(json.dumps(values))
            after = native_linux.trampoline_metadata(home, plan)
            self.assertEqual(after[key]["values"], values)
            self.assertNotEqual(before[key]["values"], after[key]["values"])
            self.assertNotEqual(before[key]["sha256"], after[key]["sha256"])

    def test_generated_metadata_rejects_wrong_owned_prefix_missing_and_nonexecutable_targets(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            metadata, values, plan = self.trampoline_fixture(home)
            other = home / ".pixi/envs/other/bin/nu"
            other.parent.mkdir(parents=True)
            other.write_text("another environment")
            other.chmod(0o755)
            nonexecutable = home / ".pixi/envs/nushell/bin/no-execute"
            nonexecutable.write_text("not executable")
            nonexecutable.chmod(0o644)
            for target in (other, nonexecutable, nonexecutable.with_name("missing")):
                with self.subTest(target=target):
                    values["exe"] = str(target)
                    metadata.write_text(json.dumps(values))
                    with self.assertRaisesRegex(RuntimeError, "outside its owned prefix"):
                        native_linux.trampoline_metadata(home, plan)


class LinuxOwnedSnapshotTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-owned-snapshot-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.home = self.root / "device with spaces"
        self.source = self.root / "source"
        payload = self.source / "deployment/agent-payload/targets.tsv"
        payload.parent.mkdir(parents=True)
        payload.write_text("file|RTK.md|.agents/RTK.md\nfile|CLIENTS.md|.agents/CLIENTS.md\n"
                           "block|AGENTS.md|.codex/AGENTS.md\nretire|AGENTS.md|.retired/AGENTS.md\n"
                           "tree|skills|.agents/skills\n")
        clients = self.source / "deployment/client-settings/targets.tsv"
        clients.parent.mkdir(parents=True)
        clients.write_text("yaml|client.yaml|.caveman/caveman.yaml|client\n")
        self.source_patch = mock.patch.object(native_linux, "SOURCE", self.source)
        self.source_patch.start()
        self.addCleanup(self.source_patch.stop)
        self.owned = tuple(str(Path(name)) for name in (
            ".config/atuin/config.toml", ".gitconfig", ".agents/RTK.md", ".agents/CLIENTS.md",
            ".codex/AGENTS.md", ".caveman/caveman.yaml", ".agents/skills/demo/SKILL.md"))
        for relative in self.owned:
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("original configuration\n")
        binary = self.home / ".local/bin/chezmoi"
        binary.parent.mkdir(parents=True)
        binary.write_text("fixture manager")
        query = mock.patch.object(native_linux.subprocess, "run", return_value=mock.Mock(
            stdout=b".config/atuin/config.toml\0.gitconfig\0"))
        self.query = query.start()
        self.addCleanup(query.stop)
        self.plan = {"packages": [], "agentPackages": []}

    def test_source_inventory_uses_the_isolated_boundary_and_lists_missing_targets(self):
        target = self.home / ".config/atuin/config.toml"
        target.unlink()
        self.assertIn(target, native_linux.source_managed_paths(self.home))
        arguments = self.query.call_args.args[0]
        for flag, expected in (("--source", self.source), ("--destination", self.home),
                               ("--config", self.home / ".config/chezmoi/chezmoi.toml"),
                               ("--cache", self.home / ".cache/chezmoi"),
                               ("--persistent-state", self.home / ".config/chezmoi/chezmoistate.boltdb")):
            self.assertEqual(arguments[arguments.index(flag) + 1], str(expected))
        self.assertEqual(arguments[-4:], ["managed", "--include=files", "--path-style=relative", "--nul-path-separator"])

    def test_changes_to_source_payload_and_merged_owned_configuration_change_snapshot(self):
        before = native_linux.snapshot(self.home, self.plan)
        self.assertTrue(set(self.owned).issubset(before))
        self.assertNotIn(str(Path(".retired/AGENTS.md")), before)
        for relative in self.owned:
            with self.subTest(path=relative):
                path = self.home / relative
                original = path.read_bytes()
                path.write_text("altered configuration\n")
                after = native_linux.snapshot(self.home, self.plan)
                self.assertNotEqual(before[relative], after[relative])
                path.write_bytes(original)

    def test_removed_source_owned_configuration_fails_instead_of_disappearing_from_snapshot(self):
        (self.home / ".config/atuin/config.toml").unlink()
        with self.assertRaises(RuntimeError) as caught:
            native_linux.snapshot(self.home, self.plan)
        self.assertIn(str(Path(".config/atuin/config.toml")), str(caught.exception))

    def test_owned_configuration_mode_changes_are_recorded(self):
        path = self.home / ".agents/RTK.md"
        path.chmod(0o600)
        before = native_linux.snapshot(self.home, self.plan)
        path.chmod(0o644)
        after = native_linux.snapshot(self.home, self.plan)
        self.assertNotEqual(before[str(Path(".agents/RTK.md"))], after[str(Path(".agents/RTK.md"))])

    def test_source_inventory_rejects_paths_outside_the_selected_home(self):
        for name in (b"../outside\0", b"/outside\0"):
            with self.subTest(name=name):
                self.query.return_value.stdout = name
                with self.assertRaisesRegex(RuntimeError, "invalid source-owned path"):
                    native_linux.source_managed_paths(self.home)


class LinuxIsolationTests(unittest.TestCase):
    def test_cgroup_v2_quota_is_the_budget_and_not_the_visible_host_cpu_count(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(os, "cpu_count", return_value=14), \
             mock.patch.object(os, "sched_getaffinity", return_value=set(range(9)), create=True):
            root = Path(temporary)
            (root / "cpu.max").write_text("250000 100000\n")
            (root / "memory.max").write_text("2147483648\n")
            (root / "cpu.stat").write_text("nr_throttled 4\nthrottled_usec 123\n")
            resources = native_linux.resource_snapshot(root)
        self.assertEqual(resources["host_visible_cpus"], 14)
        self.assertEqual(resources["affinity_cpus"], 9)
        self.assertEqual(resources["task_cpu_grant"], 4)
        self.assertEqual(resources["task_memory_bytes"], 8589934592)
        self.assertEqual(resources["usable_cpus"], 2.5)
        self.assertEqual(resources["child_parallelism"], 1)
        self.assertEqual(resources["cgroup_memory_limit_bytes"], 2147483648)
        self.assertEqual(resources["usable_memory_bytes"], 2147483648)
        self.assertEqual(resources["cpu_stat"]["throttled_usec"], 123)

    def test_cgroup_v1_unlimited_sentinels_keep_the_explicit_task_grant(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(os, "cpu_count", return_value=14), \
             mock.patch.object(os, "sched_getaffinity", return_value=set(range(9)), create=True):
            root = Path(temporary)
            (root / "cpu").mkdir()
            (root / "memory").mkdir()
            (root / "cpu/cpu.cfs_quota_us").write_text("-1\n")
            (root / "cpu/cpu.cfs_period_us").write_text("100000\n")
            (root / "memory/memory.limit_in_bytes").write_text("9223372036854771712\n")
            resources = native_linux.resource_snapshot(root)
        self.assertIsNone(resources["cgroup_cpu_quota"])
        self.assertIsNone(resources["cgroup_memory_limit_bytes"])
        self.assertEqual(resources["cgroup_cpu_state"], "unlimited")
        self.assertEqual(resources["cgroup_memory_state"], "unlimited")
        self.assertEqual(resources["usable_cpus"], 4)
        self.assertEqual(resources["child_parallelism"], 3)
        self.assertEqual(resources["usable_memory_bytes"], 8589934592)

    def test_mixed_controllers_are_measured_independently(self):
        probe = native_linux.resource_budget
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(os, "cpu_count", return_value=14), \
             mock.patch.object(os, "sched_getaffinity", return_value={0, 1}, create=True):
            root = Path(temporary)
            combined = root / "cpu,cpuacct"
            combined.mkdir()
            (combined / "cpu.cfs_quota_us").write_text("300000\n")
            (combined / "cpu.cfs_period_us").write_text("100000\n")
            memory_v1 = root / "memory/memory.limit_in_bytes"
            memory_v1.parent.mkdir()
            memory_v1.write_text("3145728\n")
            (root / "cpu.max").write_text("max 100000\n")
            preferred = probe.resource_snapshot(root, task_memory_bytes=1048576)
            self.assertEqual(preferred["cgroup_cpu_state"], "unlimited")
            self.assertEqual(preferred["memory_cgroup"], str(memory_v1))
            self.assertEqual(preferred["usable_memory_bytes"], 1048576)

            (root / "cpu.max").unlink()
            memory_v2 = root / "memory.max"
            memory_v2.write_text("2097152\n")
            measured = probe.resource_snapshot(root)
            self.assertEqual(measured["cgroup_cpu_quota"], 3)
            self.assertEqual(measured["cpu_cgroup"], str(combined))
            self.assertEqual(measured["memory_cgroup"], str(memory_v2))
            self.assertEqual(measured["usable_cpus"], 2)
            self.assertEqual(measured["child_parallelism"], 1)

    def test_unknown_limits_start_at_half_and_malformed_v2_does_not_use_stale_v1_cpu(self):
        probe = native_linux.resource_budget
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(os, "cpu_count", return_value=14), \
             mock.patch.object(os, "sched_getaffinity", return_value=set(range(8)), create=True):
            root = Path(temporary)
            missing = probe.resource_snapshot(root)
            self.assertIsNone(missing["cpu_cgroup"])
            self.assertIsNone(missing["usable_memory_bytes"])
            self.assertEqual(missing["child_parallelism"], 4)

            (root / "cpu").mkdir()
            (root / "cpu/cpu.cfs_quota_us").write_text("300000\n")
            (root / "cpu/cpu.cfs_period_us").write_text("100000\n")
            (root / "cpu.max").write_text("300000 0\n")
            (root / "memory.max").write_text("unknown-ceiling\n")
            malformed = probe.resource_snapshot(root)
            self.assertEqual(malformed["cgroup_cpu_state"], "unknown")
            self.assertEqual(malformed["cgroup_memory_state"], "unknown")
            self.assertEqual(malformed["cpu_cgroup"], str(root))
            self.assertEqual(malformed["child_parallelism"], 4)

    def test_memory_use_headroom_and_reclaim_counters_follow_the_reported_limit_layout(self):
        probe = native_linux.resource_budget
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "memory").mkdir()
            (root / "memory/memory.limit_in_bytes").write_text("68719476736\n")
            (root / "memory/memory.usage_in_bytes").write_text("68600840192\n")
            (root / "memory/memory.stat").write_text("cache 53014216704\nrss 10907566080\nshmem 17096704\n")
            (root / "memory/memory.failcnt").write_text("2241340212\n")
            (root / "memory/memory.oom_control").write_text("oom_kill_disable 0\nunder_oom 0\noom_kill 3\n")
            v1 = probe.resource_snapshot(root)
            self.assertEqual(v1["memory_cgroup"], str(root / "memory/memory.limit_in_bytes"))
            self.assertEqual(v1["cgroup_memory_usage_bytes"], 68600840192)
            self.assertEqual(v1["cgroup_memory_anon_bytes"], 10907566080)
            self.assertEqual(v1["cgroup_memory_file_bytes"], 53014216704)
            self.assertEqual(v1["cgroup_memory_shmem_bytes"], 17096704)
            self.assertEqual(v1["cgroup_memory_unreclaimable_bytes"], 10924662784)
            self.assertEqual(v1["cgroup_memory_headroom_bytes"], 118636544)
            self.assertEqual(v1["cgroup_memory_limit_hits"], 2241340212)
            self.assertEqual(v1["cgroup_memory_oom_kills"], 3)

            (root / "memory.max").write_text("68719476736\n")
            (root / "memory.current").write_text("68600840192\n")
            (root / "memory.stat").write_text("anon 10907566080\nfile 53014216704\nshmem 17096704\nkernel 4096\n")
            (root / "memory.events").write_text("low 0\nhigh 0\nmax 7\noom 0\noom_kill 2\n")
            v2 = probe.resource_snapshot(root)
            self.assertEqual(v2["memory_cgroup"], str(root / "memory.max"))
            self.assertEqual(v2["cgroup_memory_usage_bytes"], 68600840192)
            self.assertEqual(v2["cgroup_memory_anon_bytes"], 10907566080)
            self.assertEqual(v2["cgroup_memory_file_bytes"], 53014216704)
            self.assertEqual(v2["cgroup_memory_unreclaimable_bytes"], 10924662784)
            self.assertEqual(v2["cgroup_memory_headroom_bytes"], 118636544)
            self.assertEqual(v2["cgroup_memory_limit_hits"], 7)
            self.assertEqual(v2["cgroup_memory_oom_kills"], 2)

    def test_resource_cli_reports_sub_cpu_quota_and_rejects_invalid_task_grants(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "cpu.max").write_text("50000 100000\n")
            (root / "memory.max").write_text("max\n")
            command = [sys.executable, native_linux.resource_budget.__file__, "--cgroup-root", str(root)]
            result = subprocess.run([*command, "--task-cpus", "2.5", "--task-memory-bytes", "1048576"],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            resources = json.loads(result.stdout)
            self.assertEqual(resources["usable_cpus"], 0.5)
            self.assertEqual(resources["child_parallelism"], 1)
            self.assertEqual(resources["usable_memory_bytes"], 1048576)
            for argument, value in (("--task-cpus", "nan"), ("--task-cpus", "0"),
                                    ("--task-memory-bytes", "-1")):
                with self.subTest(argument=argument, value=value):
                    invalid = subprocess.run([*command, argument, value], capture_output=True,
                                             text=True, timeout=10)
                    self.assertEqual(invalid.returncode, 2)
                    self.assertIn(argument, invalid.stderr)
                    self.assertEqual(invalid.stdout, "")

    def test_child_environment_applies_the_measured_worker_bound(self):
        with mock.patch.object(native_linux, "resource_snapshot", return_value={"child_parallelism": 2}):
            environment = native_linux.clean_environment(Path("/fixture"), Path("/fixture/tmp"))
        self.assertEqual(environment["MAKEFLAGS"], "-j2")
        for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "RAYON_NUM_THREADS"):
            self.assertEqual(environment[name], "2")

    def test_existing_or_overlapping_home_is_refused_before_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / "source"
            source.mkdir()
            home = root / "home"
            artifacts = root / "artifacts"
            native_linux.validate_paths(home, artifacts, source)
            self.assertFalse(home.exists())
            self.assertFalse(artifacts.exists())
            home.mkdir()
            with self.assertRaisesRegex(RuntimeError, "fresh"):
                native_linux.validate_paths(home, artifacts, source)
            with self.assertRaisesRegex(RuntimeError, "source tree"):
                native_linux.validate_paths(source / "home", artifacts, source)
            with self.assertRaisesRegex(RuntimeError, "overlap"):
                native_linux.validate_paths(root / "other", root / "other/artifacts", source)

    def test_environment_drops_credentials_and_installed_prefixes(self):
        with mock.patch.dict(os.environ, {"GLM_API_TOKEN": "synthetic", "PIXI_HOME": "/old/pixi",
                                          "BASH_ENV": "/old/bash", "HTTP_PROXY": "http://example.invalid:9000"}, clear=True):
            environment = native_linux.clean_environment(Path("/task/home"), Path("/task/tmp"))
        self.assertNotIn("GLM_API_TOKEN", environment)
        self.assertNotIn("PIXI_HOME", environment)
        self.assertNotIn("BASH_ENV", environment)
        self.assertEqual(environment["HTTP_PROXY"], "http://example.invalid:9000")
        self.assertEqual(environment["HOME"], "/task/home")

    def test_deterministic_environment_borrows_tools_without_device_state_or_install_opt_ins(self):
        tools = {
            "HOME": "/task/installed home", "PATH": "/task/installed home/.bun/bin:/usr/bin",
            "PIXI_HOME": "/task/installed home/.pixi", "BUN_INSTALL": "/task/installed home/.bun",
            "CARGO_HOME": "/task/installed home/.cargo", "RUSTUP_HOME": "/task/installed home/.rustup",
            "XDG_CONFIG_HOME": "/task/installed home/.config", "ATUIN_CONFIG_DIR": "/task/installed home/.config/atuin",
            "CODEX_HOME": "/task/installed home/.codex", "LD_LIBRARY_PATH": "/task/installed home/lib",
            "DOTFILES_TEST_NODE": "/task/installed home/.pixi/bin/node",
            "DOTFILES_TEST_ZSH": "/task/installed home/.pixi/bin/zsh",
            "DOTFILES_TEST_TOOL_HOME": "/task/installed home",
            "DOTFILES_TEST_ROLE": "remote-compute", "DOTFILES_TEST_PLATFORM": "linux",
            "DOTFILES_TEST_INSTALL": "1", "DOTFILES_TEST_AGENT_INSTALL": "1",
        }
        with mock.patch.dict(os.environ, tools, clear=True):
            environment = native_linux.deterministic_environment(Path("/task/control"), Path("/task/tmp"), tools)
        self.assertEqual(environment["HOME"], "/task/control")
        self.assertEqual(environment["PATH"], "/usr/bin:/bin:/usr/sbin:/sbin")
        self.assertEqual({name: value for name, value in environment.items() if name.startswith("DOTFILES_TEST_")},
                         {name: tools[name] for name in ("DOTFILES_TEST_NODE", "DOTFILES_TEST_ZSH", "DOTFILES_TEST_TOOL_HOME")})
        for name in ("PIXI_HOME", "BUN_INSTALL", "CARGO_HOME", "RUSTUP_HOME", "XDG_CONFIG_HOME",
                     "ATUIN_CONFIG_DIR", "CODEX_HOME", "LD_LIBRARY_PATH"):
            self.assertNotIn(name, environment)


@unittest.skipUnless(os.name == "posix", "Linux gate process groups require POSIX")
class LinuxCommandBoundsTests(unittest.TestCase):
    def test_verbose_output_is_bounded_and_keeps_the_failure_tail(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            records = []
            log = root / "command.log"
            with mock.patch.object(native_linux, "LOG_LIMIT", 128):
                output = native_linux.run(
                    [sys.executable, "-c", "print('x' * 4096); print('last diagnostic')"],
                    env=dict(os.environ), cwd=root, timeout=10, log=log, records=records)
            self.assertIn("last diagnostic", output)
            self.assertLess(len(output.encode()), 129)
            self.assertLess(log.stat().st_size, 200)
            self.assertTrue(records[0]["log_truncated"])
            self.assertGreater(records[0]["output_bytes"], 4096)

    def test_timeout_stops_a_redirected_grandchild_that_ignores_term(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            heartbeat = root / "heartbeat"
            pid_file = root / "child.pid"
            child = ("import os,signal,time; from pathlib import Path; "
                     "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                     f"Path({str(pid_file)!r}).write_text(str(os.getpid())); "
                     f"target=Path({str(heartbeat)!r}); "
                     "exec('while True:\\n target.write_text(str(time.time()))\\n time.sleep(0.02)')")
            parent = ("import subprocess,sys,time; "
                      f"subprocess.Popen([sys.executable,'-c',{child!r}], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
                      "time.sleep(30)")
            records = []
            try:
                with self.assertRaisesRegex(RuntimeError, "timed out"):
                    native_linux.run([sys.executable, "-c", parent], env=dict(os.environ), cwd=root,
                                     timeout=1, log=root / "timeout.log", records=records)
                self.assertTrue(heartbeat.exists(), "fixture child never started")
                before = heartbeat.read_bytes()
                time.sleep(0.1)
                self.assertEqual(heartbeat.read_bytes(), before)
                self.assertTrue(records[0]["timed_out"])
            finally:
                if pid_file.exists():
                    try:
                        os.kill(int(pid_file.read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass


class LinuxMagpieIsolationTests(unittest.TestCase):
    """The synthetic Linux gate keeps Magpie wiring honest without a live gateway."""

    def test_default_public_plan_requires_magpie_and_its_apply_action(self):
        plan = {"magpie": True, "actions": ["install-agents", "magpie-apply"]}
        native_linux.require_public_magpie_enabled(plan)
        for broken in (
            {**plan, "magpie": False},
            {**plan, "magpie": None},
            {"magpie": True, "actions": ["install-agents"]},
            {"actions": ["magpie-apply"]},
        ):
            with self.subTest(broken=broken), self.assertRaisesRegex(RuntimeError, "[Mm]agpie"):
                native_linux.require_public_magpie_enabled(broken)

    @unittest.skipUnless(os.name == "posix", "the public plan uses bootstrap.sh")
    def test_real_public_linux_plan_still_enables_magpie(self):
        plan = LinuxDefaultAgentSelectionTests().public_plan()
        native_linux.require_public_magpie_enabled(plan)
        self.assertIs(plan["magpie"], True)
        self.assertIn("magpie-apply", plan["actions"])

    def test_execution_command_runs_the_full_default_without_gateway_wiring(self):
        base = ["/bin/bash", "bootstrap.sh", "--home", "/task/home"]
        command = native_linux.bootstrap_execution_command(base, "linux-remote-compute")
        self.assertEqual(command[:len(base)], base)
        self.assertEqual(command[len(base):],
                         ["--profile", "linux-remote-compute", "--no-magpie"])
        self.assertEqual(command.count("--no-magpie"), 1)

    def test_report_scope_labels_gateway_and_end_to_end_exclusions(self):
        scope = native_linux.magpie_report_scope()
        self.assertIn("enabled", scope["public_plan"])
        self.assertIn("excluded", scope["gateway"])
        self.assertLessEqual(scope["gateway"].count("excluded"), 1)
        self.assertIn("excluded", scope["provider_accounts"])
        self.assertIn("pending", scope["cli_installation"])

    def test_cli_pin_reads_only_the_native_linux_row(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            catalog = root / "deployment/magpie/releases.tsv"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(
                "# comment\n"
                "magpie|0.1.4404|linux-amd64|https://example.invalid/a|" + "a" * 64 + "\n"
                "magpie|0.1.4404|linux-arm64|https://example.invalid/b|" + "b" * 64 + "\n")
            pin = native_linux.magpie_cli_pin(root)
        self.assertEqual(pin, {"version": "0.1.4404", "target": "linux-amd64",
                               "url": "https://example.invalid/a", "digest": "a" * 64})

    def test_cli_pin_rejects_missing_wrong_target_and_malformed_catalogs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            catalog = root / "deployment/magpie/releases.tsv"
            catalog.parent.mkdir(parents=True)
            with self.subTest(case="missing"):
                with self.assertRaisesRegex(RuntimeError, "missing from the source"):
                    native_linux.magpie_cli_pin(root)
            catalog.write_text("magpie|0.1.4404|windows-amd64|https://example.invalid/a|"
                               + "a" * 64 + "\n")
            with self.subTest(case="wrong target"):
                with self.assertRaisesRegex(RuntimeError, "no native Linux"):
                    native_linux.magpie_cli_pin(root)
            catalog.write_text("magpie|not-a-version|linux-amd64|https://example.invalid/a|"
                               + "a" * 64 + "\n")
            with self.subTest(case="bad version"):
                with self.assertRaisesRegex(RuntimeError, "version is malformed"):
                    native_linux.magpie_cli_pin(root)
            catalog.write_text("magpie|0.1.4404|linux-amd64|https://example.invalid/a|deadbeef\n")
            with self.subTest(case="bad digest"):
                with self.assertRaisesRegex(RuntimeError, "digest is malformed"):
                    native_linux.magpie_cli_pin(root)

    def test_no_gateway_state_is_detected_without_touching_a_live_gateway(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            native_linux.require_no_gateway(home)
            pid_file = home / native_linux.MAGPIE_GATEWAY_PID
            pid_file.parent.mkdir(parents=True)
            pid_file.write_text("123\n")
            with self.assertRaisesRegex(RuntimeError, "started a gateway"):
                native_linux.require_no_gateway(home)

    def test_cli_evidence_requires_a_regular_executable_matching_the_pin(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            fake_cli = b"#!/bin/sh\necho 'magpie 0.1.4404'\n"
            pin = {"version": "0.1.4404", "target": "linux-amd64",
                   "digest": hashlib.sha256(fake_cli).hexdigest()}
            cli = home / native_linux.MAGPIE_CLI_RELATIVE
            cli.parent.mkdir(parents=True)
            version_command = mock.Mock(return_value="magpie 0.1.4404\n")
            with self.subTest(case="missing"):
                with self.assertRaisesRegex(RuntimeError, "not installed as a regular executable"):
                    native_linux.verify_magpie_cli_install(home, version_command, pin)
                version_command.assert_not_called()
            cli.write_bytes(fake_cli)
            with self.subTest(case="not executable"):
                with self.assertRaisesRegex(RuntimeError, "not installed as a regular executable"):
                    native_linux.verify_magpie_cli_install(home, version_command, pin)
                version_command.assert_not_called()
            cli.chmod(0o755)
            wrong_command = mock.Mock(return_value="magpie 0.1.4405\n")
            with self.subTest(case="wrong version"):
                with self.assertRaisesRegex(RuntimeError, "differs from the catalog pin"):
                    native_linux.verify_magpie_cli_install(home, wrong_command, pin)
                wrong_command.assert_called_once_with()
            link = home / "alias"
            link.symlink_to(cli)
            link_command = mock.Mock(return_value="magpie 0.1.4404\n")
            with self.subTest(case="symlink"):
                with self.assertRaisesRegex(RuntimeError, "not installed as a regular executable"):
                    native_linux.verify_magpie_cli_install(
                        home, link_command, pin, cli_relative=str(link.relative_to(home)))
                link_command.assert_not_called()

    def test_same_version_wrong_digest_is_rejected_before_the_version_callback(self):
        """A matching version string alone cannot prove the installed bytes are pinned."""
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            fake_cli = b"#!/bin/sh\necho 'magpie 0.1.4404'\n"
            cli = home / native_linux.MAGPIE_CLI_RELATIVE
            cli.parent.mkdir(parents=True)
            cli.write_bytes(fake_cli)
            cli.chmod(0o755)
            version_command = mock.Mock(return_value="magpie 0.1.4404\n")
            for broken in (
                {"version": "0.1.4404", "target": "linux-amd64",
                 "digest": hashlib.sha256(b"a substituted executable").hexdigest()},
                {"version": "0.1.4404", "target": "linux-amd64",
                 "digest": hashlib.sha256(b"other bytes").hexdigest()},
                {"version": "0.1.4404", "target": "linux-amd64"},
            ):
                with self.subTest(pin=broken):
                    with self.assertRaisesRegex(RuntimeError, "digest"):
                        native_linux.verify_magpie_cli_install(home, version_command, broken)
                    version_command.assert_not_called()

    def test_matching_digest_invokes_the_version_callback_and_records_evidence(self):
        """The pinned bytes pass once and the bounded version command runs exactly once."""
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            fake_cli = b"#!/bin/sh\necho 'magpie 0.1.4404'\n"
            pin = {"version": "0.1.4404", "target": "linux-amd64",
                   "digest": hashlib.sha256(fake_cli).hexdigest()}
            cli = home / native_linux.MAGPIE_CLI_RELATIVE
            cli.parent.mkdir(parents=True)
            cli.write_bytes(fake_cli)
            cli.chmod(0o755)
            version_command = mock.Mock(return_value="magpie 0.1.4404\n")
            evidence = native_linux.verify_magpie_cli_install(home, version_command, pin)
            version_command.assert_called_once_with()
            self.assertEqual(evidence, {"version": "0.1.4404", "target": "linux-amd64",
                                        "cli": native_linux.MAGPIE_CLI_RELATIVE,
                                        "gateway": "not started"})


if __name__ == "__main__":
    unittest.main()
