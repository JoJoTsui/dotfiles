"""Offline checks of the research environment selector and its public entry point."""

import csv
import io
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
HELPER = SOURCE / "deployment/kdense/ensure_envs.sh"


@unittest.skipUnless(
    os.name == "posix", "the K-Dense helper targets Unix virtual environments"
)
class ResearchEnvironments(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "research environments"
        self.uv = self.home / "uv wrapper"
        self.log = self.home / "calls"
        self.uv.write_text(
            "#!/bin/sh\n"
            'printf "%s %s %s\\n" "$1" "$2" "${HTTP_PROXY:-direct}" >> "$HOME/calls"\n'
            'exec "$UV_REAL" "$@"\n'
        )
        self.uv.chmod(0o755)
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.home),
            "KDENSE_VENV_ROOT": str(self.root),
            "UV": str(self.uv),
            "UV_REAL": "/bin/false",
            "UV_OFFLINE": "1",
            "UV_NO_CONFIG": "1",
            "UV_PYTHON_DOWNLOADS": "never",
            "UV_NO_INDEX": "1",
            "UV_LINK_MODE": "copy",
        }

    def invoke(self, *args, success=True):
        result = subprocess.run(
            ["bash", str(HELPER), *args],
            env=self.env,
            cwd=self.home,
            text=True,
            capture_output=True,
            check=False,
            timeout=45,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_list_and_check_leave_an_empty_home_untouched(self):
        listing = self.invoke("--list")
        self.assertEqual(
            {row.split()[0] for row in listing.splitlines()},
            {
                "research",
                "scvelo",
                "arboreto",
                "intervals",
                "figures",
                "transformers",
                "atac",
                "polars",
                "perspective",
                "xberg",
            },
        )
        default = self.invoke("--check", success=False)
        self.assertEqual(
            default.splitlines(),
            [
                f"kdense: {name}: missing environment"
                for name in ("research", "scvelo", "arboreto")
            ],
        )
        for selection in ("", "atac,", "intervals,,atac", "figures,missing"):
            self.invoke("--only", selection, success=False)
        self.assertFalse(self.log.exists())
        self.assertFalse(self.root.exists())

    def test_standalone_tools_can_be_checked_independently(self):
        for name in ("polars", "perspective", "xberg"):
            with self.subTest(name=name):
                result = self.invoke("--check", "--only", name, success=False)
                self.assertEqual(
                    result.splitlines(), [f"kdense: {name}: missing environment"]
                )
        self.assertFalse(self.log.exists())
        self.assertFalse(self.root.exists())

    def test_mirror_bypasses_inherited_proxy_but_upstream_preserves_it(self):
        marker = self.home / ".config/dotfiles/mirror"
        marker.parent.mkdir(parents=True)
        marker.write_text("tuna\n")
        self.env["HTTP_PROXY"] = "http://proxy.invalid"
        self.invoke("--only", "atac", success=False)
        self.env["DOTFILES_MIRROR"] = "upstream"
        self.invoke("--only", "intervals", success=False)
        self.assertEqual(
            self.log.read_text().splitlines(),
            ["venv --python direct", "venv --python http://proxy.invalid"],
        )

    def test_foreign_directories_and_linked_venvs_are_preserved(self):
        target = self.root / "kdense-atac"
        target.mkdir(parents=True)
        (target / "own-file").write_text("keep")
        (self.root / "kdense-figures").symlink_to(target)
        for name in ("figures", "atac"):
            self.invoke("--only", name, success=False)
        self.assertEqual((target / "own-file").read_text(), "keep")
        self.assertFalse(self.log.exists())

    def test_cpu_profile_preserves_an_existing_accelerator_build(self):
        python = shutil.which("python3.11")
        if not python:
            self.skipTest("requires a local Python 3.11")
        env = self.root / "kdense-transformers"
        subprocess.run(
            [python, "-IB", "-m", "venv", "--without-pip", env],
            env=self.env,
            check=True,
        )
        site = env / "lib/python3.11/site-packages"
        torch = site / "torch.py"
        for cuda, hip in (("13.0", None), (None, "7.0")):
            build = f"class version:\n    cuda = {cuda!r}\n    hip = {hip!r}\n"
            torch.write_text(build)
            for flags in (["--check"], []):
                result = self.invoke(*flags, "--only", "transformers", success=False)
                self.assertIn("KDENSE_VENV_ROOT", result)
                self.assertIn("accelerator", result)
            self.assertEqual(torch.read_text(), build)
            self.assertFalse(self.log.exists())

    def write_wheel(self, name, version, dependency=""):
        dist = f"{name}-{version}"
        metadata = f"{dist}.dist-info"
        files = {
            f"{name}/__init__.py": "",
            f"{metadata}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n{dependency}",
            f"{metadata}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        }
        record = f"{metadata}/RECORD"
        rows = io.StringIO()
        csv.writer(rows).writerows((path, "", "") for path in [*files, record])
        files[record] = rows.getvalue()
        with zipfile.ZipFile(self.home / f"{dist}-py3-none-any.whl", "w") as wheel:
            for path, content in files.items():
                wheel.writestr(path, content)

    def test_incremental_install_and_repair_with_real_uv_and_local_wheels(self):
        uv = shutil.which("uv")
        if not uv:
            self.skipTest("requires uv")
        lookup = subprocess.run(
            [
                uv,
                "python",
                "find",
                "--offline",
                "--no-cache",
                "--no-config",
                "--no-python-downloads",
                "3.13",
            ],
            env={"PATH": self.env["PATH"], "HOME": os.environ["HOME"]},
            cwd=self.home,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        if lookup.returncode:
            self.skipTest("requires a local Python 3.13")
        self.env.update(
            UV_REAL=uv,
            UV_FIND_LINKS=str(self.home),
            PATH=f"{Path(lookup.stdout.strip()).parent}:{self.env['PATH']}",
        )
        self.write_wheel("fixture_helper", "1.0")
        pins = HELPER.with_name("requirements-intervals.txt")
        for line in pins.read_text().splitlines():
            if line and not line.startswith("#"):
                name, version = line.split("==")
                self.write_wheel(
                    name.replace("-", "_"), version, "Requires-Dist: fixture-helper\n"
                )
        self.invoke("--only", "intervals,intervals")
        env = self.root / "kdense-intervals"
        self.assertEqual(list(self.root.iterdir()), [env])
        self.assertEqual(self.log.read_text().count("pip install"), 1)
        site = env / "lib/python3.13/site-packages"
        before = {p: p.stat().st_mtime_ns for p in env.rglob("*")}
        self.invoke("--only", "intervals")
        self.invoke("--check", "--only", "intervals")
        self.assertEqual({p: p.stat().st_mtime_ns for p in env.rglob("*")}, before)
        self.assertEqual(self.log.read_text().count("pip install"), 1)

        broken = site / "polars_bio/__init__.py"
        broken.write_text("raise ImportError('damaged')\n")
        self.invoke("--check", "--only", "intervals", success=False)
        self.assertIn("damaged", broken.read_text())
        self.invoke("--only", "intervals")
        self.assertEqual(broken.read_text(), "")
        next(site.glob("fixture_helper-*.dist-info")).rename(self.home / "quarantined")
        self.invoke("--only", "intervals", "--check", success=False)
        self.invoke("--only", "intervals")
        self.invoke("--check", "--only", "intervals")
        self.assertEqual(self.log.read_text().count("pip install"), 3)

        self.write_wheel("polars", "0.1")
        subprocess.run(
            [
                uv,
                "pip",
                "install",
                "--quiet",
                "--python",
                env / "bin/python",
                "polars==0.1",
            ],
            env=self.env,
            cwd=self.home,
            check=True,
            timeout=30,
        )
        self.invoke("--check", "--only", "intervals", success=False)
        self.invoke("--only", "intervals")
        self.invoke("--check", "--only", "intervals")
        self.assertEqual(self.log.read_text().count("pip install"), 4)


if __name__ == "__main__":
    unittest.main()
