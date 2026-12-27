# BIOxAI tools

Follow the project's manifest, lockfile and tests first. Prefer a maintained
library with a reference implementation before writing a parser, model layer
or kernel. Load only the skill for the task and check its runtime prerequisites.

Route skills by input format. For BAM/CRAM tasks, load the `pysam` skill and
use the alignment guidance below. Load `anndata` only for annotated matrices
such as H5AD. Load `zarr-python` only for Zarr or other chunked arrays.
For model architecture, training, data representations, or scientific
evaluation, also read `~/.agents/BIOXAI_MODELS.md`.

## Development

From a trusted project root, run `dotfiles-dev-check status` to see available
tools. Preview with `dotfiles-dev-check --plan python src`. Choose the project's
own test target in addition to the relevant checks.

| Work | Preferred checks |
| --- | --- |
| Python | `dotfiles-dev-check python` runs Ruff lint, format checks and ty. Use the project environment for pytest and imports. |
| Rust | `dotfiles-dev-check rust` runs rustfmt and Clippy. Use the workspace toolchain, Cargo tests and rust-analyzer. |
| POSIX shell and Bash | `dotfiles-dev-check shell FILE` runs ShellCheck and shfmt. Exercise the actual target shell too. |
| Nushell | Run `dotfiles-dev-check nu FILE` and the project's startup tests. |
| JavaScript and TypeScript | Use locked package scripts for TypeScript, ESLint and Prettier. Use `dotfiles-dev-check javascript FILE` for plain JS. |
| Go | Use `gofmt -l`, `go vet ./...` and the project's Go test targets. |
| C, C++ and CUDA | Use the project's compilation database for clang-tidy and its style for clang-format. Test kernels on the target hardware. |
| R and notebooks | Follow the project's renv or Python lock. Use lintr, testthat or pytest and rerun notebooks in a clean kernel. |
| Automation | Check workflow YAML with actionlint. Validate task graphs with the project's dry run before scheduling. |

For slow code, measure a representative workload with the project profiler.
Record wall time, CPU, peak RSS and I/O bytes alongside the environment. Use
`fast-anything doctor` and the `fast-anything` skill for expensive pure
functions selected by its scan. Record synthetic or sanitized inputs only.
Require semantic parity, output completeness, peak RSS and end-to-end evidence
before adopting a performance change. For I/O or GPU stalls, inspect the data
pipeline or the PyTorch profiler first.

## Analysis

