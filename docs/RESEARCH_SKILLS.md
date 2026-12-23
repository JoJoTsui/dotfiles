# Research analysis skills (filtered K-Dense subset)

The shared skill tree carries a deliberately small slice of
[K-Dense scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills):
24 skills out of 177, selected for four research axes. The other 153 stay out of
discovery on purpose — a package-level skill that never matches the user's work
still competes for selection on every task.

## Selection

| Axis | Skills |
| --- | --- |
| Single-cell | `scanpy`, `anndata`, `scvi-tools`, `cellxgene-census`, `scvelo`, `arboreto` |
| Variant calling and interpretation | `pysam`, `gtars`, `genomic-coordinates`, `alphagenome`, `genomic-intelligence`, `folklore-variant-evidence`, `gget`, `pacsomatic` |
| Bioinformatics × AI/deep learning | `scvi-tools`, `alphagenome`, `genomic-intelligence`, `pytorch-lightning`, `shap` |
| Bio × AI default set (`bioxai`) | `transformers`, `hugging-science`, `zarr-python`, `polars-bio`, `scientific-visualization`, `optimize-for-gpu`, `lamindb` |
| Local literature | `pyzotero` |

`scvi-tools` serves single-cell and deep learning at once: it is the probabilistic
model layer over AnnData. `pytorch-lightning` and `shap` are the framework and
attribution layer for models the user writes; they are not domain skills.

`pacsomatic` is the only calling-adjacent skill. It prepares and launches the
nf-core/pacsomatic tumor-normal workflow from unaligned BAMs; it is not a caller
and needs Nextflow, Java, and a container runtime outside the skill layer.

`pyzotero` is the library-access layer: Zotero items, collections, tags, and
attachments. Reference validation, citation formatting, and the citation gate
stay with the academic research skills.

