"""Deployment acceptance checks; all writes stay in disposable environments."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pins import common_pin, manager_pin

SOURCE = Path(__file__).resolve().parents[1]


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-deployment-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.original_home = self.root / "original"
        self.original_home.mkdir()
        self.env = os.environ.copy()
        for name in tuple(self.env):
            if name.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "ATUIN_", "UV_")) or name in (
                "GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN", "NODE_OPTIONS", "ENV", "BASH_ENV",
            ):
                self.env.pop(name)
        self.env["DOTFILES_SKILLS_DIR"] = str(SOURCE / "tests/fixtures/skill-library")
        self.env["HOME"] = str(self.original_home)
        # Guard the network/account/system boundary even while a red test runs
        # against an older bootstrap that does not understand --plan.
        self.guards = self.root / "guards"
        self.guards.mkdir()
        for name in ("curl", "sudo", "chsh", "kubectl"):
            command = self.guards / name
            command.write_text('#!/bin/sh\nprintf "forbidden external command: %s\\n" "$0" >&2\nexit 91\n')
            command.chmod(0o755)
        self.env["PATH"] = f"{self.guards}:{self.env['PATH']}"

    def deploy(self, *arguments, env=None):
        command = ["bash", str(SOURCE / "bootstrap.sh"), "--home", str(self.home), *arguments]
        return subprocess.run(command, env=env or self.env, cwd=SOURCE, capture_output=True, text=True, timeout=30)

    def plan(self, *arguments, env=None):
        result = self.deploy("--plan", *arguments, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_posix_environment(self):
        managed = [str(self.home / name) for name in
                   (".bun/bin", ".local/bin", ".pixi/bin", ".cargo/bin")]
        user_path = str(self.home / "personal tools")
        original = [user_path, managed[2], "/usr/bin", managed[1], managed[0],
                    "/bin", managed[3], managed[2]]
        editor = "device editor"
        mamba = str(self.home / "personal tools/micromamba")
        result = subprocess.run(
            ["/bin/sh", "-ec", '''
for startup in first second; do
    . "$HOME/.env_core"
    printf '%s\n' "$PATH" "$EDITOR" "$MAMBA_EXE" "$GIZMO" "$BIO_GIZMO" "$NUSHELL_PATH"
done
'''], env={"HOME": str(self.home), "PATH": ":".join(original),
           "EDITOR": editor, "MAMBA_EXE": mamba},
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        expected_path = managed + [user_path, "/usr/bin", "/bin"]
        legacy = [str(self.home / "joey" / name) for name in
                  ("gizmo", "bio_gizmo", "gizmo/nushell")]
        expected = [":".join(expected_path), editor, mamba, *legacy]
        self.assertEqual(result.stdout.splitlines(), expected * 2)

    def assert_applied_login_behavior(self, shell, options, login):
        probe = '''
case $- in *i*) interactive=yes ;; *) interactive=no ;; esac
if [ -t 0 ]; then input=yes; else input=no; fi
if [ -t 1 ]; then output=yes; else output=no; fi
printf '%s %s %s %s\\n' "$$" "$interactive" "$input" "$output" > "$DOTFILES_TEST_LOGIN_RESULT"
. "$HOME/$1"
printf 'returned %s\\n' "$?" >> "$DOTFILES_TEST_LOGIN_RESULT"
'''
        result_path = self.root / "login-probe"
        nu = self.guards / "nu"
        nu.write_text('''#!/bin/sh
printf 'nu %s %s\\n' "$$" "$#" >> "$DOTFILES_TEST_LOGIN_RESULT"
printf '%s\\n' "$@" >> "$DOTFILES_TEST_LOGIN_RESULT"
''')
        nu.chmod(0o755)

        def assert_case(terminal, *, startup=login, interactive=True, input_tty=True, output_tty=True,
                        have_nu=True, marker=None, expect_nu=False):
            result_path.unlink(missing_ok=True)
            env = {"HOME": str(self.home), "ZDOTDIR": str(self.home), "TERM": "dumb",
                   "PATH": str(self.guards if have_nu else self.root / "no-tools"),
                   "DOTFILES_TEST_LOGIN_RESULT": str(result_path)}
            if marker:
                env[marker] = "synthetic"
            run = subprocess.run([shell, *options, *(["-i"] if interactive else []),
                                  "-c", probe, "dotfiles-login-probe", startup],
                                 stdin=terminal if input_tty else subprocess.DEVNULL,
                                 stdout=terminal if output_tty else subprocess.PIPE,
                                 stderr=subprocess.PIPE, env=env, cwd=self.home, text=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)
            initial, *events = result_path.read_text().splitlines()
            pid, *shell_state = initial.split()
            self.assertEqual(shell_state, ["yes" if state else "no" for state in (interactive, input_tty, output_tty)])
            self.assertEqual(events, [f"nu {pid} 1", "--login"] if expect_nu else ["returned 0"])

        master, terminal = os.openpty()
        try:
            for case, settings in (
                ("ordinary login", {"expect_nu": True}),
                ("noninteractive", {"interactive": False}),
                ("stdin-only terminal", {"output_tty": False}),
                ("stdout-only terminal", {"input_tty": False}),
                ("missing nu", {"have_nu": False}),
            ):
                with self.subTest(case=case):
                    assert_case(terminal, **settings)
            for marker in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY",
                           "CODEX_THREAD_ID", "DOTFILES_SECONDARY_SHELL"):
                with self.subTest(marker=marker):
                    assert_case(terminal, marker=marker)
            if login == ".bash_profile":
                with self.subTest(startup=".bashrc"):
                    assert_case(terminal, startup=".bashrc")
        finally:
            os.close(terminal)
            os.close(master)

    def assert_pane_launcher_fallback(self, shell):
        tools = self.home / "fixture-tools"
        tools.mkdir()
        for interpreter in ("bash", "zsh"):
            shim = tools / interpreter
            shim.write_text('''#!/bin/sh
printf '%s\\n' "${0##*/}" "$@"
''')
            shim.chmod(0o755)
        result = subprocess.run([self.home / ".local/bin/nu-login", "-c", "synthetic command"],
                                env={"HOME": str(self.home), "PATH": str(tools)},
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [shell, "-c", "synthetic command"])

    def read_jsonc_object(self, chezmoi, path):
        result = subprocess.run(
            [chezmoi, "--config", "/dev/null", "--config-format", "toml", "--no-tty",
             "execute-template",
             '{{ include (env "DOTFILES_TEST_JSONC") | fromJsonc | toJson }}'],
            env={"HOME": str(self.original_home), "PATH": "/usr/bin:/bin",
                 "DOTFILES_TEST_JSONC": str(path)},
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, f"{path} must parse as JSONC")
        parsed = json.loads(result.stdout)
        self.assertIsInstance(parsed, dict, f"{path} must contain a JSONC object")
        return parsed

    def assert_remote_terminal_settings(self, settings):
        profiles = settings["terminal.integrated.profiles.linux"]
        terminal_environment = settings["terminal.integrated.env.linux"]
        with self.subTest(setting="Bash default"):
            name = settings["terminal.integrated.defaultProfile.linux"]
            self.assertEqual(name, "bash")
            self.assertEqual(profiles[name]["path"], str(self.home / ".pixi/bin/bash"))
            self.assertEqual(profiles[name]["args"], ["--login", "-i"])
            self.assertEqual(terminal_environment["SHELL"], profiles[name]["path"])
        with self.subTest(setting="secondary-shell startup"):
            nu = self.guards / "nu"
            nu.write_text("#!/bin/sh\nexit 91\n")
            nu.chmod(0o755)
            environment = {"HOME": str(self.home), "PATH": f"{self.guards}:/usr/bin:/bin"}
            command = ["/bin/bash", "-c", '. "$HOME/.env_core" && _dotfiles_can_start_nu']
            primary, terminal = os.openpty()
            try:
                ordinary = subprocess.run(command, stdin=terminal, stdout=terminal,
                                          env=environment, timeout=10)
                editor = subprocess.run(command, stdin=terminal, stdout=terminal, timeout=10,
                                        env=dict(environment, **profiles["bash"].get("env", {})))
            finally:
                os.close(terminal)
                os.close(primary)
            self.assertEqual(ordinary.returncode, 0)
            self.assertEqual(editor.returncode, 1)
        with self.subTest(setting="watcher polling"):
            self.assertEqual(terminal_environment.get("CHOKIDAR_USEPOLLING"), "1")

    def test_plan_selects_role_independently_and_leaves_target_absent(self):
        plan = self.plan("--platform", "linux", "--role", "remote-compute")
        self.assertEqual(plan["profile"], "linux-remote-compute")
        self.assertEqual(plan["platform"], "linux")
        self.assertEqual(plan["role"], "remote-compute")
        self.assertEqual(plan["home"], str(self.home))
        self.assertEqual(plan["source"], str(SOURCE))
        self.assertEqual(plan["settings"]["mode"], "copy")
        self.assertIn("apply-source", plan["actions"])
        self.assertFalse(self.home.exists())
        self.assertEqual(list(self.original_home.iterdir()), [])

    def test_mihomo_is_a_common_unix_tool_without_proxy_configuration(self):
        for platform in ("linux", "wsl", "macos"):
            with self.subTest(platform=platform):
                plan = self.plan("--platform", platform)
                self.assertIn("mihomo", plan["tools"])
                self.assertFalse(plan["proxy"])
                self.assertNotIn("install-proxy", plan["steps"])
        windows = self.plan("--platform", "windows", "--arch", "x86_64")
        self.assertNotIn("mihomo", windows["tools"])

    def test_ordered_bootstrap_plan_preserves_legacy_proxy_actions(self):
        plan = self.plan("--platform", "linux", "--proxy")
        self.assertEqual(plan["actions"][-3:], ["magpie-apply", "prepare-shell", "install-proxy"])
        self.assertEqual(plan["steps"][-3:], ["install-proxy", "magpie-apply", "prepare-shell"])
        self.assertFalse(self.home.exists())

    def test_agent_update_plan_limits_package_and_stage_selection(self):
        always = ["codegraph", "fast-anything", "pnpm"]
        narrow = self.plan("--platform", "linux", "--agent-update", "--agents", "kimi-code")
        self.assertEqual(narrow["agents"], ["kimi"])
        self.assertEqual([agent["name"] for agent in narrow["agentPackages"]], ["kimi", *always])
        update_steps = ["install-managers", "prepare-agent-update", "update-agent-common-tools",
                        "apply-agent-skills", "deploy-agent-skills", "install-agents"]
        self.assertEqual(narrow["steps"], update_steps)
        for tool in always:
            self.assertIn(tool, narrow["tools"])
        dependent = self.plan("--platform", "linux", "--agent-update", "--agents", "dsh-tui")
        self.assertEqual([agent["name"] for agent in dependent["agentPackages"]],
                         ["codegraph", "fast-anything", "pnpm", "dsh", "dsh-tui"])
        for selected in ("all", "pi,codex", "dsh-tui,kimi-code,kimi"):
            with self.subTest(selected=selected):
                update = self.plan("--platform", "linux", "--agent-update", "--agents", selected)
                old = self.plan("--platform", "linux", "--agents-only", "--agents", selected)
                self.assertEqual(update["steps"], narrow["steps"])
                self.assertIn("apply-source", old["steps"])
                self.assertEqual(update["agents"], old["agents"])
                expected_packages = [item["name"] for item in old["agentPackages"]]
                if selected == "dsh-tui,kimi-code,kimi":
                    at = expected_packages.index("dsh-tui")
                    expected_packages.insert(at, "dsh")
                self.assertEqual([agent["name"] for agent in update["agentPackages"]], expected_packages)
        self.assertEqual(self.plan("--platform", "linux", "--agent-update", "--agents", "none"),
                         self.plan("--platform", "linux", "--agents-only", "--agents", "none"))
        self.assertFalse(self.home.exists())

    def test_agent_update_rejects_system_config_before_planning_or_writing(self):
        arguments = ("--platform", "linux", "--agent-update", "--agents", "pi", "--system-config")
        for mode in (("--plan",), ()):
            result = self.deploy(*arguments, *mode)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--system-config cannot be used with --agent-update", result.stderr)
            self.assertFalse(self.home.exists())

    def test_ordered_plan_matches_dispatch_in_a_disposable_installer_fixture(self):
        source = self.root / "working-source"
        shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        legacy_call = self.root / "legacy-adapter-ran"
        for script in ("link-home.sh", "apply.sh"):
            (source / "deployment/legacy" / script).write_text(
                f"#!/bin/sh\n: > {shlex.quote(str(legacy_call))}\nexit 91\n"
            )
        # Use the real dispatcher and replace only its effectful interfaces.
        # The Magpie account check is bypassed solely in this source fixture.
        # Its snapshot, gateway, installers and tool processes are all stubs.
        with (source / "deployment/installers.sh").open("a") as adapter:
            adapter.write("""