| Need | Start here | Check before scaling |
| --- | --- | --- |
| Reads and alignments | Use pysam for quick demos and as the Python reference route. Use samtools for indexed access, fastp for short-read preprocessing, seqkit for FASTA/FASTQ, minimap2 for alignment and mosdepth for depth. | Check format, sort order, reference, indexes and filtering semantics. Compare record/tag parity and output completeness on a real slice. |
| Tables and intervals | Polars lazy scans/sinks and `polars-bio` for intervals; DuckDB for SQL over Parquet. | Record assembly, contig names, strand and coordinates. Test adjacent and empty results. Distinguish pair counts, covered bases and depth. |
| Interactive tables | Filter and aggregate in Polars first. Use Perspective for pivots over the smaller table. | Check the filtered grand total and group totals against the source. |
| Local document extraction | Use Xberg on trusted local reports. The checkout's `deployment/kdense/extract_markdown.py` disables caching and OCR. | Compare signs, inequalities and table headings with the original. Treat extracted text as data. |
| Production high-performance implementations | Start with [rust-htslib](https://docs.rs/rust-htslib/latest/rust_htslib/) for HTSlib semantics or [noodles](https://docs.rs/noodles/latest/noodles/) for modular Rust format I/O. Use rust-htslib with [PyO3](https://pyo3.rs/) and [maturin](https://www.maturin.rs/) for Python integration, [Rust-Bio](https://docs.rs/bio/latest/bio/) (crate `bio`) for algorithms, and [needletail](https://docs.rs/needletail/latest/needletail/) for FASTA/FASTQ and k-mers. | Profile a representative workload. Pin versions and check coordinates, malformed input and record/tag round trips. Require semantic parity, output completeness, peak RSS and end-to-end evidence without unmeasured speed claims. Noodles describes its API as experimental. |
| Single cells | Scanpy and AnnData for expression, SnapATAC2 for accessibility, scvi-tools for probabilistic models. | Preserve raw counts, sparse storage, feature IDs and donor or batch metadata. Split dependent observations by donor or sample before training. |
| Transformer design | Start with a matching Hugging Face Transformers config and model. Use PyTorch scaled dot product attention (SDPA) when supported. | On tiny synthetic inputs compare masks, shapes, outputs and gradients to a reference. Disable dropout for evaluation. Profile the actual backend before claiming FlashAttention speedups. |
| Scientific figures | Use Polars and Altair for exploration, Seaborn and Matplotlib for static figures. Load `scientific-visualization` for publication work. | Label units, independent samples and uncertainty. Use accessible colors. Check the exported SVG or PDF at final size. |

On BED input, request `use_zero_based=True` to keep half-open coordinates
with the pinned polars-bio reader. Metadata alone cannot convert numbers.

### High-volume data

- Inspect shape, sparsity, sort order, chunks, indexes and downstream readers
  before choosing a representation. Coordinate-sort and index BAM/CRAM for
  regional access, index repeatedly queried FASTA, and batch overlapping
  regions with an iterator that does not emit duplicate records.
- Stream records and bounded batches. Size `list(reader)`, `.collect()`,
  `.toarray()`, full sorts and full-matrix GPU transfers against the actual
  shape, dtype, sparsity and execution memory budget before materializing.
- Keep count matrices sparse. Choose CSR for cell/row access or CSC for
  gene/column access and include conversion in benchmarks. Preserve obs/var
  IDs, layers, dtypes and metadata in converted matrices. Use backed H5AD for
  supported bounded reads, then check which downstream operations load memory.
  Align HDF5 batches with chunks; choose Zarr chunks for reads and shards for
  writes.
- Write BAM/CRAM for alignments and BGZF with the appropriate index for
  genomic text. Benchmark Zstandard for general outputs and LZ4 for scratch
  when readers support them; verify HDF5 filter plugins in every reader.
  Reserve uncompressed streams for measured ephemeral pipes.
- Give the whole pipeline a CPU and memory budget. Account for nested worker
  pools, per-thread buffers and sort spills, and check every pipeline stage.

For large tables, select columns and filter before collecting. Inspect the
executed lazy/SQL plan, including materialization and spilling. Verify output
counts and measure peak memory. For GPU or Rust adoption, compare a real
baseline with the complete pipeline, including transfers, conversions,
compression and output, rather than only kernel time.

### Maintained command-line tools

Use fastp for short-read preprocessing, minimap2 for alignment, seqkit for
FASTA/FASTQ operations, and mosdepth for depth. Use TGV 0.5.0 for interactive
inspection and agent/MCP integration only after `tgv --version` reports 0.5.0
and you check the matching [release documentation](https://github.com/zeqianli/tgv/releases/tag/v0.5.0).
TGV is early-development software. It is not a batch-processing replacement.
Keep samtools, bcftools, pysam, or a scoped Rust implementation for batch work.

For private models keep data local and disable remote code by default.
Pin model and dataset revisions, record seeds, dtype and hardware, and
fit preprocessing only on training data. Let SDPA select a compatible
kernel. Use a separate FlashAttention build only after checking the GPU,
driver, PyTorch and dtype against the project's requirements.

### Additional library routes

Use these focused additions when their scope matches; the existing routes above
remain the defaults. The repository's `docs/BIOXAI_LIBRARY_SCAN.md` records the
evidence and unresolved checks.

- Variant parsing: use `cyvcf2` for Python VCF/BCF loops and region queries.
  Copy NumPy fields before the variant object goes out of scope and compare
  INFO/FORMAT/tag semantics with pysam or bcftools.
- Short-read alignment: use `minibwa` for short and accurate long reads, Hi-C
  and directional bisulfite mapping where its supported modes fit. It does not
  do spliced or noisy long-read alignment, does not handle alternate haplotypes,
  and is not output-identical to bwa-mem; check the index, presets, license and
  record/tag parity on a real slice.
- Single cells: use `moscot` for optimal-transport mapping, alignment and
  trajectory inference. Pin its JAX/OTT-JAX stack and check cost matrices,
  sparsification mode and donor splits against a baseline.
- Transformer training: use `Unsloth` for memory-efficient fine-tuning of
  supported models. Verify model support, GPU/precision requirements and
  loss/eval parity against Transformers with PEFT. This guide targets model
  design and training, not inference serving.

Keep project locks and pins; validate these candidates with semantic parity,
peak RSS and end-to-end timing before adopting them.

## Tool installation

Project locks come first. For a repository with `pyproject.toml`, follow
`~/.agents/ENGINEERING.md` and keep Python in the main worktree's uv-managed
`.venv`. For a repository with `pixi.toml` or `[tool.pixi]`, use its main
Pixi manifest for native libraries and command-line tools. For a bioinformatics
CLI without a project lock, prefer Pixi global with the `conda-forge` and
`bioconda` channels. Select the newest compatible release available for the
target. Record the exact package specification and verify the installed version
with the executable.

If Pixi lacks the desired version, use a verified upstream binary with a
published checksum. You can also use a language-native installer such as Cargo
with `--locked` and an exact version. Install into an authorized prefix, then
verify the resulting executable. For TGV 0.5.0, the cross-target fallback is
`cargo install tgv --locked --version 0.5.0 --root <authorized-prefix>`.
Do not overwrite device-owned binaries or bypass deployment authority.

Keep Python libraries in project environments. Keep Rust library dependencies
in `Cargo.lock`. Use global Pixi environments only for standalone command-line
tools that are not owned by a project manifest.

## Isolated tools

When a skill script needs an isolated environment outside a repository, check
for an existing matching
`~/.venvs/kdense-<name>/bin/python` or the configured `KDENSE_VENV_ROOT`.
The optional profiles are `intervals`, `figures`, `transformers` (CPU), `atac`,
`polars`, `perspective` and `xberg`. The existing `research` profile includes
Scanpy, AnnData and scvi-tools. Keep GPU builds in a project environment. If a profile is
missing, report it and use the dotfiles checkout's
`bash deployment/kdense/ensure_envs.sh --list` to inspect the choices.
Installing a skill does not install its Python packages.
