"""Linux remote-compute acceptance in a fresh, unprivileged validation home.

The caller owns the Linux runtime, image, resource limits, and network route.
This gate installs the default selection or the specified eight-agent selection;
it never claims T9K kernel, network-filesystem, legacy-home migration, or
native Windows evidence.

The selected public plan is validated with Magpie enabled, but the synthetic
home bootstraps with --no-magpie: no gateway is probed, started, or used and
no real provider accounts are touched. The pinned native Magpie CLI is
installed and checked separately, without starting a gateway, because a
default-port `magpie status` could otherwise reach the real account's gateway.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

from dsh_adapter import capability_status
import native_report
from pins import common_pin, manager_pin

SOURCE = Path(__file__).resolve().parents[1]
RESOURCE_PROBE = importlib.util.spec_from_file_location(
    "dotfiles_resource_budget", SOURCE / "dot_local/lib/dotfiles/resource_budget.py",
)
resource_budget = importlib.util.module_from_spec(RESOURCE_PROBE)
RESOURCE_PROBE.loader.exec_module(resource_budget)
REQUIRED_SUITES = (
    "test_shell_behavior.py", "test_agent_payload.py", "test_codegraph.py",
    "test_history_behavior.py", "test_local_history_behavior.py", "test_portable_history_import.py",
)
DEFAULT_AGENTS = {"pi", "opencode", "claude", "codex", "minimax", "dsh", "dsh-tui"}
SCOPED_AGENTS = ("kimi", "pi", "opencode", "claude", "codex", "minimax", "qoder", "commandcode")
LOG_LIMIT = 2 * 1024 * 1024
TASK_CPUS = 4
TASK_MEMORY_BYTES = 8 * 1024 ** 3
MAGPIE_CLI_RELATIVE = ".local/share/dotfiles/magpie/bin/magpie"
MAGPIE_GATEWAY_PID = ".local/state/dotfiles/magpie/gateway/gateway.pid"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def native_runtime_available():
    """Whether this runner can execute the Linux acceptance natively.

    A runner on another operating system or processor establishes nothing about
    the Linux target, so its report is unavailable rather than passed.
    """
    return sys.platform == "linux" and platform.machine() == "x86_64"


def require_remote_compute_plan(plan):
    require(plan["platform"] == "linux" and plan["arch"] == "x86_64" and plan["role"] == "remote-compute",
            "plan does not target Linux x86_64 remote compute")
    require(plan.get("t9kJobs") is False, "native Linux acceptance excludes the T9K job surface")


def require_default_agents(plan):
    """The public all-agent selection, with CodeGraph as the independent default."""
    require(set(plan["agents"]) == DEFAULT_AGENTS and len(plan["agents"]) == len(DEFAULT_AGENTS)
            and {item["name"] for item in plan["agentPackages"]} == DEFAULT_AGENTS | {"codegraph", "fast-anything", "pnpm"},
            f"plan does not include all {len(DEFAULT_AGENTS)} default agents and the independent defaults")


def require_selected_agents(plan, selection):
    """The requested agent selection, with CodeGraph as the independent default."""
    require(set(plan["agents"]) == set(selection) and len(plan["agents"]) == len(selection)
            and {item["name"] for item in plan["agentPackages"]} == set(selection) | {"codegraph", "fast-anything", "pnpm"},
            "plan does not match the requested agent selection and the independent defaults")


def require_public_magpie_enabled(plan):
    """The selected public plan must still declare the Magpie gateway step.

    The synthetic home runs with --no-magpie, so checking the public plan keeps
    the gate honest: a plan that silently dropped Magpie would otherwise pass.
    """
    require(plan.get("magpie") is True,
            "public plan does not enable the Magpie gateway")
    require("magpie-apply" in plan.get("actions", []),
            "public plan does not include the magpie-apply action")


def bootstrap_execution_command(base, profile, selection=None):
    """Full bootstrap for the synthetic home, without gateway wiring."""
    command = [*base, "--profile", profile]
    if selection:
        command += ["--agents", ",".join(selection)]
    return [*command, "--no-magpie"]


def magpie_report_scope(selection=None):
    """Report fields that label what the Magpie step does and does not prove."""
    plan_scope = "selected" if selection else "default"
    return {
        "public_plan": f"enabled: the {plan_scope} public plan includes Magpie and magpie-apply",
        "gateway": "excluded: --no-magpie; no live gateway is probed, started, or used",
        "provider_accounts": "excluded: no real credentials, accounts, or model traffic in the synthetic home",
        "cli_installation": "pending: pinned native CLI verified separately without a gateway",
    }


def probe_dsh_adapter(home, installed_version, command):
    """Record adapter self-validation, not headless execution or routing."""
    if installed_version is None:
        return {"status": "not-selected"}
    try:
        output = command([home / ".local/bin/dst", "cli", "capabilities", "--json"])
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return {"status": "unknown"}
    return capability_status(output, installed_version)


def probe_minimax_sqlite(home, selected_agents, scratch, command):
    """Observe MiniMax Code's local ACP initialization without an account."""
    if "minimax" not in selected_agents:
        return {"selected_clients": [], "clients": {}}
    # MiniMax Code is the only selected project with this package in the
    # current locks. A JavaScript package on disk does not prove its binding loads.
    package = home / ".bun/managed/minimax/node_modules/better-sqlite3"
    client = {
        "operation": "acp.initialize",
        "package_present": (package / "package.json").is_file(),
        "native_binding_present": any(path.is_file() for path in package.rglob("better_sqlite3.node")),
        "status": "unverified",
    }
    report = {"selected_clients": ["minimax"], "clients": {"minimax": client}}
    with tempfile.TemporaryDirectory(prefix="minimax-acp-", dir=scratch) as temporary:
        root = Path(temporary)
        env = clean_environment(root, root)
        env.update(PATH=f"{home}/.bun/bin:{home}/.local/bin:{home}/.pixi/bin:" + env["PATH"],
                   XDG_CONFIG_HOME=str(root / "config"), XDG_CACHE_HOME=str(root / "cache"),
                   XDG_STATE_HOME=str(root / "state"), XDG_DATA_HOME=str(root / "data"),
                   MINIMAX_DATA_DIR=str(root / ".minimax"))
        with tempfile.TemporaryFile(dir=root) as request:
            request.write(b'{"jsonrpc":"2.0","id":1,"method":"initialize",'
                          b'"params":{"protocolVersion":1,"clientCapabilities":{}}}\n')
            request.seek(0)
            try:
                output = command([home / ".local/bin/mcode", "acp"], env=env, cwd=root, stdin=request)
            except CommandFailed as error:
                diagnostic = error.output.lower()
                if ("sqlite:runtime-state:open:" in diagnostic
                        and "could not locate the bindings file" in diagnostic):
                    client.update(status="degraded", reason="local ACP startup could not load the SQLite native binding")
                else:
                    client["reason"] = "ACP command exited before successful initialization"
                return report
            except (OSError, subprocess.SubprocessError):
                client["reason"] = "ACP command could not start or complete"
                return report
            except RuntimeError:
                client["reason"] = "ACP probe exceeded its time limit"
                return report
    for line in output.splitlines():
        try:
            response = json.loads(line)
        except ValueError:
            continue
        result = response.get("result") if isinstance(response, dict) else None
        if (isinstance(result, dict) and response.get("id") == 1 and response.get("jsonrpc") == "2.0"
                and "error" not in response and type(result.get("protocolVersion")) is int
                and result["protocolVersion"] == 1):
            client.update(status="healthy", reason="local ACP initialization answered with protocol version 1")
            return report
    client["reason"] = "no successful ACP initialize response"
    return report


