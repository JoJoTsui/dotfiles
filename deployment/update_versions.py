"""Refresh the repo-owned version set through an explicit review proposal.

Normal deployment never calls this module. ``refresh`` edits a temporary copy,
regenerates changed Bun locks, and installs the candidate into the worktree only
after all source and runtime compatibility checks pass.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_~-]*$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")

# The per-agent provider catalog. One record per agent and provider; both
# bootstrap adapters read the same file.
AGENT_CATALOG_FIELDS = 16
AGENT_PROVIDERS = ("bun", "native", "homebrew")

# A bootstrap manager's version and its per-target release digests are one
# pin: the bytes differ per target and per rebuild, so a version without
# matching digests cannot be verified. Each entry names where upstream
# publishes the digest for one target of that manager.
MANAGER_DIGEST_SOURCES = {
    # Pixi is not here: its release is resolved and verified from the
    # publisher's metadata at install time, so there is no inline digest to
    # refresh. The remaining managers still carry one until they migrate.
    "chezmoi": {
        "targets": ("linux-musl_amd64", "linux_arm64", "darwin_amd64", "darwin_arm64"),
        "url": "https://github.com/twpayne/chezmoi/releases/download/v{version}/chezmoi_{version}_checksums.txt",
        "match": "chezmoi_{version}_{target}.tar.gz",
    },
    "rustup": {
        "targets": ("x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu",
                    "x86_64-apple-darwin", "aarch64-apple-darwin"),
        "url": "https://static.rust-lang.org/rustup/archive/{version}/{target}/rustup-init.sha256",
    },
}
MANAGER_ROW_RE = re.compile(
    r"^(?P<head>\s*[^)]*\)\s+target=(?P<target>[^\s;]+);\s+digest=)[0-9a-f]{64}(?P<tail>\s+;;\s*)$")
WINDOWS_ASSETS = {
    "pixi": "pixi", "chezmoi": "chezmoi", "rustup": "rustup",
    "bun": "bun", "atuin": "atuin", "git-bash": "git-bash",
    "helix": "helix", "jq": "jq", "clink": "clink",
}


class VersionError(ValueError):
    pass


class NativeBaselineUnavailable(VersionError):
    """The latest native release cannot serve Linux hosts without AVX/AVX2."""

    def __init__(self, version: str):
        self.version = version
        super().__init__(
            f"native release {version} dropped the linux amd64-baseline build"
        )


def rows(path: Path, minimum_fields: int) -> list[list[str]]:
    result = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        fields = line.split("|")
        if len(fields) < minimum_fields:
            raise VersionError(f"{path}:{line_number}: expected at least {minimum_fields} pipe-separated fields")
        result.append(fields)
    return result


def exact_specs(value: str, context: str) -> dict[str, str]:
    result = {}
    for item in value.split(","):
        if "==" not in item:
            raise VersionError(f"{context}: expected exact package pin, got {item!r}")
        package, version = item.rsplit("==", 1)
        if not package or not VERSION_RE.fullmatch(version):
            raise VersionError(f"{context}: invalid exact package pin {item!r}")
        if package in result:
            raise VersionError(f"{context}: duplicate package {package!r}")
        result[package] = version
    return result


def common_versions(root: Path) -> dict[str, str]:
    versions: dict[str, str] = {}
    for row in rows(root / "deployment/common-tools.tsv", 4):
        if len(row) > 6 and row[6] not in ("", "yes", "no"):
            raise VersionError(f"invalid common catalog enabled switch for {row[0]}")
        if len(row) > 7 and row[7] not in ("", "yes", "no"):
            raise VersionError(f"invalid common catalog agent-tool switch for {row[0]}")
        for package, version in exact_specs(row[1], f"common environment {row[0]}").items():
            if package in versions and versions[package] != version:
                raise VersionError(f"common package {package!r} has inconsistent pins")
            versions[package] = version
    return versions


def common_agent_homebrew_rows(root: Path) -> list[tuple[str, str, str]]:
    """Enabled common tools marked for agent updates that Homebrew manages."""
    common = {}
    for row in rows(root / "deployment/common-tools.tsv", 4):
        fields = row + [""] * (8 - len(row))
        environment, _specs, _mappings, _targets, _t9k, _bundle, enabled, agent_tool = fields[:8]
        enabled = enabled or "yes"
        agent_tool = agent_tool or "no"
        if enabled not in ("yes", "no"):
            raise VersionError(f"invalid common catalog enabled switch for {environment}")
        if agent_tool not in ("yes", "no"):
            raise VersionError(f"invalid common catalog agent-tool switch for {environment}")
        if enabled == "yes" and agent_tool == "yes":
            common[environment] = True
    result = []
    for row in rows(root / "deployment/installer-tools.tsv", 7):
        name, installer, kind, package, _minimum, bundle, platforms = row[:7]
        if name not in common or bundle != "common":
            continue
        if installer != "homebrew" or kind not in ("formula", "cask"):
            continue
        if "macos" not in platforms.split(",") and platforms != "all":
            continue
        result.append((f"{name} ({package})", package, kind))
    return result


def _read_constant(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(rf"^{re.escape(name)}=([^\r\n]+)$", text, re.MULTILINE)
    if not match:
        raise VersionError(f"cannot read {name} from {path}")
    return match.group(1)


def manager_digest_rows(text: str) -> dict[str, dict[str, tuple[int, str]]]:
    """Read the pinned target digests of every bootstrap manager."""
    found: dict[str, dict[str, tuple[int, str]]] = {}
    current = None
    for number, line in enumerate(text.splitlines()):
        function = re.match(r"^install_(pixi|chezmoi|rustup)\(\)", line)
        if function:
            current = function.group(1)
            continue
        if current is None:
            continue
        row = MANAGER_ROW_RE.match(line)
        if row:
            found.setdefault(current, {})[row.group("target")] = (number, line)
    return found


def _fetch_text(url: str, context: str) -> str:
    try:
        with urlopen(url, timeout=30) as response:
            return response.read().decode("utf-8", errors="replace")
    except HTTPError as error:
        raise VersionError(f"upstream returned HTTP {error.code} for {context}") from error
    except URLError as error:
        raise VersionError(f"upstream unavailable for {context} ({type(error.reason).__name__})") from error
    except TimeoutError as error:
        raise VersionError(f"upstream timed out for {context}") from error


def manager_digests(manager: str, version: str) -> dict[str, str]:
    """Read the digests upstream publishes for one manager release."""
    source = MANAGER_DIGEST_SOURCES[manager]
    digests: dict[str, str] = {}
    for target in source["targets"]:
        url = source["url"].format(version=version, target=target)
        text = _fetch_text(url, f"{manager} {version} {target}")
        wanted = source.get("match")
        digest = None
        for line in text.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            if wanted and parts[1].lstrip("*") != wanted.format(version=version, target=target):
                continue
            digest = parts[0]
            break
        if digest is None or not SHA256_RE.fullmatch(digest):
            raise VersionError(f"upstream published no SHA-256 digest for {manager} {version} {target}")
        digests[target] = digest
    return digests


def rewrite_manager_digests(path: Path, versions: dict[str, str]) -> list[str]:
    """Move the pinned digests with the manager versions they verify."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    changed: list[str] = []
    pinned = manager_digest_rows("".join(lines))
    for manager, version in versions.items():
        if manager not in MANAGER_DIGEST_SOURCES:
            continue
        digests = manager_digests(manager, version)
        for target, (number, line) in pinned.get(manager, {}).items():
            if target not in digests:
                raise VersionError(f"{manager} {version} publishes no digest for {target}")
            pattern = re.compile(
                rf"^(?P<head>\s*[^)]*\)\s+target={re.escape(target)};\s+digest=)[0-9a-f]{{64}}"
                rf"(?P<tail>\s+;;\s*)$")
            updated, count = pattern.subn(
                lambda match: f"{match.group('head')}{digests[target]}{match.group('tail')}", line)
            if count != 1:
                raise VersionError(f"cannot rewrite the {manager} digest for {target}")
            if updated != line:
                changed.append(f"{manager} {target}")
            lines[number] = updated + "\n"
    path.write_text("".join(lines), encoding="utf-8", newline="\n")
    return changed


