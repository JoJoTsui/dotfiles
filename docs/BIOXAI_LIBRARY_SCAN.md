# BIOxAI high-performance additions

Evidence reviewed through **2026-12-17**. This focused report adds four
libraries to the [BIOxAI tool guide](../deployment/agent-payload/BIOXAI.md) and
[model guide](../deployment/agent-payload/BIOXAI_MODELS.md): `cyvcf2`,
`minibwa`, `moscot`, and `Unsloth`.

The transformer scope here is **high-performance model design and training, not
inference serving**. Inference-only runtimes and the broader candidates from an
earlier scan are intentionally left out so the guidance stays focused on the
genomics, single-cell, and training workflows this repository uses.

Recommendations below are routing choices to validate on the intended data.
Documented capabilities, maintainer benchmarks, and release activity do not
establish local throughput or scientific quality. No packages were installed and
no runtime benchmarks were run for this review. Managed pins in
`deployment/kdense/` and `deployment/skills.lock.tsv` remain compatibility
baselines; this report does not instruct upgrades.

## Summary

| Library | Area | Route | Key boundary | Evidence |
| --- | --- | --- | --- | --- |
| **minibwa** | Genomics: short-read alignment | Successor of bwa-mem for short and accurate long reads; Hi-C and directional bisulfite modes. | No spliced or noisy long-read alignment, no alternate haplotypes, and output is not identical to bwa-mem. | 0.7 (r421), 2026-08-07; commits 2026-10-30. |
| **cyvcf2** | Genomics: variant parsing | Fast Python VCF/BCF parsing and region queries over HTSlib. | Copy NumPy fields before the variant object is released; compare tag and multi-allelic semantics with pysam/bcftools. | 0.35.1, 2026-11-27; commits 2026-12-16. |
| **moscot** | Single-cell: optimal transport | Multi-omic single-cell optimal transport for mapping, alignment and trajectory inference on OTT-JAX. | Pin the JAX/OTT stack together; verify cost matrices, sparsification and donor splits against a baseline. | 0.5.3, 2026-11-25; commits 2026-10-14. |
| **Unsloth** | Transformers: fine-tuning | Memory-efficient, faster fine-tuning and reinforcement learning for supported transformer models. | Verify model support, GPU/precision requirements and loss/eval parity against Transformers + PEFT; training only. | 2026.12.9, 2026-12-15; commits 2026-12-17. |

## Genomics

### minibwa