def magpie_cli_pin(source=SOURCE):
    """The pinned native Linux Magpie CLI from the single release catalog."""
    catalog = source / "deployment/magpie/releases.tsv"
    require(catalog.is_file() and not catalog.is_symlink(),
            "the Magpie release catalog is missing from the source")
    for line in catalog.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("|")
        if len(fields) != 5:
            continue
        name, version, target, url, digest = fields
        if name == "magpie" and target == "linux-amd64":
            require(re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", version) is not None,
                    "the pinned Magpie version is malformed")
            require(re.fullmatch(r"[0-9a-f]{64}", digest) is not None,
                    "the pinned Magpie digest is malformed")
            return {"version": version, "target": target, "url": url, "digest": digest}
    raise RuntimeError("no native Linux Magpie release is pinned")


def require_no_gateway(home):
    """The synthetic home must hold no gateway lifecycle state."""
    require(not (home / MAGPIE_GATEWAY_PID).exists(),
            "Magpie CLI verification started a gateway in the synthetic home")


def verify_magpie_cli_install(home, version_command, pin, cli_relative=MAGPIE_CLI_RELATIVE):
    """Check the installed bytes once, then validate the CLI version, without a gateway.

    The digest of the installed binary is verified before the supplied version
    command runs, so a substituted executable with a matching version string
    cannot pass and the large binary is hashed only once. The caller supplies
    the version command so the native gate keeps its normal bounded command
    path; no release is downloaded and no gateway is probed or started here.
    """
    cli = home / cli_relative
    require(cli.is_file() and not cli.is_symlink() and os.access(cli, os.X_OK),
            "pinned Magpie CLI was not installed as a regular executable")
    digest = pin.get("digest")
    require(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None,
            "the Magpie catalog pin has no valid digest")
    actual = hashlib.sha256(cli.read_bytes()).hexdigest()
    require(actual == digest, "installed Magpie CLI digest differs from the catalog pin")
    output = version_command()
    require(first_line_version_matches(output, pin["version"]),
            "installed Magpie CLI differs from the catalog pin")
    require_no_gateway(home)
    return {"version": pin["version"], "target": pin["target"],
            "cli": cli_relative, "gateway": "not started"}


def write_json(path, value):
    temporary = path.with_name(path.name + ".part")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def validate_paths(home, artifacts, source=SOURCE):
    require(home.is_absolute() and artifacts.is_absolute(), "home and artifacts must be absolute paths")
    require(home == home.resolve() and artifacts == artifacts.resolve(), "validation paths must not traverse symlinks")
    require(not home.exists() and not home.is_symlink(), "validation home must be fresh and absent")
    require(home != Path.home().resolve(), "validation home must differ from the account home")
    require(not (home.is_relative_to(source) or artifacts.is_relative_to(source)),
            "validation home and artifacts must be outside the source tree")
    require(not (home.is_relative_to(artifacts) or artifacts.is_relative_to(home)),
            "validation home and artifacts must not overlap")
    require(not artifacts.exists() or (artifacts.is_dir() and not any(artifacts.iterdir())),
            "artifacts must be absent or an empty directory")


def resource_snapshot(cgroup=resource_budget.CGROUP):
    return resource_budget.resource_snapshot(cgroup, task_cpus=TASK_CPUS,
                                             task_memory_bytes=TASK_MEMORY_BYTES)

def clean_environment(home, temporary):
    parallelism = str(resource_snapshot()["child_parallelism"])
    environment = {
        "HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "TERM": "xterm-256color", "LANG": "C.UTF-8", "CI": "1",
        "TMPDIR": str(temporary), "TMP": str(temporary), "TEMP": str(temporary),
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        "CODEGRAPH_NO_DOWNLOAD": "1", "CODEGRAPH_NO_DAEMON": "1", "DO_NOT_TRACK": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_TELEMETRY": "1",
        "DISABLE_AUTOUPDATER": "1", "OMP_NUM_THREADS": parallelism, "OPENBLAS_NUM_THREADS": parallelism,
        "RAYON_NUM_THREADS": parallelism, "MAKEFLAGS": "-j" + parallelism,
        "NODE_OPTIONS": "--max-old-space-size=2048",
    }
    # Only network routing/CA inputs cross the controller boundary. No account,
    # shell, package cache, or agent authentication state is inherited.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy",
                 "all_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR"):
        if name in os.environ:
            environment[name] = os.environ[name]
    return environment


