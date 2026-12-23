"""Run the documented CPU example offline, from manifest to worker."""

import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
LAUNCHER = SOURCE / "dot_local/bin/executable_t9k-run-job"
GUIDE = SOURCE / "dot_local/share/dotfiles/t9k-automation/README.md"


def example(heading):
    section = GUIDE.read_text().split("## " + heading + "\n", 1)[1].split("\n## ", 1)[0]
    return section.split("```bash\n", 1)[1].split("\n```", 1)[0]


@unittest.skipUnless(sys.platform.startswith("linux"), "T9K uses a Linux worker")
class WorkerGuideTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.home = base / "fresh worker"
        self.home.mkdir()
        self.main_project = base / "mounted main project"
        self.main_project.mkdir()
        (self.main_project / "pyproject.toml").write_text(
            "[project]\nname = 'worker-fixture'\nversion = '0.1.0'\n"
        )
        venv.EnvBuilder(symlinks=True).create(self.main_project / ".venv")
        self.project = base / "mounted project worktree"
        (self.project / "runs").mkdir(parents=True)
        (self.project / "data").mkdir()
        self.input = self.project / "data/input.tsv"
        self.input.write_text("count\n42\n")
        self.script = self.project / "worker.sh"
        self.script.write_text(example("Worker environment and links"))
        (self.project / "env.sh").write_text("export TASK_ENV=ready\n")
        (self.project / "task.py").write_text(
            "import os, sys\n"
            "from pathlib import Path\n"
            "assert os.environ['TASK_ENV'] == 'ready'\n"
            "if os.environ.get('DOTFILES_JOB_LINK_HOME'):\n"
            "    assert os.environ['LINK_ENV'] == 'linked'\n"
            f"assert Path(sys.prefix) == Path({str(self.main_project / '.venv')!r})\n"
            f"assert os.environ['UV_PROJECT_ENVIRONMENT'] == {str(self.main_project / '.venv')!r}\n"
            f"assert os.environ['VIRTUAL_ENV'] == {str(self.main_project / '.venv')!r}\n"
            "if os.environ.get('DOTFILES_JOB_ENV_ROOT'):\n"
            "    assert Path.home() == Path(os.environ['DOTFILES_JOB_ENV_ROOT']) / 'home'\n"
            "assert sys.argv[1::2] == ['--input', '--out']\n"
            "(Path(sys.argv[4]) / 'result.tsv').write_bytes(Path(sys.argv[2]).read_bytes())\n"
        )

    def test_printed_job_runs_in_a_clean_worker(self):
        submitter = self.home.parent / "submitter"
        launcher = submitter / ".local/bin/t9k-run-job"
        launcher.parent.mkdir(parents=True)
        shutil.copyfile(LAUNCHER, launcher)
        launcher.chmod(0o755)
        preview = example("Prepare and submit")
        preview = preview.replace("/t9k/mnt/joey/project-main", str(self.main_project))
        preview = preview.replace("/t9k/mnt/joey/project-worktree", str(self.project))
        self.assertIn("--print", preview)
        self.assertNotIn("--dry-run", preview)
        manifest = subprocess.run(
            ["bash", "-c", preview],
            env={"HOME": str(submitter), "PATH": "/usr/bin:/bin"},
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout
        self.assertIn(f'workingDir: "{self.project}"', manifest)
        self.assertRegex(
            manifest, rf'name: "JOB_ROOT"\s+value: "{re.escape(str(self.project))}"'
        )
        self.assertRegex(
            manifest,
            rf'name: "DOTFILES_JOB_MAIN_ROOT"\s+value: "{re.escape(str(self.main_project))}"',
        )
        self.assertRegex(
            manifest,
            rf'name: "DOTFILES_JOB_VENV"\s+value: "{re.escape(str(self.main_project / ".venv"))}"',
        )
        self.assertNotIn("nvidia.com/gpu", manifest)
        command = [
            json.loads(arg)
            for arg in re.findall(r'^ +- (".*")$', manifest, re.MULTILINE)
        ]
        self.assertEqual(command[:3], ["bash", str(self.script), str(self.input)])
        out = Path(command[3])
        self.assertEqual(out.parent, self.project / "runs")
        self.run_worker(command, self.project)
        self.assertEqual((out / "result.tsv").read_bytes(), self.input.read_bytes())
        self.run_worker(command, self.project, expected=1)

    def test_worker_guide_selects_uv_and_pixi_without_conda_fallback(self):
        worker = example("Worker environment and links")
        self.assertIn("DOTFILES_JOB_PIXI_MANIFEST", worker)
        self.assertIn("pixi run --manifest-path", worker)
        self.assertIn("refusing conda/image fallback", worker)

    def run_worker(self, command, cwd, expected=0):
        run = subprocess.run(
            command,
            env={
                "HOME": str(self.home),
                "PATH": "/usr/bin:/bin",
                "JOB_ROOT": str(self.project),
                "DOTFILES_JOB_MAIN_ROOT": str(self.main_project),
                "DOTFILES_JOB_VENV": str(self.main_project / ".venv"),
            },
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        self.assertEqual(run.returncode, expected, run.stdout + run.stderr)

    def test_failed_workload_propagates_its_exit_status(self):
        (self.project / "task.py").write_text("raise SystemExit(27)\n")
        out = self.project / "runs/failed"
        self.run_worker(
            ["bash", self.script, self.input, out], self.project, expected=27
        )

    def test_managed_worker_environment_uses_a_persistent_root(self):
        managed = self.project / "managed environment"
        (managed / ".pixi/bin").mkdir(parents=True)
        (managed / ".pixi/bin/python3").symlink_to(self.main_project / ".venv/bin/python")
        (self.project / "env.sh").write_text(
            f"export TASK_ENV=ready\n"
            f"export DOTFILES_JOB_ENV_ROOT={shlex.quote(str(managed))}\n"
            "export DOTFILES_JOB_REQUIRED_TOOLS=python3\n"
        )
        out = self.project / "runs/managed"
        self.run_worker(["bash", self.script, self.input, out], self.project)
        self.assertEqual((out / "result.tsv").read_bytes(), self.input.read_bytes())

    def test_worker_relinks_managed_home_without_privileged_setup(self):
        managed = self.project / "managed environment"
        (managed / ".pixi/bin").mkdir(parents=True)
        (managed / ".pixi/bin/python3").symlink_to(self.main_project / ".venv/bin/python")
        live = managed / "live"
        checkout = live / "dotfiles"
        (checkout / "deployment/legacy").mkdir(parents=True)
        for name in ("link-home.sh", "home-links.tsv"):
            shutil.copy2(SOURCE / "deployment/legacy" / name, checkout / "deployment/legacy" / name)
        (live / ".env_core").write_text("export LINK_ENV=linked\n")
        (live / ".pixi").symlink_to(managed / ".pixi")
        (self.project / "env.sh").write_text(
            f"export TASK_ENV=ready\n"
            f"export DOTFILES_JOB_ENV_ROOT={shlex.quote(str(managed))}\n"
            f"export DOTFILES_JOB_LINK_HOME={shlex.quote(str(checkout / 'deployment/legacy/link-home.sh'))}\n"
            "export DOTFILES_JOB_REQUIRED_TOOLS=python3\n"
        )
        out = self.project / "runs/linked"

        self.run_worker(["bash", self.script, self.input, out], self.project)

        home = managed / "home"
        self.assertTrue((home / ".env_core").is_symlink())
        self.assertTrue((home / ".pixi").is_symlink())
        self.assertEqual((out / "result.tsv").read_bytes(), self.input.read_bytes())

    def test_wrong_workdir_missing_input_and_missing_runtime_stop_before_output(self):
        out = self.project / "runs/new"
        command = ["bash", self.script, self.input, out]
        self.run_worker(command, self.home, expected=1)
        self.run_worker(
            ["bash", self.script, self.project / "absent", out],
            self.project,
            expected=1,
        )
        (self.main_project / ".venv").rename(self.main_project / "unmounted")
        self.run_worker(command, self.project, expected=1)
        self.assertFalse(out.exists())
