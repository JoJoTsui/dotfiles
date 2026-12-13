"""Opt-in, offline checks against the four installed BIOxAI environments."""

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = os.environ.get("DOTFILES_TEST_BIOXAI_VENVS")


@unittest.skipUnless(ROOT, "set DOTFILES_TEST_BIOXAI_VENVS to the installed venv root")
class BioXaiRuntimeTests(unittest.TestCase):
    def exercise(self, profile, code):
        python = Path(os.environ["DOTFILES_TEST_BIOXAI_VENVS"]).absolute() / (
            f"kdense-{profile}/bin/python"
        )
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run(
                [python, "-IB", "-c", textwrap.dedent(code)],
                cwd=home,
                env={
                    "PATH": os.defpath,
                    "HOME": home,
                    "MPLBACKEND": "Agg",
                    "HF_HUB_OFFLINE": "1",
                    "OMP_NUM_THREADS": "2",
                    "OPENBLAS_NUM_THREADS": "2",
                    "NUMBA_NUM_THREADS": "2",
                    "POLARS_MAX_THREADS": "2",
                    "RAYON_NUM_THREADS": "2",
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_half_open_bed_intervals(self):
        self.exercise(
            "intervals",
            r"""
            from pathlib import Path
            import polars_bio as pb

            Path("a.bed").write_text("chr1\t0\t10\nchr1\t10\t20\n")
            Path("b.bed").write_text("chr1\t7\t10\n")
            a = pb.read_bed("a.bed", use_zero_based=True)
            b = pb.read_bed("b.bed", use_zero_based=True)
            hits = pb.overlap(a, b).collect()
            assert hits.height == 1 and hits["start_1"][0] == 0, hits
            """,
        )

    def test_static_and_interactive_figures(self):
        self.exercise(
            "figures",
            """
            from xml.etree import ElementTree
            import polars as pl
            import seaborn as sns

            frame = pl.DataFrame({"x": [1, 2], "y": [3, 4]})
            chart = frame.plot.point(x="x:Q", y="y:Q").to_dict()
            assert chart["encoding"]["y"]["field"] == "y"
            axes = sns.scatterplot(data=frame.to_dict(as_series=False), x="x", y="y")
            axes.figure.savefig("figure.svg")
            svg = ElementTree.parse("figure.svg")
            assert len(svg.findall(".//{*}g[@id='PathCollection_1']//{*}use")) == frame.height
            """,
        )

    def test_cpu_attention_matches_eager(self):
        self.exercise(
            "transformers",
            """
            import torch
            from transformers import BertConfig, BertModel

            assert torch.version.cuda is None and torch.version.hip is None
            torch.manual_seed(0)
            config = BertConfig(vocab_size=20, hidden_size=16, num_hidden_layers=1,
                                num_attention_heads=2, intermediate_size=32)
            model = BertModel(config).eval()
            inputs = torch.tensor([[1, 2, 3, 0]])
            mask = inputs.ne(0).long()
            def evaluate(backend):
                model.set_attn_implementation(backend)
                assert model.config._attn_implementation == backend
                model.zero_grad()
                output = model(inputs, attention_mask=mask).last_hidden_state
                output[..., 0].sum().backward()
                grad = model.get_input_embeddings().weight.grad
                assert torch.isfinite(grad).all() and grad.abs().sum() > 0
                return output.detach(), grad

            torch.testing.assert_close(evaluate("sdpa"), evaluate("eager"))
            """,
        )

    def test_accessibility_matrix_round_trip(self):
        self.exercise(
            "atac",
            """
            import anndata
            import numpy as np
            import snapatac2 as snap
            from scipy.sparse import csr_matrix

            matrix = csr_matrix([[0, 2, 1], [1, 0, 0]], dtype=np.float32)
            cells = anndata.AnnData(matrix)
            cells.obs_names = ["a", "b"]
            cells.write_h5ad("cells.h5ad")
            restored = snap.read("cells.h5ad", backed=None)
            assert list(restored.obs_names) == ["a", "b"]
            np.testing.assert_array_equal(restored.X.toarray(), matrix.toarray())
            """,
        )