def managed_environment(home, temporary):
    environment = clean_environment(home, temporary)
    environment.update(
        PATH=f"{home}/.bun/bin:{home}/.local/bin:{home}/.pixi/bin:{home}/.cargo/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"),
        XDG_STATE_HOME=str(home / ".local/state"), XDG_CACHE_HOME=str(home / ".cache"),
        PIXI_HOME=str(home / ".pixi"), BUN_INSTALL=str(home / ".bun"),
        CARGO_HOME=str(home / ".cargo"), RUSTUP_HOME=str(home / ".rustup"),
        ATUIN_CONFIG_DIR=str(home / ".config/atuin"), ATUIN_DATA_DIR=str(home / ".local/share/atuin"),
        CODEX_HOME=str(home / ".codex"), CLAUDE_CONFIG_DIR=str(home / ".claude"),
        KIMI_CODE_HOME=str(home / ".kimi-code"), PI_CODING_AGENT_DIR=str(home / ".pi/agent"),
    )
    return environment


def deterministic_environment(home, temporary, tools):
    environment = clean_environment(home, temporary)
    # These tests own their HOME, state roots, PATH and fake executables. Borrow
    # only explicitly requested read-only tools, never the installed device env.
    for name in ("DOTFILES_TEST_CHEZMOI", "DOTFILES_TEST_TOOL_HOME", "DOTFILES_TEST_NODE",
                 "DOTFILES_TEST_NU", "DOTFILES_TEST_MAMBA", "DOTFILES_TEST_BASH", "DOTFILES_TEST_ZSH",
                 "DOTFILES_TEST_KIMI", "DOTFILES_TEST_OPENCODE", "DOTFILES_TEST_POWERSHELL", "DOTFILES_TEST_PWSH"):
        if name in tools:
            environment[name] = tools[name]
    return environment


class CommandFailed(RuntimeError):
    def __init__(self, log, exit_code, output):
        super().__init__(f"command exited {exit_code}; see {log.name}")
        self.output = output


def run(command, *, env, cwd, timeout, log, records, stdin=None, observe=None):
    """Bound output and stop the entire subprocess group on timeout."""
    command = [str(part) for part in command]
    started = time.monotonic()
    output = bytearray()
    total = 0
    timed_out = False
    with subprocess.Popen(command, env=env, cwd=cwd, stdin=stdin, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, start_new_session=True) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while selector.get_map():
                    remaining = timeout - (time.monotonic() - started)
                    if remaining <= 0:
                        timed_out = True
                        break
                    for key, _events in selector.select(min(remaining, 0.5)):
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        total += len(chunk)
                        if observe is not None:
                            observe(chunk, time.monotonic() - started)
                        output.extend(chunk)
                        if len(output) > LOG_LIMIT:
                            del output[:-LOG_LIMIT]
                if not timed_out:
                    try:
                        process.wait(timeout=max(0.01, timeout - (time.monotonic() - started)))
                    except subprocess.TimeoutExpired:
                        timed_out = True
        finally:
            if timed_out:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                # A child can outlive its parent and close the output pipe.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            process.stdout.close()
    prefix = b"[earlier output omitted; bounded tail follows]\n" if total > LOG_LIMIT else b""
    log.write_bytes(prefix + output)
    records.append({"command": command, "exit_code": process.returncode,
                    "timed_out": timed_out, "timeout_seconds": timeout,
                    "seconds": round(time.monotonic() - started, 3), "log": log.name,
                    "output_bytes": total, "log_truncated": total > LOG_LIMIT,
                    "log_sha256": hashlib.sha256(log.read_bytes()).hexdigest()})
    require(not timed_out, f"command timed out; see {log.name}")
    decoded = output.decode("utf-8", errors="replace")
    if process.returncode:
        raise CommandFailed(log, process.returncode, decoded)
    return decoded


def classify_skip(identifier, reason):
    """Allow named foreign or unselected cases, never a missing Linux runtime."""
    module = identifier.split(".", 1)[0]
    foreign = {
        "test_portable_history_import.PortableHistoryImportTests.test_macos_nu_defaults_import_the_only_native_history":
            "native macOS history discovery",
        "test_portable_history_import.PortableHistoryImportTests.test_macos_explicit_nu_file_selects_one_of_two_default_histories":
            "native macOS history discovery",
        "test_macos.MacOSProfileTests.test_native_verifier_reports_foreign_execution_as_unavailable":
            "this check exercises refusal on a foreign runtime",
        "test_wsl.WSLNativeBoundaryTests.test_disposable_distro_plan_pins_rootfs_and_never_provisions":
            "PowerShell parser/planning check requires DOTFILES_TEST_PWSH",
        "test_wsl.WSLNativeBoundaryTests.test_provisioning_refuses_an_ordinary_linux_host_without_creating_state":
            "the non-Windows refusal check requires Linux PowerShell",
        "test_wsl.WSLNativeBoundaryTests.test_native_gate_reports_linux_as_unavailable_before_bootstrap":
            "this check demonstrates that ordinary Linux cannot establish a WSL pass",
    }
    if foreign.get(identifier) == reason:
        return "foreign-platform"
    if (identifier.startswith("test_windows_deployment.WindowsBoundaryTests.")
            and reason == "set DOTFILES_TEST_POWERSHELL for the public Windows boundary"):
        return "foreign-platform"
    if (identifier.startswith("test_windows_deployment.WindowsNativeInstallTests.")
            and reason == "actual Windows installation runs on the native runner"):
        return "foreign-platform"
    opt_in = {
        "test_bioxai_runtime": "set DOTFILES_TEST_BIOXAI_VENVS to the installed venv root",
        "test_table_tools_runtime": "set DOTFILES_TEST_TABLE_VENVS to the installed venv root",
        "test_common_install": "requires explicit isolated network installation",
        "test_agents": "requires explicit isolated network agent installation",
        "test_bundle_install": "requires explicit isolated bundle installation",
        "test_bundle_resolution": "requires explicit foreign package resolution",
        "test_package_resolution": "requires explicit isolated Pixi resolution for all supported targets",
        "test_agent_herdr": "herdr is not installed",
    }
    if opt_in.get(module) == reason:
        return "unselected-scope"
    return "unexpected"


def audit_suite(summary):
    require(summary.get("tests_run", 0) > 0, "suite executed no tests")
    require(summary.get("successful") and not summary.get("expected_failures"),
            "suite reported a failure, error, or expected failure")
    skipped = [{**item, "classification": classify_skip(item["test"], item["reason"])}
               for item in summary.get("skipped", [])]
    unexpected = [item for item in skipped if item["classification"] == "unexpected"]
    require(not unexpected, "unexpected acceptance skips: " + ", ".join(item["test"] for item in unexpected))
    return {**summary, "skipped": skipped, "unexpected_skips": 0}


