# BIOxAI tools

Follow the project's manifest, lockfile and tests first. Prefer a maintained
library with a reference implementation before writing a parser, model layer
or kernel. Load only the skill for the task and check its runtime prerequisites.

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
Use `fast-anything doctor` and the `fast-anything` skill for expensive pure
functions. Record synthetic or sanitized inputs only. Verify output parity
and end-to-end timing before enabling a Rust port. For I/O or GPU stalls,
inspect the data pipeline or the PyTorch profiler first.

## Analysis

| Need | Start here | Check before scaling |
| --- | --- | --- |
| Genomic data in Python | Polars lazy scans and `polars-bio` for intervals, pysam for indexed access. | Record assembly, contig names, strand and coordinates. Test adjacent and empty results. Distinguish pair counts, covered bases and depth. |
| Rust bioinformatics | [noodles](https://docs.rs/noodles/latest/noodles/) for format I/O and [Rust-Bio](https://docs.rs/bio/latest/bio/) (crate `bio`) for algorithms. | Check the reader's coordinate types and round-trip a small fixture before replacing an existing reader. |
| Single cells | Scanpy and AnnData for expression, SnapATAC2 for accessibility, scvi-tools for probabilistic models. | Preserve raw counts, sparse storage, feature IDs and donor or batch metadata. Split dependent observations by donor or sample before training. |
| Transformer design | Start with a matching Hugging Face Transformers config and model. Use PyTorch scaled dot product attention (SDPA) when supported. | On tiny synthetic inputs compare masks, shapes, outputs and gradients to a reference. Disable dropout for evaluation. Profile the actual backend before claiming FlashAttention speedups. |
| Scientific figures | Use Polars and Altair for exploration, Seaborn and Matplotlib for static figures. Load `scientific-visualization` for publication work. | Label units, independent samples and uncertainty. Use accessible colors. Check the exported SVG or PDF at final size. |

On BED input, request `use_zero_based=True` to keep half-open coordinates
with the pinned polars-bio reader. Metadata alone cannot convert numbers.
For large tables, select columns and filter before collecting. Verify
output counts and measure peak memory.

For private models keep data local and disable remote code by default.
Pin model and dataset revisions, record seeds, dtype and hardware, and
fit preprocessing only on training data. Let SDPA select a compatible
kernel. Use a separate FlashAttention build only after checking the GPU,
driver, PyTorch and dtype against the project's requirements.

## Isolated tools

When a project lacks an environment, check for an existing matching
`~/.venvs/kdense-<name>/bin/python` or the configured `KDENSE_VENV_ROOT`.
The optional profiles are `intervals`, `figures`, `transformers` (CPU) and
`atac`. The existing `research` profile includes Scanpy, AnnData and
scvi-tools. Keep GPU builds in a project environment. If a profile is
missing, report it and use the dotfiles checkout's
`bash deployment/kdense/ensure_envs.sh --list` to inspect the choices.
Installing a skill does not install its Python packages.
