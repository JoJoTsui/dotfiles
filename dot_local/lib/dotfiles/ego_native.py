"""Find or install the native Ego Lite app without starting the browser."""

from __future__ import annotations

import os
import platform
import plistlib
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from xml.parsers.expat import ExpatError


@dataclass(frozen=True)
class App:
    gui: Path
    cli: Path
    version: str


def _target() -> str:
    machine = platform.machine().lower()
    if sys.platform == "win32" and machine in ("amd64", "x86_64"):
        return "windows/x64"
    if sys.platform == "darwin" and machine in ("arm64", "x86_64"):
        return "macos/arm64" if machine == "arm64" else "macos/x64"
    raise RuntimeError(
        "Ego Lite requires native Windows x64 or macOS Intel/Apple silicon"
    )


def _run(*args, env=None) -> str:
    result = subprocess.run(
        args, check=False, capture_output=True, text=True, errors="replace", env=env
    )
    if result.returncode:
        detail = result.stderr.strip()
        raise RuntimeError(
            f"{Path(args[0]).name} failed (exit {result.returncode}): {detail}"
        )
    return result.stdout.strip()


def _powershell(path: Path, script: str) -> str:
    system = Path(os.environ["SystemRoot"]) / "System32"
    return _run(
        system / "WindowsPowerShell/v1.0/powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "$ErrorActionPreference = 'Stop'\n" + script,
        env={**os.environ, "EGO_LITE_FILE": str(path)},
    )


def _windows_dirs():
    import winreg

    key = (
        r"SOFTWARE\Citro Labs\Update\ClientState\{712B23BF-E734-4038-BE42-D5736B6D9570}"
    )
    for hive, view, roots in (
        (
            winreg.HKEY_LOCAL_MACHINE,
            winreg.KEY_WOW64_32KEY,
            ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"),
        ),
        (winreg.HKEY_CURRENT_USER, 0, ("LOCALAPPDATA",)),
    ):
        for name in roots:
            if os.environ.get(name):
                yield Path(os.environ[name]) / "Citro Labs/ego lite/Application"
        try:
            with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as handle:
                value, kind = winreg.QueryValueEx(handle, "UninstallString")
        except OSError:
            continue
        if kind == winreg.REG_SZ:
            setup = Path(value.strip().strip('"'))
            if setup.is_absolute() and setup.match("*/Installer/setup.exe"):
                yield setup.parents[2]


def _mac_app(bundle: Path) -> App:
    contents = bundle / "Contents"
    gui = contents / "MacOS/ego lite"
    cli = (
        contents
        / "Frameworks/ego Framework.framework/Versions/Current/Helpers/ego-browser"
    )
    try:
        with (contents / "Info.plist").open("rb") as f:
            info = plistlib.load(f)
    except (ValueError, OSError, ExpatError) as error:
        raise RuntimeError(f"Cannot read Ego Lite metadata in {bundle}") from error
    if (
        not isinstance(info, dict)
        or info.get("CFBundleIdentifier") != "com.citrolabs.ego.lite"
        or info.get("CFBundleExecutable") != gui.name
        or not isinstance(info.get("CFBundleShortVersionString"), str)
        or not info["CFBundleShortVersionString"]
        or not gui.is_file()
        or not os.access(gui, os.X_OK)
    ):
        raise RuntimeError(f"Unrecognized or incomplete Ego Lite app in {bundle}")
    return App(gui, cli, info["CFBundleShortVersionString"])


def discover() -> App | None:
    if _target() == "windows/x64":
        for folder in _windows_dirs():
            gui = folder / "ego.exe"
            if not gui.is_file():
                continue
            version = _powershell(
                gui,
                """
                $v = [Diagnostics.FileVersionInfo]::GetVersionInfo($env:EGO_LITE_FILE)
                '{0}.{1}.{2}.{3}' -f $v.FileMajorPart,$v.FileMinorPart,$v.FileBuildPart,$v.FilePrivatePart
            """,
            )
            if not re.fullmatch(r"\d+(\.\d+){3}", version) or version == "0.0.0.0":
                raise RuntimeError(f"Unknown Ego Lite version in {gui}")
            return App(gui, folder / version / "ego-browser.exe", version)
    else:
        for folder in (Path.home() / "Applications", Path("/Applications")):
            bundle = folder / "ego lite.app"
            if os.path.lexists(bundle):
                return _mac_app(bundle)
    return None