def verify_manager_digests(root: Path) -> None:
    """Check that every pinned manager digest matches its pinned version."""
    managers = root / "deployment/managers.sh"
    pinned = manager_digest_rows(managers.read_text(encoding="utf-8"))
    versions = {
        "pixi": _read_constant(root / "deployment/common.sh", "PIXI_VERSION"),
        "chezmoi": _read_constant(root / "deployment/managers.sh", "CHEZMOI_VERSION"),
        "rustup": _read_constant(root / "deployment/common.sh", "RUSTUP_VERSION"),
    }
    for manager, version in versions.items():
        # Pixi carries no inline digest to verify (see the source table
        # comment): it is resolved and verified at install time instead.
        if manager not in MANAGER_DIGEST_SOURCES:
            continue
        rows = pinned.get(manager, {})
        if set(rows) != set(MANAGER_DIGEST_SOURCES[manager]["targets"]):
            raise VersionError(f"{manager} digest rows do not cover every supported target")
        published = manager_digests(manager, version)
        for target, (_, line) in rows.items():
            digest = re.search(r"digest=([0-9a-f]{64})", line).group(1)
            if digest != published[target]:
                raise VersionError(
                    f"{manager} {version} digest for {target} does not match the published release")


def bundle_versions(root: Path) -> dict[tuple[str, str], str]:
    versions: dict[tuple[str, str], str] = {}
    for row in rows(root / "deployment/bundle-tools.tsv", 6):
        bundle = row[0]
        for package, version in exact_specs(row[2], f"bundle {bundle}/{row[1]}").items():
            key = (bundle, package)
            if key in versions and versions[key] != version:
                raise VersionError(f"bundle package {bundle}/{package} has inconsistent target pins")
            versions[key] = version
    return versions


def provider_rows(root: Path) -> list[dict[str, str]]:
    """Every record of the per-agent provider catalog.

    The catalog is the only source of agent installation data: the POSIX and
    the native Windows adapter read the same records.
    """
    result = []
    for row in rows(root / "deployment/agents/providers.tsv", AGENT_CATALOG_FIELDS):
        if len(row) != AGENT_CATALOG_FIELDS:
            raise VersionError(
                f"agent provider catalog record must have {AGENT_CATALOG_FIELDS} fields: {'|'.join(row)}")
        (agent, provider, package, package_kind, version, policy, commands, platforms, order,
         selection, herdr, minimum_node, trusted, lock, diagnostic, enabled) = row
        result.append({"agent": agent, "provider": provider, "package": package,
                       "packageKind": package_kind,
                       "version": version, "policy": policy, "commands": commands,
                       "platforms": platforms, "order": order, "selection": selection,
                       "herdr": herdr, "minimumNode": minimum_node, "trusted": trusted,
                       "lock": lock, "diagnostic": diagnostic, "enabled": enabled})
    return result


def herdr_kinds(root: Path) -> list[str]:
    """The Herdr integration kinds the deployment recognizes."""
    return [line for line in
            (root / "deployment/agents/herdr-kinds.tsv").read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")]


def check_agent_catalog(root: Path) -> dict[str, int]:
    """Reject a provider catalog the deployment cannot install from."""
    catalog = provider_rows(root)
    if not catalog:
        raise VersionError("agent provider catalog is empty")
    kinds = herdr_kinds(root)
    seen: set[str] = set()
    agents: dict[str, list[dict[str, str]]] = {}
    for row in catalog:
        label = f"{row['agent']}/{row['provider']}"
        if row["provider"] not in AGENT_PROVIDERS:
            raise VersionError(f"unknown agent provider '{row['provider']}' in {label}")
        if label in seen:
            raise VersionError(f"duplicate agent provider catalog record: {label}")
        seen.add(label)
        if row["policy"] not in ("exact", "floor"):
            raise VersionError(f"unknown agent version policy '{row['policy']}' in {label}")
        if row["selection"] not in ("selectable", "always"):
            raise VersionError(f"unknown agent selection '{row['selection']}' in {label}")
        if row["enabled"] not in ("yes", "no"):
            raise VersionError(f"unknown agent enabled switch '{row['enabled']}' in {label}")
        if not row["commands"] or any(
                not re.fullmatch(r"[A-Za-z0-9._-]+", item) for item in row["commands"].split(",")):
            raise VersionError(f"invalid agent commands in {label}")
        allowed = {"all", "unix", "windows", "linux", "macos", "wsl"}
        if not row["platforms"] or set(row["platforms"].split(",")) - allowed:
            raise VersionError(f"invalid agent platforms in {label}")
        if not row["order"].isdigit() or int(row["order"]) < 1:
            raise VersionError(f"invalid agent provider order in {label}")
        if row["herdr"] != "-" and row["herdr"] not in kinds:
            raise VersionError(f"unknown Herdr kind '{row['herdr']}' in {label}")
        if row["provider"] == "homebrew":
            if not row["package"]:
                raise VersionError(f"missing Homebrew package in {label}")
            if row["packageKind"] not in ("formula", "cask"):
                raise VersionError(f"unknown Homebrew package kind '{row['packageKind']}' in {label}")
            if row["policy"] != "floor":
                raise VersionError(f"an installer-owned provider carries a floor in {label}")
        elif row["packageKind"] != "-":
            raise VersionError(f"a deployment-owned provider has no package kind in {label}")
        agents.setdefault(row["agent"], []).append(row)
    for name, records in agents.items():
        owned = [item for item in records if item["provider"] in ("bun", "native")]
        if len(owned) != 1:
            raise VersionError(f"agent {name} must declare exactly one deployment-owned provider")
        if len({item["herdr"] for item in records}) != 1:
            raise VersionError(f"agent provider catalog records disagree on the Herdr kind of {name}")
        if len({item["selection"] for item in records}) != 1:
            raise VersionError(f"agent provider catalog records disagree on the selection of {name}")
        if len({item["enabled"] for item in records}) != 1:
            raise VersionError(f"agent provider catalog records disagree on the enabled switch of {name}")
        for item in records:
            if item["policy"] == "exact" and item["version"] != owned[0]["version"]:
                raise VersionError(f"agent provider catalog records disagree on the version of {name}")
    return {"records": len(catalog), "agents": len(agents)}


def agent_rows(root: Path) -> dict[str, dict[str, str]]:
    """The Bun-owned records of the provider catalog."""
    result = {}
    for row in provider_rows(root):
        if row["provider"] != "bun":
            continue
        name = row["agent"]
        if name in result:
            raise VersionError(f"duplicate agent catalog entry: {name}")
        if not VERSION_RE.fullmatch(row["version"]) or not re.fullmatch(r"\d+(?:\.\d+){1,2}", row["minimumNode"]):
            raise VersionError(f"invalid agent version or minimum Node pin for {name}")
        result[name] = {"package": row["package"], "version": row["version"],
                        "commands": row["commands"], "minimumNode": row["minimumNode"],
                        "trusted": row["trusted"]}
    return result


def native_agent_rows(root: Path) -> dict[str, dict[str, str]]:
    """The native-release records of the provider catalog."""
    result = {}
    for row in provider_rows(root):
        if row["provider"] != "native":
            continue
        name = row["agent"]
        if name in result:
            raise VersionError(f"duplicate native agent catalog entry: {name}")
        if not VERSION_RE.fullmatch(row["version"]):
            raise VersionError(f"invalid native agent version for {name}")
        commands = row["commands"]
        if not commands or any(not re.fullmatch(r"[A-Za-z0-9._-]+", item) for item in commands.split(",")):
            raise VersionError(f"invalid native agent commands for {name}")
        allowed_platforms = {"all", "unix", "windows", "linux", "macos", "wsl"}
        if not row["platforms"] or set(row["platforms"].split(",")) - allowed_platforms:
            raise VersionError(f"invalid native agent platforms for {name}")
        if not row["lock"].startswith("https://"):
            raise VersionError(f"native agent {name} manifest must use HTTPS")
        result[name] = {"version": row["version"], "commands": commands,
                        "platforms": row["platforms"], "manifest": row["lock"]}
    return result


def parse_bun_lock(path: Path) -> dict[str, Any]:
    # Bun's text lock is JSON with trailing commas.
    source = re.sub(r",(?=\s*[}\]])", "", path.read_text(encoding="utf-8"))
    try:
        parsed = json.loads(source)
    except json.JSONDecodeError as error:
        raise VersionError(f"invalid Bun lockfile {path}: {error}") from error
    if not isinstance(parsed, dict) or not isinstance(parsed.get("packages"), dict):
        raise VersionError(f"unsupported Bun lockfile structure: {path}")
    return parsed


def version_tuple(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-+].*)?", value)
    if not match:
        raise VersionError(f"unsupported Node version: {value!r}")
    return tuple(int(part or 0) for part in match.groups())  # type: ignore[return-value]