installer_real_account_home() { return 0; }
deploy_proxy_ensure() { :; }
validate_proxy_destinations() { :; }
magpie_snapshot_clients() { :; }
magpie_apply() { :; }
install_managers() { DEPLOY_CHEZMOI=/usr/bin/true; }
prepare_skill_library() { :; }
deploy_agent_payload() { :; }
deploy_agent_skills() { :; }
update_agent_common_tools() { :; }
prune_managed_skills() { :; }
deploy_client_settings() { :; }
deploy_macos_config() { :; }
install_installer_tools() { :; }
install_common() { :; }
install_agents() { :; }
install_proxy() { :; }
prepare_shell() { :; }
""")
        environment = dict(self.env, DOTFILES_STEP_TRACE="1")
        for mode in (("--proxy",), ("--no-magpie",), ("--apply-only",), ("--agents-only",)):
            with self.subTest(mode=mode):
                self.home = self.root / mode[0][2:]
                args = ("--source", str(source), "--platform", "linux", *mode)
                planned = self.deploy("--plan", *args, env=environment)
                self.assertEqual(planned.returncode, 0, planned.stderr)
                self.assertFalse(self.home.exists())
                self.assertNotIn(" started", planned.stderr)
                result = self.deploy(*args, env=environment)
                self.assertFalse(legacy_call.exists(), "Keep legacy home linking and sync opt-in")
                self.assertEqual(result.returncode, 0, result.stderr)
                observed = re.findall(r"^dotfiles: step ([a-z.-]+) started$", result.stderr, re.MULTILINE)
                self.assertEqual(observed, json.loads(planned.stdout)["steps"])
                self.assertEqual("install-proxy" in observed, mode == ("--proxy",))
                self.assertEqual("magpie-apply" in observed, mode == ("--proxy",))
                self.assertEqual("install-agents" in observed, mode != ("--apply-only",))
                self.assertEqual("prepare-shell" in observed, mode in (("--proxy",), ("--no-magpie",)))
        self.assertEqual(list(self.original_home.iterdir()), [])

    def test_profile_presets_and_explicit_selectors_override_environment(self):
        legacy = dict(self.env, DOTFILES_CLASS="t9k")
        self.assertEqual(self.plan(env=legacy)["profile"], "linux-remote-compute")
        self.assertEqual(self.plan("--role", "workstation", env=legacy)["profile"], "linux-workstation")
        self.assertEqual(self.plan("--profile", "macos-workstation", env=legacy)["profile"], "macos-workstation")
        self.assertEqual(self.plan()["role"], "workstation")

    def test_t9k_jobs_require_the_t9k_preset(self):
        for arguments, environment, enabled in (
            (("--profile", "t9k"), self.env, True),
            (("--class", "t9k"), self.env, True),
            ((), dict(self.env, DOTFILES_PROFILE="t9k"), True),
            ((), dict(self.env, DOTFILES_CLASS="t9k"), True),
            (("--profile", "linux-remote-compute"), dict(self.env, DOTFILES_CLASS="t9k"), False),
            (("--platform", "linux", "--role", "remote-compute"), self.env, False),
            (("--role", "workstation"), dict(self.env, DOTFILES_PROFILE="t9k"), False),
            (("--profile", "wsl-remote-compute"), self.env, False),
        ):
            with self.subTest(arguments=arguments, enabled=enabled):
                self.assertIs(self.plan(*arguments, env=environment)["t9kJobs"], enabled)

    def test_t9k_profile_exposes_managed_job_setup_clis(self):
        plan = self.plan("--profile", "t9k")
        for command in ("uv", "python3", "micromamba", "watchexec"):
            with self.subTest(command=command):
                self.assertIn(command, plan["tools"])

    def test_t9k_submit_requires_server_admission_for_the_rendered_job(self):
        kubectl = self.guards / "kubectl"
        kubectl.write_text("""#!/bin/sh
