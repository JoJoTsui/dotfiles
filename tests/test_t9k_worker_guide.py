"""Run the documented CPU example offline, from manifest to worker."""

import json
import re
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
        self.project = base / "mounted project"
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
            "assert Path(sys.prefix) == Path.cwd() / '.venv'\n"
            "assert sys.argv[1::2] == ['--input', '--out']\n"
            "(Path(sys.argv[4]) / 'result.tsv').write_bytes(Path(sys.argv[2]).read_bytes())\n"
        )
        venv.EnvBuilder(symlinks=True).create(self.project / ".venv")

    def test_printed_job_runs_in_a_clean_worker(self):
        submitter = self.home.parent / "submitter"
        launcher = submitter / ".local/bin/t9k-run-job"
        launcher.parent.mkdir(parents=True)
        shutil.copyfile(LAUNCHER, launcher)
        launcher.chmod(0o755)
        preview = example("Prepare and submit").replace(
            "/t9k/mnt/joey/project", str(self.project)
        )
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

    def run_worker(self, command, cwd, expected=0):
        run = subprocess.run(
            command,
            env={
                "HOME": str(self.home),
                "PATH": "/usr/bin:/bin",
                "JOB_ROOT": str(self.project),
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

    def test_wrong_workdir_missing_input_and_missing_runtime_stop_before_output(self):
        out = self.project / "runs/new"
        command = ["bash", self.script, self.input, out]
        self.run_worker(command, self.home, expected=1)
        self.run_worker(
            ["bash", self.script, self.project / "absent", out],
            self.project,
            expected=1,
        )
        (self.project / ".venv").rename(self.project / "unmounted")
        self.run_worker(command, self.project, expected=1)
        self.assertFalse(out.exists())
