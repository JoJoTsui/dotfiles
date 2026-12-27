# High-performance bioinformatics

Evidence reviewed through 2026-12-16. This guide covers large
SAM/BAM/CRAM, FASTA/FASTQ, AnnData/H5AD, converted matrices, and high-volume
tabular data. **Facts** have adjacent primary-source citations.
**Recommendations** are choices to validate on the stated workload. A
**maintainer benchmark** is evidence about that project's test setup, not an
expected local speedup. No packages were installed or local benchmarks run for
this review. Focused library additions reviewed on 2026-12-17 are in
[BIOXAI_LIBRARY_SCAN.md](BIOXAI_LIBRARY_SCAN.md).

## Starting point in this repository

The managed skills route single-cell work through Scanpy, AnnData, scvi-tools
and SnapATAC2, and intervals through polars-bio and gtars. Use pysam for quick
BAM/CRAM demos and as the Python reference route. For production
high-performance implementations, start with rust-htslib or noodles. Use
rust-htslib with PyO3 and maturin for Python integration, Rust-Bio for
algorithms, and needletail for FASTA/FASTQ and k-mers. Reserve zarr-python for
Zarr or other chunked arrays, and fast-anything for profiled pure functions.
The [research-skill guide](RESEARCH_SKILLS.md) also explains why
some general-purpose packages are deliberately outside the managed subset.
The default [bio tool bundle](../deployment/bundle-tools.tsv) includes
Aardvark, samtools, bcftools, HTSlib/bgzip, fastp, seqkit, minimap2, mosdepth,
BEDTools, Picard, TGV and vg. The separate `bio-extra` bundle supplies GDC
Client, KMC, Salmon, Sambamba, the DuckDB CLI and managed curl.
Use `duckdb` for SQL over local Parquet files. The common `duckdb-python`
launcher keeps the Python API in a separate environment.
Neither bundle is selected by default; choose `--bundles bio,bio-extra` when
those secondary tools and transport are required. Both target Linux and WSL,
while the K-Dense Python environments are separate opt-in profiles.
[Platform selection](../deployment/bundles.tsv),
[environment guide](RESEARCH_SKILLS.md#environments).

Several managed versions are behind the releases in the maintenance table below,
including polars-bio 0.36.0, gtars 0.10.x, AnnData 0.13.4, Scanpy 1.12.4,
scvi-tools 1.5.1, Polars 1.44.2 and mosdepth 0.3.14. Treat a version update and
its API/dependency changes as a separate tested migration; the older pin does
not make a newer library's feature or benchmark immediately applicable.
[Core requirements](../deployment/kdense/requirements-core.txt),
[interval requirements](../deployment/kdense/requirements-intervals.txt),
[skill lock](../deployment/skills.lock.tsv). The fast-anything package pin is
1.8.1, while the CLI observed during this review reports 3.0.0; verify the
interface and benchmark evidence against the version in each execution
environment rather than silently replacing either one.
[fast-anything provider pin](../deployment/agents/providers.tsv).

### CLI pins and installation

Follow project locks first. For bioinformatics CLIs, prefer Pixi global with
`conda-forge` and `bioconda`. Select the newest compatible release available
for the target, record the exact specification, and verify the installed
executable. If Pixi lacks that release, verify an upstream binary and its
published checksum. Alternatively, use a language-native installer with an
exact version, such as `cargo install tgv --locked --version 0.5.0 --root
<authorized-prefix>`. Verify the resulting executable. Do not overwrite
device-owned binaries or bypass deployment authority. Keep Python libraries in
project environments and Rust library dependencies in `Cargo.lock`.

The catalog adds [fastp 1.4.0](https://github.com/OpenGene/fastp/releases/tag/v1.4.0)
and [minimap2 2.31](https://github.com/lh3/minimap2/releases/tag/v2.31) after
`pixi search --no-config` found both on linux-64 and linux-aarch64. It advances
[gdc-client to 2.7.0](https://github.com/NCI-GDC/gdc-client/releases/tag/2.7.0)
after release-note review found download, timeout, Python, and build changes.
The [curl 8.24.0 changes](https://curl.se/changes.html#8_24_0) remove NTLM and
the OpenSSL common-name fallback. The bio helper uses HTTPS without those
features, so its pin advances from 8.22.0.

The catalog now accepts [aardvark 1.3.0](https://github.com/PacificBiosciences/aardvark/releases/tag/v1.3.0).
Its metadata headers on every TSV output are a breaking format change: migrate
downstream parsers instead of assuming the 1.0.0 output layout. Optional Salmon
advances to 2.13.0 and likewise requires an explicit migration.
[Salmon 2.9.0](https://github.com/COMBINE-lab/salmon/releases/tag/v2.9.0)
requires an index rebuild. [Salmon 2.12.0](https://github.com/COMBINE-lab/salmon/releases/tag/v2.12.0)
removes `--online` and changes default pairing, while [Salmon 2.13.0](https://github.com/COMBINE-lab/salmon/releases/tag/v2.13.0)
changes bootstrap replicates and several option-specific outputs. Review index,
command-line and output compatibility before selecting `bio-extra` for an
existing analysis.

Bioconda and `pixi search` provide TGV 0.3.0, so that Pixi pin remains. The
[TGV 0.5.0 release](https://github.com/zeqianli/tgv/releases/tag/v0.5.0) has a
checksummed Linux x86_64 musl asset and macOS ARM assets, but no Linux ARM
asset. Use the Cargo fallback above across targets. Bioconda mosdepth remains
0.3.14. Follow the installation policy above when [mosdepth 0.3.15](https://github.com/brentp/mosdepth/releases/tag/v0.3.15)
is required.

The 34-environment resolution performed with Pixi 0.83.0 covered the previous
17-environment bio catalog on linux-64 and linux-aarch64. It is historical
evidence, not validation of the current bio/bio-extra split or updated pins.
No Linux executables were installed or run by that check. The revised catalogs
subsequently passed the maintained all-package Pixi resolution across every
declared target profile; that solver result is not executable evidence.

## Priority decisions

| Workload and bottleneck | Start here | Integration and expected value | Benchmark before adoption |
| --- | --- | --- | --- |
| Region-limited BAM/CRAM; repeated full scans | Coordinate-sort and index, then use `samtools view` regions or `pysam.AlignmentFile.fetch`. Use the multi-region iterator for overlapping regions. | Low integration; usually the highest-value change because irrelevant compressed blocks can be skipped instead of scanning the whole file. | Number of regions, bytes read, seeks, wall time, and duplicate records. [samtools view](https://www.htslib.org/doc/samtools-view.html), [samtools index](https://www.htslib.org/doc/samtools-index.html), [pysam API](https://pysam.readthedocs.io/en/stable/api.html#pysam.AlignmentFile.fetch). |
| Whole-file alignment streaming; Python object and I/O overhead | Keep `pysam`/HTSlib, stream records, request only needed CRAM fields, and use compressed binary output. Replace only a profiled hot kernel. | Low integration; avoids a risky format rewrite. | End-to-end time, CPU versus I/O wait, peak RSS, record/tag parity, and output size. |
| Production high-performance alignment or sequence component | Start with `rust-htslib` for HTSlib semantics or `noodles` for modular Rust format I/O. Use rust-htslib with PyO3 and maturin for Python integration, `needletail` for FASTA/FASTQ plus k-mers, and Rust-Bio for algorithms. | Medium integration; valuable for a demonstrated CPU hot path or a new component. | The same real parser/algorithm, allocation rate, malformed-input behavior, format round trips, semantic parity, output completeness, peak RSS, and end-to-end time. |
| FASTQ preprocessing, sequence utilities, alignment | `fastp` for integrated short-read QC/trimming, `seqkit` for FASTA/FASTQ operations, `minimap2` for alignment. | Low integration; use maintained implementations before writing another parser or aligner. | Read-level output parity, memory, compression time, index reuse, and full-pipeline time. |
| Persistent output and exchange size | BGZF for indexed HTS text, BAM/CRAM for alignments, Zstandard for general streams/Parquet/Zarr, LZ4 for latency-sensitive scratch. | Low integration; can reduce storage and I/O, but codec CPU can dominate. | Compressed bytes, write/read time, RSS, downstream compatibility, and total pipeline time. |
| Large H5AD; dense allocation and small repeated reads | Keep sparse AnnData, use backed reads where supported, choose CSR/CSC for the access axis, and batch chunk-aligned I/O. | Low to medium integration; often removes the largest memory spikes without changing format. | `n_obs`, `n_vars`, `nnz`, shape/schema/value parity, chunks read, peak RSS, and read amplification. |
| Remote or repeatedly sliced arrays; many small Zarr objects | AnnData on Zarr v3 with access-aware chunks and shards; consider TileDB-SOMA for corpus-scale shared queries. | Medium to high integration; worthwhile for repeated slicing or shared remote data, not an automatic local-file win. | Remote request count/bytes, write amplification, object count, interoperability, and export time. |
| Scanpy/scvi-tools compute; CPU or GPU underuse | Keep sparse Scanpy operations; use SnapATAC2 for ATAC, scvi-tools for probabilistic models, and rapids-singlecell for supported GPU-heavy steps after profiling. | Medium integration; GPU value appears only when compute savings exceed transfer and fallback costs. | CPU+GPU trace, host/device bytes, GPU memory/utilization, numerical parity, convergence, and epoch-to-end time. |
| Large metadata, interval results, and long tables | Polars lazy scans/sinks or DuckDB SQL over Parquet; Arrow for interchange; polars-bio or gtars for interval-specific work. | Low to medium integration; projection/filter pushdown and spilling reduce avoidable materialization. | Query plan, rows before/after filters, spill bytes, output cardinality, peak RSS, and sink time. |

## Sequence formats and algorithms

### Choose the library by scope

| Choice | Documented capability | Recommendation and integration cost |
| --- | --- | --- |
| **pysam** | `AlignmentFile` reads/writes SAM/BAM/CRAM and opens BAI/CRAI indexes automatically; without an index, random-access `fetch` and `pileup` are disabled. Region strings are 1-based inclusive while `start`/`stop` are 0-based half-open. [API](https://pysam.readthedocs.io/en/stable/api.html#pysam.AlignmentFile) | Use for quick demos and as the Python reference route. Stream records and regions instead of accumulating `AlignedSegment` objects. Compare production implementations against its semantics. |
| **rust-htslib** | High-level Rust access to HTSlib SAM/BAM/CRAM, VCF/BCF, BGZF, FASTA and tabix; indexed `fetch`, pileup, thread pools, and CRAM field selection are exposed. [Crate API](https://docs.rs/rust-htslib/latest/rust_htslib/), [reader API](https://docs.rs/rust-htslib/latest/rust_htslib/bam/trait.Read.html) | Prefer for a production Rust component that must track HTSlib behavior. Use [PyO3](https://pyo3.rs/) and [maturin](https://www.maturin.rs/) for Python integration. A C toolchain is required and the build script builds HTSlib; CRAM compression features affect dependencies. [Build requirements](https://github.com/rust-bio/rust-htslib#requirements). Reuse a `Record` with `read` or use `rc_records`; the maintainer documents allocation overhead for plain `records()`. |
| **noodles** | Format-specific crates cover BAM, CRAM 3.0/3.1, BGZF, CSI, FASTA/Q, SAM, VCF/BCF and others; BAM has indexed regional queries, and the meta-crate has optional async and libdeflate features. [Format API](https://docs.rs/noodles/latest/noodles/), [BAM queries](https://docs.rs/noodles-bam/latest/noodles_bam/), [crate features](https://docs.rs/crate/noodles/0.119.0) | Prefer for new modular Rust I/O or async services. The project calls its API experimental, so pin versions and budget parity work. Do not assume HTSlib-identical edge behavior or faster I/O. |
| **needletail** | Minimal-copying FASTA/FASTQ parser with sequence normalization, reverse complements and k-mer utilities; Python bindings are also provided. [Repository](https://github.com/onecodex/needletail), [crate API](https://docs.rs/needletail/latest/needletail/) | A stronger scoped alternative when FASTX parsing/k-mer generation is the hot path. It is not an alignment-format library. Benchmark against `seqkit` and the existing parser, including allocations and malformed records. |
| **Rust-Bio** (`bio`) | Alignment, pattern matching, suffix arrays, BWT/FM-index, ORF search, HMM and FASTA/FASTQ/BED I/O. Its own documentation directs SAM/BAM/CRAM and VCF/BCF users to rust-htslib. [Crate API](https://docs.rs/bio/latest/bio/) | Use as an algorithm library alongside noodles or rust-htslib, not as the default replacement for every format reader. Its published pattern-matching timings are old, narrow maintainer benchmarks and say nothing about BAM/FASTQ throughput. |

No current primary-source, head-to-head benchmark was found that establishes a
general speed ranking among noodles, rust-htslib, and needletail on large real
BAM/CRAM/FASTQ inputs. Select by required semantics first; measure the proposed
component second. Rust does not accelerate a workload already limited by disk,
network, decompression, or output volume.

### Index and stream before rewriting

- **Use the right index.** `samtools index` requires coordinate-sorted input;
  BAM uses BAI or CSI and CRAM uses CRAI. BAI supports contigs up to 512 Mbp;
  use CSI beyond that limit. Name-sorted output cannot receive a coordinate
  index. [Index manual](https://www.htslib.org/doc/samtools-index.html),
  [sort manual](https://www.htslib.org/doc/samtools-sort.html).
- **Batch regions deliberately.** `samtools view -M` uses a multi-region
  iterator over the union of regions, avoiding rereads and duplicate records.
  Without `-M`, separate overlapping command-line regions can emit a record
  more than once. [View manual](https://www.htslib.org/doc/samtools-view.html).
- **Index FASTA too.** `samtools faidx` creates `.fai`; BGZF FASTA/FASTQ also
  uses `.gzi`, and both can be written with `--write-index`. Use this for
  repeated reference subsequence retrieval rather than full scans.
  [Faidx manual](https://www.htslib.org/doc/samtools-faidx.html).
- **Bound sorting resources.** `samtools sort -m` is approximately memory per
  thread, not a global cap; it spills temporary BAM files when data exceeds
  memory. Set `-m`, `-@`, and the temporary directory together and measure the
  spill volume. [Sort manual](https://www.htslib.org/doc/samtools-sort.html).
- **Decode only required CRAM data.** rust-htslib exposes
  `CRAM_OPT_REQUIRED_FIELDS`; its example restricts decoding to RNAME and FLAG.
  Apply the equivalent HTSlib option only after checking every downstream field.
  [Reader API](https://docs.rs/rust-htslib/latest/rust_htslib/bam/trait.Read.html).
- **Avoid uncompressed persistent intermediates.** `samtools view -u` is useful
  for an ephemeral pipe between samtools commands because it skips codec work;
  it is not a recommendation to leave large uncompressed files on disk.
  [View manual](https://www.htslib.org/doc/samtools-view.html).

### Maintained command-line choices

| Tool | Recommended role and documented boundary | What to measure |
| --- | --- | --- |
| **fastp** | Integrated short-read FASTQ filtering, adapter/quality trimming, UMI handling and JSON/HTML reports; gzip output is selected by `.gz`. [Official guide](https://github.com/OpenGene/fastp#features) | Per-read acceptance and trimming parity, pair survival, compression level, worker count, and report overhead. Its duplication estimate is documented to use 1 GB and add 10–20% runtime at the default no-dedup accuracy; disable that estimate only when it is unused and dedup is off. [Duplication settings](https://github.com/OpenGene/fastp#duplication-rate-and-deduplication). |
| **seqkit** | FASTA/FASTQ inspection, filtering, sampling, conversion and indexed subsequence operations. Current documentation supports gzip, xz, zstd, bzip2 and LZ4 input/output. [Usage](https://bioinf.shenwei.me/seqkit/usage/) | End-to-end record operations and codec cost. Its claim that built-in gzip output beats an external `gzip`/`pigz` pipe is a maintainer benchmark, so compare the complete command locally. Preserve IDs, order, quality scores and read pairing. |
| **minimap2** | Maintained genomic/spliced aligner for long and short reads, with data-type presets and reusable `.mmi` indexes. It accepts gzip FASTA/Q and emits PAF or SAM. [Official guide](https://github.com/lh3/minimap2#getting-started) | Use the correct `-x` preset, save/reuse indexes when worthwhile, and pipe SAM directly into a bounded compressed `samtools sort`. Benchmark mapping accuracy and pairing before runtime; index parameters cannot be changed at mapping time. |
| **mosdepth** | BAM/CRAM per-base, windowed and region depth, thresholds and quantized output. Use `-n` when per-base text is unnecessary. [Official guide](https://github.com/brentp/mosdepth#usage) | The maintainer reports about 2× faster per-base depth than `samtools depth` in its setup, but also documents roughly 32 bits times the longest chromosome in memory and worse performance for small one-time regions. Compare against `samtools depth`/`coverage`, especially flags, deletions and mate-overlap semantics. [Samtools depth caveats](https://www.htslib.org/doc/samtools-depth.html). |
| **TGV 0.5.0** | Interactive BAM/VCF/BCF/BED/bigBed and S3 inspection, plus `tgv mcp` for agent integration. [v0.5.0 README](https://github.com/zeqianli/tgv/blob/v0.5.0/README.md) | TGV is early-development software. Check `tgv --version` and the matching documentation before interactive or agent/MCP use. It is not a batch-processing replacement. Use samtools, bcftools, pysam, or a scoped Rust implementation for batch work. |

A full rewrite is unnecessary when an existing command already implements the
operation, when indexing removes most input, or when the profile points to
compression or output. For a new production high-performance implementation,
start with the scoped Rust libraries above. Keep the existing `fast-anything`
route for a profiled pure computational kernel.

## Compression and streaming formats

| Data | Recommendation | Evidence and boundary |
| --- | --- | --- |
| Indexed BAM, CRAM, FASTA and genomic text | Use the required BAM/CRAM container or BGZF plus BAI/CSI/CRAI/FAI/GZI. | BGZF is a gzip-compatible series of blocks no larger than 64 KiB, permitting indexed retrieval without decompressing the whole file; `bgzip -i` writes `.gzi` and `-@` controls threads. Ordinary gzip does not supply these virtual offsets. [bgzip manual](https://www.htslib.org/doc/bgzip.html). |
| Gzip-compatible hot paths | Check whether the existing HTSlib build uses libdeflate before adding a codec or rewriting the application. | HTSlib probes for libdeflate by default and recommends it for faster gzip. [HTSlib build guide](https://raw.githubusercontent.com/samtools/htslib/1.25/INSTALL). libdeflate is a whole-buffer, non-streaming API, so use it through a suitable block-oriented library such as HTSlib or noodles' BGZF/CRAM feature rather than as a drop-in large-stream compressor. [libdeflate API](https://github.com/ebiggers/libdeflate#api), [noodles features](https://docs.rs/crate/noodles/0.119.0). |
| Alignment archives | Evaluate CRAM with an explicit reference and CRAI when its size reduction justifies decode/reference costs. | `samtools view -C -T ref.fa` writes CRAM; the reference is required for CRAM output. [View manual](https://www.htslib.org/doc/samtools-view.html). Keep a lossless configuration and compare decoded records, including CIGAR, flags, auxiliary tags, MD/NM behavior and reference availability. |
| General FASTA/FASTQ, Parquet and Zarr | Start with Zstandard when all consumers support it; tune level rather than assuming maximum compression is best. | Seqkit supports `.zst`; Polars defaults Parquet sinks to zstd and Zarr v3 defaults to Zstandard. [SeqKit formats](https://bioinf.shenwei.me/seqkit/usage/#fastaq-format-parsing-and-writing), [Polars sink](https://docs.pola.rs/api/python/stable/reference/api/polars.LazyFrame.sink_parquet.html), [Zarr codecs](https://zarr.readthedocs.io/en/stable/user-guide/arrays.html#compressors). Zstd's published Silesia results are maintainer benchmarks on a general corpus, not genomics. [Zstd benchmark scope](https://github.com/meta/zstd#benchmarks). |
| Frequently rewritten scratch data | Benchmark LZ4 when latency and decode throughput matter more than archival ratio. | Seqkit supports LZ4 and both Polars and DuckDB expose LZ4 Parquet output. [SeqKit formats](https://bioinf.shenwei.me/seqkit/usage/#fastaq-format-parsing-and-writing), [DuckDB Parquet](https://duckdb.org/docs/stable/data/parquet/overview.html#writing-to-parquet-files). LZ4's speed figures are maintainer benchmarks on Silesia; measure genomic records and resulting bytes. [LZ4 benchmark scope](https://github.com/lz4/lz4#benchmarks). |
| H5AD/HDF5 | Start with portable HDF5 filters; evaluate zstd through `hdf5plugin` only when every reader loads the plugin. | AnnData documents gzip read/write cost and warns that alternative-filter datasets require importing `hdf5plugin`; it suggests considering Zarr for a more transparent compression pipeline. [AnnData H5AD writing](https://anndata.readthedocs.io/en/stable/generated/anndata.AnnData.write_h5ad.html). SnapATAC2 2.9 changed its default H5AD compression to zstd and documents the same external requirement for AnnData readers. [SnapATAC2 changelog](https://snapatac2.scverse.org/changelog.html#release-290-released-march-13-2026). |

Do not infer compatibility from a filename suffix. A `.zst` or `.lz4` stream is
not a replacement for a required BAM/CRAM/BGZF container and index.

## Single-cell and matrix workloads

### H5AD/HDF5: fix representation and access first

AnnData stores dense arrays directly and CSR/CSC matrices as `data`, `indices`
and `indptr` arrays in HDF5 or Zarr groups. [On-disk specification](https://anndata.readthedocs.io/en/stable/fileformat-prose.html#sparse-arrays).
CSR has efficient row slicing and CSC efficient column slicing in SciPy;
choose cell-oriented versus gene-oriented access accordingly and include the
conversion pass in any benchmark. [CSR](https://docs.scipy.org/doc/scipy-1.18.0/reference/generated/scipy.sparse.csr_matrix.html#notes),
[CSC](https://docs.scipy.org/doc/scipy-1.18.0/reference/generated/scipy.sparse.csc_matrix.html#notes).

- **Keep count matrices sparse.** Avoid `.toarray()`, `.todense()` and implicit
  dense conversions. AnnData explicitly recommends CSR for sparse data stored
  densely to reduce disk and improve performance. [H5AD writing](https://anndata.readthedocs.io/en/stable/generated/anndata.AnnData.write_h5ad.html).
- **Use backed mode as an I/O contract.** `read_h5ad(backed="r")` avoids loading
  the full object; backed updates apply only to `X`, so write other changed
  slots to a new file. `as_sparse` reads a dense-stored matrix in chunks but
  still iterates through the whole dataset; it is not a lazy compute plan.
  [read_h5ad](https://anndata.readthedocs.io/en/stable/generated/anndata.io.read_h5ad.html).
- **Read in useful blocks, not tiny slices.** HDF5 reads/decompresses an entire
  chunk when any element is needed. Align requests with chunk shape and check
  that the raw chunk cache can retain a working chunk; larger caches increase
  memory across open datasets. [h5py chunking](https://docs.h5py.org/en/stable/high/dataset.html#chunked-storage),
  [HDF Group performance guide](https://support.hdfgroup.org/documentation/hdf5/latest/improve_compressed_perf.html).
- **Treat compression as a measured tradeoff.** Compression can reduce bytes
  while increasing codec work and read amplification. Record both compressed
  bytes and full read/compute time; rechunk or repack only after measuring the
  actual access pattern.

### Zarr and TileDB-SOMA: choose by repeated access and sharing

**Zarr** is the first alternative to evaluate for remote or parallel sliced
arrays. Zarr v3 supports access-aware chunks, Zstandard/Blosc codecs, and
sharding that stores many independently readable chunks in one object; chunks
are the read unit while shards are the efficient write unit.
[Zarr performance guide](https://zarr.readthedocs.io/en/stable/user-guide/performance.html#chunk-optimizations),
[sharding API](https://zarr.readthedocs.io/en/stable/user-guide/arrays.html#sharding).
AnnData writes consolidated metadata by default; after structural mutation,
open unconsolidated and reconsolidate so readers do not see stale metadata.
[AnnData Zarr guide](https://anndata.readthedocs.io/en/stable/tutorials/zarr-v3.html).

For actual lazy computation, `anndata.experimental.read_elem_lazy` creates
Dask-backed dense or sparse elements. Its sparse defaults read complete minor
axes and the API is experimental, so inspect graph size and memory rather than
assuming every Scanpy operation becomes out-of-core.
[Lazy element API](https://anndata.readthedocs.io/en/stable/generated/anndata.experimental.read_elem_lazy.html).

**zarrs-python** is an optional Rust codec pipeline for a measured Zarr
write/read bottleneck. It supports only selected stores and falls back to the
Python pipeline for unsupported codecs and several non-contiguous indexing
cases. [zarrs support matrix](https://github.com/zarrs/zarrs-python#supported-indexing-methods).
AnnData recommends evaluating it for full local writes and contiguous reads,
not as a universal remote/indexing accelerator. [AnnData Zarr guide](https://anndata.readthedocs.io/en/stable/tutorials/zarr-v3.html#local-data).
Verify which path executed and compare output bytes and values.

**TileDB-SOMA** is the higher-integration option for shared, cloud-resident,
corpus-scale annotated matrices. Its API provides coordinate/value-filter
queries and documents out-of-core access and remote slicing.
[SOMA Python API](https://tiledbsoma.readthedocs.io/en/latest/python-api.html),
[AxisQuery](https://tiledbsoma.readthedocs.io/en/latest/python-tiledbsoma-axisquery.html).
Evaluate it when many users/jobs query subsets of a durable corpus. Benchmark
migration, query latency, remote requests, AnnData export and operational cost;
no primary evidence reviewed establishes it as universally faster than a local
H5AD or Zarr file.

### Tables and intervals: keep them out of dense matrix code

- **Polars** suits programmatic column transformations. Lazy optimization
  includes predicate/projection/slice pushdown, and `sink_parquet` can stream
  results larger than RAM; its documented engine fallback means the executed
  plan still needs inspection. [Optimizations](https://docs.pola.rs/user-guide/lazy/optimizations/),
  [streaming sink](https://docs.pola.rs/api/python/stable/reference/api/polars.LazyFrame.sink_parquet.html).
- **DuckDB** suits SQL joins, grouping and Parquet scans. It supports filter and
  projection pushdown and disk spilling for larger-than-memory operators, but
  documents limits for multiple blocking operators and some aggregate states.
  Use `EXPLAIN ANALYZE`, place temporary storage on a measured filesystem, and
  cap threads when oversubscription hurts. [Parquet scans](https://duckdb.org/docs/stable/data/parquet/overview.html#partial-reading),
  [workload tuning](https://duckdb.org/docs/stable/guides/performance/how_to_tune_workloads.html).
- **Arrow** is an in-memory columnar representation and interchange layer with
  zero-copy shared-memory/RPC facilities; it is not by itself an out-of-core
  query engine or a sparse matrix format. [Arrow introduction](https://arrow.apache.org/docs/format/Intro.html).
  Use Parquet for `obs`, `var`, annotations and long/COO-style tables, while
  preserving matrix sparsity, identities and layer semantics explicitly.
- **polars-bio** adds DataFrame/SQL genomic readers and interval operations
  through DataFusion, Arrow and Polars. [Official feature guide](https://biodatageeks.org/polars-bio/).
  Its February 2026 maintainer benchmark reports wins in 7 of 8 large interval
  operations, but GenomicRanges wins `nearest` and some small-input cases.
  Treat that as a reason to benchmark overlap/count/coverage workloads, including
  result materialization, not as a universal ranking. [Benchmark setup and results](https://biodatageeks.org/polars-bio/blog/2026/02/20/interval-operations-benchmark--update-february-2026/).
- **gtars** is complementary for interval indexes/set operations, genomic ML
  tokenization, refget and fragment processing, with Rust and Python APIs.
  [Official guide](https://docs.bedbase.org/gtars/), [Python API](https://docs.bedbase.org/gtars/python-overview/).
  Its `BinaryGenomeAssembly` uses memory mapping and its overlap queries use an
  AIList index; use it for those specific contracts, not as a BAM/FASTQ parser.
  Compare against polars-bio on coordinates, output cardinality and downstream
  Arrow/Python conversion cost.

#### Streaming a count table

Use the [standalone Polars profile](RESEARCH_SKILLS.md#polars-perspective-and-xberg)
for a CSV with a `batch` column and integer counts in `n`. This query keeps the
grouped result in memory. Check peak memory for your input, especially when
nearly every row has a distinct group.

```bash
"${KDENSE_VENV_ROOT:-$HOME/.venvs}/kdense-polars/bin/python" -IB - <<'PY'
import polars as pl

summary = (
    pl.scan_csv("counts.csv")
    .group_by("batch")
    .agg(pl.len(), pl.col("n").sum())
    .sort("batch")
    .collect(engine="streaming")
)
print(summary)
PY
```

For rows `a,4`, `b,7` and `a,9`, expect two rows for a total of 13 in group
`a` and one for 7 in group `b`. Keep raw records local. Pass only the
summary needed for an interactive Perspective view.

### Computation and GPU choices

- **Scanpy/AnnData** remain the default expression-analysis stack. Scanpy PCA
  supports sparse inputs with implicit zero-centering; its `chunked=True` path
  is incremental PCA with different solver behavior, so treat it as an algorithm
  change requiring numerical validation. [PCA API](https://scanpy.readthedocs.io/en/stable/generated/scanpy.pp.pca.html).
  AnnData is the container, not proof that every downstream operation is backed.
- **SnapATAC2** is the scoped choice for ATAC fragments and accessibility. The
  project documents backed AnnData, BAM-to-fragment and matrix generation, and
  matrix-free spectral embedding. [Official overview](https://snapatac2.scverse.org/).
  Its “more than 10 million cells” statement is a project scalability claim;
  reproduce the intended fragment/matrix workflow and measure memory before
  generalizing it to expression analysis.
- **scvi-tools** is for probabilistic model training/inference. `SCVI.train`
  exposes `accelerator`, `devices`, `batch_size`, data-splitter arguments and an
  experimental sparse-tensor transfer option. [Training API](https://docs.scvi-tools.org/en/stable/api/reference/scvi.model.SCVI.html#scvi.model.SCVI.train).
  Start with one GPU; tune batch/data loading from a CPU+CUDA PyTorch profile,
  then compare time to a chosen validation epoch and final model quality.
  [PyTorch Profiler](https://docs.pytorch.org/docs/stable/profiler.html).
  Multi-GPU DDP is limited to documented models/strategies and the project shows
  overhead can erase gains on small data. [scvi multi-GPU guide](https://docs.scvi-tools.org/en/stable/user_guide/use_case/multi_gpu_training.html).
- **rapids-singlecell** provides GPU implementations of selected Scanpy-like
  preprocessing/tools using CuPy arrays and sparse matrices in AnnData.
  [Usage principles](https://rapids-singlecell.readthedocs.io/en/latest/usage_principles.html).
  Use it for supported compute-heavy steps after measuring CPU/GPU transfers,
  GPU memory, CPU fallbacks and numerical differences. Do not use it to hide an
  H5AD read or dense-conversion bottleneck.
- **Arboreto** is specifically GRNBoost2/GENIE3 regulatory-network inference
  with Dask execution, not a general single-cell accelerator.
  [Official documentation](https://arboreto.readthedocs.io/en/latest/).
  **PyTorch Lightning** provides model-training abstractions; its Trainer
  automates loops/devices but does not establish an I/O speedup.
  [Trainer documentation](https://lightning.ai/docs/pytorch/stable/common/trainer.html).
  Keep scientific visualization after filtering/aggregation and outside the
  measured data-loading hot path.

### Model and workflow-specific choices

**DeepSomatic** is a neural-network somatic variant caller for tumor-normal or
tumor-only aligned BAM/CRAM inputs, producing VCF or gVCF. Evaluate its
scientific validation, reference/version compatibility and complete workflow
for that calling task; it is not a general replacement for alignment I/O or a
way to make an unrelated pipeline faster. [Official repository](https://github.com/google/deepsomatic).
The repository showed recent activity at the review cutoff.
[Commit history](https://github.com/google/deepsomatic/commits/r1.11).

**TranscriptFormer** is a generative single-cell model family with an explicit
large-data inference path. Its CLI supports an OOM-safe loader using backed
H5AD reads and per-row densification, configurable data workers and batch size,
and multi-GPU inference. For a scientifically appropriate model, this is a
concrete candidate for large inference workloads. [Official repository](https://github.com/czi-ai/transcriptformer),
[recent commits](https://github.com/czi-ai/transcriptformer/commits/main).
Measure the per-row dense conversion, worker count, GPU memory and end-to-end
inference time: the loader bounds memory but does not keep the whole computation
sparse. Preserve raw counts, Ensembl gene identifiers and metadata, and validate
its vocabulary filtering against the intended output. Its A100 40 GB
recommendation is a maintainer guideline, not a requirement to buy hardware;
test smaller batches on the available GPU before scaling out.

## Agent instructions and skills

No additional general “performance skill” is recommended from this review. The
review did not find first-party evidence sufficient to vet one across these
workloads. Keep the existing pinned package skills for API routing, but derive
project-local performance instructions from the primary guides above and the
project's locked versions. In particular:

1. Require indexed/streaming access and bounded batches; prohibit collecting a
   full reader solely to count, filter or take a prefix.
2. Require a memory justification for every dense conversion, `.collect()`,
   `list(reader)`, full sort, or full-matrix GPU transfer.
3. Require sparse count storage, access-aware CSR/CSC and chunking, and an
   explicit schema for converted matrices.
4. Require compressed persistent outputs, the correct container/index, and an
   atomic rename after completeness checks. Permit uncompressed BAM only as a
   measured ephemeral pipe.
5. Require thread/memory caps per tool and per stage; nested worker pools must
   have a total budget.
6. Require correctness parity, peak RSS and end-to-end timing for a performance
   change. Language choice alone is not acceptance evidence.
7. Route `fast-anything` only to a profiled pure hot function; use primary API
   documentation for noodles, polars-bio, gtars, Zarr and the scverse stack.

## Anti-patterns and corrections

| Anti-pattern | Correction |
| --- | --- |
| Rescanning a whole BAM/CRAM for every region or reopening it per tiny query | Coordinate-sort/index and batch regions; measure seek versus scan tradeoffs. |
| Writing SAM, dense CSV, or uncompressed BAM as durable intermediate data | Stream BAM/CRAM or the domain format with suitable compression; use text only for interoperable summaries. |
| Allocating a new record/Python object per iteration and retaining all records | Reuse native records where the API allows and process one bounded batch at a time. |
| Calling `.toarray()` on `X`, or converting a sparse matrix to a dense Parquet table | Preserve CSR/CSC/COO and benchmark the actual sparse algorithm. |
| Assuming `backed="r"` makes every Scanpy operation out-of-core | Inspect each operation and stage supported in-memory/blockwise steps explicitly. |
| Reading one row/element at a time from large compressed HDF5 chunks | Use chunk-aligned blocks and a working chunk cache; record read amplification. |
| Creating millions of tiny Zarr objects or writing partial shards repeatedly | Tune chunks for reads and shards for writes; consolidate metadata after structural changes. |
| Adding threads to every library simultaneously | Set a total CPU/I/O budget and sweep thread counts; include temporary-file and memory growth. |
| Adding zstd/LZ4 or an HDF5 plugin without checking readers | Test the slowest supported downstream reader and record the codec/filter dependency. |
| Porting I/O-bound code to Rust or moving it to GPU before profiling | Remove scans, copies, conversion and output first; port only the demonstrated hot stage. |

## Practical evaluation sequence

1. **Define three sanitized workloads.** Use (a) many small BAM/CRAM regions and
   a full scan, (b) cell-row and gene-column H5AD/Zarr slices plus a full
   compute, and (c) a metadata/interval join with a large result. Match real
   read lengths, depth, compression, sparsity, chunking, region distribution
   and output cardinality. Use public or synthetic identifiers/sequences and
   record input generation parameters and checksums.
2. **Capture the unchanged baseline.** Record locked versions, hardware,
   filesystem/object store, reference build, thread/env settings, commands,
   input checksums, warm/cold cache policy, stage and end-to-end wall time, CPU
   time, peak RSS, I/O bytes and output bytes. Hyperfine supports repeated runs,
   warmups and wall/RSS metrics. [Hyperfine guide](https://github.com/sharkdp/hyperfine#usage).
   Its documentation defines process-tree RSS as the largest per-process peak,
   not simultaneous tree-wide memory, so also monitor the process group/cgroup
   for parallel pipelines. [Metric scope](https://github.com/sharkdp/hyperfine#choosing-metrics-and-units).
3. **Locate the bottleneck.** Use py-spy for Python sampling and Memray for
   Python/native allocation stacks; use PyTorch Profiler for model CPU/device
   activity. [py-spy](https://github.com/benfred/py-spy#usage),
   [Memray](https://bloomberg.github.io/memray/), [PyTorch Profiler](https://docs.pytorch.org/docs/stable/profiler.html).
   Distinguish disk/network wait, decompression, parsing, conversion, compute,
   sorting/spilling and output.
4. **Prove semantic parity on a small complete fixture first.** For FASTQ,
   compare IDs, sequences, qualities, pairing and order policy. For alignments,
   decode and compare headers, references, coordinates, flags, CIGAR, sequence,
   qualities and auxiliary tags; binary bytes and `@PG` headers may legitimately
   differ. For matrices, compare shape, obs/var IDs, layers, dtypes, `nnz`,
   values and metadata. Use tolerances for floating-point and stochastic
   methods, and compare validation metrics/model quality rather than bitwise
   weights.
5. **Change one variable at a time.** Compare index/no index, batch shape,
   CSR/CSC, codec/level, chunk/shard shape, engine, thread count and GPU only in
   isolated runs. Include one-time index/build/conversion costs and repeated-use
   amortization. Keep input and requested scientific output identical.
6. **Run full-scale parity and completeness checks.** Verify counts/schema and
   targeted or full semantic comparisons, then checksum final artifacts and
   indexes. Write to temporary paths, validate readers and expected indexes,
   and atomically rename complete outputs.
7. **Adopt against a written gate.** Require acceptable parity and compatibility,
   peak memory within the execution budget, and a material improvement in
   end-to-end median time without unacceptable spread, output growth or CPU
   cost. Save raw timings and environment metadata; pin the accepted versions.

## Maintenance evidence at the cutoff

These are the newest stable releases/tags observed in maintainer metadata,
except where a recent default-branch commit is also shown to explain a longer
release gap. They are evidence of activity, not instructions to upgrade an
existing pin.

| Project | Release or activity reviewed |
| --- | --- |
| noodles | 0.119.0 tag, 2026-10-29 ([tag](https://github.com/zaeleus/noodles/tree/noodles-0.119.0)); default-branch commit, 2026-12-15 ([commit](https://github.com/zaeleus/noodles/commit/640f4f2307e908e6e4e7870b52f6a3bdaa5fbbd1)). |
| Rust-Bio / rust-htslib / needletail | 4.2.2, 2026-10-09 ([release](https://github.com/rust-bio/rust-bio/releases/tag/v4.2.2)); 1.0.2, 2026-08-15 ([release](https://github.com/rust-bio/rust-htslib/releases/tag/v1.0.2)); 0.7.4, 2026-10-30 ([release](https://github.com/onecodex/needletail/releases/tag/v0.7.4)). |
| HTSlib / samtools / pysam | 1.25, 2026-10-27 ([HTSlib](https://github.com/samtools/htslib/releases/tag/1.25), [samtools](https://github.com/samtools/samtools/releases/tag/1.25)); pysam 0.24.1, 2026-09-07 ([release](https://github.com/pysam-developers/pysam/releases/tag/v0.24.1)), with a 2026-12-11 default-branch [commit](https://github.com/pysam-developers/pysam/commit/b367cc1f9f09c357a267eb7ef2c0e675dd1d5e5d). |
| fastp / seqkit / minimap2 / mosdepth | 1.4.0, 2026-10-07 ([release](https://github.com/OpenGene/fastp/releases/tag/v1.4.0)); 2.14.0, 2026-09-24 ([release](https://github.com/shenwei356/seqkit/releases/tag/v2.14.0)); 2.31, 2026-05-19 ([release](https://github.com/lh3/minimap2/releases/tag/v2.31)); 0.3.15, 2026-10-29 ([release](https://github.com/brentp/mosdepth/releases/tag/v0.3.15)). |
| zstd / LZ4 / libdeflate | 1.6.0, 2026-11-23 ([release](https://github.com/meta/zstd/releases/tag/v1.6.0)); 1.11.1, 2026-11-10 ([release](https://github.com/lz4/lz4/releases/tag/v1.11.1)); 1.27, 2026-12-01 ([release](https://github.com/ebiggers/libdeflate/releases/tag/v1.27)). |
| AnnData / Scanpy / SnapATAC2 / scvi-tools / rapids-singlecell | 0.14.0, 2026-12-04 ([release](https://github.com/scverse/anndata/releases/tag/0.14.0)); 1.13.1, 2026-12-14 ([release](https://github.com/scverse/scanpy/releases/tag/1.13.1)); 2.10.0, 2026-07-28 ([changelog](https://snapatac2.scverse.org/changelog.html#release-2100-released-july-28-2026)) plus 2026-12-09 [commit](https://github.com/scverse/SnapATAC2/commit/575c06aba8ae9fea569253a408bff39a172d10b9); 1.5.3, 2026-12-08 ([release](https://github.com/scverse/scvi-tools/releases/tag/1.5.3)); 0.18.1, 2026-10-12 ([release](https://github.com/scverse/rapids-singlecell/releases/tag/v0.18.1)). |
| h5py / Zarr / zarrs-python / TileDB-SOMA | h5py 3.16.0, 2026-03-06 ([release](https://github.com/h5py/h5py/releases/tag/3.16.0)); zarr-python 3.4.2, 2026-10-27 ([release](https://github.com/zarr-developers/zarr-python/releases/tag/v3.4.2)); zarrs-python 0.2.3, 2026-03-27 ([release](https://github.com/zarrs/zarrs-python/releases/tag/v0.2.3)) plus 2026-12-15 [commit](https://github.com/zarrs/zarrs-python/commit/0bdd5a1396fcbbba83a3aa3734458daf60021774); TileDB-SOMA 2.3.0, 2026-01-27 ([release](https://github.com/single-cell-data/TileDB-SOMA/releases/tag/2.3.0)) plus 2026-11-17 [commit](https://github.com/single-cell-data/TileDB-SOMA/commit/47c71e02915e855fbf1ed8d90402e938e804fbbe). |
| Polars / DuckDB / Arrow / polars-bio / gtars | Polars Python 2.2.0, 2026-11-24 ([release](https://github.com/pola-rs/polars/releases/tag/py-2.2.0)); DuckDB 2.0.1, 2026-11-20 ([release](https://github.com/duckdb/duckdb/releases/tag/v2.0.1)); Arrow 26.0.1, 2026-11-03 ([release](https://github.com/apache/arrow/releases/tag/apache-arrow-26.0.1)); polars-bio 0.38.0, 2026-11-17 ([release](https://github.com/biodatageeks/polars-bio/releases/tag/0.38.0)); gtars 0.11.0 and gtars-python 0.12.0, 2026-11-20 ([Rust](https://github.com/databio/gtars/releases/tag/gtars-v0.11.0), [Python](https://github.com/databio/gtars/releases/tag/gtars-python-v0.12.0)). |
| Hyperfine / Memray / py-spy | 2.0.0, 2026-10-07 ([release](https://github.com/sharkdp/hyperfine/releases/tag/v2.0.0)); 1.21.0, 2026-11-26 ([release](https://github.com/bloomberg/memray/releases/tag/v1.21.0)); 0.4.4, 2026-11-19 ([release](https://github.com/benfred/py-spy/releases/tag/v0.4.4)). |

## Unresolved questions

- Which of noodles, rust-htslib, pysam, or a maintained CLI is fastest for a
  particular BAM/CRAM mix remains a local benchmark question; format support
  and release activity do not establish throughput.
- The best H5AD chunk/cache, Zarr chunk/shard, or TileDB layout depends on the
  actual cell/gene access distribution and storage system. No universal layout
  or format speedup is claimed here.
- zarrs-python's fallback paths, rapids-singlecell's supported-operation mix,
  and scvi-tools' data-loading behavior must be measured with the locked
  versions and target hardware; documented capabilities do not prove an
  end-to-end GPU/Rust gain.
- Long-read-specific QC/trimming and the broader aligner/caller landscape were
  not surveyed. Choose those by chemistry and scientific validation before
  adding another performance candidate.
