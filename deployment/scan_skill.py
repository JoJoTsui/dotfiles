"""Review one staged public skill with a prebuilt local SkillSpector image."""
import argparse
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

IMAGE = "dotfiles-skillspector:2.14.0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill", type=Path, help="staged public directory containing SKILL.md")
    parser.add_argument("--osv", required=True, type=Path, help="local OSV root with PyPI/all.zip or npm/all.zip")
    args = parser.parse_args()
    skill = args.skill.resolve()
    if not (skill / "SKILL.md").is_file():
        parser.error("expected a staged skill containing SKILL.md")
    sources = {"/skill": skill}
    for ecosystem in ("PyPI", "npm"):
        archive = args.osv.resolve() / ecosystem / "all.zip"
        if archive.exists():
            if (archive.is_symlink() or archive.parent.is_symlink()
                    or not archive.is_file() or not zipfile.is_zipfile(archive)):
                parser.error(f"invalid local {ecosystem} snapshot")
            sources[f"/osv/{ecosystem}/all.zip"] = archive
    if len(sources) == 1:
        parser.error("provide at least one local OSV snapshot")
    options = ["--pull=never", "--network=none", "--read-only", "--rm", "--tmpfs", "/tmp",
               "--cap-drop=ALL", "--security-opt=no-new-privileges",
               "--env", "HOME=/tmp", "--env", "SKILLSPECTOR_OSV_DB_PATH=/osv"]
    for destination, source in sources.items():
        if "," in str(source):
            parser.error("Docker mount paths cannot contain commas")
        options.extend(["--mount", f"type=bind,src={source},dst={destination},readonly"])
    try:
        endpoint = os.environ.get("DOCKER_HOST") or subprocess.check_output(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            text=True,
        ).strip()
        if not endpoint.startswith(("unix:///", "npipe:////./pipe/")):
            parser.error("a local Docker socket or named pipe is required")
        # Docker can otherwise inject proxy settings from the user's client config.
        with tempfile.TemporaryDirectory() as config:
            command = ["docker", "--config", config, "--host", endpoint, "run", *options,
                       IMAGE, "scan", "/skill", "--no-llm", "--format", "json",
                       "--fail-on-incomplete", "--fail-on-findings"]
            environment = {k: v for k, v in os.environ.items() if not k.startswith("DOCKER_")}
            return subprocess.run(command, env=environment, check=False).returncode
    except (OSError, subprocess.CalledProcessError):
        parser.error("cannot run local Docker. No host scanner fallback is allowed")


if __name__ == "__main__":
    raise SystemExit(main())