set -eu
case "$3:${6-}" in
  get:-o)
    printf 'quota\\n' >> "$T9K_FIXTURE/calls"
    printf '{"metadata":{"name":"admission-test"}}\\n'
    ;;
  create:--dry-run=server)
    printf 'preview\\n' >> "$T9K_FIXTURE/calls"
    cat > "$T9K_FIXTURE/preview"
    if [ "$T9K_FIXTURE_MODE" = reject ]; then
      printf 'fixture admission denied\\n' >&2
      exit 1
    fi
    printf 'fixture preview\\n'
    ;;
  create:)
    printf 'create\\n' >> "$T9K_FIXTURE/calls"
    cat > "$T9K_FIXTURE/created"
    printf 'fixture job created\\n'
    ;;
  *) exit 91 ;;
esac
""")
        script = SOURCE / "dot_local/bin/executable_t9k-run-job"
        for mode, flags, calls in (
            ("print", ["--print"], []),
            ("preview", ["--dry-run"], ["quota", "preview"]),
            ("reject", [], ["quota", "preview"]),
            ("submit", [], ["quota", "preview", "create"]),
        ):
            with self.subTest(mode=mode):
                fixture = self.root / mode
                fixture.mkdir()
                result = subprocess.run(
                    ["bash", script, "-n", "admission-smoke", "-p", "admission-test",
                     "-c", "printf ok", "-g", "0", "--no-wait", *flags],
                    env=dict(self.env, T9K_FIXTURE=str(fixture), T9K_FIXTURE_MODE=mode),
                    capture_output=True, text=True, timeout=10,
                )
                calls_file = fixture / "calls"
                self.assertEqual(calls_file.read_text().splitlines() if calls_file.exists() else [], calls)
                self.assertEqual((fixture / "created").exists(), mode == "submit")
                if mode == "reject":
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("fixture admission denied", result.stderr)
                    self.assertNotIn("submitted", result.stdout)
                    continue
                self.assertEqual(result.returncode, 0, result.stderr)
                if mode == "print":
                    self.assertIn('name: "admission-smoke"', result.stdout)
                    self.assertIn('cpu: "4"', result.stdout)
                    self.assertIn('memory: "16Gi"', result.stdout)
                elif mode == "preview":
                    self.assertIn("fixture preview", result.stdout)
                else:
                    self.assertEqual((fixture / "preview").read_bytes(), (fixture / "created").read_bytes())
                    self.assertNotIn("fixture preview", result.stdout)
                    self.assertIn("submitted admission-test/admission-smoke", result.stdout)

        invalid = self.root / "invalid-resource"
        invalid.mkdir()
        result = subprocess.run(
            ["bash", script, "-n", "invalid-resource", "-p", "admission-test",
             "-c", "printf ok", "-g", "0", "--cpu-request", "5",
             "--cpu-limit", "4", "--dry-run"],
            env=dict(self.env, T9K_FIXTURE=str(invalid), T9K_FIXTURE_MODE="invalid"),
            capture_output=True, text=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("resource error: cpu request 5 exceeds limit 4", result.stdout)
        self.assertFalse((invalid / "preview").exists())

        gpu_print = subprocess.run(
            ["bash", script, "-n", "gpu-default", "-p", "admission-test",
             "-c", "printf ok", "-g", "1", "--print"],
            env=self.env, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(gpu_print.returncode, 0, gpu_print.stderr)
        self.assertIn('sizeLimit: "4Gi"', gpu_print.stdout)

    def test_explicit_cli_target_overrides_conflicting_inherited_presets(self):
        environment = dict(self.env, DOTFILES_CLASS="t9k", DOTFILES_PROFILE="linux-workstation")
        for arguments in (("--profile", "macos-workstation"),
                          ("--platform", "macos", "--role", "workstation")):
            with self.subTest(arguments=arguments):
                plan = self.plan(*arguments, "--arch", "aarch64", env=environment)
                self.assertEqual(plan["profile"], "macos-workstation")
                self.assertFalse(self.home.exists())
        self.assertEqual(list(self.original_home.iterdir()), [])

    def test_cli_component_only_ignores_the_inherited_dimension_it_overrides(self):
        role_conflict = dict(self.env, DOTFILES_CLASS="t9k", DOTFILES_PROFILE="linux-workstation")
        self.assertEqual(self.plan("--role", "workstation", env=role_conflict)["profile"],
                         "linux-workstation")
        platform_conflict = dict(self.env, DOTFILES_CLASS="linux", DOTFILES_PROFILE="macos-workstation")
        self.assertEqual(self.plan("--platform", "wsl", env=platform_conflict)["profile"],
                         "wsl-workstation")
        unresolved = dict(self.env, DOTFILES_CLASS="t9k", DOTFILES_PROFILE="macos-workstation")
        result = self.deploy("--plan", "--role", "workstation", env=unresolved)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("conflicting DOTFILES_PROFILE and DOTFILES_CLASS", result.stderr)
        self.assertFalse(self.home.exists())

    def test_common_plan_names_default_tools_and_exact_package_owners(self):
        plan = self.plan("--platform", "linux")
        for command in ("pixi", "uv", "bun", "node", "codex", "nu", "bash", "zsh",
                        "rtk", "atuin", "zoxide", "tspin", "less", "rustup"):
            self.assertIn(command, plan["tools"])
        packages = {item["environment"]: item for item in plan["packages"]}
        self.assertEqual(packages["rtk-cli"]["dependencies"], {"rtk-cli": "==" + common_pin("rtk-cli")})
        self.assertEqual(packages["tailspin"]["exposed"], {"tspin": "tspin"})
        self.assertEqual(packages["nodejs"]["dependencies"], {"nodejs": "==" + common_pin("nodejs")})
        self.assertEqual(packages["python"]["dependencies"], {"python": "==" + common_pin("python"), "pip": "==" + common_pin("pip")})
        self.assertEqual(packages["codex"]["dependencies"], {"codex": "==" + common_pin("codex")})
        for specialist in ("samtools", "nvtop", "zed", "firefox"):
            self.assertNotIn(specialist, packages)
        self.assertFalse(self.home.exists())

    def assert_pixi_manifests_match_plan(self, plan, subdir):
        directory = self.home / ".config/dotfiles"
        for field, filename in (("packages", "pixi-global.toml"), ("bundlePackages", "pixi-bundles.toml")):
            with self.subTest(manifest=filename):
                rendered = tomllib.loads((directory / filename).read_text(encoding="utf-8"))
                expected = {package["environment"]: {
                    "channels": package.get("channels", ["conda-forge"]),
                    "platform": subdir,
                    "dependencies": package["dependencies"],
                    "exposed": package["exposed"],
                } for package in plan[field]}
                self.assertEqual(len(expected), len(plan[field]), "duplicate environment in public plan")
                self.assertEqual(rendered.keys(), {"version", "envs"})
                self.assertEqual(rendered["version"], 1)
                self.assertEqual(rendered["envs"].keys(), expected.keys(),
                                 f"{filename} disagrees with the public {field} plan environment list")
                for name, package in sorted(expected.items()):
                    with self.subTest(environment=name):
                        self.assertEqual(rendered["envs"][name], package,
                                         f"{filename} environment {name} disagrees with the public {field} plan")

    def test_plans_supply_commands_used_by_rendered_settings(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi)
        cases = (
            ("x86_64", "linux-64", ("--profile", "linux-workstation", "--bundles", "bio,developer")),
            ("aarch64", "linux-aarch64", ("--profile", "linux-remote-compute")),
            ("x86_64", "linux-64", ("--class", "t9k")),
            ("x86_64", "linux-64", ("--profile", "wsl-workstation")),
            ("aarch64", "osx-arm64", ("--profile", "macos-workstation")),
            ("x86_64", "win-64", ("--profile", "windows-remote-compute")),
        )
        for architecture, subdir, arguments in cases:
            profile = arguments[1]
            with self.subTest(profile=profile):
                self.home = self.root / profile
                target = (*arguments, "--arch", architecture)
                plan = self.plan(*target, env=environment)
                result = self.deploy("--apply-only", *target, env=environment)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assert_pixi_manifests_match_plan(plan, subdir)
                shell = subprocess.run(
                    ["/bin/sh", "-ec", '. "$HOME/.env_core"; '
                     'printf "%s\\n" "$EDITOR" "${RUSTUP_DIST_SERVER:-}" "${RUSTUP_UPDATE_ROOT:-}"'],
                    env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"},
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(shell.returncode, 0, shell.stderr)
                editor, rustup_dist, rustup_update = shell.stdout.splitlines()
                self.assertIn(editor, plan["tools"], f"EDITOR={editor!r} has no tool in the {profile} plan")
                if rustup_dist or rustup_update:
                    self.assertIn("rustup", plan["tools"], f"{profile} sets Rustup mirrors without selecting rustup")
                if (self.home / ".config/pip/pip.conf").is_file():
                    packages = {item["environment"]: item for item in plan["packages"]}
                    self.assertEqual(packages.get("python", {}).get("exposed", {}).get("pip"), "pip",
                                     f"{profile} renders pip config without a Python pip exposure")
                vscode = self.home / ".vscode-server/data/Machine/settings.json"
                if plan["role"] == "remote-compute":
                    settings = self.read_jsonc_object(chezmoi, vscode)
                    if settings.get("ty.enabled"):
                        self.assertIn("ty", plan["tools"], f"{profile} enables the VS Code ty extension without ty")
                    windows = plan["platform"] == "windows"
                    mamba = "micromamba.exe" if windows else "micromamba"
                    self.assertEqual(Path(settings["python.condaPath"]), self.home / ".pixi/bin" / mamba)
                    self.assertIn("micromamba", plan["tools"])
                    suffix = "windows" if windows else "linux"
                    profiles = settings[f"terminal.integrated.profiles.{suffix}"]
                    nu = ".local/bin/dotfiles-shell.cmd" if windows else ".pixi/bin/nu"
                    self.assertEqual(Path(profiles["nushell"]["path"]), self.home / nu)
                    self.assertIn("nu", plan["tools"])
                    bash = ".local/share/dotfiles/git-bash/bin/bash.exe" if windows else ".pixi/bin/bash"
                    self.assertEqual(Path(profiles["bash"]["path"]), self.home / bash)
                    if not windows:
                        self.assertIn("bash", plan["tools"])
                if "developer" in plan["bundles"]:
                    self.assertIn("zellij", plan["tools"])
                    config = (self.home / ".config/zellij/config.kdl").read_text()
                    launcher = self.home / ".local/bin/nu-login"
                    self.assertIn(f'default_shell "{launcher}"', config.splitlines())
                    self.assertTrue(os.access(launcher, os.X_OK), f"Zellij shell is not executable: {launcher}")

    @unittest.skipUnless(os.name == "posix", "Unix standalone Nushell startup")
    def test_standalone_nushell_uses_managed_paths_and_the_selected_micromamba(self):
        nu = os.environ.get("DOTFILES_TEST_NU") or shutil.which("nu")
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not nu or not chezmoi:
            self.skipTest("standalone Nushell apply requires nu and chezmoi")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi)
        profiles = (
            ("linux-workstation", (".bun/bin", ".local/bin", ".pixi/bin", ".cargo/bin")),
            ("t9k", (".bun/bin", ".local/bin", ".pixi/bin", ".cargo/bin")),
            ("macos-workstation", (".local/bin", ".bun/bin", ".pixi/bin", ".cargo/bin")),
        )
        for profile, order in profiles:
            with self.subTest(profile=profile):
                self.home = self.root / f"{profile} device"
                applied = self.deploy("--apply-only", "--profile", profile, env=environment)
                self.assertEqual(applied.returncode, 0, applied.stderr)
                variants = [("managed", self.home / ".pixi/bin/micromamba")]
                if profile == "macos-workstation":
                    variants.append(("macos-ready", self.home / ".local/bin/micromamba"))
                variants.append(("device", self.home / "device tools/chosen-mamba"))
                managed_path = [str(self.home / entry) for entry in order]
                startup_env = self.home / ".config/nushell/env.nu"
                script = f'''
let started = ($env | select JOEY GIZMO BIO_GIZMO NUSHELL_PATH JSHELL MAMBA_EXE PATH)
source {json.dumps(str(startup_env))}
let repeated_path = $env.PATH
activate witness
let prefix = $env.CONDA_PREFIX
$env.UNRELATED_SESSION_VALUE = "changed while active"
deactivate
{{started: $started, repeated_path: $repeated_path, prefix: $prefix, restored_path: $env.PATH,
  unrelated: $env.UNRELATED_SESSION_VALUE}} | to json --raw
'''
                for variant, executable in variants:
                    with self.subTest(variant=variant):
                        if variant == "macos-ready":
                            marker = self.home / ".local/state/dotfiles/common-tools.ready"
                            marker.parent.mkdir(parents=True, exist_ok=True)
                            marker.touch()
                        prefix = self.home / f"{variant} environments" / "witness"
                        prefix.mkdir(parents=True)
                        response = json.dumps({"envs": [str(prefix)], "root_prefix": str(prefix.parent)})
                        executable.parent.mkdir(parents=True, exist_ok=True)
                        executable.write_text(
                            '#!/bin/sh\n[ "$#" -eq 3 ] && [ "$1" = env ] && [ "$2" = list ] && '
                            '[ "$3" = --json ] || exit 37\n'
                            f"printf '%s\\n' {shlex.quote(response)}\n",
                            encoding="utf-8",
                        )
                        executable.chmod(0o755)
                        startup = {"HOME": str(self.home),
                                   "UNRELATED_SESSION_VALUE": "before activation",
                                   "PATH": os.pathsep.join([managed_path[2], "/usr/bin", *managed_path, "/bin"])}
                        joey = self.home / "joey"
                        if variant == "device":
                            joey = self.home / "device legacy"
                            startup.update(JOEY=str(joey), MAMBA_EXE=str(executable))
                        result = subprocess.run(
                            [nu, "--config", str(startup_env.with_name("config.nu")),
                             "--env-config", str(startup_env), "-c", script],
                            env=startup, cwd=self.home, capture_output=True, text=True, timeout=15,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stderr, "")
                        state = json.loads(result.stdout)
                        path = state["started"].pop("PATH")
                        legacy = {
                            "JOEY": str(joey), "GIZMO": str(joey / "gizmo"), "BIO_GIZMO": str(joey / "bio_gizmo"),
                            "NUSHELL_PATH": str(joey / "gizmo/nushell"), "JSHELL": str(joey / "SHELL"),
                        }
                        self.assertEqual(state["started"], {**legacy, "MAMBA_EXE": str(executable)})
                        self.assertEqual(path[:len(managed_path)], managed_path)
                        original_path = [*managed_path, "/usr/bin", "/bin"]
                        self.assertEqual([entry for entry in path if entry in original_path], original_path)
                        self.assertTrue(set(legacy.values()).isdisjoint(path))
                        self.assertEqual(state["repeated_path"], path)
                        self.assertEqual(state["restored_path"], path)
                        self.assertEqual(state["prefix"], str(prefix))
                        self.assertEqual(state["unrelated"], "changed while active")

    @unittest.skipUnless(os.name == "posix", "login paths need a Unix PTY")
    def test_applied_bash_and_zsh_login_boundaries(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi)
        for profile, shell, options, login in (
            ("linux-workstation", "bash", ("--noprofile", "--norc"), ".bash_profile"),
            ("macos-workstation", "zsh", ("-f",), ".zprofile"),
        ):
            with self.subTest(profile=profile):
                self.home = self.root / f"device {profile}"
                applied = self.deploy("--apply-only", "--profile", profile, env=environment)
                self.assertEqual(applied.returncode, 0, applied.stderr)
                self.assertTrue((self.home / login).is_file())
                if profile == "macos-workstation":
                    plan = self.plan("--profile", profile, env=environment)
                    self.assertNotIn("bash", plan["tools"])
                    self.assertNotIn("bash", {package["environment"] for package in plan["packages"]})
                    for startup in (".bash_profile", ".bashrc", ".bash_logout"):
                        path = self.home / startup
                        self.assertFalse(path.exists() or path.is_symlink(), startup)
                posix = subprocess.run(["/bin/sh", "-ec", '. "$HOME/.profile"; printf "%s" "$DOTFILES_PLATFORM"'],
                                       env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"},
                                       capture_output=True, text=True, timeout=10)
                self.assertEqual(posix.returncode, 0, posix.stderr)
                self.assertEqual(posix.stdout, profile.split("-", 1)[0])
                self.assert_pane_launcher_fallback(shell)
                executable = shutil.which(shell)
                if not executable:
                    self.skipTest(f"{shell} unavailable for login execution")
                self.assert_applied_login_behavior(executable, options, login)

    def test_invalid_or_conflicting_selections_fail_before_writing(self):
        cases = (
            ("--platform", "plan9"),
            ("--role", "server"),
            ("--profile", "linux-workstation", "--role", "remote-compute"),
            ("--class", "t9k", "--platform", "macos"),
            ("--platform", "windows", "--arch", "arm64"),
            ("--arch", "sparc"),
        )
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = self.deploy("--plan", *arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(result.stderr.startswith("dotfiles:"), result.stderr)
                self.assertFalse(self.home.exists())

    def test_orca_preferences_follow_native_desktops_only(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("requires Chezmoi")
        env = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi)
        for platform, role, bundles, server, desktop in (
            ("linux", "workstation", "desktop", False, True),
            ("macos", "workstation", "desktop", False, True),
            ("linux", "workstation", "desktop", True, False),
            ("linux", "remote-compute", "desktop", False, False),
            ("wsl", "workstation", "desktop", False, False),
            ("linux", "workstation", "none", False, False),
        ):
            with self.subTest(platform=platform, role=role, bundles=bundles, server=server):
                self.home = self.root / f"{platform}-{role}-{bundles}-{server}"
                if server:
                    cli = self.home / ".local/share/dotfiles/orca/current/bin/orca-ide"
                    cli.parent.mkdir(parents=True)
                    cli.write_bytes(b"server only")
                args = ("--apply-only", "--platform", platform, "--role", role,
                        "--arch", "aarch64" if platform == "macos" else "x86_64",
                        "--bundles", bundles, "--agents", "none")
                result = self.deploy(*args, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((self.home / "AppData").exists())
                self.assertFalse((self.home / ".config/dotfiles/windows-terminal-env.ps1").exists())
                path = self.home / ".orca/settings.json"
                baseline = self.home / ".local/state/dotfiles/client-settings/orca-settings.json"
                self.assertEqual(path.is_file(), desktop)
                self.assertEqual(baseline.is_file(), desktop)
                if server:
                    self.assertEqual(cli.read_bytes(), b"server only")
                if desktop:
                    managed = path.read_bytes()
                    self.assertEqual(json.loads(managed), {"terminal.darkTheme": "Catppuccin Mocha",
                                                          "terminal.separateLightTheme": False})
                    old = b'{\n  "terminal.darkTheme": "Old",\n  "terminal.lightTheme": "Old"\n}'
                    path.write_bytes(old)
                    baseline.write_bytes(old)
                    result = self.deploy(*args, env=env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(path.read_bytes(), managed)
                    bindings = self.home / ".orca/keybindings.json"
                    bindings.write_bytes(b'{"custom": true}')
                    custom = b'{\n  // device override\n  "terminal.darkTheme": "Nord",\n}\n'
                    path.write_bytes(custom)
                    result = self.deploy(*args, env=env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(path.read_bytes(), custom)
                    self.assertEqual(bindings.read_bytes(), b'{"custom": true}')
                    self.assertEqual(baseline.read_bytes(), managed)

    def test_apply_uses_working_source_in_copy_mode_and_is_idempotent(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi; set DOTFILES_TEST_CHEZMOI to an isolated binary")
        source = self.root / "working-source"
        shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        with (source / "dot_env_core.tmpl").open("a") as handle:
            handle.write("\n# uncommitted-working-tree-marker\n")
        bytecode = source / "dot_local/lib/dotfiles/__pycache__/unwanted.pyc"
        bytecode.parent.mkdir(parents=True, exist_ok=True)
        bytecode.write_bytes(b"generated bytecode must not deploy")
        private_paths = {
            "dot_local/state/dotfiles/handoff/task": ".local/state/dotfiles/handoff/task",
            "dot_config/nushell/history.txt": ".config/nushell/history.txt",
            "dot_config/nushell/history.sqlite3-wal": ".config/nushell/history.sqlite3-wal",
            "dot_config/dotfiles/magpie.env": ".config/dotfiles/magpie.env",
            "dot_config/magpie/settings.json": ".config/magpie/settings.json",
            "dot_codex/history.jsonl": ".codex/history.jsonl",
            "dot_bash_history": ".bash_history",
        }
        for relative in private_paths:
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("private fixture")
        sentinel = self.original_home / "untouched"
        sentinel.write_text("other device state\n")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_STEP_TRACE="1",
                           XDG_CONFIG_HOME=str(self.original_home / "config"),
                           PIXI_HOME=str(self.original_home / "pixi"),
                           BUN_INSTALL=str(self.original_home / "bun"))
        for selector, preset, role in (
            ("--class", "linux", "workstation"),
            ("--profile", "linux-remote-compute", "remote-compute"),
            ("--class", "t9k", "remote-compute"),
        ):
            with self.subTest(preset=preset):
                self.home = self.root / preset
                args = ("--apply-only", "--source", str(source), selector, preset)
                planned_steps = self.plan(*args, env=environment)["steps"]
                result = self.deploy(*args, env=environment)
                self.assertEqual(result.returncode, 0, result.stderr)
                observed = re.findall(r"^dotfiles: step ([a-z.-]+) started$", result.stderr, re.MULTILINE)
                self.assertEqual(observed, planned_steps)
                self.assertIn("uncommitted-working-tree-marker", (self.home / ".env_core").read_text())
                self.assertFalse((self.home / ".env_core").is_symlink())
                self.assert_posix_environment()
                self.assertFalse((self.home / ".local/lib/dotfiles/__pycache__").exists())
                for relative in private_paths.values():
                    self.assertFalse((self.home / relative).exists(), relative)
                budget_probe = self.home / ".local/lib/dotfiles/resource_budget.py"
                budget = subprocess.run(
                    [sys.executable, budget_probe, "--cgroup-root", self.root / "no-cgroup",
                     "--task-cpus", "1", "--task-memory-bytes", "1048576"],
                    env={"HOME": str(self.home), "PATH": os.defpath},
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(budget.returncode, 0, budget.stderr)
                measured = json.loads(budget.stdout)
                self.assertEqual(measured["child_parallelism"], 1)
                self.assertEqual(measured["usable_memory_bytes"], 1048576)
                self.assertTrue((self.home / ".local/bin/nu-login").stat().st_mode & 0o100)
                for name in ("dotfiles-dev-check", "dotfiles-handoff"):
                    tool = self.home / ".local/bin" / name
                    self.assertTrue(os.access(tool, os.X_OK), name)
                    self.assertEqual(tool.read_bytes(), (source / "dot_local/bin" / ("executable_" + name)).read_bytes())
                self.assertFalse((self.home / ".venvs").exists())
                self.read_jsonc_object(chezmoi, self.home / ".config/opencode/opencode.jsonc")
                vscode = self.home / ".vscode-server/data/Machine/settings.json"
                self.assertEqual(vscode.exists(), role == "remote-compute")
                if role == "remote-compute":
                    self.assert_remote_terminal_settings(self.read_jsonc_object(chezmoi, vscode))
                # Claude Code is device-owned off macOS: the Magpie branch is
                # macOS-only, and the Linux render must not point at a gateway
                # the platform cannot run.
                claude = json.loads((self.home / ".claude/settings.json").read_text())
                self.assertNotIn("ANTHROPIC_BASE_URL", claude["env"])
                self.assertNotIn("ANTHROPIC_AUTH_TOKEN", claude["env"])
                self.assertNotIn("model", claude)
                self.assertIn("REPLACE_ME", (self.home / ".kimi-code/config.toml").read_text())
                profile = json.loads((self.home / ".config/dotfiles/profile.json").read_text())
                self.assertEqual(profile["role"], role)
                catalogs = source / "deployment/magpie"
                deployed = self.home / ".config/dotfiles/magpie"
                self.assertEqual({p.name for p in deployed.glob("*.tsv")},
                                 {p.name for p in catalogs.glob("*.tsv")})
                for catalog in catalogs.glob("*.tsv"):
                    target = deployed / catalog.name
                    self.assertFalse(target.is_symlink(), target)
                    self.assertTrue(target.read_bytes().rstrip(b"\n") == catalog.read_bytes().rstrip(b"\n"),
                                    f"{preset} changed the contents of {catalog.name}")
                job_dir = self.home / ".local/share/dotfiles/t9k-automation"
                runner = self.home / ".local/bin/t9k-run-job"
                self.assertEqual(job_dir.is_dir(), preset == "t9k")
                self.assertEqual(runner.is_file(), preset == "t9k")
                for instruction in (".agents/AGENTS.md", ".codex/AGENTS.md", ".claude/CLAUDE.md"):
                    self.assertEqual(
                        "t9k-automation/README.md" in (self.home / instruction).read_text(),
                        preset == "t9k",
                    )
                if preset == "t9k":
                    self.assertEqual({p.name for p in job_dir.iterdir()},
                                     {"kubeconfig-incluster.yaml", "README.md", "storage_probe.py"})
                    self.assertTrue(all(p.is_file() and not p.is_symlink() for p in job_dir.iterdir()))
                    self.assertFalse(runner.is_symlink())
                    self.assertTrue(runner.stat().st_mode & 0o100)
                    magpie = self.home / ".local/bin/dotfiles-magpie"
                    offline = {"HOME": str(self.home), "PATH": f"{self.guards}:/usr/bin:/bin"}
                    catalog_routes = subprocess.run(
                        [magpie, "routes", "codex"], env=offline, cwd=self.root,
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(catalog_routes.returncode, 0, catalog_routes.stderr)
                    self.assertEqual(catalog_routes.stdout,
                                     "route|codex|group/advisor|group/workhorse|orchestrator|configured\n")
                    live_status = subprocess.run(
                        [magpie, "status"], env=offline, cwd=self.root,
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertNotEqual(live_status.returncode, 0)
                    self.assertIn("require the real account home", live_status.stderr)
                    self.assertNotIn("forbidden external command", live_status.stderr)
                    manifest = subprocess.run(
                        [runner, "-n", "render-smoke", "-s", "/t9k/mnt/joey/work/task.sh",
                         "-g", "2", "--shm", "32Gi", "--print", "--", "argument with spaces"],
                        env=environment, capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(manifest.returncode, 0, manifest.stderr)
                    for expected in (
                        "kind: PyTorchTrainingJob", 'namespace: "aim-xzy"',
                        'nvidia.com/gpu.shared: "2"', 'sizeLimit: "32Gi"',
                        'claimName: ssd-joey', '- "argument with spaces"',
                    ):
                        self.assertIn(expected, manifest.stdout)
                    invalid = subprocess.run(
                        [runner, "-n", "render-smoke", "-c", "true", "--gpu", "one", "--print"],
                        env=environment, capture_output=True, text=True, timeout=10,
                    )
                    self.assertNotEqual(invalid.returncode, 0)
                    self.assertIn("--gpu must be a nonnegative integer", invalid.stderr)
                    malformed = subprocess.run(
                        [runner, "-n", "render-smoke", "-c", "true", "--env", "missing-value"],
                        env=environment, capture_output=True, text=True, timeout=10,
                    )
                    self.assertNotEqual(malformed.returncode, 0)
                    self.assertIn("--env expects KEY=VALUE", malformed.stderr)
                    self.assertNotIn("forbidden external command", malformed.stderr)
                    mock_bin = self.root / "mock-bin"
                    mock_bin.mkdir()
                    kubectl = mock_bin / "kubectl"
                    kubectl.write_text(
                        '#!/bin/sh\ncase "$3" in\n'
                        '  create) cat >/dev/null ;;\n'
                        '  get) echo "Forbidden" >&2; exit 1 ;;\n'
                        '  *) exit 91 ;;\nesac\n'
                    )
                    kubectl.chmod(0o755)
                    lost_status = subprocess.run(
                        [runner, "-n", "monitor-smoke", "-c", "true", "--skip-quota-check"],
                        env=dict(environment, PATH=f"{mock_bin}:{environment['PATH']}"),
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertNotEqual(lost_status.returncode, 0)
                    self.assertIn("submitted aim-xzy/monitor-smoke", lost_status.stdout)
                    self.assertIn("Forbidden", lost_status.stderr)
                    self.assertIn("could not monitor submitted job aim-xzy/monitor-smoke", lost_status.stderr)
                for name in ("docs", "README.md", "AGENTS.md", "GLOSSARY.md", "deployment", "tests", "bootstrap.sh"):
                    self.assertFalse((self.home / name).exists(), name)
                before = {p.relative_to(self.home): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
                repeated = self.deploy(*args, env=environment)
                self.assertEqual(repeated.returncode, 0, repeated.stderr)
                after = {p.relative_to(self.home): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
                # chezmoi's state database records operation times; the target
                # payload and config remain identical after reapplication.
                before.pop(Path(".config/chezmoi/chezmoistate.boltdb"), None)
                after.pop(Path(".config/chezmoi/chezmoistate.boltdb"), None)
                self.assertEqual(before, after)
        self.assertEqual(sentinel.read_text(), "other device state\n")
        self.assertEqual(list(self.original_home.iterdir()), [sentinel])

    def test_windows_editor_example_is_jsonc(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("JSONC verification requires chezmoi")
        self.read_jsonc_object(chezmoi, SOURCE / "docs/vscode-win-settings.jsonc")

    def test_wsl_apply_handles_crlf_deployment_catalogs(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi; set DOTFILES_TEST_CHEZMOI to an isolated binary")
        source = self.root / "crlf-source"
        shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        for catalog in (source / "deployment").rglob("*.tsv"):
            original = catalog.read_bytes().replace(b"\r\n", b"\n")
            catalog.write_bytes(original.replace(b"\n", b"\r\n"))
        self.home = self.root / "crlf-device"
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi)
        arguments = ("--source", str(source), "--platform", "wsl", "--role", "workstation")
        plan_result = self.deploy("--plan", *arguments, env=environment)
        self.assertEqual(plan_result.returncode, 0, plan_result.stderr)
        plan = json.loads(plan_result.stdout)
        self.assertEqual(plan["profile"], "wsl-workstation")
        self.assertTrue(all("\r" not in value for package in plan["packages"]
                            for value in package["dependencies"].values()))
        result = self.deploy("--apply-only", *arguments, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / ".agents/skills/tdd/SKILL.md").is_file())
        self.assertTrue((self.home / ".claude/skills/implement-spec/SKILL.md").is_file())
        self.assertTrue((self.home / ".claude.json").is_file())
        profile = json.loads((self.home / ".config/dotfiles/profile.json").read_text())
        self.assertEqual((profile["platform"], profile["role"]), ("wsl", "workstation"))

    def test_plan_reports_isolated_state_roots_and_configured_actions(self):
        self.home = self.root / 'device "quoted" \\ path'
        environment = dict(self.env, GLM_API_TOKEN="synthetic-plan-secret", KIMI_API_KEY="synthetic-plan-secret")
        plan = self.plan("--apply-only", "--platform", "linux", env=environment)
        self.assertEqual(plan["actions"], ["apply-source"])
        self.assertEqual(plan["roots"]["config"], str(self.home / ".config"))
        self.assertEqual(plan["roots"]["pixi"], str(self.home / ".pixi"))
        self.assertEqual(plan["roots"]["bun"], str(self.home / ".bun"))
        self.assertEqual(plan["settings"]["primaryShell"], "nu")
        self.assertFalse(plan["settings"]["systemChanges"])
        self.assertFalse(plan["settings"]["loginShellChanges"])
        self.assertNotIn("synthetic-plan-secret", json.dumps(plan))
        self.assertFalse(self.home.exists())

    def test_plan_reports_explicit_system_and_login_shell_actions_without_running_them(self):
        plan = self.plan("--platform", "linux", "--system-config", "--login-shell")
        self.assertTrue(plan["settings"]["systemChanges"])
        self.assertTrue(plan["settings"]["loginShellChanges"])
        self.assertEqual(plan["actions"][-2:], ["configure-system", "set-login-shell"])
        self.assertFalse(self.home.exists())
        self.assertEqual(list(self.original_home.iterdir()), [])

    def test_privileged_options_reject_a_simulated_home_before_writing(self):
        # A forced Linux target on WSL exercises the foreign-platform guard instead.
        result = self.deploy("--system-config", "--login-shell")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot target a simulated or different home", result.stderr)
        self.assertNotIn("forbidden external command", result.stderr)
        self.assertFalse(self.home.exists())
        self.assertEqual(list(self.original_home.iterdir()), [])

    def test_privileged_options_are_rejected_for_native_windows_plans(self):
        result = self.deploy("--plan", "--platform", "windows", "--system-config")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unavailable on native Windows", result.stderr)
        self.assertFalse(self.home.exists())

    def test_login_shell_opt_in_requires_normal_shell_preparation(self):
        result = self.deploy("--plan", "--apply-only", "--login-shell")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires a full deployment with shell preparation", result.stderr)
        self.assertFalse(self.home.exists())

    def test_apply_renders_owned_manifest_without_replacing_local_registries(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi")
        registry = self.home / ".pixi/manifests/pixi-global.toml"
        registry.parent.mkdir(parents=True)
        existing = 'version = 1\n[envs.my-tool]\nchannels = ["conda-forge"]\ndependencies = { my-tool = "==1.0.0" }\n'
        registry.write_text(existing)
        bun_registry = self.home / ".bun/install/global/package.json"
        bun_registry.parent.mkdir(parents=True)
        bun_registry.write_text('{"dependencies":{"my-agent":"1.0.0"}}\n')
        overrides = self.home / ".config/dotfiles/versions.tsv"
        overrides.parent.mkdir(parents=True)
        device_versions = b"# device-owned choices\ncli|gh|2.99.0\n"
        overrides.write_bytes(device_versions)
        result = self.deploy("--apply-only", "--platform", "linux",
                             env=dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(registry.read_text(), existing)
        self.assertEqual(json.loads(bun_registry.read_text())["dependencies"], {"my-agent": "1.0.0"})
        self.assertEqual(overrides.read_bytes(), device_versions)
        desired = (self.home / ".config/dotfiles/pixi-global.toml").read_text()
        self.assertIn('[envs."rtk-cli"]', desired)
        self.assertIn('"rtk-cli" = "==' + common_pin("rtk-cli") + '"', desired)
        self.assertIn('"tspin" = "tspin"', desired)
        self.assertIn('"pip" = "==' + common_pin("pip") + '"', desired)
        self.assertIn('[envs."codex"]', desired)
        self.assertIn('"codex" = "==' + common_pin("codex") + '"', desired)
        self.assertIn('[envs."herdr"]', desired)
        self.assertIn('"herdr" = "==' + common_pin("herdr") + '"', desired)
        for specialist in ("samtools", "nvtop", "zed", "firefox"):
            self.assertNotIn(f'[envs."{specialist}"]', desired)

    def test_apply_refuses_state_roots_that_escape_through_symlinks(self):
        self.home.mkdir()
        (self.home / ".local").symlink_to(self.original_home, target_is_directory=True)
        installer = self.guards / "chezmoi"
        installer.write_text("#!/bin/sh\nexit 42\n")
        installer.chmod(0o755)
        result = self.deploy("--apply-only", env=dict(self.env, DOTFILES_CHEZMOI_BIN=str(installer)))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.assertEqual(list(self.original_home.iterdir()), [])

    def test_required_apply_failure_is_named_and_returns_failure(self):
        installer = self.guards / "chezmoi"
        installer.write_text("#!/bin/sh\nexit 42\n")
        installer.chmod(0o755)
        result = self.deploy("--apply-only", env=dict(self.env, DOTFILES_CHEZMOI_BIN=str(installer)))
        self.assertEqual(result.returncode, 42)
        self.assertIn("step apply-source failed (exit 42)", result.stderr)
        self.assertNotIn("applied", result.stdout)

    def test_required_pixi_sync_failure_is_named_and_returns_failure(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual apply requires chezmoi")
        pixi = self.guards / "pixi"
        pixi.write_text('#!/bin/sh\ncase "$1 $2" in "--version ") echo "pixi ' + manager_pin("PIXI_VERSION") + '" ;; "exec "*) exit 0 ;; "global sync") exit 37 ;; *) exit 95 ;; esac\n')
        pixi.chmod(0o755)
        # This full bootstrap targets a synthetic home, so opt out of the
        # gateway: its real-home guard would otherwise fail before the pixi
        # sync this test is meant to exercise.
        result = self.deploy("--platform", "linux", "--no-magpie", env=dict(self.env,
                             DOTFILES_CHEZMOI_BIN=chezmoi, DOTFILES_PIXI_BIN=str(pixi)))
        self.assertEqual(result.returncode, 37, result.stderr)
        self.assertIn("step install-common.pixi-sync failed (exit 37)", result.stderr)
        self.assertNotIn("applied", result.stdout)

    def test_unverified_manager_download_fails_before_execution_or_apply(self):
        # The provider answers with release metadata and a checksum for a
        # corrupt artifact, so the run fails on the digest, before anything
        # is published or applied.
        downloader = self.guards / "curl"
        downloader.write_text("""#!/bin/sh
