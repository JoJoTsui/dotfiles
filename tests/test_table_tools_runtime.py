"""Opt-in, offline checks of the standalone table and document tools."""

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = os.environ.get("DOTFILES_TEST_TABLE_VENVS", "")
EXTRACT = Path(__file__).resolve().parents[1] / "deployment/kdense/extract_markdown.py"


@unittest.skipUnless(ROOT, "set DOTFILES_TEST_TABLE_VENVS to the installed venv root")
class TableToolsTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)

    def invoke(self, profile, *args, success=True):
        python = Path(ROOT).absolute() / f"kdense-{profile}/bin/python"
        result = subprocess.run(
            [python, "-IB", *args],
            cwd=self.home,
            env={
                "HOME": str(self.home),
                "PATH": os.defpath,
                "POLARS_MAX_THREADS": "2",
                "RAYON_NUM_THREADS": "2",
                "TOKIO_WORKER_THREADS": "2",
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_polars_streaming_aggregate(self):
        (self.home / "counts.csv").write_text("batch,n\na,4\nb,7\na,9\n")
        self.invoke(
            "polars",
            "-c",
            textwrap.dedent("""
                import polars as pl
                rows = (pl.scan_csv("counts.csv").group_by("batch")
                        .agg(pl.len(), pl.col("n").sum()).sort("batch")
                        .collect(engine="streaming").rows())
                assert rows == [("a", 2, 13), ("b", 1, 7)], rows
            """),
        )

    def test_perspective_filtered_pivot(self):
        self.invoke(
            "perspective",
            "-c",
            textwrap.dedent("""
                import perspective
                perspective.set_num_cpus(2)
                table = perspective.table({"batch": ["a", "b", "a"], "n": [4, 7, 9]})
                view = table.view(group_by=["batch"], columns=["n"], filter=[["n", ">", 4]])
                rows = view.to_records()
                view.delete()
                table.delete()
                assert len(rows) == 3, rows
                assert {tuple(r["__ROW_PATH__"]): r["n"] for r in rows} == {
                    (): 16, ("a",): 9, ("b",): 7
                }, rows
            """),
        )

    def test_xberg_preserves_table_values(self):
        report = self.home / "local report.html"
        report.write_text(
            "<html><body><table><tr><th>batch</th><th>change</th></tr>"
            "<tr><td>A</td><td>-0.025</td></tr>"
            "<tr><td>B</td><td>&lt;0.05</td></tr></table></body></html>"
        )
        output = self.invoke("xberg", EXTRACT, report).stdout
        rows = [
            [cell.strip() for cell in line.strip("|").split("|")]
            for line in output.splitlines()
            if line.startswith("|")
        ]
        self.assertEqual(rows[0], ["batch", "change"])
        self.assertEqual(rows[2:], [["A", "-0.025"], ["B", "<0.05"]])

    def test_xberg_rejects_empty_or_missing_documents(self):
        (self.home / "empty.html").touch()
        for name in ("empty.html", "missing.html"):
            with self.subTest(name=name):
                result = self.invoke("xberg", EXTRACT, name, success=False)
                self.assertEqual(result.stdout, "")
                self.assertIn(name, result.stderr)
