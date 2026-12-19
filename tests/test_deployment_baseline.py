"""The benchmark records comparable samples through public bootstrap."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from pins import agent_pins, common_pin


SOURCE = Path(__file__).resolve().parents[1]


class DeploymentBaselineTests(unittest.TestCase):
    def test_toolchain_assisted_benchmark_captures_repeatable_workloads(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("benchmark fixture requires Chezmoi")
        with tempfile.TemporaryDirectory(prefix="dotfiles-benchmark-test-") as temporary:
            root = Path(temporary).resolve()
            bun = root / "bun"
            pins = agent_pins()
            launchers = {name: (record["commands"].split(","), record["version"])
                         for name, record in pins.items()}
            bun.write_text(
                f"#!{sys.executable}\n"
                "import os, sys\nfrom pathlib import Path\n"
                "if sys.argv[1:] == ['--version']:\n"
                f"    print({common_pin('bun')!r}); raise SystemExit\n"
                "if len(sys.argv) > 1 and Path(sys.argv[1]).is_file():\n"
                "    os.execv(sys.argv[1], sys.argv[1:])\n"
                "if '--cwd' in sys.argv:\n"
                "    project = Path(sys.argv[sys.argv.index('--cwd') + 1])\n"
                f"    commands, version = {launchers!r}[project.name]\n"
                "    directory = project / 'node_modules/.bin'\n"
                "    directory.mkdir(parents=True, exist_ok=True)\n"
                "    for command in commands:\n"
                "        launcher = directory / command\n"
                "        launcher.write_text('#!/bin/sh\\necho ' + version + '\\n')\n"
                "        launcher.chmod(0o755)\n"
            )
            bun.chmod(0o755)
            node = root / "node"
            node.write_text(f"#!/bin/sh\necho v{common_pin('nodejs')}\n")
            node.chmod(0o755)
            report = root / "report"
            execution = "native-macos" if sys.platform == "darwin" else "native-linux"
            result = subprocess.run(
                [sys.executable, str(SOURCE / "tests/deployment_baseline.py"),
                 "--execution", execution, "--samples", "1", "--report", str(report),
                 "--chezmoi", chezmoi, "--bun", str(bun), "--node", str(node)],
                cwd=SOURCE, capture_output=True, text=True, timeout=120,
            )
            baseline = report / "baseline.json"
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr +
                             (baseline.read_text() if baseline.exists() else ""))
            data = json.loads(baseline.read_text())
            self.assertEqual(data["scope"], "toolchain-assisted agents-only")
            self.assertEqual(set(data["workloads"]), {"fresh", "reapply", "single-agent"})
            for name, samples in data["workloads"].items():
                sample, = samples
                plan = json.loads((report / f"001-{name}-plan.json").read_text())
                self.assertEqual(sample["status"], "passed")
                self.assertGreater(sample["time_to_usable_seconds"], 0)
                self.assertEqual(sample["diagnostics"]["exit_code"], 0)
                self.assertEqual(sample["started_steps"], plan["steps"])
                self.assertIn("install-agents", sample["started_steps"])
                self.assertEqual(sample["observed_agent"]["version"], pins["pi"]["version"])
                self.assertIn("observed_retry_lines", sample["traffic_observations"])
            self.assertGreater(data["workloads"]["fresh"][0]["owned_mutations"]["added"], 0)
            self.assertEqual(data["workloads"]["reapply"][0]["owned_mutations"]["added"], 0)


if __name__ == "__main__":
    unittest.main()
