"""Render desired Pixi environments for enabled agent-related common tools.

A targeted agent update merges only the enabled common tools marked
`agent-tool=yes` into the device registry. Disabled tools keep their rows and
never enter the desired manifest, so their CLIs stay untouched.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def quote(value: str) -> str:
    return json.dumps(value)


def rows(path: Path):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        fields = line.split("|")
        if len(fields) < 4:
            raise ValueError(f"{path.name}:{number}: expected at least 4 fields")
        fields += [""] * (8 - len(fields))
        environment, specs, mappings, targets, t9k, bundle, enabled, agent_tool = fields[:8]
        enabled = enabled or "yes"
        if enabled not in ("yes", "no"):
            raise ValueError(f"{path.name}:{number}: invalid enabled switch: {environment}")
        if agent_tool not in ("", "yes", "no"):
            raise ValueError(f"{path.name}:{number}: invalid agent-tool switch: {environment}")
        if t9k not in ("", "yes", "no"):
            raise ValueError(f"{path.name}:{number}: invalid t9kJobs value: {environment}")
        yield {
            "environment": environment, "specs": specs, "mappings": mappings,
            "targets": targets, "t9k": t9k or "yes", "bundle": bundle,
            "enabled": enabled, "agent_tool": agent_tool or "no",
        }


def matches(row, platform: str, t9k: bool, bundles: set[str]) -> bool:
    if row["enabled"] != "yes" or row["agent_tool"] != "yes":
        return False
    targets = row["targets"]
    if targets == "all":
        pass
    elif targets == "unix":
        if platform == "windows":
            return False
    elif platform not in targets.split(","):
        return False
    if t9k and row["t9k"] == "no":
        return False
    if row["bundle"] and row["bundle"] not in bundles:
        return False
    return True


def subdir(platform: str, arch: str) -> str:
    if platform in ("linux", "wsl"):
        return "linux-aarch64" if arch in ("aarch64", "arm64") else "linux-64"
    if platform == "macos":
        return "osx-arm64" if arch in ("aarch64", "arm64") else "osx-64"
    if platform == "windows":
        return "win-64"
    raise ValueError(f"unsupported platform: {platform}")


def render(catalog: Path, platform: str, arch: str, t9k: bool, bundles: set[str]) -> str:
    target = subdir(platform, arch)
    lines = ["# Desired enabled agent-related common tools.", "version = 1", "[envs]"]
    for row in rows(catalog):
        if not matches(row, platform, t9k, bundles):
            continue
        dependencies = ", ".join(
            f"{quote(package)} = {quote('==' + version)}"
            for package, version in (item.split("==", 1) for item in row["specs"].split(","))
        )
        exposed = ", ".join(
            f"{quote(name)} = {quote(executable)}"
            for name, executable in (item.split("=", 1) for item in row["mappings"].split(","))
        )
        lines += [
            "",
            f"[envs.{quote(row['environment'])}]",
            'channels = ["conda-forge"]',
            f"platform = {quote(target)}",
            f"dependencies = {{ {dependencies} }}",
            f"exposed = {{ {exposed} }}",
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--arch", required=True)
    parser.add_argument("--t9k", choices=("0", "1"), default="0")
    parser.add_argument("--bundles", default="none")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    bundles = {item for item in args.bundles.split(",") if item and item != "none"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(args.catalog, args.platform, args.arch, args.t9k == "1", bundles),
                           encoding="utf-8")


if __name__ == "__main__":
    main()
