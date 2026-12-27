"""Reconcile only the named K-Dense environments, independently of bootstrap."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple


class Profile(NamedTuple):
    python: str
    requirements: str
    probe: str


PROFILES = {
    "research": Profile(
        "3.13",
        "core",
        "import scanpy, anndata, scvi, pysam, gtars, shap, lightning, "
        "cellxgene_census, gget, alphagenome, pyzotero",
    ),
    "scvelo": Profile("3.13", "velocity", "import scvelo, scanpy, anndata"),
    "arboreto": Profile(
        "3.11",
        "grn",
        "import dask; dask.config.set({'dataframe.query-planning': False}); "
        "from arboreto.algo import grnboost2, genie3",
    ),
    "intervals": Profile("3.13", "intervals", "import polars, polars_bio"),
    "figures": Profile(
        "3.13", "figures", "import polars, altair, seaborn, matplotlib.pyplot, pandas"
    ),
    "transformers": Profile(
        "3.11",
        "transformers",
        "import torch, huggingface_hub; from transformers import AutoModel, AutoConfig",
    ),
    "atac": Profile("3.13", "atac", "import snapatac2"),
    "polars": Profile("3.13", "polars", "import polars"),
    "perspective": Profile("3.13", "perspective", "import perspective"),
    "xberg": Profile("3.13", "xberg", "import xberg"),
}
DEFAULTS = "research,scvelo,arboreto"

CHECK_TORCH = """
import importlib.util
import sys
if importlib.util.find_spec("torch") is not None:
    import torch
    if torch.version.cuda is not None or torch.version.hip is not None:
        sys.exit(2)
"""

# Check installed metadata in the selected interpreter. A local build suffix
# such as +cpu is valid for an exact public version in a requirements file.
CHECK_PINS = """
import importlib.metadata as metadata
from pathlib import Path
import sys
for line in Path(sys.argv[1]).read_text().splitlines():
    spec = line.partition('#')[0].strip()
    if not spec:
        continue
    name, pin = spec.split('==')
    try:
        version = metadata.version(name.partition('[')[0])
    except metadata.PackageNotFoundError:
        sys.exit(1)
    if version.partition('+')[0] != pin:
        sys.exit(1)
"""
CHECK_VENV = """
import sys
from pathlib import Path
sys.exit(sys.prefix == sys.base_prefix or Path(sys.prefix).resolve() != Path(sys.argv[1]).resolve()
         or sys.version_info[:2] != tuple(map(int, sys.argv[2].split('.'))))
"""


def check(python, requirements, profile, uv):
    with tempfile.TemporaryDirectory() as cache:
        env = dict(
            os.environ,
            HOME=cache,
            XDG_CACHE_HOME=cache,
            MPLCONFIGDIR=cache,
            NUMBA_CACHE_DIR=cache,
            HF_HUB_OFFLINE="1",
        )
        # Check the build before repairing any pins, even in a partial stack.
        script = CHECK_PINS
        if profile.requirements == "transformers":
            script = CHECK_TORCH + script
        pins = subprocess.run(
            [*python, "-c", script, requirements], env=env, cwd=cache, check=False
        )
        if pins.returncode == 2:
            raise ValueError(
                "preserving accelerator PyTorch, choose another KDENSE_VENV_ROOT for CPU"
            )
        if pins.returncode:
            return "missing or outdated pins"
        verify = [
            uv,
            "pip",
            "check",
            "--quiet",
            "--offline",
            "--no-cache",
            "--no-python-downloads",
        ]
        if subprocess.run([*verify, "--python", python[0]], check=False).returncode:
            return "inconsistent dependencies"
        probe = subprocess.run(
            [*python, "-c", profile.probe], env=env, cwd=cache, check=False
        )
        if probe.returncode:
            return "import failure"
    return None


def ensure(name, root, uv, check_only):
    profile = PROFILES[name]
    requirements = Path(__file__).with_name(f"requirements-{profile.requirements}.txt")
    if not requirements.is_file():
        raise ValueError(f"missing {requirements.name}")
    venv = root / f"kdense-{name}"
    python = [venv / "bin/python", "-IB"]
    if venv.is_symlink():
        raise ValueError("refusing a symlinked environment")
    if not venv.exists():
        if check_only:
            raise ValueError("missing environment")
        subprocess.run([uv, "venv", "--python", profile.python, venv], check=True)
    if (
        not (venv / "pyvenv.cfg").is_file()
        or subprocess.run(
            [*python, "-c", CHECK_VENV, venv, profile.python], check=False
        ).returncode
    ):
        raise ValueError(
            f"expected a Python {profile.python} venv, choose another KDENSE_VENV_ROOT"
        )
    problem = check(python, requirements, profile, uv)
    if not problem:
        return "current"
    if check_only:
        raise ValueError(problem)
    command = [
        uv,
        "pip",
        "install",
        "--quiet",
        "--python",
        python[0],
        "-r",
        requirements,
    ]
    if name == "transformers":
        command.extend(["--torch-backend", "cpu"])
    if problem == "import failure":
        command.append("--reinstall")
    subprocess.run(command, check=True)
    problem = check(python, requirements, profile, uv)
    if problem:
        raise ValueError(f"{problem} after installation")
    return "ready"


def main():
    parser = argparse.ArgumentParser(prog="ensure_envs.sh", description=__doc__)
    parser.add_argument(
        "--list", action="store_true", help="list environments without checking them"
    )
    parser.add_argument(
        "--only", default=DEFAULTS, help=f"comma-separated names (default {DEFAULTS})"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="check selected environments offline without installing",
    )
    args = parser.parse_args()
    if args.list:
        for name, profile in PROFILES.items():
            print(
                f"{name}\tPython {profile.python}\tkdense-{name}\trequirements-{profile.requirements}.txt"
            )
        return 0
    names = dict.fromkeys(args.only.split(","))
    if names.keys() - PROFILES.keys():
        parser.error("choose nonempty profile names from --list")
    root = Path(os.environ.get("KDENSE_VENV_ROOT") or Path.home() / ".venvs").absolute()
    uv = os.environ.get("UV") or "uv"
    status = 0
    for name in names:
        try:
            result = ensure(name, root, uv, args.check)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"kdense: {name}: {error}", file=sys.stderr)
            status = 1
            if not args.check:
                break
        else:
            print(f"kdense: {name} {result}")
    return status


if __name__ == "__main__":
    sys.exit(main())