**Documented capability.** `minibwa` is the successor of bwa-mem for short-read
alignment and a hybrid of bwa-mem and minimap2: it indexes the genome with a
BWT, finds variable-length seeds like bwa-mem, and uses minimap2-style chaining
and SIMD nucleotide alignment. The project reports more than 3× faster runs than
original bwa-mem and 2× faster than bwa-mem2 at comparable accuracy. It supports
paired and single-end reads, accurate long reads, Hi-C (`--hic`) and directional
bisulfite sequencing (`--meth`, with a `--meth` index). The index writes
`.l2b` and `.mbw` files; `minibwa index` uses roughly 18N RAM for a genome of
size N unless `-l` trades memory for speed. [Repository](https://github.com/lh3/minibwa),
[preprint](https://arxiv.org/abs/2606.15357)

**Boundaries and checks.** Use for short reads and accurate long reads where
bwa-mem semantics are the baseline. It does not support spliced alignment,
noisy long reads, undirectional bisulfite data or alternate haplotypes, and is
not tuned for long contigs. The legacy `mem` subcommand ignores many bwa-mem
options and does not produce identical output, so compare SAM/PAF records,
flags, CIGAR, tags and pairing on a real slice instead of assuming drop-in
parity. It needs SSE4.2 on x86 or NEON on ARM plus zlib. The code is MIT, but
the default build compiles GPL'd `bwtgen` for low-memory BWT construction, which
makes the resulting binary GPL'd; use `make gpl=0` or the Apache2 branch when
distributing a non-GPL binary. [Usage and limitations](https://github.com/lh3/minibwa#readme)

**Python bindings.** The separate `minibwa` PyPI package (0.1.7, 2026-07-31)
wraps a Rust crate through PyO3, releases the GIL during alignment, and exposes
`Index.build`/`load`, `map`, `map_pair`, `map_many` and bisulfite modes. Pin it
separately from the CLI and verify index compatibility. [PyPI](https://pypi.org/project/minibwa/),
[bindings repository](https://github.com/fg-labs/minibwa-bindings)

### cyvcf2

**Documented capability.** `cyvcf2` is a Cython wrapper around HTSlib for fast
VCF and BCF parsing, including region queries and NumPy arrays for genotype
fields. It targets Python variant loops where per-record pysam object overhead or
a bcftools subprocess is the bottleneck. [PyPI](https://pypi.org/project/cyvcf2/),
[docs](https://brentp.github.io/cyvcf2/)

**Boundaries and checks.** Arrays such as `gt_ref_depths` are views backed by C
data and become invalid when the variant object goes out of scope; copy them
with `np.array(...)` to persist. Compare INFO/FORMAT/tag handling, missing
values, multi-allelic records and region-query semantics with pysam or bcftools
on a fixture. Requires Python >= 3.9 and HTSlib >= 1.10; wheels bundle HTSlib,
while source builds need a C compiler and HTSlib dependencies. [Repository](https://github.com/brentp/cyvcf2)

## Single-cell

### moscot

**Documented capability.** `moscot` is a multi-omic single-cell optimal
transport framework powered by OTT-JAX. Its documented applications include
trajectory inference with spatial or lineage information, mapping cells to
spatial organisation, aligning spatial transcriptomics slides, translating
modalities and prototyping new OT models. OTT-JAX provides JIT compilation, GPU
acceleration, automatic differentiation and linear-memory OT solvers.
[Repository](https://github.com/theislab/moscot), [docs](https://moscot.readthedocs.io)

**Boundaries and checks.** Use for OT-based mapping and alignment where a
probabilistic model (scvi-tools) or a simple baseline is not the right tool.
Version 0.5.3 requires Python >= 3.11, JAX >= 0.6.1 and ott-jax >= 0.6.0 (with
Flax, Optax and Diffrax). Pin the JAX stack together and record device
placement, cost matrices, solver and sparsification mode; 0.5.3 includes
`mode="mass"` sparsification changes, so compare results across versions.
Validate on donor-disjoint splits against scvi-tools and a simple baseline, and
record whether the run is CPU or GPU. [PyPI](https://pypi.org/project/moscot/)

## Transformers and deep learning: design and training

The scope is model architecture, training and fine-tuning. Attention-kernel
checks already in the tool guide still apply: start with PyTorch SDPA, and add a
separate FlashAttention build only after checking the GPU, driver, PyTorch and
dtype. Inference serving is out of scope for this report.

### Unsloth

**Documented capability.** `Unsloth` provides faster training, reinforcement
learning and fine-tuning for transformer models; the package description claims
2–5× faster training. It is intended for memory-efficient fine-tuning of
supported model families. [Repository](https://github.com/unslothai/unsloth),
[PyPI](https://pypi.org/project/unsloth/)

**Boundaries and checks.** Use it as a fine-tuning route, not as an inference
stack. Verify that the target architecture is supported, match the GPU, driver,
CUDA and dtype, and pin the date-based release (2026.12.9 here). Compare loss
curves and held-out evaluation against Transformers Trainer with PEFT on
identical grouped splits; do not assume adapter, task-head, full fine-tuning
and Unsloth all behave identically. The speedup claim is a maintainer claim, not
a local benchmark. [Docs](https://unsloth.ai/docs)

## Maintenance evidence at the cutoff

| Project | Release or activity reviewed | Routing implication |
| --- | --- | --- |
| minibwa | 0.7 (r421), 2026-08-07; default-branch commit 2026-10-30. | Active; young successor with explicit mode limits and a license choice at build time. |
| cyvcf2 | 0.35.1, 2026-11-27; default-branch commit 2026-12-16. | Active and stable interface. |
| moscot | 0.5.3, 2026-11-25; default-branch commit 2026-10-14. | Active; JAX/OTT dependency coupling. |
| Unsloth | 2026.12.9, 2026-12-15; default-branch commit 2026-12-17. | Very active; pin date-based releases. |

## Unresolved questions

- Does `minibwa` reproduce the current aligner's records, flags, pairing and
  tags closely enough on the target read set, and how do index build time,
  mapping time and peak memory compare end to end? Which reference (without
  alternate contigs) is required?
- Which license path is acceptable for distributing a `minibwa` binary in this
  environment: the default GPL build, `make gpl=0`, or the Apache2 branch?
- Do the `minibwa` Python bindings match the CLI version and index format used
  by the project, and is the PyO3 wrapper maintained in step with upstream?
- How does `cyvcf2` compare with pysam and bcftools on the project's VCF/BCF
  fixtures, especially multi-allelic records, missing values and INFO/FORMAT
  fields?
- Which `moscot` solver, cost matrix and sparsification mode fit the intended
  atlas, and how much GPU memory does the OTT-JAX path need? Does its JAX pin
  conflict with other JAX-based tools in the same environment?
- Does `Unsloth` support the target model architecture and precision, and does
  its fine-tuning match Transformers + PEFT on identical splits and seeds?