def _download(url: str, output: Path) -> None:
    curl = (
        Path(os.environ["SystemRoot"]) / "System32/curl.exe"
        if sys.platform == "win32"
        else Path("/usr/bin/curl")
    )
    command = [curl, "--disable", "--fail", "--silent", "--show-error", "--location"]
    command.extend(["--proto", "=https", "--proto-redir", "=https"])
    command.extend(
        [
            "--max-time",
            "600",
            "--retry",
            "2",
            "--continue-at",
            "-",
            "--output",
            output,
            url,
        ]
    )
    size = 0
    while True:
        result = subprocess.run(command, check=False)
        if result.returncode == 0:
            return
        # curl 18 signals a partial response. Resume interrupted DMGs only while the file grows.
        if (
            result.returncode != 18
            or not output.is_file()
            or output.stat().st_size <= size
        ):
            raise RuntimeError(
                f"Ego Lite download failed (curl exit {result.returncode})"
            )
        size = output.stat().st_size


def _verify_windows(setup: Path) -> None:
    _powershell(
        setup,
        r"""
        Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1"
        $signature = Get-AuthenticodeSignature -LiteralPath $env:EGO_LITE_FILE
        $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($env:EGO_LITE_FILE)
        if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)O="?CITRO LABS PTE\. LIMITED"?(?:,|$)' -or
            $info.ProductName -ne 'ego Installer (x64)') {
            throw 'Unverified Ego Lite installer or wrong platform'
        }
    """,
    )


def _install_windows(setup: Path) -> None:
    _verify_windows(setup)
    _powershell(
        setup,
        """
        $process = Start-Process -FilePath $env:EGO_LITE_FILE -ArgumentList '--silent=allow-uac' -WindowStyle Hidden -PassThru
        $process.WaitForExit()
        exit $process.ExitCode
    """,
    )


def _install_mac(image: Path, arch: str) -> None:
    apps = Path.home() / "Applications"
    destination = apps / "ego lite.app"
    if apps.is_symlink():
        raise RuntimeError(f"Cannot install through a symlink at {apps}")
    apps.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=apps, prefix=".ego-") as stage:
        staged = Path(stage) / destination.name
        mount = Path(tempfile.mkdtemp(prefix="ego-mount-"))
        try:
            _run(
                "/usr/bin/hdiutil",
                "attach",
                "-readonly",
                "-nobrowse",
                "-mountpoint",
                mount,
                image,
            )
            try:
                source = mount / destination.name
                if source.is_symlink():
                    raise RuntimeError("The Ego Lite image contains a linked app")
                _run("/usr/bin/ditto", source, staged)
            finally:
                _run("/usr/bin/hdiutil", "detach", mount)
        finally:
            if mount.exists() and not mount.is_mount():
                mount.rmdir()
        _run("/usr/bin/codesign", "--verify", "--deep", "--strict", staged)
        _run(
            "/usr/bin/codesign",
            "--verify",
            '-R=anchor apple generic and identifier "com.citrolabs.ego.lite" '
            'and certificate leaf[subject.OU] = "JGQLC6YQYJ"',
            staged,
        )
        _run("/usr/sbin/spctl", "--assess", "--type", "execute", staged)
        app = _mac_app(staged)
        for binary in (app.gui, app.cli):
            if (
                not binary.is_file()
                or not os.access(binary, os.X_OK)
                or arch not in _run("/usr/bin/file", "-b", binary)
            ):
                raise RuntimeError(
                    f"Missing or incompatible Ego Lite executable: {binary}"
                )
        if os.path.lexists(destination):
            raise RuntimeError(f"Preserving existing {destination}")
        staged.rename(destination)


def install() -> App:
    existing = discover()
    if existing is not None:
        return existing
    target = _target()
    with tempfile.TemporaryDirectory(prefix="ego-lite-") as temp:
        windows = target == "windows/x64"
        asset = Path(temp) / ("egoliteSetup.exe" if windows else "egolite.dmg")
        print(f"Downloading Ego Lite for {target}...", file=sys.stderr)
        _download(f"https://cdn.ego.app/setup/{target}/{asset.name}", asset)
        if windows:
            print(
                "Windows may ask you to approve the Citro Labs installer.",
                file=sys.stderr,
            )
            _install_windows(asset)
        else:
            _install_mac(asset, "arm64" if target == "macos/arm64" else "x86_64")
    actual = discover()
    if actual is None or not actual.cli.is_file():
        raise RuntimeError(
            "Ego Lite installation did not provide both the GUI and ego-browser"
        )
    return actual
