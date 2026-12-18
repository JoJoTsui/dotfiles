"""Offline Unix deployment benchmark. Run with --baseline /path/to/old/source.

Uses actual Chezmoi, one synthetic file per automatic skill and the agent test
suite's fake Bun and Node. Timings include bootstrap startup but exclude input
generation and post-run verification. No production installs or network calls.
"""
import argparse
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time

from test_agents import AgentTests, SOURCE, agent_pins
from fixtures.skills import skill_fixture_inventory


def check_skills(home, library, names):
    roots = (".agents/skills", ".claude/skills", ".minimax/skills")
    state = home / ".local/state/dotfiles/managed-skills.tsv"
    recorded = {row for row in state.read_text().splitlines() if not row.startswith("#")}
    if recorded != {f"{name}|{root}" for root in roots for name in names}:
        raise ValueError("managed skill inventory mismatch")
    for root in roots:
        for name in names:
            resource = home / root / name / "SKILL.md"
            original = library / name / "SKILL.md"
            if (resource.parent.is_symlink() or resource.is_symlink()
                    or resource.stat().st_mode != original.stat().st_mode
                    or resource.read_bytes() != original.read_bytes()):
                raise ValueError(f"skill copy mismatch: {resource}")


def benchmark(case, sources, runs, chezmoi):
    library = case.root / "library"
    for row in (SOURCE / "deployment/skills.tsv").read_text().splitlines():
        fields = row.split("|")
        if (len(fields) >= 6 and fields[5] == "auto" and (len(fields) < 7 or fields[6] in ("", "yes"))
                and not row.startswith("#")):
            name = fields[0]
            directory = library / name
            directory.mkdir(parents=True)
            (directory / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: Synthetic skill {name}\n---\nHello\n")
    names, _ = skill_fixture_inventory(SOURCE, library)
    print(f"{len(names)} automatic skills, {runs} warm runs per source")
    bun, node = case.fake_runtime()
    pins = agent_pins()
    timings = {}
    platform = "macos" if sys.platform == "darwin" else "linux"
    for iteration in range(runs + 1):
        for label, source in sources.items():
            home = case.root / label
            # A disposable HOME still shares the host's loopback proxy listeners.
            env = dict(HOME=str(home), PATH="/usr/bin:/bin", DEPLOY_PROXY_PORTS="0",
                       DOTFILES_CHEZMOI_BIN=chezmoi,
                       DOTFILES_SKILLS_DIR=str(library), DOTFILES_BUN_BIN=str(bun),
                       DOTFILES_NODE_BIN=str(node))
            command = ["/bin/bash", str(source / "bootstrap.sh"), "--source", str(source),
                       "--platform", platform, "--home", str(home)]
            for selection in ("", "pi,opencode", "pi"):
                flags = ["--agent-update", "--agents", selection] if selection else ["--apply-only"]
                start = time.monotonic()
                subprocess.run(command + flags, env=env, cwd=source, check=True,
                               stdout=subprocess.DEVNULL, timeout=300)
                elapsed = time.monotonic() - start
                check_skills(home, library, names)
                for name in selection.split(",") if selection else ():
                    launcher = home / ".local/bin" / name
                    version = subprocess.check_output([launcher, "--version"], env=env, text=True)
                    if version.strip() != pins[name]["version"]:
                        raise ValueError(f"unexpected version for {name}")
                if iteration:
                    timings.setdefault((label, selection or "apply"), []).append(elapsed)
    for (label, action), values in timings.items():
        print(f"{label} {action} median {statistics.median(values):.4f}s "
              f"range {min(values):.4f}–{max(values):.4f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    binary = shutil.which("chezmoi")
    if not binary or args.runs < 1:
        parser.error("requires chezmoi and a positive run count")
    sources = {"baseline": args.baseline.resolve()} if args.baseline else {}
    sources["current"] = SOURCE
    fixture = AgentTests()
    fixture.setUp()
    try:
        benchmark(fixture, sources, args.runs, binary)
    finally:
        fixture.doCleanups()
