"""Native macOS installation and observable behavior, confined to temporary homes.

Invoke directly on the target runtime. The report contains check results and
runtime metadata; homes, credentials, history, and client configuration are
never artifacts. Foreign execution fails with an unavailable report.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

from dsh_adapter import capability_status
import native_report

SOURCE = Path(__file__).resolve().parents[1]
MIRROR = "https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(arguments, *, env, cwd, timeout=60, allow_failure=False):
    # Package managers spawn downloaders and lifecycle children. A timed-out
    # bootstrap must not leave those children writing into a deleted fixture.
    with subprocess.Popen(arguments, env=env, cwd=cwd, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, start_new_session=True) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            finally:
                # A child can ignore TERM and close its inherited pipes, so
                # parent exit/EOF alone does not establish group cleanup.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.communicate()
            raise
        result = subprocess.CompletedProcess(arguments, process.returncode, stdout, stderr)
    if not allow_failure:
        failure = next((line for line in result.stderr.splitlines() if line.startswith("dotfiles: step ")),
                       f"command failed: {Path(arguments[0]).name}")
        # The step name alone hides what went wrong; keep the last lines of
        # the output with it.
        detail = [line for line in result.stderr.splitlines()
                  if line.strip() and not line.startswith("dotfiles: step ")]
        if detail:
            failure = f"{failure} | {detail[-1].strip()[:160]}"
        require(result.returncode == 0, failure)
    return result


def source_state(directory):
    """Identify working source without reading ignored device-local files."""
    return native_report.establish_identity(directory)


PUBLIC_CACHE_PATHS = ("pixi/pkgs", "pixi/repodata", "bun/install",
                      "dotfiles/skills", "dotfiles/nu-scripts")


def _cache_entries(root):
    entries = []
    for directory, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            path = Path(directory) / name
            relative = path.relative_to(root)
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                target = path.resolve(strict=True)
                require(target.is_relative_to(root), "package cache link escapes its allowed subtree")
                raw = os.readlink(path)
                # Bun aliases are absolute. Rebase them without following links
                # when copying; relative Pixi package links remain byte-for-byte.
                link = os.path.relpath(raw, path.parent) if os.path.isabs(raw) else raw
                entries.append((relative, "link", link))
            elif stat.S_ISDIR(mode):
                entries.append((relative, "directory", None))
            else:
                require(stat.S_ISREG(mode), "package cache contains a special file")
                entries.append((relative, "file", None))
    return entries


def _open_cache_file(root_fd, relative):
    # Anchor every component to an open allowed-root descriptor. A source
    # ancestor replaced by a symlink after preflight must not redirect reads.
    descriptor = os.dup(root_fd)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=descriptor)
    finally:
        os.close(descriptor)


def seed_package_cache(cache, home):
    """Copy only public caches into a new fixture, never an installed prefix.

    The caller supplies a private, quiescent cache snapshot. Package managers
    still own installation and their normal lock/integrity checks. Copies are
    independent: neither hard links nor source-pointing aliases are retained.
    """
    cache, home = Path(cache).absolute(), Path(home).absolute()
    require(cache == cache.resolve(strict=True) and cache.is_dir(),
            "package cache must be a canonical real directory")
    require(home == home.resolve() and not home.exists(),
            "package cache seeding requires a fresh real fixture path")
    require(cache != home and cache not in home.parents and home not in cache.parents,
            "package cache and fixture paths overlap")
    trees = []
    for relative in PUBLIC_CACHE_PATHS:
        root = cache / relative
        component = cache
        for part in Path(relative).parts:
            component /= part
            require(not component.is_symlink(), "allowed package cache subtree contains a symlink")
            if not component.exists():
                break
        if not root.exists() and not root.is_symlink():
            continue
        require(root.is_dir() and root == root.resolve(strict=True),
                "allowed package cache subtree contains a symlink")
        trees.append((relative, root, _cache_entries(root)))
    require(trees, "package cache contains no allowed public cache subtree")
    # Validate every input before creating any destination. An invalid cache
    # cannot leave a partially accepted seed or cause the install to start.
    home.mkdir(mode=0o700)
    summary = {"source": str(cache), "paths": [], "regular_files": 0,
               "symlinks": 0, "bytes": 0}
    for relative, root, entries in trees:
        destination = home / ".cache" / relative
        destination.mkdir(parents=True)
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for path, kind, link in entries:
                target = destination / path
                if kind == "directory":
                    target.mkdir(exist_ok=True)
                elif kind == "file":
                    with os.fdopen(_open_cache_file(root_fd, path), "rb") as reader:
                        info = os.fstat(reader.fileno())
                        require(stat.S_ISREG(info.st_mode), "package cache file changed type")
                        with target.open("xb") as writer:
                            shutil.copyfileobj(reader, writer)
                            os.fchmod(writer.fileno(), stat.S_IMODE(info.st_mode))
                            os.utime(writer.fileno(), ns=(info.st_atime_ns, info.st_mtime_ns))
                    summary["regular_files"] += 1
                    summary["bytes"] += info.st_size
            # Files/directories are complete before links become visible.
            for path, kind, link in entries:
                if kind == "link":
                    (destination / path).symlink_to(link)
                    summary["symlinks"] += 1
        finally:
            os.close(root_fd)
        summary["paths"].append(relative)
    return summary


def minimal_environment(home):
    return {"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "TERM": "xterm-256color", "LANG": "en_US.UTF-8"}


def pixi_concurrency_bound():
    """Positive Pixi concurrency bound derived from the host CPU count.

    Bound Pixi's downloads and solves for the synthetic gate. Leave one CPU
    for the bootstrap itself; an unknown or
    single-CPU count starts at one.
    """
    cpus = os.cpu_count()
    return max(1, cpus - 1) if cpus else 1


def managed_environment(home):
    environment = minimal_environment(home)
    environment.update(PATH=f"{home}/.bun/bin:{home}/.local/bin:{home}/.pixi/bin:{home}/.cargo/bin:{environment['PATH']}",
                       XDG_CONFIG_HOME=str(home / ".config"),
                       XDG_DATA_HOME=str(home / ".local/share"),
                       XDG_STATE_HOME=str(home / ".local/state"),
                       XDG_CACHE_HOME=str(home / ".cache"),
                       PIXI_HOME=str(home / ".pixi"),
                       DOTFILES_COMMON_BIN=str(home / ".local/bin"),
                       CARGO_HOME=str(home / ".cargo"), RUSTUP_HOME=str(home / ".rustup"),
                       ATUIN_CONFIG_DIR=str(home / ".config/atuin"),
                       ATUIN_DATA_DIR=str(home / ".local/share/atuin"),
                       CODEGRAPH_NO_DOWNLOAD="1", DO_NOT_TRACK="1",
                       CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
                       DISABLE_TELEMETRY="1", DISABLE_AUTOUPDATER="1")
    return environment


def managed_snapshot(home):
    snapshot = {}
    for relative in (".config/nushell", ".config/pip", ".config/uv", ".config/opencode",
                     "Library/Application Support/nushell", "Library/Application Support/pip",
                     ".agents/skills", ".claude/skills"):
        for path in (home / relative).rglob("*"):
            if path.is_file():
                snapshot[str(path.relative_to(home))] = hashlib.sha256(path.read_bytes()).hexdigest()
    # Compare owned configs/instructions and preservation sentinels, rather
    # than timestamps in unrelated runtime client logs or session caches.
    for relative in (".env_core", ".claude/settings.json", ".claude.json", ".bash_history",
                     ".codex/config.toml", ".codex/auth.json", ".codex/AGENTS.md",
                     ".kimi-code/config.toml", ".kimi-code/tui.toml", ".kimi-code/mcp.json",
                     ".pi/agent/settings.json", ".pi/agent/models-store.json", ".pi/agent/AGENTS.md",
                     ".agents/AGENTS.md", ".claude/CLAUDE.md",
                     ".bun/install/global/package.json", ".local/share/atuin/device-sentinel"):
        path = home / relative
        snapshot[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def check_native_discovery(home, role):
    """Ordinary startup has no XDG, Nu config flags, or Python mirror overrides."""
    env = minimal_environment(home)
    native = home / "Library/Application Support/nushell"
    nu = str(home / ".local/bin/nu")
    script = ('print ({config_dir: $nu.default-config-dir, editor: $env.EDITOR, '
              'polling: $env.CHOKIDAR_USEPOLLING, paths: $env.PATH, '
              'preference: $env.UV_PYTHON_PREFERENCE, index: $env.UV_DEFAULT_INDEX} | to json --raw)')
    # -e enters REPL startup and executes after user/vendor autoload. In the
    # pinned release -c takes the command path even when combined with -i.
    result = run([nu, "-e", script + "; exit"], env=env, cwd=home)
    values = json.loads(result.stdout)
    require(values["config_dir"] == str(native), "ordinary macOS Nu config discovery")
    require(values["editor"] == "hx", "standalone Nu editor")
    require(values["polling"] == ("1" if role == "remote-compute" else "0"), "standalone Nu role")
    require(values["preference"] == "managed" and values["index"] == MIRROR, "standalone Nu Python defaults")
    require(values["paths"][:4] == [str(home / path) for path in
            (".local/bin", ".bun/bin", ".pixi/bin", ".cargo/bin")], "standalone Nu managed path order")
    require(len(values["paths"]) == len(set(values["paths"])), "standalone Nu idempotent path")
    autoload = run([nu, "-e",
                    'print ({starship: $env.STARSHIP_SHELL?, pixi: (scope commands | where name == "pixi" | length), '
                    'history_hooks: ($env.config.hooks.pre_execution | length), device: $env.DOTFILES_DEVICE_STARTUP?} | to json --raw); exit'],
                   env=env, cwd=home)
    hooks = json.loads(autoload.stdout)
    require(hooks["starship"] == "nu" and hooks["pixi"] == 1, "native Nu prompt and completion discovery")
    require(hooks["history_hooks"] > 0, "native Nu Atuin hook discovery")
    require(hooks["device"] == "preserved", "unrelated native Nu startup preserved")
    require(any(str(native / "autoload") == path for path in json.loads(run(
        [nu, "-e", 'print ($nu.user-autoload-dirs | to json --raw); exit'], env=env, cwd=home).stdout)),
        "native Nu user autoload path")
    pip = str(home / ".local/bin/pip")
    mirror = run([pip, "config", "get", "global.index-url"], env=env, cwd=home)
    require(mirror.stdout.strip() == MIRROR, "ordinary native pip TUNA discovery")
    debug = run([pip, "config", "debug"], env=env, cwd=home)
    require(str(home / "Library/Application Support/pip/pip.conf") in debug.stdout,
            "native pip discovery path")
    uv_command = str(home / ".local/bin/uv")
    uv_arguments = ["pip", "install", "--dry-run", "--system", "--python",
                    str(home / ".local/bin/python"), "--offline", "dotfiles-unavailable==0.0.0"]
    uv_settings = run([uv_command, "--show-settings", *uv_arguments],
                      env=env, cwd=home, allow_failure=True)
    require(uv_settings.returncode == 0 and MIRROR in uv_settings.stdout + uv_settings.stderr,
            "ordinary uv settings discovery")
    offline = run([uv_command, *uv_arguments], env=env, cwd=home, allow_failure=True)
    require(offline.returncode != 0, "ordinary uv offline dry run")
    # Validate ordinary discovery plus relative imports; --config flags would
    # hide a broken native location and are deliberately absent above.
    for name in ("env.nu", "config.nu", "proxy.nu", "rclone.nu", "direnv.nu", "micromamba.nu", "zoxide.nu"):
        path = native / name
        require(path.is_file() and not path.is_symlink(), f"native Nu regular file: {name}")
        require(path.read_bytes() == (home / ".config/nushell" / name).read_bytes(), f"canonical Nu copy: {name}")
    for name in ("starship.nu", "pixi-completions.nu", "atuin.nu"):
        require((native / "autoload" / name).read_bytes() ==
                (home / ".local/share/nushell/vendor/autoload" / name).read_bytes(),
                f"canonical startup copy: {name}")
    remote = run(["/bin/sh", "-c", '. "$HOME/.env_core"; rclone listremotes'], env=env, cwd=home)
    require(remote.stdout.strip() == "pvc:", "managed rclone remote discovery")
    shortcut = run(["/bin/sh", "-c", '. "$HOME/.env_core"; pvc-ls --help'], env=env, cwd=home)
    require("rclone lsd remote:path [flags]" in shortcut.stdout + shortcut.stderr,
            "managed PVC shortcut reaches rclone without a network request")
    nu_remote = run([str(home / ".pixi/bin/nu"), "-e", "rclone listremotes; exit"], env=env, cwd=home)
    require(nu_remote.stdout.strip() == "pvc:", "native Nu loads the managed rclone remote")


def reported_version(output):
    """The first dotted version a diagnostic reports."""
    match = re.search(r"\d+(?:\.\d+)+", output)
    return match.group(0) if match else ""


def version_at_least(output, minimum):
    """Whether a diagnostic reports a version at or above the minimum."""
    actual = reported_version(output)
    if not actual:
        return False
    def parts(value):
        return [int(part) for part in value.split(".")]
    reported, floor = parts(actual), parts(minimum)
    width = max(len(reported), len(floor))
    reported += [0] * (width - len(reported))
    floor += [0] * (width - len(floor))
    return reported >= floor


def check_dsh_adapter(home, installed_version, env):
    """Report adapter validation separately from installation and routing."""
    try:
        result = run([str(home / ".local/bin/dst"), "cli", "capabilities", "--json"],
                     env=env, cwd=home, timeout=60, allow_failure=True)
        if result.returncode != 0:
            return {"status": "unknown"}
    except (OSError, subprocess.TimeoutExpired):
        return {"status": "unknown"}
    return capability_status(result.stdout, installed_version)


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


def check_pinned_tools(home, plan, report):
    env = managed_environment(home)
    versions = {}
    recorded = recorded_agent_versions(home)
    tools = {exposed for package in plan["packages"] for exposed in package["exposed"]}
    tools.update(("pixi", "rustup"))
    version_args = {
        "git-lfs": "version", "7z": "i", "ffmpeg": "-version", "ffprobe": "-version",
        "pdftoppm": "-v", "pdftotext": "-v",
    }
    for command in sorted(tools):
        directory = ".local/bin"
        if command == "rustup": directory = ".cargo/bin"
        if command == "pixi": directory = ".pixi/bin"
        location = home / directory / command
        require(location.is_file() and os.access(location, os.X_OK), f"managed exposure: {command}")
        arguments = [str(location), version_args.get(command, "--version")]
        diagnostic = run(arguments, env=env, cwd=home)
        versions[command] = (diagnostic.stdout + diagnostic.stderr).strip().splitlines()[0]
    for package in plan["agentPackages"]:
        if package["manager"] == "native":
            locations = [(home / ".local/bin" / command, command) for command in package["commands"]]
            for location, command in locations:
                require(location.is_file() and not location.is_symlink(),
                        f"owned native launcher: {command}")
                result = run([str(location), "--version"], env=env, cwd=home)
                require(package["version"] in result.stdout + result.stderr,
                        f"pinned native agent version: {command}")
                versions[command] = (result.stdout + result.stderr).strip().splitlines()[0]
            continue
        for command in package["commands"]:
            location = home / ".bun/bin" / command
            require(location.is_file() and not location.is_symlink(), f"owned agent launcher: {command}")
            require(location.read_bytes() == (home / ".local/bin" / command).read_bytes(), f"owned agent copy: {command}")
            result = run([str(location), "--version"], env=env, cwd=home)
            output = result.stdout + result.stderr
            if package["policy"] == "floor":
                # The device's installer owns the version; the plan names the
                # floor the deployment accepts.
                require(version_at_least(output, package["version"]),
                        f"installer-owned agent version: {command}")
            else:
                # A resolution row may install the newest published release.
                # The device record names what was installed and the floor it
                # was installed against, so the check does not re-resolve.
                installed = recorded.get(package["name"])
                require(installed is not None, f"recorded agent version: {command}")
                require(installed[1] == package["version"],
                        f"recorded agent floor: {command}")
                require(installed[0] in output, f"installed agent version: {command}")
            versions[command] = output.strip().splitlines()[0]
    report["versions"] = versions
    dsh = next((package for package in plan["agentPackages"] if package["name"] == "dsh"), None)
    # Profile startup loads native add-ons that --version never exercises.
    if dsh:
        run([str(home / ".local/bin/dsh"), "--profile", "headless", "--help"], env=env, cwd=home)
    if dsh and "dst" in versions:
        run([str(home / ".local/bin/dst"), "dsh", "--profile", "headless", "--help"], env=env, cwd=home)
        report["dsh_adapter"] = check_dsh_adapter(home, recorded["dsh"][0], env)
    else:
        report["dsh_adapter"] = {"status": "not-selected"}
    status = run([str(home / ".local/bin/dotfiles-history"), "status"], env=env, cwd=home)
    require("pending activation" in status.stdout, "history stays pending without account setup")
    require(not (home / ".codegraph").exists() and not (SOURCE / ".codegraph").exists(),
            "installation does not index a repository")
    require(not (home / ".github").exists(), "workflow bookkeeping excluded from target")


def bundle_diagnostic(home, command, env):
    """Run the first harmless diagnostic the exposed bundle command accepts.

    `--version` is the recorded evidence where it works. A GUI entry point can
    refuse it without a graphical session, and bundles.tsv declares that session
    a host prerequisite this deployment never provisions, so `--help` is the
    fallback. The repository already treats `--help` as the harmless diagnostic
    for helpers whose real transport is unavailable.
    """
    for arguments in (["--version"], ["--help"]):
        result = run([str(home / ".pixi/bin" / command), *arguments], env=env, cwd=home,
                     timeout=180, allow_failure=True)
        if result.returncode == 0:
            return arguments[0], (result.stdout + result.stderr).strip().splitlines()[0]
    return None, None


def check_bundle_tools(home, bundles, report):
    """Verify a selected bundle's tools are exposed and run harmlessly.

    Only the selected bundle's macOS-supported rows are checked. The Linux
    bundle evidence runs the same shape of diagnostic; this establishes it on a
    native macOS runtime rather than inferring it from package metadata.
    """
    require(bundles, "native bundle execution requires an explicit selection")
    selected = {name for name in bundles.split(",") if name}
    env = managed_environment(home)
    versions = {}
    for line in (SOURCE / "deployment/bundle-tools.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        bundle, _environment, _specifications, exposures, _channels, platforms = line.split("|")
        if bundle not in selected:
            continue
        if platforms != "all" and "macos" not in platforms.split(","):
            continue
        for exposure in exposures.split(","):
            command = exposure.split("=", 1)[0]
            location = home / ".pixi/bin" / command
            require(location.is_file() and not location.is_symlink(), f"bundle exposure: {command}")
            flag, output = bundle_diagnostic(home, command, env)
            require(flag is not None, f"bundle command is exposed but runs no harmless diagnostic: {command}")
            versions[command] = {"diagnostic": flag, "output": output}
    require(versions, "no macOS-supported tool matched the selected bundle")
    report["bundle_versions"] = versions


def seed_device(home):
    values = {
        ".claude/settings.json": '{"env":{"DEVICE_VALUE":"keep"}}\n',
        ".codex/auth.json": '{"synthetic-only":"untouched"}\n',
        ".bash_history": 'echo existing-device-history\n',
        ".bun/install/global/package.json": '{"dependencies":{"device-extra":"1.0.0"}}\n',
        ".local/share/atuin/device-sentinel": 'unrelated history state\n',
        "Library/Application Support/nushell/autoload/device.nu": '$env.DOTFILES_DEVICE_STARTUP = "preserved"\n',
        ".agents/skills/device-extra/SKILL.md": '---\nname: device-extra\ndescription: Unrelated device skill.\n---\nRetain this device skill.\n',
        ".pixi/manifests/pixi-global.toml": 'version = 1\n[envs.device-extra]\nchannels = ["conda-forge"]\ndependencies = { zoxide = "==0.10.0" }\nexposed = { device-zoxide = "zoxide" }\n',
    }
    for relative, content in values.items():
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return values


def check_preservation(home, originals):
    for relative in (".codex/auth.json", ".bash_history", ".bun/install/global/package.json",
                     ".local/share/atuin/device-sentinel", ".agents/skills/device-extra/SKILL.md",
                     "Library/Application Support/nushell/autoload/device.nu"):
        require((home / relative).read_text() == originals[relative], f"unrelated state preserved: {relative}")
    settings = json.loads((home / ".claude/settings.json").read_text())
    require(settings["env"]["DEVICE_VALUE"] == "keep", "unrelated client settings preserved")
    import tomllib
    registry = tomllib.loads((home / ".pixi/manifests/pixi-global.toml").read_text())
    require(registry["envs"]["device-extra"]["exposed"] == {"device-zoxide": "zoxide"},
            "unrelated Pixi exposure preserved")


def check_portable_suites(home, role, report):
    env = managed_environment(home)
    env.update(TMPDIR=str(home / ".cache/tmp"), DOTFILES_TEST_PLATFORM="macos", DOTFILES_TEST_ROLE=role,
               DOTFILES_TEST_CHEZMOI=str(home / ".local/bin/chezmoi"), DOTFILES_TEST_TOOL_HOME=str(home),
               DOTFILES_TEST_NODE=str(home / ".local/bin/node"),
               DOTFILES_TEST_PI_MODULE=str(home / ".bun/managed/pi/node_modules/@earendil-works/pi-coding-agent/dist/index.js"))
    for name in ("claude", "codex", "opencode", "codegraph"):
        env["DOTFILES_TEST_" + name.upper()] = str(home / ".local/bin" / name)
    kimi = home / ".local/bin/kimi"
    if kimi.is_file():
        env["DOTFILES_TEST_KIMI"] = str(kimi)
    summaries = []
    for pattern in ("test_shell_behavior.py", "test_agent_payload.py", "test_codegraph.py", "test_history_behavior.py"):
        result = run([str(home / ".local/bin/python"), "-m", "unittest", "discover", "-s", "tests",
                      "-p", pattern, "-v"], env=env, cwd=SOURCE, timeout=600, allow_failure=True)
        # Required native checks may not be converted to successful skips.
        if result.returncode != 0 or "skipped=" in result.stderr:
            print(result.stderr, file=sys.stderr)
            failed_tests = []
            for line in result.stderr.splitlines():
                fields = line.strip().split()
                if len(fields) >= 2 and fields[0] in ("FAIL:", "ERROR:"):
                    name = fields[1]
                    if name.startswith("test_") and name.replace("_", "").isalnum():
                        failed_tests.append(name)
            failed_tests = sorted(set(failed_tests))
            report["failed_suite"] = pattern
            report["failed_tests"] = failed_tests
            diagnostics = (["failed tests: " + ", ".join(failed_tests)] if failed_tests else [])
            if result.returncode != 0:
                diagnostics.append("unittest exited nonzero")
            if "skipped=" in result.stderr:
                diagnostics.append("unittest reported skipped tests")
            detail = f" ({'; '.join(diagnostics[:8])})" if diagnostics else ""
            require(False, f"native observable suite failed or skipped: {pattern}{detail}")
        summary = next((line for line in result.stderr.splitlines() if line.startswith("Ran ")), "")
        require(bool(summary), f"native suite did not run: {pattern}")
        summaries.append({"suite": pattern, "result": summary, "skips": 0})
    report["behavior_suites"] = summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=("x86_64", "aarch64"), required=True)
    parser.add_argument("--role", choices=("workstation", "remote-compute"), required=True)
    parser.add_argument("--bundles", default="",
                        help="comma-separated optional bundle names to install with the common defaults")
    parser.add_argument("--agents", default="",
                        help="comma-separated agent selection to verify instead of the defaults")
    parser.add_argument("--skip-pixi-codex", action="store_true",
                        help="exclude the parallel Pixi Codex package and keep the selected agent provider")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--package-cache", type=Path,
                        help="seed allowed public caches from a canonical private snapshot; reports cache-assisted installation")
    parser.add_argument("--install-timeout", type=int, default=2400,
                        help="positive per-installation timeout in seconds (default: 2400)")
    parser.add_argument("--keep-failed-home", action="store_true",
                        help="retain the private synthetic fixture after a failed gate for diagnosis")
    args = parser.parse_args()
    if args.install_timeout <= 0:
        parser.error('--install-timeout must be positive')
    machine = platform.machine()
    actual_arch = {"arm64": "aarch64", "aarch64": "aarch64", "x86_64": "x86_64"}.get(machine, machine)
    report = {"platform": "macos", "arch": args.arch, "actual_arch": actual_arch,
              "role": args.role, "native_execution": sys.platform == "darwin", "status": "unavailable",
              "runtime": platform.platform(), "image_version": os.environ.get("ImageVersion", "unknown"),
              "commit": os.environ.get("GITHUB_SHA", "local"), "scenarios": [],
              "installation_timeout_seconds": args.install_timeout,
              "installation_cache": "cache-assisted" if args.package_cache else "empty",
              "account_gateway": "excluded: synthetic homes have no operator accounts",
              "agents": [name for name in args.agents.split(",") if name] if args.agents else "default",
              "skip_pixi_codex": args.skip_pixi_codex,
              "bundles": [name for name in args.bundles.split(",") if name]}
    if os.environ.get("GITHUB_RUN_ID"):
        report["run_url"] = f"https://github.com/{os.environ.get('GITHUB_REPOSITORY')}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    phase = "runtime"
    temporary = None
    started = time.monotonic()
    log = native_report.ScenarioLog()

    def checkpoint(name):
        report['current_check'] = name
        report['scenarios'] = log.records
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n')
        print(f'native macOS: {name}', flush=True)

    try:
        require(sys.platform == "darwin", "native macOS execution requires Darwin; foreign rendering is separate")
        require(actual_arch == args.arch, "native macOS runner architecture does not match the requested target")
        # The checkout the run verifies is established before any check runs.
        identity = source_state(SOURCE)
        report.update(identity)
        report["checkout"] = identity
        version = subprocess.check_output(["/usr/bin/sw_vers", "-productVersion"], text=True).strip()
        report["os_version"] = version
        require(int(version.split(".")[0]) >= 13, "common defaults require macOS 13 or newer")
        log.passed("native runtime and architecture")
        report["status"] = "running"
        # Every install/cache/client fixture belongs to this temporary tree.
        # The temporary root is resolved because macOS puts it behind the
        # /var -> /private/var symlink and Nushell reports canonical paths.
        temporary = tempfile.mkdtemp(prefix="dotfiles-native-macos-", dir=os.environ.get("RUNNER_TEMP"))
        try:
            home = Path(temporary).resolve() / "device with spaces"
            if args.package_cache:
                phase = "public package cache seed"
                checkpoint(phase)
                report["package_cache_seed"] = seed_package_cache(args.package_cache, home)
                log.passed(phase)
            originals = seed_device(home)
            env = minimal_environment(home)
            # Bound Pixi's concurrent solves and downloads in the synthetic
            # bootstrap only; ordinary deployments leave the value unset. The
            # bound leaves one CPU for the bootstrap and starts at one when the
            # host CPU count is unavailable.
            env["DOTFILES_PIXI_CONCURRENCY"] = str(pixi_concurrency_bound())
            report["pixi_concurrency_bound"] = env["DOTFILES_PIXI_CONCURRENCY"]
            # Account gateway wiring belongs to the operator's device. Synthetic
            # installs must not borrow its gateway or need its provider accounts.
            command = ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(home),
                       "--role", args.role, "--no-magpie"]
            if args.bundles:
                command += ["--bundles", args.bundles]
            if args.agents:
                command += ["--agents", args.agents]
            if args.skip_pixi_codex:
                command.append("--skip-pixi-codex")
            phase = "profile detection"
            checkpoint(phase)
            plan = json.loads(run([*command, "--plan"], env=env, cwd=SOURCE).stdout)
            require(plan["platform"] == "macos" and plan["arch"] == args.arch and plan["role"] == args.role,
                    "detected macOS deployment profile")
            require(plan.get("magpie") is False, "synthetic installation excludes account gateway wiring")
            if args.skip_pixi_codex:
                require(plan.get("skipPixiCodex") is True and
                        all(p["environment"] != "codex" for p in plan["packages"]),
                        "the scoped plan must omit the parallel Pixi Codex package")
                if "codex" in plan["agents"]:
                    require(any(p["name"] == "codex" for p in plan["agentPackages"]),
                            "the scoped plan must keep the selected Codex agent")
            if args.agents:
                require(set(plan["agents"]) == set(args.agents.split(",")),
                        "requested agent selection reached the native plan")
            if args.bundles:
                require(plan.get("bundles") == sorted(name for name in args.bundles.split(",") if name),
                        "requested bundle selection reached the native plan")
            log.passed(phase)
            snapshot = None
            for attempt in (1, 2):
                phase = f"scoped installation {attempt}" if args.skip_pixi_codex else f"default installation {attempt}"
                checkpoint(phase)
                run(command, env=env, cwd=SOURCE, timeout=args.install_timeout)
                check_preservation(home, originals)
                current = managed_snapshot(home)
                if snapshot is not None:
                    changed = sorted(path for path in snapshot.keys() | current.keys()
                                     if snapshot.get(path) != current.get(path))
                    if changed:
                        report["changed_managed_files"] = changed
                    require(not changed, "managed files are idempotent after default reapplication")
                snapshot = current
                log.passed(phase)
            phase = "pinned commands and pending history"
            checkpoint(phase)
            check_pinned_tools(home, plan, report)
            log.passed(phase)
            phase = "ordinary native configuration discovery"
            checkpoint(phase)
            check_native_discovery(home, args.role)
            log.passed(phase)
            phase = "native shell, instruction, CodeGraph and encrypted-history behavior"
            checkpoint(phase)
            check_portable_suites(home, args.role, report)
            log.passed(phase)
            if args.bundles:
                phase = "selected bundle exposures"
                checkpoint(phase)
                check_bundle_tools(home, args.bundles, report)
                log.passed(phase)
            phase = "source remains unchanged"
            checkpoint(phase)
            require(source_state(SOURCE)['source_sha256'] == report['source_sha256'],
                    'working source changed during native verification')
            log.passed(phase)
        except BaseException:
            if args.keep_failed_home:
                report['retained_fixture'] = str(Path(temporary).resolve())
            raise
        finally:
            if 'retained_fixture' not in report:
                shutil.rmtree(temporary)
        report["status"] = "passed"
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        report["failed_check"] = phase
        # Errors contain test/check labels only, never config or account data.
        report["reason"] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        if report["native_execution"]:
            log.failed(phase, report["reason"])
            report["status"] = "failed"
        else:
            # A runner that cannot execute natively establishes nothing about
            # the target platform, so it reports unavailable rather than failed.
            log.unavailable(phase, report["reason"])
            report["status"] = "unavailable"
        suite = report.get("failed_suite", "")
        message = f"{phase}: {suite}" if suite else phase
        print(f"::error title=Native macOS acceptance failed::{message}", file=sys.stderr, flush=True)
    finally:
        if report['status'] == 'running':
            report['status'] = 'failed'
            report.setdefault('failed_check', phase)
            report.setdefault('reason', 'Interrupted')
        report["scenarios"] = log.records
        # Acceptance needs a passed run; an interrupted or unavailable runner
        # establishes nothing.
        report["acceptance"] = (report["status"] == "passed"
                                 and native_report.acceptance(
                                     log.records, native_execution=report["native_execution"],
                                     identity=report.get("checkout")))
        report.pop('current_check', None)
        report["elapsed_seconds"] = round(time.monotonic() - started, 3)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(f"native macOS {args.arch} {args.role}: {report['status']}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