def suite_main(pattern, destination, exclude_required=False):
    # Run suites in their own bounded process and preserve structured skip IDs;
    # string searches for 'skipped' confuse test names and platform exclusions.
    sys.path.insert(0, str(SOURCE))
    suite = unittest.defaultTestLoader.discover(str(SOURCE / "tests"), pattern=pattern)
    if exclude_required:
        def selected(tests):
            for test in tests:
                if isinstance(test, unittest.TestSuite):
                    yield from selected(test)
                elif test.__class__.__module__ + ".py" not in REQUIRED_SUITES:
                    yield test
        suite = unittest.TestSuite(selected(suite))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    summary = {"pattern": pattern, "tests_run": result.testsRun,
               "successful": result.wasSuccessful(),
               "skipped": [{"test": test.id(), "reason": reason} for test, reason in result.skipped],
               "failures": [test.id() for test, _detail in result.failures],
               "errors": [test.id() for test, _detail in result.errors],
               "expected_failures": [test.id() for test, _detail in result.expectedFailures],
               "unexpected_successes": [test.id() for test in result.unexpectedSuccesses]}
    write_json(destination, summary)
    return 0 if result.wasSuccessful() else 1


def first_line_version_matches(output, pin):
    first_line = output.splitlines()[0] if output.splitlines() else ""
    tokens = re.findall(r"(?<![A-Za-z0-9_.+-])v?([0-9]+(?:\.[0-9]+)+(?:[-+][A-Za-z0-9.-]+)?)(?![A-Za-z0-9_.+-])",
                        first_line)
    return pin in tokens


def recorded_agent_versions(home):
    """The version and floor an install recorded for each agent.

    A Bun install may resolve the newest published release, so the catalog pin
    is the recorded floor rather than the version the launcher must report.
    """
    path = home / ".local/state/dotfiles/agents.lock.tsv"
    rows = {}
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("|")
        if len(fields) >= 4:
            rows[fields[0]] = (fields[2], fields[3])
    return rows


def snapshot_fingerprint(path, home):
    require(path.is_file() and not path.is_symlink(), f"managed file must be regular: {path.relative_to(home)}")
    contents = path.read_bytes()
    return {"sha256": hashlib.sha256(contents).hexdigest(), "mode": path.stat().st_mode & 0o777}


def record_git_ignore(home, evidence, stage):
    path = home / evidence["path"]
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        fingerprint = {"exists": False, "mode": None, "sha256": None}
    else:
        fingerprint = {"exists": True, "mode": mode & 0o777, "sha256": None}
        if stat.S_ISREG(mode):
            fingerprint.update(snapshot_fingerprint(path, home))
    checkpoints = evidence["checkpoints"]
    # The first transition is the fresh apply creating the file. Record the
    # first later change without replacing it when reapply restores the bytes.
    if len(checkpoints) > 1 and evidence["first_divergence"] is None and checkpoints[-1]["file"] != fingerprint:
        evidence["first_divergence"] = {"after": checkpoints[-1]["stage"], "at": stage}
    checkpoints.append({"stage": stage, "file": fingerprint})


def trampoline_metadata(home, plan):
    registry = tomllib.loads((home / ".pixi/manifests/pixi-global.toml").read_text())
    owners = {command: name for name, environment in registry["envs"].items()
              for command in environment.get("exposed", {})}
    expected = {command: package["environment"] for package in plan["packages"]
                for command in package["exposed"]}
    directory = home / ".pixi/bin/trampoline_configuration"
    for command, owner in expected.items():
        require(owners.get(command) == owner, f"Pixi exposure has an unexpected owner: {command}")
        require((directory / (command + ".json")).is_file(), f"missing Pixi trampoline metadata: {command}")
    captured = {}
    for path in sorted(directory.glob("*.json")):
        fingerprint = snapshot_fingerprint(path, home)
        values = json.loads(path.read_bytes())
        require(isinstance(values, dict) and isinstance(values.get("exe"), str),
                f"Pixi trampoline metadata has no executable: {path.name}")
        require(path.stem in owners, f"Pixi trampoline metadata has no registry owner: {path.name}")
        executable = Path(values["exe"])
        prefix = home / ".pixi/envs" / owners[path.stem]
        require(executable.is_absolute() and executable.resolve().is_relative_to(prefix)
                and executable.is_file() and os.access(executable, os.X_OK),
                f"Pixi trampoline executable is missing, not executable, or outside its owned prefix: {path.name}")
        captured[str(path.relative_to(home))] = {**fingerprint, "values": values,
                                               "resolved_executable": str(executable.resolve())}
    return captured


def source_managed_paths(home, chezmoi=None):
    # Chezmoi owns source-name mapping, ignore rules and profile selection.
    # Its inventory lists desired paths even when a target has been removed.
    result = subprocess.run([
        str(chezmoi or home / ".local/bin/chezmoi"), "--source", str(SOURCE), "--destination", str(home),
        "--config", str(home / ".config/chezmoi/chezmoi.toml"),
        "--cache", str(home / ".cache/chezmoi"),
        "--persistent-state", str(home / ".config/chezmoi/chezmoistate.boltdb"),
        "--no-tty", "managed", "--include=files", "--path-style=relative", "--nul-path-separator",
    ], env=managed_environment(home, home / ".cache/tmp"), capture_output=True, check=True, timeout=30)
    paths = set()
    for name in result.stdout.split(b"\0"):
        if not name:
            continue
        relative = Path(os.fsdecode(name))
        require(not relative.anchor and relative.parts and ".." not in relative.parts,
                "Chezmoi returned an invalid source-owned path")
        paths.add(home / relative)
    return paths