`bioxai` names the group in this guide. For model architecture, training, data
representations, and scientific evaluation, follow the scoped
[model-development guide](../deployment/agent-payload/BIOXAI_MODELS.md).
Use individual skill names for catalog selection: `transformers` for Hub models
and fine-tuning, `hugging-science` for scientific dataset/model discovery,
`zarr-python` for chunked training tensors,
`polars-bio` for coordinate-aware genomic frames, `scientific-visualization` for
publication figures, `optimize-for-gpu` for moving numerical work onto the GPU,
and `lamindb` for dataset and model lineage. Installing instructions does not
install Python packages. Prefer the project's lockfile when it has one.
For standalone work, choose a matching [environment](#environments).
These environments contain Python libraries. For bioinformatics CLIs, follow
project locks first, then Pixi global with the newest compatible release. Use
a verified upstream binary or an exact locked language-native installation in
an authorized prefix when Pixi lags. See the [CLI installation policy](HIGH_PERFORMANCE_BIOINFORMATICS.md#cli-pins-and-installation).
Keep Rust library dependencies in the project's `Cargo.lock`.
Focused library additions beyond the skill catalog are reviewed in
[BIOXAI_LIBRARY_SCAN.md](BIOXAI_LIBRARY_SCAN.md).

Not selected, on purpose: `deepchem` (chemistry/ADMET), `tiledbvcf` (variant
storage), `pathogen-variant-surveillance` (viral epidemiology), `geniml`
(BED-interval embeddings), and the general literature/writing skills
(`literature-review`, `peer-review`, `scientific-writing`, `citation-management`,
`scholar-evaluation`, `paper-lookup`) that duplicate the academic research
skills. Duplicate function is what makes a unified loader route unpredictably.

The catalog pins one commit for all 24 rows. `deployment/skills.tsv` names
`main` and `deployment/skills.lock.tsv` holds the reviewed commit, so an update
is a deliberate lock refresh, not a moving target. The reviewed snapshot is
`c21d13b3cc2894680229ba9959a53281acb9200e` (2026-11-23).

`deployment/skill-budget-exceptions.tsv` records the 20 upstream descriptions
above the 240-character budget, with their measured values and the reason the
bytes are not rewritten.

## Environments

From the checkout on a Unix host with Python 3 and `uv`, request only the
profiles you need. Bootstrap and reboot preparation never install these environments.
These are skill-owned standalone environments. They do not replace a
repository's uv-managed `.venv` or its Pixi manifest. With no options the
[helper](../deployment/kdense/ensure_envs.sh) retains its
original selection of `research,scvelo,arboreto`. The four other profiles are
opt-in. Each uses an independent `~/.venvs/kdense-<name>` directory.

| Name | Python | Direct requirements | Use |
| --- | --- | --- | --- |
| `research` | 3.13 | [core](../deployment/kdense/requirements-core.txt) | Scanpy, AnnData, scvi-tools, Lightning and related analysis tools |
| `scvelo` | 3.13 | [velocity](../deployment/kdense/requirements-velocity.txt) | scVelo with its compatible pandas and NumPy |
| `arboreto` | 3.11 | [grn](../deployment/kdense/requirements-grn.txt) | Arboreto with the legacy Dask backend |
| `intervals` | 3.13 | [intervals](../deployment/kdense/requirements-intervals.txt) | Polars and [polars-bio](https://pypi.org/project/polars-bio/0.36.0/) with compatible Arrow and DataFusion |
| `figures` | 3.13 | [figures](../deployment/kdense/requirements-figures.txt) | Matplotlib and Seaborn for static figures, Polars and Altair for interactive charts |
| `transformers` | 3.11 | [transformers](../deployment/kdense/requirements-transformers.txt) | CPU PyTorch and [Transformers](https://pypi.org/project/transformers/5.18.0/) for local model design |
| `atac` | 3.13 | [atac](../deployment/kdense/requirements-atac.txt) | [SnapATAC2](https://pypi.org/project/snapatac2/2.10.0/) with its own AnnData and Arrow dependencies |

List profiles and check the existing installation without provisioning anything.
The check returns a nonzero status when any selected profile needs attention.

```bash
bash deployment/kdense/ensure_envs.sh --list
bash deployment/kdense/ensure_envs.sh --check --only intervals,figures
```

To provision or repair just those two profiles after reviewing the selection,
omit `--check`. Use their interpreters directly.

```bash
bash deployment/kdense/ensure_envs.sh --only intervals,figures
~/.venvs/kdense-intervals/bin/python -c 'import polars_bio, polars'
~/.venvs/kdense-figures/bin/python -c 'import seaborn, altair'
```

Set `KDENSE_VENV_ROOT` to change the parent directory or `UV` to select the
uv executable. Each run checks the interpreter, direct package versions,
dependency consistency and imports. A current environment skips installation.
A broken import with intact metadata triggers a reinstall of the selected
stack. An unexpected interpreter or linked environment stops the install.
Choose a fresh root to keep a pre-existing environment untouched. These files
pin direct dependencies only. Lock the full graph in each research project.

The [mirror profile](MIRRORS.md) keeps TUNA downloads direct. The
`transformers` profile requests the [CPU wheel index](https://docs.astral.sh/uv/guides/integration/pytorch/)
from uv. It refuses to replace CUDA or ROCm builds. Choose a separate
`KDENSE_VENV_ROOT` for CPU experiments if the existing environment uses
an accelerator. The model import probe downloads no weights. Keep GPU
builds in a project environment matched to its drivers.
The `atac` stack can require a C compiler to build MACS3 from source.

With the four optional profiles installed, run the [offline examples](../tests/test_bioxai_runtime.py).
They check half-open BED overlap, Altair and SVG output, masked attention
and gradients against eager PyTorch, and a sparse AnnData round trip through
SnapATAC2. The examples use synthetic data and random model weights.

```bash
DOTFILES_TEST_BIOXAI_VENVS="${KDENSE_VENV_ROOT:-$HOME/.venvs}" \
  python3 -m unittest discover -s tests -p test_bioxai_runtime.py -v
```

For the three original profiles, run each skill's helper with the matching
interpreter.

```bash
~/.venvs/kdense-research/bin/python <skill>/scripts/<script>.py
~/.venvs/kdense-scvelo/bin/python    <skill>/scripts/<script>.py
~/.venvs/kdense-arboreto/bin/python  <skill>/scripts/<script>.py
```

Arboreto needs the legacy Dask dataframe backend selected before import; the
skill's bundled wrapper does it, and the environment check does the same:

```python
import dask
dask.config.set({"dataframe.query-planning": False})  # see requirements-grn.txt
```

Skills that need network or credentials say so in their own `compatibility:`
field: `alphagenome` needs `ALPHAGENOME_API_KEY`, `genomic-intelligence` accepts
`GI_API_KEY` (its demo tier is keyless), `folklore-variant-evidence` uses a
credential-free public MCP endpoint, and `pyzotero` needs a Zotero API key for
private libraries.

## Routing against the academic research skills

Select the standalone writing, review, and screening suite with
`DOTFILES_SKILLS=academic`, or select a skill by name.

The two families are sequential, not alternatives. The analysis skills produce
artifacts — `.h5ad`, VCF/BAM derivatives, effect scores, cohort summaries — and
the academic research skills consume them for methods, results, review, and
submission.

- Analysis request → the package skill. Writing, review, citation, and journal
  fit → the academic research skills, always.
- Evidence about one variant → `folklore-variant-evidence`. Literature synthesis
  on a question → `deep-research`.
- A gene, disease, or Census fact → `gget` or `cellxgene-census`. What the
  literature says about it → the academic research skills.
- Variant effect prediction → `alphagenome` or `genomic-intelligence`; the
  write-up of that prediction → the academic research skills.

## Gaps

No raw read-to-VCF caller is in the catalog. `pacsomatic` launches a calling
workflow but is not a caller. DeepVariant, GATK, bcftools, or scDeepVariant run
outside the skill layer, and their VCF output feeds `pysam`,
`genomic-coordinates`, and `gtars`, then the annotation skills. Clinical-grade
annotation (VEP, ANNOVAR, ClinVar) and custom model research — fine-tuning
single-cell foundation models, designing variant-effect architectures — are also
outside the catalog.

## Changing the subset

Add a row to `deployment/skills.tsv` and refresh the lock with
`python3 deployment/update_skills.py refresh`; the refresh re-resolves every
row, so review the resulting diff before committing. Removing a skill is a
catalog deletion plus a lock refresh. A removed skill's directory is pruned from
each managed root on the next deployment because the inventory records it.

## Software reference

The interval and model profiles use the reviewed package combinations from
the `polars-bio` and `transformers` skills. See Kassis, T., Agarwal, V.,
He, Y., Patel, D., & Brueckner, A. M. (2026).
[Scientific Agent Skills: A Library of Procedural Knowledge for Research Agents](https://doi.org/10.48550/arXiv.2609.00065).