def compare(left: tuple[int, int, int], right: tuple[int, int, int]) -> int:
    return (left > right) - (left < right)


def _range_token_matches(version: tuple[int, int, int], token: str) -> bool:
    token = token.strip().lstrip("v")
    if token in ("", "*", "x", "X"):
        return True
    wildcard = re.fullmatch(r"(\d+)(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?", token)
    if wildcard and any(part and part.lower() == "x" or part == "*" for part in wildcard.groups()[1:]):
        major, minor, patch = wildcard.groups()
        if version[0] != int(major):
            return False
        if minor and minor.lower() not in ("x", "*") and version[1] != int(minor):
            return False
        return not (patch and patch.lower() not in ("x", "*") and version[2] != int(patch))
    operator_match = re.match(r"^(>=|<=|>|<|=|\^|~)?(.+)$", token)
    if not operator_match:
        raise VersionError(f"unsupported Node engine range token: {token!r}")
    operator, raw = operator_match.groups()
    target = version_tuple(raw)
    if operator == "^":
        if compare(version, target) < 0:
            return False
        if target[0]:
            upper = (target[0] + 1, 0, 0)
        elif target[1]:
            upper = (0, target[1] + 1, 0)
        else:
            upper = (0, 0, target[2] + 1)
        return compare(version, upper) < 0
    if operator == "~":
        upper = (target[0], target[1] + 1, 0)
        return compare(version, target) >= 0 and compare(version, upper) < 0
    relation = compare(version, target)
    return {None: relation == 0, "=": relation == 0, ">=": relation >= 0,
            ">": relation > 0, "<=": relation <= 0, "<": relation < 0}[operator]


def node_satisfies(version: str, expression: str) -> bool:
    """Handle npm's common comparator, wildcard, caret, tilde and OR ranges."""
    satisfied = False
    for alternative in expression.split("||"):
        tokens = alternative.replace(",", " ").split()
        if tokens:
            matches = [_range_token_matches(version_tuple(version), token) for token in tokens]
            satisfied = satisfied or all(matches)
    return satisfied