def managed_paths(home, plan, chezmoi=None):
    paths = source_managed_paths(home, chezmoi)
    trees = {".config/nushell", ".local/share/nushell/vendor", ".local/bin", ".local/lib/dotfiles"}
    for line in (SOURCE / "deployment/agent-payload/targets.tsv").read_text().splitlines():
        if line and not line.startswith("#"):
            kind, _source, destination = line.split("|")
            if kind == "tree":
                trees.add(destination)
            elif kind in {"file", "block"}:
                paths.add(home / destination)
    # Runtime client settings are intentionally excluded from Chezmoi and
    # merged by the adapter; its target catalog remains their ownership source.
    for line in (SOURCE / "deployment/client-settings/targets.tsv").read_text().splitlines():
        if line and not line.startswith("#"):
            fields = line.split("|")
            _format, _source, destination, _policy = fields[:4]
            bundle = fields[4] if len(fields) > 4 else ""
            if bundle and bundle not in plan.get("bundles", []):
                continue
            paths.add(home / destination)
    for relative in trees:
        paths.update(path for path in (home / relative).rglob("*") if path.is_file())
    for package in plan["packages"]:
        paths.update(home / ".pixi/bin" / command for command in package["exposed"])
    for package in plan["agentPackages"]:
        paths.update(home / ".local/bin" / command for command in package["commands"])
    return paths


def snapshot(home, plan):
    return {str(path.relative_to(home)): snapshot_fingerprint(path, home)
            for path in sorted(managed_paths(home, plan))}


def seed_device(home):
    originals = {
        ".codex/auth.json": '{"synthetic-device-state":"untouched"}\n',
        ".bash_history": "echo synthetic-existing-history\n",
        ".bun/install/global/package.json": '{"dependencies":{"device-extra":"1.0.0"}}\n',
        ".bun/bin/device-extra": "#!/bin/sh\nprintf 'synthetic-device-extra\\n'\n",
        ".agents/skills/device-extra/SKILL.md": "---\nname: device-extra\ndescription: Synthetic device skill.\n---\nPreserve this skill.\n",
    }
    for relative, contents in originals.items():
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    (home / ".bun/bin/device-extra").chmod(0o755)
    settings_path = home / ".claude/settings.json"
    settings = json.loads(settings_path.read_text())
    settings.setdefault("env", {})["DOTFILES_SYNTHETIC_DEVICE"] = "preserved"
    write_json(settings_path, settings)
    registry_path = home / ".pixi/manifests/pixi-global.toml"
    registry = tomllib.loads(registry_path.read_text())
    registry["envs"]["device-extra"] = {
        "channels": ["conda-forge"], "dependencies": {"zoxide": "==" + common_pin("zoxide")},
        "exposed": {"device-zoxide": "zoxide"}}
    # Reuse the existing manifest encoder; preservation assertions below check
    # the sentinel environment independently of the merge implementation.
    sys.path.insert(0, str(SOURCE / "deployment"))
    from merge_pixi import toml_value
    registry_path.write_text("\n".join(f"{toml_value(key)} = {toml_value(value)}"
                                        for key, value in registry.items()) + "\n")
    return originals


def check_preservation(home, originals):
    for relative, contents in originals.items():
        path = home / relative
        require(path.is_file() and not path.is_symlink() and path.read_text() == contents,
                f"synthetic device state changed: {relative}")
    require(json.loads((home / ".claude/settings.json").read_text())["env"]["DOTFILES_SYNTHETIC_DEVICE"] == "preserved",
            "reapplication lost a nonowned client setting")
    registry = tomllib.loads((home / ".pixi/manifests/pixi-global.toml").read_text())
    extra = registry["envs"]["device-extra"]
    require(extra["exposed"] == {"device-zoxide": "zoxide"}
            and extra["dependencies"]["zoxide"] == "==" + common_pin("zoxide"),
            "reapplication lost unrelated package ownership")