url=''; out=''
while [ "$#" -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -w|--write-out) shift 2 ;;
    http*) url="$1"; shift ;;
    *) shift ;;
  esac
done
case "$url" in
  */releases/latest)
    printf 'https://github.com/prefix-dev/pixi/releases/tag/v9.9.9'
    [ -z "$out" ] || : > "$out"
    exit 0 ;;
  *.sha256)
    printf '%s  pixi.tar.gz\n' "$(printf 'corrupt archive' | sha256sum | cut -d' ' -f1)"
    exit 0 ;;
esac
if [ -n "$out" ]; then printf 'corrupt archive\n' > "$out"; exit 0; fi
exit 94
""")
        downloader.chmod(0o755)
        # Opt out of the gateway so the real-home guard does not fail before
        # the manager download this test checks.
        result = self.deploy("--platform", "linux", "--no-magpie")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertIn("step install-managers.pixi failed (exit 1)", result.stderr)
        self.assertFalse((self.home / ".env_core").exists())
        self.assertFalse((self.home / ".pixi/bin/pixi").exists())
        self.assertNotIn("applied", result.stdout)

    def test_all_profile_plans_resolve_the_accepted_platform_role_matrix(self):
        for platform in ("linux", "macos", "wsl", "windows"):
            for role in ("workstation", "remote-compute"):
                for architecture in (("x86_64",) if platform == "windows" else ("x86_64", "aarch64")):
                    with self.subTest(platform=platform, role=role, architecture=architecture):
                        plan = self.plan("--profile", f"{platform}-{role}", "--arch", architecture)
                        self.assertEqual(plan["platform"], platform)
                        self.assertEqual(plan["role"], role)
                        self.assertEqual(plan["arch"], architecture)
        self.assertFalse(self.home.exists())

    def test_detection_is_independent_of_ssh_and_explicit_flags_override_it(self):
        uname = self.guards / "uname"
        uname.write_text('#!/bin/sh\ncase "$1" in -s) echo Linux ;; -r) echo generic ;; -m) echo x86_64 ;; esac\n')
        uname.chmod(0o755)
        environment = dict(self.env, SSH_CONNECTION="synthetic", WSL_DISTRO_NAME="")
        environment.pop("WSL_INTEROP", None)
        self.assertEqual(self.plan(env=environment)["profile"], "linux-workstation")
        environment["WSL_DISTRO_NAME"] = "SyntheticLinux"
        self.assertEqual(self.plan(env=environment)["profile"], "wsl-workstation")
        self.assertEqual(self.plan("--platform", "linux", env=environment)["profile"], "linux-workstation")
        uname.write_text('#!/bin/sh\ncase "$1" in -s) echo SunOS ;; -m) echo x86_64 ;; esac\n')
        self.assertEqual(self.plan("--profile", "linux-workstation", env=environment)["profile"], "linux-workstation")


if __name__ == "__main__":
    unittest.main()