def check(root: Path) -> dict[str, int]:
    common = common_versions(root)
    bundles = bundle_versions(root)
    catalog = check_agent_catalog(root)
    agents = agent_rows(root)
    native_agents = native_agent_rows(root)
    if not agents:
        raise VersionError("agent catalog is empty")
    overlap = set(agents) & set(native_agents)
    if overlap:
        raise VersionError(f"agent names appear in both catalogs: {', '.join(sorted(overlap))}")
    node_pin = common.get("nodejs")
    if node_pin is None:
        raise VersionError("common catalog is missing the Node runtime pin")
    codex = agents.get("codex")
    if codex is None or common.get("codex") != codex["version"]:
        raise VersionError("Codex provider and parallel Pixi pins disagree")
    for name, agent in agents.items():
        if version_tuple(node_pin) < version_tuple(agent["minimumNode"]):
            raise VersionError(f"Node {node_pin} is below {name}'s declared minimum {agent['minimumNode']}")
        directory = root / "deployment/agents" / name
        try:
            package_json = json.loads((directory / "package.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise VersionError(f"cannot read {name} package.json: {error}") from error
        dependencies = package_json.get("dependencies")
        if not isinstance(dependencies, dict) or dependencies.get(agent["package"]) != agent["version"]:
            raise VersionError(f"{name} catalog and package.json pins disagree")
        for dependency, version in dependencies.items():
            if dependency == agent["package"]:
                continue
            if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
                raise VersionError(f"{name} has an unpinned direct dependency: {dependency}")
        lock = parse_bun_lock(directory / "bun.lock")
        workspace = lock.get("workspaces", {}).get("")
        if not isinstance(workspace, dict) or workspace.get("dependencies") != package_json["dependencies"]:
            raise VersionError(f"{name} package.json and bun.lock workspace pins disagree")
        locked_package = lock["packages"].get(agent["package"])
        expected = f"{agent['package']}@{agent['version']}"
        if not isinstance(locked_package, list) or not locked_package or locked_package[0] != expected:
            raise VersionError(f"{name} bun.lock package entry does not resolve to {expected}")
        for dependency, version in dependencies.items():
            if dependency == agent["package"]:
                continue
            locked_dependency = lock["packages"].get(dependency)
            expected_dependency = f"{dependency}@{version}"
            if (not isinstance(locked_dependency, list) or not locked_dependency
                    or locked_dependency[0] != expected_dependency):
                raise VersionError(f"{name} bun.lock {dependency} does not resolve to {expected_dependency}")
        if package_json.get("trustedDependencies", []) != lock.get("trustedDependencies", []):
            raise VersionError(f"{name} trusted lifecycle dependencies differ from bun.lock")

    assets_path = root / "deployment/windows-assets.json"
    try:
        assets_list = json.loads(assets_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise VersionError(f"cannot read Windows asset catalog: {error}") from error
    assets = {item.get("name"): item for item in assets_list if isinstance(item, dict)}
    if set(assets) != set(WINDOWS_ASSETS):
        raise VersionError("Windows asset catalog must contain exactly the declared managed exceptions")
    for name, asset in assets.items():
        if not isinstance(asset.get("url"), str) or not asset["url"].startswith("https://"):
            raise VersionError(f"Windows asset {name} must use HTTPS")
        if not SHA256_RE.fullmatch(str(asset.get("sha256", ""))):
            raise VersionError(f"Windows asset {name} must have a lowercase SHA-256 digest")
        if not VERSION_RE.fullmatch(str(asset.get("version", ""))):
            raise VersionError(f"Windows asset {name} has an invalid version")

    common_asset_pairs = {"bun": "bun", "atuin": "atuin", "helix": "helix", "jq": "jq"}
    for asset_name, package in common_asset_pairs.items():
        if assets[asset_name]["version"] != common.get(package):
            raise VersionError(f"Windows {asset_name} exception and common {package} pins disagree")
    pinned_digests = manager_digest_rows((root / "deployment/managers.sh").read_text(encoding="utf-8"))
    for manager, source in MANAGER_DIGEST_SOURCES.items():
        manager_rows = pinned_digests.get(manager, {})
        if set(manager_rows) != set(source["targets"]):
            raise VersionError(f"{manager} digest rows do not cover every supported target")
    for asset_name, constant, file_name in (
        ("pixi", "PIXI_VERSION", "common.sh"),
        ("rustup", "RUSTUP_VERSION", "common.sh"),
        ("chezmoi", "CHEZMOI_VERSION", "managers.sh"),
    ):
        text = (root / "deployment" / file_name).read_text(encoding="utf-8")
        match = re.search(rf"^{constant}=([^\r\n]+)$", text, re.MULTILINE)
        if not match or match.group(1) != assets[asset_name]["version"]:
            raise VersionError(f"Windows {asset_name} exception and {constant} pin disagree")

    return {
        "commonEnvironments": len(rows(root / "deployment/common-tools.tsv", 4)),
        "commonPins": len(common),
        "bundleToolRows": len(rows(root / "deployment/bundle-tools.tsv", 6)),
        "bundlePins": len(bundles),
        "agentProviderRecords": catalog["records"],
        "agents": len(agents),
        "nativeAgents": len(native_agents),
        "windowsAssets": len(assets),
    }


def _rewrite_tsv_pins(path: Path, updates: dict[str, str], field_index: int,
                      name_for_error: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    found: set[str] = set()
    output = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            output.append(line)
            continue
        fields = line.rstrip("\r\n").split("|")
        specs = exact_specs(fields[field_index], f"{path}:{fields[0]}")
        for package, version in updates.items():
            if package in specs:
                specs[package] = version
                found.add(package)
        fields[field_index] = ",".join(f"{package}=={version}" for package, version in specs.items())
        ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        output.append("|".join(fields) + ending)
    missing = set(updates) - found
    if missing:
        raise VersionError(f"unknown {name_for_error} package(s): {', '.join(sorted(missing))}")
    path.write_text("".join(output), encoding="utf-8", newline="\n")


def _rewrite_bundle_pins(path: Path, updates: dict[str, dict[str, str]]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    found: set[tuple[str, str]] = set()
    output = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            output.append(line)
            continue
        fields = line.rstrip("\r\n").split("|")
        bundle = fields[0]
        specs = exact_specs(fields[2], f"{path}:{bundle}/{fields[1]}")
        for package, version in updates.get(bundle, {}).items():
            if package in specs:
                specs[package] = version
                found.add((bundle, package))
        fields[2] = ",".join(f"{package}=={version}" for package, version in specs.items())
        ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        output.append("|".join(fields) + ending)
    missing = {(bundle, package) for bundle, packages in updates.items() for package in packages} - found
    if missing:
        names = ", ".join(f"{bundle}/{package}" for bundle, package in sorted(missing))
        raise VersionError(f"unknown bundle package(s): {names}")
    path.write_text("".join(output), encoding="utf-8", newline="\n")


def _rewrite_agent_versions(path: Path, agent: str, version: str, previous: str) -> None:
    """Move one agent's pin to every record that carries it.

    A record with an exact version policy states the agent's pin, so it moves
    with it. A record with a floor policy states an installer-owned minimum
    and keeps its own value.
    """
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    output = []
    updated = False
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            output.append(line)
            continue
        fields = line.rstrip("\r\n").split("|")
        if fields[0] == agent and fields[5] == "exact" and fields[4] == previous:
            fields[4] = version
            ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
            line = "|".join(fields) + ending
            updated = True
        output.append(line)
    if not updated:
        raise VersionError(f"missing agent provider catalog record: {agent}")
    path.write_text("".join(output), encoding="utf-8", newline="\n")


def _proposal(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise VersionError("proposal root must be a JSON object")
    allowed = {"common", "bundles", "agents", "managers", "windowsAssets"}
    if set(value) - allowed:
        raise VersionError(f"unknown proposal section(s): {', '.join(sorted(set(value) - allowed))}")
    if not value:
        raise VersionError("proposal must change at least one pin")
    for section in ("common", "agents", "managers"):
        entries = value.get(section, {})
        if not isinstance(entries, dict):
            raise VersionError(f"proposal {section} must be an object")
        for name, version in entries.items():
            if not isinstance(name, str) or not isinstance(version, str) or not VERSION_RE.fullmatch(version):
                raise VersionError(f"invalid version entry in proposal {section}: {name!r}")
    bundle_entries = value.get("bundles", {})
    if not isinstance(bundle_entries, dict):
        raise VersionError("proposal bundles must be an object")
    normalized_bundles: dict[str, dict[str, str]] = {}
    for key, version in bundle_entries.items():
        parts = key.split("/", 1) if isinstance(key, str) else []
        if len(parts) != 2 or not all(parts) or not isinstance(version, str) or not VERSION_RE.fullmatch(version):
            raise VersionError(f"bundle proposal keys must be bundle/package with an exact version: {key!r}")
        normalized_bundles.setdefault(parts[0], {})[parts[1]] = version
    value["bundles"] = normalized_bundles
    managers = value.get("managers", {})
    if set(managers) - {"pixi", "rustup", "chezmoi"}:
        raise VersionError("manager proposal keys are limited to pixi, rustup, and chezmoi")
    windows_assets = value.get("windowsAssets", {})
    if not isinstance(windows_assets, dict):
        raise VersionError("proposal windowsAssets must be an object")
    if set(windows_assets) - set(WINDOWS_ASSETS):
        raise VersionError("proposal contains an unknown Windows exception asset")
    for name, asset in windows_assets.items():
        if not isinstance(asset, dict) or set(asset) != {"version", "url", "sha256"}:
            raise VersionError(f"Windows asset proposal for {name} must contain version, url, and sha256")
        if not isinstance(asset["version"], str) or not VERSION_RE.fullmatch(asset["version"]):
            raise VersionError(f"invalid Windows asset version for {name}")
        if not isinstance(asset["url"], str) or not asset["url"].startswith("https://"):
            raise VersionError(f"Windows asset proposal for {name} must use HTTPS")
        if not isinstance(asset["sha256"], str) or not SHA256_RE.fullmatch(asset["sha256"]):
            raise VersionError(f"Windows asset proposal for {name} requires a lowercase SHA-256")
    value["windowsAssets"] = windows_assets
    return value


def _set_constant(path: Path, name: str, version: str) -> None:
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(rf"^{re.escape(name)}=[^\r\n]+$", re.MULTILINE)
    updated, count = pattern.subn(f"{name}={version}", text)
    if count != 1:
        raise VersionError(f"expected one {name} pin in {path}")
    path.write_text(updated, encoding="utf-8", newline="\n")


def npm_metadata(package: str, version: str) -> dict[str, Any]:
    url = f"https://registry.npmjs.org/{quote(package, safe='@')}/{quote(version, safe='')}"
    try:
        with urlopen(url, timeout=30) as response:
            payload = response.read()
    except HTTPError as error:
        if error.code == 429 or error.code >= 500:
            raise VersionError(f"npm registry unavailable (HTTP {error.code}) for {package}@{version}; engine verification is pending") from error
        raise VersionError(f"npm registry returned HTTP {error.code} for {package}@{version}") from error
    except URLError as error:
        raise VersionError(f"npm registry unavailable for {package}@{version}; engine verification is pending ({type(error.reason).__name__})") from error
    except TimeoutError as error:
        raise VersionError(f"npm registry timed out for {package}@{version}; engine verification is pending") from error
    try:
        metadata = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise VersionError(f"npm registry returned invalid metadata for {package}@{version}") from error
    if not isinstance(metadata, dict) or metadata.get("version") != version:
        raise VersionError(f"npm registry did not return the requested package {package}@{version}")
    return metadata


def _fetch_json(url: str, context: str) -> dict[str, Any]:
    try:
        with urlopen(url, timeout=30) as response:
            payload = response.read()
    except HTTPError as error:
        if error.code == 429 or error.code >= 500:
            raise VersionError(f"registry unavailable (HTTP {error.code}) for {context}") from error
        raise VersionError(f"registry returned HTTP {error.code} for {context}") from error
    except URLError as error:
        raise VersionError(f"registry unavailable for {context} ({type(error.reason).__name__})") from error
    except TimeoutError as error:
        raise VersionError(f"registry timed out for {context}") from error
    try:
        parsed = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise VersionError(f"registry returned invalid metadata for {context}") from error
    if not isinstance(parsed, dict):
        raise VersionError(f"registry returned a non-object for {context}")
    return parsed


def npm_latest(package: str) -> str:
    metadata = _fetch_json(f"https://registry.npmjs.org/{quote(package, safe='@')}/latest",
                           f"{package}@latest")
    version = metadata.get("version")
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise VersionError(f"npm registry returned an invalid latest version for {package}")
    return version


def native_metadata(manifest_base: str, version: str) -> dict[str, Any]:
    manifest = _fetch_json(f"{manifest_base}/{quote(version, safe='')}/manifest.json",
                           f"native agent {version}")
    if manifest.get("latest") != version:
        raise VersionError(f"native manifest did not advertise the requested version {version}")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise VersionError(f"native manifest for {version} has no release files")
    for item in files:
        if not isinstance(item, dict):
            raise VersionError(f"native manifest for {version} has an invalid release entry")
        if not isinstance(item.get("url"), str) or not item["url"].startswith("https://"):
            raise VersionError(f"native manifest for {version} requires HTTPS release URLs")
        if not isinstance(item.get("sha256"), str) or not SHA256_RE.fullmatch(item["sha256"]):
            raise VersionError(f"native manifest for {version} requires SHA-256 digests")
    return manifest


def native_has_baseline(manifest: dict[str, Any]) -> bool:
    """Whether a native manifest still ships the baseline Linux build.

    The installer falls back to that build on a host without AVX and AVX2,
    so a release that drops it cannot be installed on such a host.
    """
    for item in manifest.get("files", []):
        if isinstance(item, dict) and item.get("os") == "linux" and item.get("arch") == "amd64-baseline":
            return True
    return False


def native_latest(manifest_base: str) -> str:
    manifest = _fetch_json(f"{manifest_base}/manifest.json", "native agent latest")
    version = manifest.get("latest")
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise VersionError("native manifest returned an invalid latest version")
    if not native_has_baseline(manifest):
        raise NativeBaselineUnavailable(version)
    return version


def validate_node_engine(metadata: dict[str, Any], node_pin: str, name: str, version: str) -> None:
    engines = metadata.get("engines", {})
    if not isinstance(engines, dict):
        raise VersionError(f"npm metadata for {name}@{version} has an invalid engines object")
    node_range = engines.get("node")
    if node_range is None:
        return
    if not isinstance(node_range, str):
        raise VersionError(f"npm metadata for {name}@{version} has an invalid Node engine")
    if not node_satisfies(node_pin, node_range):
        raise VersionError(f"Node {node_pin} does not satisfy {name}@{version} engine {node_range!r}")


def tool_diagnostic(result: subprocess.CompletedProcess[str]) -> str:
    output = result.stderr + result.stdout
    if re.search(r"enotfound|econn|timed? ?out|network|failed.{0,30}fetch|fetch.{0,30}failed|http 5\d\d|http 429|connection refused|unable to connect",
                 output, re.IGNORECASE):
        return "network or registry unavailable; verification for this package is pending"
    safe_lines = []
    for line in output.splitlines():
        if re.search(r"token|password|authorization|secret|credential", line, re.IGNORECASE):
            safe_lines.append("[sensitive diagnostic line redacted]")
            continue
        safe_lines.append(re.sub(r"(https?://)[^/\s@]+@", r"\1[redacted]@", line))
    return "\n".join(safe_lines[-8:])[-1200:] or "no diagnostic output"


def _isolated_env(home: Path, executable: Path) -> dict[str, str]:
    allowed = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "SYSTEMROOT"}
    environment = {key: value for key, value in os.environ.items() if key in allowed}
    environment.update({
        "HOME": str(home), "PATH": os.pathsep.join((str(executable.parent), "/usr/bin", "/bin")),
        "BUN_INSTALL": str(home / ".bun"), "BUN_INSTALL_CACHE_DIR": str(home / ".cache/bun"),
        "NPM_CONFIG_GLOBAL": "false", "npm_config_global": "false", "npm_config_location": "project",
        "CI": "1", "DO_NOT_TRACK": "1",
    })
    return environment


def _regenerate_bun_locks(root: Path, changed_agents: set[str], bun: Path,
                          current_bun_pin: str) -> None:
    if not changed_agents:
        return
    if not bun.is_absolute() or not bun.is_file():
        raise VersionError("--bun must point to an absolute Bun executable")
    try:
        actual = subprocess.run([str(bun), "--version"], check=True, capture_output=True,
                                text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise VersionError(f"cannot run Bun from --bun: {type(error).__name__}") from error
    if actual != current_bun_pin:
        raise VersionError(f"lock refresh requires the currently pinned Bun {current_bun_pin}; got {actual}")
    with tempfile.TemporaryDirectory(prefix="dotfiles-bun-lock-") as temporary:
        isolated_home = Path(temporary) / "home"
        isolated_home.mkdir()
        environment = _isolated_env(isolated_home, bun)
        for name in sorted(changed_agents):
            source = root / "deployment/agents" / name
            project = Path(temporary) / "projects" / name
            project.mkdir(parents=True)
            shutil.copy2(source / "package.json", project / "package.json")
            # Resolve from the manifest, never from the previous lock. A lock
            # produced by an older Bun or package graph can retain stale peer
            # versions that satisfy the new direct pin but break runtime imports.
            result = subprocess.run([str(bun), "install", "--cwd", str(project),
                                     "--lockfile-only", "--ignore-scripts"],
                                   check=False, env=environment, capture_output=True, text=True, timeout=900)
            if result.returncode:
                detail = tool_diagnostic(result)
                raise VersionError(f"Bun lock refresh failed for {name} (exit {result.returncode}): {detail}")
            if not (project / "bun.lock").is_file():
                raise VersionError(f"Bun did not write the expected lockfile for {name}")
            shutil.copy2(project / "bun.lock", source / "bun.lock")


def rewrite_windows_assets(path: Path, updates: dict[str, Any]) -> None:
    """Update the named Windows assets and keep the one-asset-per-line layout."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    remaining = dict(updates)
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("{"):
            output.append(line)
            continue
        # The catalog is a JSON array with one asset per line, so each line
        # but the last carries the array separator.
        separator = "," if stripped.endswith(",") else ""
        try:
            asset = json.loads(stripped[:-1] if separator else stripped)
        except ValueError:
            output.append(line)
            continue
        name = asset.get("name")
        if name not in remaining:
            output.append(line)
            continue
        asset.update(remaining.pop(name))
        indent = line[:len(line) - len(line.lstrip())]
        ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        output.append(indent + json.dumps(asset, separators=(",", ":")) + separator + ending)
    if remaining:
        raise VersionError("unknown Windows asset in proposal: " + ", ".join(sorted(remaining)))
    path.write_text("".join(output), encoding="utf-8", newline="\n")


def refresh(root: Path, proposal_path: Path, bun: Path) -> list[Path]:
    try:
        proposal = _proposal(json.loads(proposal_path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as error:
        raise VersionError(f"cannot read version proposal: {type(error).__name__}") from error
    check(root)
    current_bun_pin = common_versions(root).get("bun")
    if current_bun_pin is None:
        raise VersionError("cannot find the current Bun pin")
    original_agents = agent_rows(root)
    original_native = native_agent_rows(root)
    original_codex = original_agents["codex"]["version"]
    common_updates = dict(proposal.get("common", {}))
    target_codex = proposal.get("agents", {}).get("codex", original_codex)
    if common_updates.get("codex", target_codex) != target_codex:
        raise VersionError("Codex common and agent proposal pins disagree")
    if "codex" in proposal.get("agents", {}):
        common_updates["codex"] = target_codex

    with tempfile.TemporaryDirectory(prefix="dotfiles-version-candidate-") as temporary:
        stage = Path(temporary)
        shutil.copytree(root / "deployment", stage / "deployment",
                        ignore=shutil.ignore_patterns("agent-payload"))
        staged_deployment = stage / "deployment"
        _rewrite_tsv_pins(staged_deployment / "common-tools.tsv", common_updates, 1, "common")
        _rewrite_bundle_pins(staged_deployment / "bundle-tools.tsv", proposal.get("bundles", {}))
        manager_constants = {"pixi": ("PIXI_VERSION", "common.sh"),
                             "rustup": ("RUSTUP_VERSION", "common.sh"),
                             "chezmoi": ("CHEZMOI_VERSION", "managers.sh")}
        for manager, version in proposal.get("managers", {}).items():
            constant, filename = manager_constants[manager]
            _set_constant(staged_deployment / filename, constant, version)
        # The version and the per-target digests are one pin: the digests move
        # with the version they verify.
        rewrite_manager_digests(staged_deployment / "managers.sh", proposal.get("managers", {}))

        assets_path = staged_deployment / "windows-assets.json"
        if proposal.get("windowsAssets"):
            rewrite_windows_assets(assets_path, proposal["windowsAssets"])

        changed_agents: set[str] = set()
        changed_native: dict[str, str] = {}
        catalog_path = staged_deployment / "agents/providers.tsv"
        for name, version in proposal.get("agents", {}).items():
            if name in original_agents:
                package = original_agents[name]["package"]
                package_path = staged_deployment / "agents" / name / "package.json"
                package_json = json.loads(package_path.read_text(encoding="utf-8"))
                package_json["dependencies"][package] = version
                package_path.write_text(json.dumps(package_json, indent=2) + "\n", encoding="utf-8", newline="\n")
                _rewrite_agent_versions(catalog_path, name, version, original_agents[name]["version"])
                changed_agents.add(name)
            elif name in original_native:
                _rewrite_agent_versions(catalog_path, name, version, original_native[name]["version"])
                changed_native[name] = version
            else:
                raise VersionError(f"unknown agent in proposal: {name}")

        # Validate the release metadata's Node engine before generating locks.
        candidate_node = common_versions(stage).get("nodejs")
        if candidate_node is None:
            raise VersionError("candidate common catalog is missing Node")
        for name in sorted(changed_agents):
            package = original_agents[name]["package"]
            version = proposal["agents"][name]
            metadata = npm_metadata(package, version)
            validate_node_engine(metadata, candidate_node, name, version)
        for name, version in changed_native.items():
            previous = original_native[name]["version"]
            manifest = native_metadata(original_native[name]["manifest"], version)
            # A native bump may not drop the baseline Linux build the
            # installer's fallback needs: the release would be uninstallable
            # on a host without AVX and AVX2.
            if previous != version and native_has_baseline(
                    native_metadata(original_native[name]["manifest"], previous)) \
                    and not native_has_baseline(manifest):
                raise VersionError(
                    "native manifest for %s %s dropped the linux amd64-baseline build the "
                    "installer fallback needs; keep the pin at %s" % (name, version, previous))

        _regenerate_bun_locks(stage, changed_agents, bun, current_bun_pin)
        check(stage)

        changed = []
        for candidate in sorted((stage / "deployment").rglob("*")):
            if not candidate.is_file():
                continue
            relative = candidate.relative_to(stage)
            destination = root / relative
            if not destination.is_file() or candidate.read_bytes() != destination.read_bytes():
                changed.append(relative)
        for relative in changed:
            source = stage / relative
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_file = tempfile.mkstemp(prefix=".dotfiles-version-", dir=destination.parent)
            try:
                with os.fdopen(descriptor, "wb") as output:
                    output.write(source.read_bytes())
                os.chmod(temporary_file, source.stat().st_mode & 0o777)
                os.replace(temporary_file, destination)
            finally:
                if os.path.exists(temporary_file):
                    os.unlink(temporary_file)
        return changed


def agent_version_overrides(path: Path | None = None) -> dict[str, str]:
    """Read exact agent versions owned by one device.

    Other override kinds belong to their own deployment readers. The update
    proposal needs only agent entries so it can leave those versions untouched.
    """
    path = path or Path.home() / ".config" / "dotfiles" / "versions.tsv"
    if path.is_symlink():
        raise VersionError(f"device version override is a symlink: {path}")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise VersionError(f"cannot read device version overrides: {type(error).__name__}") from error
    result: dict[str, str] = {}
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = [field.strip() for field in stripped.split("|")]
        if len(fields) != 3:
            raise VersionError(f"{path}:{number}: invalid version override (expected kind|name|version)")
        kind, name, version = fields
        if kind != "agent":
            continue
        if not re.fullmatch(r"[0-9A-Za-z._-]+", name):
            raise VersionError(f"{path}:{number}: invalid agent override name")
        if not VERSION_RE.fullmatch(version):
            raise VersionError(f"{path}:{number}: invalid agent override version")
        if name in result:
            raise VersionError(f"duplicate agent version override for {name}")
        result[name] = version
    return result


def selected_agents(root: Path, selection: str) -> list[str]:
    aliases = {"kimi-code": "kimi", "claude-code": "claude", "minimax-code": "minimax"}
    ordered: list[str] = []
    enabled: set[str] = set()
    for row in provider_rows(root):
        if row["agent"] not in ordered:
            ordered.append(row["agent"])
        if row["enabled"] == "yes":
            enabled.add(row["agent"])
    if selection == "all":
        return [name for name in ordered if name in enabled]
    if selection == "none":
        return []
    if not selection or selection.startswith(",") or selection.endswith(",") or ",," in selection:
        raise VersionError("invalid agent selection: use all, none, or a comma-separated named list")
    requested = []
    for item in selection.split(","):
        canonical = aliases.get(item, item)
        if canonical not in ordered:
            raise VersionError(f"unknown agent: {item} (choose {', '.join(ordered)})")
        if canonical not in requested:
            requested.append(canonical)
    return [name for name in ordered if name in requested]


def probe_workers() -> int:
    cores = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if quota != "max":
            cores = min(cores, int(quota) // int(period))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    # Leave a CPU for the host and limit simultaneous CLI and registry requests.
    return max(1, min(4, cores - 1))


def probe_agents(names, probe):
    """Yield independent reads in catalog order, including any failures."""
    if len(names) < 2:
        yield from map(probe, names)
        return
    with ThreadPoolExecutor(max_workers=probe_workers()) as pool:
        yield from pool.map(probe, names)


def propose_agents(root: Path, selection: str,
                   overrides: dict[str, str] | None = None) -> dict[str, dict[str, str]]:
    agents = agent_rows(root)
    native = native_agent_rows(root)
    overrides = overrides or {}
    names = [name for name in selected_agents(root, selection) if name not in overrides]

    def resolve(name: str) -> str | NativeBaselineUnavailable:
        if name in agents:
            return npm_latest(agents[name]["package"])
        try:
            return native_latest(native[name]["manifest"])
        except NativeBaselineUnavailable as error:
            return error

    updates: dict[str, str] = {}
    for name, latest in zip(names, probe_agents(names, resolve)):
        if isinstance(latest, NativeBaselineUnavailable):
            print(
                f"dotfiles: version update: {name} {latest.version} dropped the "
                "linux amd64-baseline build; keeping the repository pin",
                file=sys.stderr,
            )
            continue
        current = (agents if name in agents else native)[name]["version"]
        if latest != current:
            updates[name] = latest
    return {"agents": updates}


def verify_bun_locks(root: Path, bun: Path) -> None:
    current_bun_pin = common_versions(root).get("bun")
    if not bun.is_absolute() or not bun.is_file():
        raise VersionError("--bun must point to an absolute Bun executable")
    try:
        actual = subprocess.run([str(bun), "--version"], check=True, capture_output=True,
                                text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise VersionError(f"cannot run Bun from --bun: {type(error).__name__}") from error
    if actual != current_bun_pin:
        raise VersionError(f"verification requires Bun {current_bun_pin}; got {actual}")
    with tempfile.TemporaryDirectory(prefix="dotfiles-bun-verify-") as temporary:
        home = Path(temporary) / "home"
        home.mkdir()
        environment = _isolated_env(home, bun)
        for agent in sorted(agent_rows(root)):
            project = Path(temporary) / "projects" / agent
            project.mkdir(parents=True)
            source = root / "deployment/agents" / agent
            shutil.copy2(source / "package.json", project / "package.json")
            shutil.copy2(source / "bun.lock", project / "bun.lock")
            result = subprocess.run([str(bun), "install", "--cwd", str(project),
                                     "--frozen-lockfile", "--dry-run", "--ignore-scripts"],
                                   check=False, env=environment, capture_output=True, text=True, timeout=900)
            if result.returncode:
                detail = tool_diagnostic(result)
                raise VersionError(f"frozen Bun lock verification failed for {agent} (exit {result.returncode}): {detail}")


def verify_agent_engines(root: Path) -> None:
    node_pin = common_versions(root)["nodejs"]
    for name, agent in sorted(agent_rows(root).items()):
        metadata = npm_metadata(agent["package"], agent["version"])
        validate_node_engine(metadata, node_pin, name, agent["version"])


def run_schema_tests(root: Path) -> None:
    environment = {key: value for key, value in os.environ.items()
                   if (key == "DOTFILES_TEST_CHEZMOI"
                       or not key.startswith(("DOTFILES_", "XDG_", "BUN_", "PIXI_", "NPM_", "ATUIN_",
                                              "CARGO_", "RUSTUP_", "UV_", "PIP_", "KIMI_", "PI_",
                                              "OPENCODE_", "CODEX_", "CLAUDE_", "MINIMAX_", "MAVIS_",
                                              "QODER_")))
                   and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                                   "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN", "NODE_OPTIONS", "ENV", "BASH_ENV")}
    with tempfile.TemporaryDirectory(prefix="dotfiles-version-schema-") as temporary:
        home = Path(temporary) / "home"
        home.mkdir()
        environment.update(HOME=str(home), PATH="/usr/bin:/bin", CI="1")
        for pattern in ("test_agents.py", "test_codegraph.py", "test_windows_deployment.py"):
            command = [sys.executable, "-m", "unittest", "discover", "-s", str(root / "tests"), "-p", pattern]
            result = subprocess.run(command, check=False, cwd=root, env=environment,
                                    capture_output=True, text=True, timeout=900)
            if result.returncode:
                sys.stderr.write(result.stdout + result.stderr)
                raise VersionError(f"version-dependent integration checks failed for {pattern}")


def brew_installed_version(brew: str, package: str, kind: str) -> str:
    """The installed version of a Homebrew formula or cask, empty when absent."""
    command = [brew, "list", "--versions"]
    if kind == "cask":
        command.append("--cask")
    command.append(package)
    result = subprocess.run(command, capture_output=True, text=True, timeout=180)
    if result.returncode or not result.stdout.strip():
        return ""
    # "package 1.2.3_1" carries a revision the deployment's comparison does
    # not use.
    fields = result.stdout.split()
    version = fields[-1] if len(fields) > 1 else ""
    return version.split("_")[0]


def homebrew_upgrade(root: Path, selection: str, brew: str) -> dict[str, list[str]]:
    """Bring installed Homebrew clients and agent tools up to date.

    Homebrew owns an installed formula or cask: the catalog states a floor
    and the deployment adopts what is installed without installing it. A
    successful no-op is current, not an upgrade, so compare the observed
    version on both sides of Homebrew's command.
    """
    catalog = provider_rows(root)
    names = selected_agents(root, selection)
    report: dict[str, list[str]] = {"upgraded": [], "current": [], "notInstalled": []}
    targets = []
    for name in names:
        for row in catalog:
            if row["agent"] != name or row["provider"] != "homebrew":
                continue
            package = row["package"]
            kind = row["packageKind"]
            if kind not in ("formula", "cask"):
                raise VersionError(f"unknown Homebrew package kind for {name}: {kind}")
            targets.append((f"{name} ({package})", package, kind))
    # Enabled common tools shared with the agent stack follow the same
    # Homebrew update rule during an agent update. A nonempty selection keeps
    # an explicit `none` update from touching unrelated device state.
    if names:
        targets.extend(common_agent_homebrew_rows(root))
    seen = set()
    for label, package, kind in targets:
        key = (package, kind)
        if key in seen:
            continue
        seen.add(key)
        installed = brew_installed_version(brew, package, kind)
        if not installed:
            # The deployment adopts a Homebrew client and never installs
            # one, so a client that is not installed is not upgraded
            # either: the chain falls through to the deployment-owned
            # provider.
            report["notInstalled"].append(label)
            continue
        command = [brew, "upgrade"] + (["--cask"] if kind == "cask" else []) + [package]
        result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=3600)
        if result.returncode:
            raise VersionError(f"cannot upgrade the Homebrew {kind} {package}: {tool_diagnostic(result)}")
        observed = brew_installed_version(brew, package, kind)
        if not observed:
            raise VersionError(f"cannot verify the Homebrew {kind} {package} after its upgrade command")
        if observed != installed:
            report["upgraded"].append(f"{label} {installed} -> {observed}")
        else:
            report["current"].append(f"{label} {observed}")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "refresh", "verify", "propose-agents", "upgrade-homebrew"))
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    parser.add_argument("--proposal", type=Path, help="reviewed JSON pin proposal (refresh only)")
    parser.add_argument("--selection", default="all", help="agent selection for propose-agents")
    parser.add_argument("--overrides", type=Path, help="device-owned version manifest (propose-agents only)")
    parser.add_argument("--output", type=Path, help="proposal JSON destination (propose-agents only)")
    parser.add_argument("--bun", type=Path, help="absolute path to the currently pinned Bun binary")
    parser.add_argument("--brew", default="brew", help="the Homebrew executable (upgrade-homebrew only)")
    parser.add_argument("--pixi", type=Path, help="absolute path to the currently pinned Pixi binary")
    parser.add_argument("--resolve", action="store_true", help="also resolve all common and supported bundle targets")
    arguments = parser.parse_args(argv)
    root = arguments.root.resolve()
    try:
        if arguments.command == "check":
            counts = check(root)
            print("version catalog is internally consistent")
            labels = (
                ("commonEnvironments", "common environments"),
                ("commonPins", "distinct common package pins"),
                ("bundleToolRows", "bundle-tool rows"),
                ("bundlePins", "distinct bundle package pins"),
                ("agents", "agents"),
                ("nativeAgents", "native agents"),
                ("windowsAssets", "Windows exceptions"),
            )
            print("; ".join(f"{counts[key]} {label}" for key, label in labels))
            print("Pixi global packages use exact direct pins; Pixi global has no committed transitive lock.")
        elif arguments.command == "refresh":
            if not arguments.proposal or not arguments.bun:
                raise VersionError("refresh requires --proposal FILE and --bun /absolute/path/to/currently-pinned-bun")
            changed = refresh(root, arguments.proposal, arguments.bun.resolve())
            print(f"refreshed {len(changed)} files; review with git diff")
            for path in changed:
                print(path.as_posix())
            print("Run deployment/update_versions.py verify before applying this version set.")
        elif arguments.command == "upgrade-homebrew":
            if not shutil.which(arguments.brew):
                print("Homebrew is not available on this host; no Homebrew client was upgraded")
            else:
                report = homebrew_upgrade(root, arguments.selection, arguments.brew)
                if report["upgraded"]:
                    print(f"upgraded {len(report['upgraded'])} Homebrew-managed client(s):")
                    for entry in report["upgraded"]:
                        print(f"  {entry}")
                if report["current"]:
                    print(f"already up-to-date {len(report['current'])} Homebrew-managed client(s):")
                    for entry in report["current"]:
                        print(f"  {entry}")
                if report["notInstalled"]:
                    print("no Homebrew update (package not installed):")
                    for entry in report["notInstalled"]:
                        print(f"  {entry}")
                if not any(report.values()):
                    print("the selection has no Homebrew-managed client")
        elif arguments.command == "propose-agents":
            if not arguments.output:
                raise VersionError("propose-agents requires --output FILE")
            overrides = agent_version_overrides(arguments.overrides) if arguments.overrides else {}
            proposal = propose_agents(root, arguments.selection, overrides)
            arguments.output.parent.mkdir(parents=True, exist_ok=True)
            arguments.output.write_text(json.dumps(proposal, indent=2) + "\n", encoding="utf-8")
            updates = proposal["agents"]
            if updates:
                print(f"resolved {len(updates)} repository agent update(s):")
                agents = agent_rows(root)
                native = native_agent_rows(root)
                for name, version in updates.items():
                    current = agents[name]["version"] if name in agents else native[name]["version"]
                    print(f"  {name} {current} -> {version}")
            else:
                print("no repository agent updates")
            agents = agent_rows(root)
            native = native_agent_rows(root)
            for name in selected_agents(root, arguments.selection):
                if name in updates:
                    continue
                if name in overrides:
                    print(f"no repository update: {name} {overrides[name]} (device-owned)")
                else:
                    current = agents[name]["version"] if name in agents else native[name]["version"]
                    print(f"already up-to-date: {name} {current}")
        else:
            check(root)
            if not arguments.bun:
                raise VersionError("verify requires --bun /absolute/path/to/pinned-bun")
            verify_manager_digests(root)
            verify_agent_engines(root)
            verify_bun_locks(root, arguments.bun.resolve())
            run_schema_tests(root)
            print("Bun frozen-lock and version-dependent configuration checks passed.")
            print("Native client execution and Windows assets still require their native runners.")
            if arguments.resolve:
                if not arguments.pixi:
                    raise VersionError("--resolve also requires --pixi /absolute/path/to/pinned-pixi")
                environment = {key: value for key, value in os.environ.items()
                               if not key.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "UV_", "NPM_"))}
                environment.update(DOTFILES_TEST_PACKAGE_RESOLUTION="1",
                                   DOTFILES_TEST_PIXI=str(arguments.pixi.resolve()))
                command = [sys.executable, "-m", "unittest", "discover", "-s", str(root / "tests"),
                           "-p", "test_package_resolution.py"]
                result = subprocess.run(command, check=False, cwd=root, env=environment, text=True)
                if result.returncode:
                    raise VersionError("common and supported bundle target resolution failed")
                print("All supported common and declared bundle package targets resolved.")
    except VersionError as error:
        print(f"dotfiles: version update: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