def main():
    if sys.argv[1:2] == ["--run-suite"]:
        return suite_main(sys.argv[2], Path(sys.argv[3]), "--exclude-required" in sys.argv[4:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--ubuntu-release", choices=("20.04", "24.04"), required=True)
    parser.add_argument("--execution", choices=("emulated", "native"), required=True,
                        help="runtime origin supplied by the outer runner; x86_64 uname cannot detect emulation")
    parser.add_argument("--install-timeout", type=int, default=3600)
    parser.add_argument("--suite-timeout", type=int, default=1800)
    parser.add_argument("--agents", help="eight-agent selection to verify instead of the defaults")
    args = parser.parse_args()
    selection = args.agents.split(",") if args.agents is not None else None
    if selection is not None and (len(selection) != len(SCOPED_AGENTS) or set(selection) != set(SCOPED_AGENTS)):
        parser.error("--agents must name " + ",".join(SCOPED_AGENTS))
    if args.install_timeout <= 0 or args.suite_timeout <= 0:
        parser.error("installation and suite timeouts must be positive")
    try:
        validate_paths(args.home, args.artifacts)
    except RuntimeError as error:
        parser.error(str(error))
    args.artifacts.mkdir(parents=True, exist_ok=True)
    temporary = args.artifacts / "tmp"
    temporary.mkdir()
    report_path = args.artifacts / "report.json"
    report = {"schema_version": 1, "status": "running", "profile": "linux-remote-compute",
              "execution": args.execution, "native_t9k_pass": False, "installation_cache": "empty",
              "home": str(args.home), "scenarios": [], "commands": [], "suites": [],
              "git_ignore": {"path": ".config/git/ignore", "checkpoints": [], "first_divergence": None},
              "agents": selection if selection is not None else "default",
              "magpie": magpie_report_scope(selection),
              "limits": "Linux userspace evidence; no T9K kernel/netfs/legacy migration, Windows claim, "
                        "live Magpie gateway, provider accounts, or end-to-end model path"}
    report["resources_before"] = resource_snapshot()
    report["disk_free_bytes_before"] = shutil.disk_usage(args.artifacts).free
    started = time.monotonic()
    environment = clean_environment(args.home, temporary)
    log = native_report.ScenarioLog()

    def command(name, arguments, *, env=environment, cwd=SOURCE, timeout=60, stdin=None):
        write_json(report_path, report)
        return run(arguments, env=env, cwd=cwd, timeout=timeout, stdin=stdin,
                   log=args.artifacts / f"{len(report['commands']) + 1:03d}-{name}.log",
                   records=report["commands"])

    def check(name, operation):
        report["current_check"] = name
        write_json(report_path, report)
        print(f"linux acceptance: {name}", flush=True)
        tick = time.monotonic()
        details = operation()
        log.passed(name, seconds=time.monotonic() - tick, details=details)
        report["scenarios"] = log.records
        write_json(report_path, report)

    def track_git_ignore(stage, operation):
        record_git_ignore(args.home, report["git_ignore"], "before-" + stage)
        try:
            return operation()
        finally:
            record_git_ignore(args.home, report["git_ignore"], "after-" + stage)

    def source_identity():
        git = ["/usr/bin/git", "--no-optional-locks", "-c", f"safe.directory={SOURCE}", "-C", SOURCE]
        identity = {"commit": command("source-commit", [*git, "rev-parse", "HEAD"]).strip(),
                    "tree": command("source-tree", [*git, "rev-parse", "HEAD^{tree}"]).strip()}
        require(not command("source-status", [*git, "status", "--porcelain", "--untracked-files=normal"]).strip(),
                "Linux acceptance requires a clean committed source snapshot")
        return identity

    try:
        def preflight():
            require(sys.version_info >= (3, 11), "controller Python 3.11 or newer is required")
            require(not any(character.isspace() for character in sys.executable),
                    "controller Python path must contain no whitespace for deterministic fixture shebangs")
            require(native_runtime_available(), "Linux x86_64 execution is required")
            require(os.geteuid() != 0, "Linux acceptance must run as an unprivileged user")
            release = {}
            for line in Path("/etc/os-release").read_text().splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    release[key] = value.strip('"')
            require(release.get("ID") == "ubuntu" and release.get("VERSION_ID") == args.ubuntu_release,
                    "actual Ubuntu userspace differs from the selected baseline")
            report["runtime"] = {"system": platform.system(), "kernel": platform.release(),
                                 "architecture": platform.machine(), "uid": os.geteuid(),
                                 "ubuntu_release": release["VERSION_ID"], "glibc": platform.libc_ver(),
                                 "controller_python": sys.version.split()[0], "execution_claim": "caller-supplied"}
            report["source"] = source_identity()
            # The shared identity fields every native report declares.
            report["checkout"] = native_report.establish_identity(SOURCE)
            return report["runtime"]
        check("runtime, source identity, and fresh target", preflight)
        bootstrap = ["/bin/bash", SOURCE / "bootstrap.sh", "--source", SOURCE, "--home", args.home]

        def planning():
            selection_args = ["--agents", ",".join(selection)] if selection is not None else []
            plan = json.loads(command("remote-plan", [*bootstrap, "--profile", "linux-remote-compute", *selection_args, "--plan"]))
            require(not args.home.exists(), "planning created the validation home")
            require_remote_compute_plan(plan)
            if selection is None:
                require_default_agents(plan)
            else:
                require_selected_agents(plan, selection)
            require_public_magpie_enabled(plan)
            require(not plan["bundles"] and not plan["settings"]["systemChanges"]
                    and not plan["settings"]["loginShellChanges"] and plan["settings"]["mode"] == "copy",
                    "plan expands beyond default copy-mode user deployment")
            write_json(args.artifacts / "plan.json", plan)
            return plan
        check("canonical and legacy plans", planning)
        plan = json.loads((args.artifacts / "plan.json").read_text())
        full = bootstrap_execution_command(bootstrap, "linux-remote-compute", selection)
        check("bootstrap without gateway wiring from empty home and caches",
              lambda: track_git_ignore("fresh-apply",
                                       lambda: command("bootstrap-first", full, timeout=args.install_timeout) and "completed"))
        require(not (args.home / ".codex/auth.json").exists(), "fresh bootstrap created authentication")
        # The client credentials moved to the gateway's own store when the
        # deployment migrated to Magpie, so the fresh home carries a
        # placeholder where the deployment still holds a key and no client
        # file carries a credential of its own.
        require("REPLACE_ME" in (args.home / ".kimi-code/config.toml").read_text(),
                "fresh configuration did not retain placeholder credentials")
        require("ANTHROPIC_AUTH_TOKEN" not in (args.home / ".claude/settings.json").read_text(),
                "fresh configuration carried a client credential without the gateway")
        require(not any((args.home / name).exists() for name in
                        ("docs", "deployment", "tests", "bootstrap.sh", "README.md", ".github")),
                "source bookkeeping was deployed into the validation home")
        profile = json.loads((args.home / ".config/dotfiles/profile.json").read_text())
        require(all(profile[key] == plan[key] for key in ("platform", "role", "arch", "profile"))
                and profile["mode"] == "copy" and not profile["bundles"], "rendered profile differs from plan")
        managed = managed_environment(args.home, temporary)

        def pinned_commands():
            trampoline_metadata(args.home, plan)
            inventory = json.loads(command("pixi-inventory", [args.home / ".pixi/bin/pixi", "global", "list", "--json"], env=managed))
            installed = {item["name"]: item for item in inventory}
            for package in plan["packages"]:
                require(package["environment"] in installed, f"missing installed environment: {package['environment']}")
                actual = installed[package["environment"]]
                require(actual["platform"] == "linux-64", "installed package has a foreign platform")
                dependencies = {item["name"]: item["version"] for item in actual["dependencies"]}
                for name, version in package["dependencies"].items():
                    normalized = lambda value: tuple(int(part) if part.isdecimal() else part for part in value.split("."))
                    require(name in dependencies and normalized(dependencies[name]) == normalized(version.removeprefix("==")),
                            f"installed dependency differs from its catalog pin: {name}")
            tools = {command for package in plan["packages"] for command in package["exposed"]}
            tools.update(("pixi", "chezmoi", "rustup"))
            pins = {"pixi": manager_pin("PIXI_VERSION"), "chezmoi": manager_pin("CHEZMOI_VERSION"),
                    "rustup": manager_pin("RUSTUP_VERSION")}
            recorded = recorded_agent_versions(args.home)
            for package in plan["agentPackages"]:
                for exposed in package["commands"]:
                    tools.add(exposed)
                    launcher = args.home / ".local/bin" / exposed
                    require(launcher.is_file() and not launcher.is_symlink(), f"missing regular agent launcher: {exposed}")
                    if package["manager"] == "bun":
                        require(launcher.read_bytes() == (args.home / ".bun/bin" / exposed).read_bytes(),
                                f"agent launcher copies differ: {exposed}")
                        # A resolution row may install the newest published
                        # release; the device record names what was installed
                        # and the floor it was installed against.
                        installed_version = recorded.get(package["name"])
                        require(installed_version is not None, f"recorded agent version: {exposed}")
                        require(installed_version[1] == package["version"],
                                f"recorded agent floor: {exposed}")
                        pins[exposed] = installed_version[0]
                    else:
                        pins[exposed] = package["version"]
            versions = {}
            for exposed in sorted(tools):
                require(re.fullmatch(r"[a-zA-Z0-9_.+-]+", exposed), "catalog has an invalid command name")
                location = Path(command("locate-" + exposed, ["/bin/sh", "-c", "command -v " + exposed], env=managed).strip())
                require(location.is_relative_to(args.home) and location.is_file() and os.access(location, os.X_OK),
                        f"command is not owned by the validation home: {exposed}")
                output = command("version-" + exposed, [location, "version" if exposed == "git-lfs" else "--version"], env=managed)
                if exposed in pins:
                    require(first_line_version_matches(output, pins[exposed]),
                            f"command differs from its catalog version: {exposed}")
                versions[exposed] = output.strip().splitlines()[0]
            report["versions"] = versions
            dsh = next((package for package in plan["agentPackages"] if package["name"] == "dsh"), None)
            dsh_version = dsh["version"] if dsh is not None and "dst" in versions else None
            report["dsh_adapter"] = probe_dsh_adapter(
                args.home, dsh_version,
                lambda arguments: command("dsh-adapter-capabilities", arguments,
                                          env=managed, cwd=args.home, timeout=60))
            report.setdefault("managed_snapshot", snapshot(args.home, plan))
            return {"commands": len(versions), "installed_environments": len(installed)}
        check("regular managed files, installed pins, and executable commands", pinned_commands)
        report["optional_capabilities"] = {
            "better-sqlite3": probe_minimax_sqlite(
                args.home, plan["agents"], temporary,
                lambda arguments, **probe: command("minimax-acp-initialize", arguments, timeout=30, **probe),
            )
        }
        minimax_sqlite = report["optional_capabilities"]["better-sqlite3"]["clients"].get("minimax")
        if minimax_sqlite is not None:
            print(f"linux acceptance: MiniMax ACP {minimax_sqlite['status']}: {minimax_sqlite['reason']}", flush=True)

        def installed_skills(stage):
            destination = args.artifacts / ("installed-skills-" + stage)
            summary = None
            try:
                command("installed-skills-" + stage,
                        [args.home / ".pixi/envs/python/bin/python", SOURCE / "tests/installed_skill_discovery.py",
                         "--home", args.home, "--artifacts", destination, "--agents", *plan["agents"]],
                        env=managed, timeout=300)
            finally:
                if (destination / "report.json").is_file():
                    summary = json.loads((destination / "report.json").read_text())
                    report.setdefault("installed_skill_discovery", {})[stage] = summary
            require(summary is not None and summary["status"] == "passed",
                    "installed selected skill discovery did not pass")
            return {"selected_skills": summary["selected_count"], "clients": len(summary["clients"])}
        check("actual fetched default skill discovery after fresh installation",
              lambda: track_git_ignore("fresh-discovery", lambda: installed_skills("fresh")))

        def reapplication():
            originals = track_git_ignore("fixture-seeding", lambda: seed_device(args.home))
            history_env = dict(managed)
            history_env["ATUIN_SESSION"] = command("history-uuid", [args.home / ".pixi/bin/atuin", "uuid"], env=managed).strip()
            token = "printf synthetic-linux-preserved-history"
            record = command("history-start", [args.home / ".pixi/bin/atuin", "history", "start", "--", token], env=history_env).strip()
            command("history-end", [args.home / ".pixi/bin/atuin", "history", "end", "--exit", "0", record], env=history_env)
            before = snapshot(args.home, plan)
            metadata_before = trampoline_metadata(args.home, plan)
            report["trampoline_metadata"] = {"before": metadata_before}
            track_git_ignore("reapply", lambda: command("bootstrap-reapply", full, timeout=args.install_timeout))
            check_preservation(args.home, originals)
            after = snapshot(args.home, plan)
            metadata_after = trampoline_metadata(args.home, plan)
            # Activation env/path_diff depend on the installer's current PATH.
            # Preserve their full values as evidence; runtime checks establish
            # the resulting behavior instead of requiring generated identity.
            metadata_changed = sorted(path for path in metadata_before.keys() | metadata_after.keys()
                                      if metadata_before.get(path) != metadata_after.get(path))
            report["trampoline_metadata"].update(after=metadata_after, changed=metadata_changed)
            changed = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
            # The failure names what changed, so a red reapplication is
            # diagnosable from the record alone.
            def describe(value):
                value = value or {}
                return "%s mode %s" % (str(value.get("sha256", "absent"))[:12],
                                       oct(value.get("mode", 0)))
            require(not changed, "managed reapplication changed files: " + ", ".join(
                "%s (%s -> %s)" % (path, describe(before.get(path)), describe(after.get(path)))
                for path in changed[:20]))
            require("synthetic-linux-preserved-history" in command("history-preserved", [args.home / ".pixi/bin/atuin", "search", "--cmd-only", "synthetic-linux-preserved-history"], env=history_env),
                    "reapplication lost synthetic command history")
            command("device-package", [args.home / ".pixi/bin/device-zoxide", "--version"], env=managed)
            require("synthetic-device-extra" in command("device-bun", [args.home / ".bun/bin/device-extra"], env=managed),
                    "reapplication lost the unrelated Bun launcher")
            require("pending activation" in command("history-status", [args.home / ".local/bin/dotfiles-history", "status"], env=managed).lower(),
                    "ordinary bootstrap activated history sync")
            require(not (SOURCE / ".codegraph").exists() and not (args.home / ".codegraph").exists(),
                    "ordinary deployment indexed a source or device home")
            report["reapplication_snapshot"] = after
            return {"synthetic_auth": "preserved", "settings": "preserved", "history": "preserved",
                    "pixi_and_bun_inventory": "preserved", "managed_files": "stable", "sync": "pending activation",
                    "generated_metadata_changed": len(metadata_changed)}
        reapplied_inventory = "installed inventory, exact pins, and executable commands after reapplication"
        reapplied_discovery = "actual fetched default skill discovery after reapplication"
        try:
            check("reapplication without gateway wiring and synthetic device preservation", reapplication)
        except Exception:
            report["checks_not_run"] = [
                {"name": name, "reason": "reapplication check failed"}
                for name in (reapplied_inventory, reapplied_discovery,
                             "pinned native Magpie CLI installation without a gateway",
                             "installed runtime and deterministic acceptance suites", "source remains unchanged")
            ]
            raise
        check(reapplied_inventory, pinned_commands)
        check(reapplied_discovery, lambda: track_git_ignore("reapplied-discovery", lambda: installed_skills("reapplied")))

        def magpie_cli():
            # The public plan was validated with Magpie enabled, but the
            # install above ran with --no-magpie. Install only the pinned native
            # CLI through its public command: it verifies the digest and never
            # probes, starts, or uses a gateway, nor reads provider accounts.
            pin = magpie_cli_pin()
            command("magpie-cli-install", [args.home / ".local/bin/dotfiles-magpie", "install"], env=managed)
            # Check the installed bytes once through the verifier, then let it
            # run the normal bounded version command; a matching version string
            # alone is not identity.
            def version_command():
                return command("magpie-cli-version", [args.home / MAGPIE_CLI_RELATIVE, "--version"], env=managed)
            evidence = verify_magpie_cli_install(args.home, version_command, pin)
            report["magpie"]["cli_installation"] = (
                "verified: pinned native CLI installed without starting a gateway")
            return evidence
        check("pinned native Magpie CLI installation without a gateway", magpie_cli)

        test_env = dict(managed, DOTFILES_TEST_PLATFORM="linux", DOTFILES_TEST_ROLE="remote-compute",
                        DOTFILES_TEST_CHEZMOI=str(args.home / ".local/bin/chezmoi"), DOTFILES_TEST_TOOL_HOME=str(args.home),
                        DOTFILES_TEST_NODE=str(args.home / ".pixi/bin/node"), DOTFILES_TEST_NU=str(args.home / ".pixi/bin/nu"),
                        DOTFILES_TEST_BASH=str(args.home / ".pixi/bin/bash"), DOTFILES_TEST_ZSH=str(args.home / ".pixi/bin/zsh"),
                        DOTFILES_TEST_MAMBA=str(args.home / ".pixi/bin/micromamba"),
                        DOTFILES_TEST_ATUIN=str(args.home / ".pixi/envs/atuin/bin/atuin"),
                        DOTFILES_TEST_PYTHON=str(args.home / ".pixi/envs/python/bin/python"),
                        DOTFILES_TEST_PI_MODULE=str(args.home / ".bun/managed/pi/node_modules/@earendil-works/pi-coding-agent/dist/index.js"))
        for name in ("codegraph", "codex", "claude", "opencode"):
            test_env["DOTFILES_TEST_" + name.upper()] = str(args.home / ".local/bin" / name)
        kimi = args.home / ".local/bin/kimi"
        if kimi.is_file():
            test_env["DOTFILES_TEST_KIMI"] = str(kimi)
        for key, value in test_env.items():
            if key.startswith("DOTFILES_TEST_") and key not in {"DOTFILES_TEST_PLATFORM", "DOTFILES_TEST_ROLE", "DOTFILES_TEST_TOOL_HOME"}:
                require(Path(value).is_file(), f"required installed test prerequisite missing: {key}")
        python = args.home / ".pixi/envs/python/bin/python"
        for pattern in (*REQUIRED_SUITES, "test*.py"):
            def behavior(pattern=pattern):
                destination = args.artifacts / (pattern.replace("*", "-deterministic") + ".json")
                suite_python, suite_env = python, test_env
                if pattern == "test*.py":
                    control_home = args.artifacts / "deterministic-home"
                    control_home.mkdir()
                    suite_env = deterministic_environment(control_home, temporary, test_env)
                    # Fixture executables embed sys.executable in a shebang;
                    # the deployed home deliberately contains spaces, so keep
                    # that runtime proof in the five required suites above.
                    suite_python = Path(sys.executable)
                    report["deterministic_context"] = {
                        "python": str(suite_python), "home": str(control_home), "path": suite_env["PATH"],
                        "borrowed_prerequisites": sorted(name for name in suite_env if name.startswith("DOTFILES_TEST_"))}
                arguments = [suite_python, SOURCE / "tests/native_linux.py", "--run-suite", pattern, destination]
                if pattern == "test*.py":
                    arguments.append("--exclude-required")
                summary = None
                try:
                    command(pattern.replace("*", "-deterministic"), arguments, env=suite_env, timeout=args.suite_timeout)
                finally:
                    if destination.exists():
                        summary = json.loads(destination.read_text())
                        report["suites"].append(summary)
                require(summary is not None, "suite did not produce its structured result")
                audited = audit_suite(summary)
                report["suites"][-1] = audited
                return {"tests_run": audited["tests_run"], "classified_skips": len(audited["skipped"]), "unexpected_skips": 0}
            label = "remaining deterministic acceptance" if pattern == "test*.py" else "actual installed runtime: " + pattern
            check(label, behavior)
        check("source remains unchanged", lambda: require(source_identity() == report["source"], "source changed during acceptance"))
        report["status"] = "passed"
        report["unexpected_required_skips"] = 0
        return 0
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        report["reason"] = str(error)
        scenario = report.get("current_check", "acceptance")
        if native_runtime_available():
            log.failed(scenario, report["reason"])
            report["status"] = "failed"
        else:
            # A runner that cannot execute natively establishes nothing about
            # the Linux target, so the scenario is unavailable, not failed.
            log.unavailable(scenario, report["reason"])
            report["status"] = "unavailable"
        print(f"linux acceptance failed: {error}", file=sys.stderr, flush=True)
        return 1
    finally:
        report["scenarios"] = log.records
        # Acceptance needs a passed run on a runner that could execute the
        # Linux target natively.
        report["acceptance"] = (report["status"] == "passed"
                                 and native_report.acceptance(
                                     log.records, native_execution=native_runtime_available(),
                                     identity=report.get("checkout")))
        report["resources_after"] = resource_snapshot()
        report["cpu_stat_delta"] = {name: value - report["resources_before"]["cpu_stat"].get(name, value)
                                    for name, value in report["resources_after"]["cpu_stat"].items()}
        report["seconds"] = round(time.monotonic() - started, 3)
        write_json(report_path, report)


if __name__ == "__main__":
    sys.exit(main())
