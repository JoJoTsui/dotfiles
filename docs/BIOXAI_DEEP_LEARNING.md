# BIOxAI deep learning tools

Evidence reviewed through **2026-12-16**. This report evaluates architecture,
training, data representation, scalable loading, and scientific evaluation for
genomics and single-cell development. It compares the current
[BIOxAI guidance](../deployment/agent-payload/BIOXAI.md) and
[managed skill selection](RESEARCH_SKILLS.md) with primary documentation.

Recommendations below are routing choices to validate on the intended data.
Documented capabilities and release activity do not establish local throughput or
scientific quality. No packages were installed and no runtime benchmarks were run
for this review. Focused library additions reviewed on 2026-12-17 are in
[BIOXAI_LIBRARY_SCAN.md](BIOXAI_LIBRARY_SCAN.md).

## Prioritized changes to BIOXAI.md

| Priority | Scoped addition | Recommended route | Integration cost |
| --- | --- | --- | --- |
| P0 | Model input contract | Preserve measured counts in a named layer. Record the semantics of `.X`, `.raw`, and every layer. Align model vocabularies through stable feature IDs. Split by donor or sample before learned preprocessing. Make each sparse-to-dense conversion explicit at the batch boundary. | Low. This clarifies existing Scanpy, AnnData, and scvi-tools routing. |
| P0 | Scientific evaluation | Use donor-held-out task metrics for predictive models and `scib-metrics` for single-cell integration. Evaluate SHAP only after predictive validation. | Medium. `scib-metrics` adds JAX, Scanpy, and plotting dependencies. |
| P0 | Training framework boundary | Use scvi-tools for probabilistic omics models, Transformers Trainer with optional PEFT for compatible Hub models, and Lightning for custom PyTorch architectures. Use a domain model's native trainer when its architecture requires one. | Low for routing. Datasets and PEFT are documented in the managed Transformers skill but are not direct pins in [requirements-transformers.txt](../deployment/kdense/requirements-transformers.txt). |
| P1 | Large AnnData training | Evaluate `annbatch.Loader` for custom models over multiple on-disk AnnData objects. Treat the scvi-tools custom datamodule path as experimental. | Medium. It adds a Zarr collection layout, Dask, optional codec and GPU extras, and pre-1.0 API constraints. |
| P1 | Sequence loading and batching | Use Hugging Face Datasets streaming for supported row-oriented corpora. Start with dynamic padding. Use padding-free flattening only when the model and attention implementation support it. Keep RNN packing on the RNN path. | Low to medium within the Transformers environment. Custom tokenization and split-aware sharding remain project work. |
| P2 | Domain foundation models | Route TranscriptFormer to local embedding inference, STACK to local in-context modeling or native fine-tuning, and Evo 2 to local DNA inference or native fine-tuning. Keep each in a project-specific environment. | High. Native dependencies, hardware, licenses, vocabulary coverage, and scientific validation dominate. |

Start with the P0 and P1 documentation changes. Promote a domain model to a
managed skill only after a real slice passes input-contract checks, a small local
run, license review, and donor-held-out evaluation.

## Current managed coverage and missing routing

| Area | Current managed guidance | Missing high-value route |
| --- | --- | --- |
| Architecture and training | Transformers with PyTorch scaled dot-product attention covers model configuration and reference checks. scvi-tools covers probabilistic single-cell models. Lightning is in the research environment. [BIOXAI.md](../deployment/agent-payload/BIOXAI.md), [Transformers Trainer](https://huggingface.co/docs/transformers/main_classes/trainer), [PyTorch SDPA](https://docs.pytorch.org/docs/stable/generated/torch.nn.functional.scaled_dot_product_attention.html), [Lightning Trainer](https://lightning.ai/docs/pytorch/stable/common/trainer.html) | A decision rule for scvi-tools, Trainer with optional PEFT, custom Lightning, and native domain runtimes. |
| Expression representation | The guidance preserves raw counts, sparse storage, feature IDs, and donor metadata. The scvi-tools skill specifies model-specific count inputs. AnnData and Zarr cover storage and bounded reads. [BIOXAI.md](../deployment/agent-payload/BIOXAI.md), [AnnData format](https://anndata.readthedocs.io/en/stable/fileformat-prose.html), [Zarr arrays](https://zarr.readthedocs.io/en/stable/user-guide/arrays.html) | Exact `.raw` semantics, per-model normalization, vocabulary alignment, and the memory cost of dense batches. |
| Large single-cell training | Backed H5AD, Zarr chunks and shards, scvi-tools loaders, measured GPU optimization, and selected rapids-singlecell preprocessing are covered. [High-performance bioinformatics](HIGH_PERFORMANCE_BIOINFORMATICS.md), [scvi AnnDataLoader](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.dataloaders.AnnDataLoader.html), [rapids-singlecell usage](https://rapids-singlecell.readthedocs.io/en/latest/usage_principles.html) | Multi-file, on-disk mini-batch loading through `annbatch`, including split and categorical-metadata contracts. |
| Sequence corpora | Hugging Science covers discovery and input-contract checks. Transformers covers tokenization and fine-tuning. [Research skills](RESEARCH_SKILLS.md) | Streaming supported files, dynamic padding, padding-free flattening, and explicit treatment of truncated or overlapping windows. |
| Evaluation | SHAP covers attribution, scientific-visualization covers figures, and the managed model skills require held-out evaluation. [SHAP documentation](https://shap.readthedocs.io/en/latest/) | Biological conservation and batch-correction metrics, per-donor predictive results, calibration where relevant, and an unintegrated baseline. |
| Domain models | AlphaGenome and Genomic Intelligence cover hosted prediction. Hugging Science covers discovery of local models. [AlphaGenome documentation](https://www.alphagenomedocs.com/), [Genomic Intelligence documentation](https://docs.genomicintelligence.ai/) | Local model selection by task, runtime, input representation, license, and evaluation cost. |

The managed pins are compatibility baselines. The research profile currently pins
scvi-tools 1.5.1, AnnData 0.13.4, Lightning 2.6.6, and SHAP 0.52.0. The optional
Transformers profile pins PyTorch 2.14.1 and Transformers 5.18.0.
[Core requirements](../deployment/kdense/requirements-core.txt),
[Transformers requirements](../deployment/kdense/requirements-transformers.txt).
Check each upstream API against those pins before copying a current example.

## Make the model input contract explicit

### Raw counts and normalized expression

Use the representation required by the model. Do not infer that representation
from integer-looking values, a filename, or a layer name.

- Store measured, unnormalized counts in `adata.layers["counts"]` before any
  normalization. Record what `.X`, `.raw`, and each derived layer contain.
  AnnData defines `.raw` as a snapshot of the current `X` and `var`. Its name does
  not guarantee unnormalized counts. [AnnData `.raw` semantics](https://anndata.readthedocs.io/en/stable/generated/anndata.AnnData.raw.html).
- For SCVI, register the count layer with
  `SCVI.setup_anndata(adata, layer="counts", ...)`. The API describes that layer
  as raw count data. [SCVI setup API](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.model.SCVI.html#scvi.model.SCVI.setup_anndata).
  The official annbatch tutorial preserves counts, then stores log-normalized
  values in `.raw`. [scvi-tools preprocessing example](https://docs.scvi-tools.org/en/1.5.3/tutorials/notebooks/custom_dl/api_overview_annbatch.html).
- For Scanpy feature selection, the default `seurat` and `cell_ranger` flavors
  expect logarithmized data. `seurat_v3` and `seurat_v3_paper` expect counts.
  Select the flavor and layer together, and fit feature selection on training
  donors only. [Scanpy HVG API](https://scanpy.readthedocs.io/en/stable/generated/scanpy.pp.highly_variable_genes.html).
- TranscriptFormer expects unnormalized counts but checks `adata.raw.X` before
  `adata.X` in its automatic mode. An AnnData object prepared by the scvi or
  Scanpy example can therefore supply log-normalized values to a count-expecting
  model. Use a model-specific input object, or select `--use-raw=False` only when
  `adata.X` contains the required counts. Record clipping and any configured
  count scaling. [TranscriptFormer input contract](https://github.com/czi-ai/transcriptformer#input-data-format-and-preprocessing).

Normalized expression remains useful for exploratory analysis and integration
benchmarks. It is not an interchangeable input for a count likelihood or a
model-specific tokenizer.

### Gene vocabularies and identifiers

Store a stable feature identifier separately from display symbols. Ensembl aims
to keep stable IDs consistent across releases, while its version suffix can
change when the underlying gene, transcript, protein, or exon changes.
[Ensembl stable ID policy](https://www.ensembl.org/info/genome/stable_ids/index.html).
For each model, record the following items:

- species, reference annotation release, and assembly where applicable;
- the model vocabulary revision and the exact identifier column;
- the identifier-version suffix policy and any mapping table used;
- duplicate, many-to-one, unmapped, and out-of-vocabulary feature counts;
- feature order after alignment and the count of retained nonzero values.

TranscriptFormer reads `var["ensembl_id"]` by default and filters genes outside
its vocabulary. Measure retained genes and retained expression per cell before
inference. [TranscriptFormer vocabulary handling](https://github.com/czi-ai/transcriptformer#input-data-format-and-preprocessing).
For custom models, keep a reference-derived vocabulary fixed across splits. Fit
HVG masks, scalers, and other learned feature transformations on training data.

### Donor and sample splits

Choose the independent unit from the scientific question. Use a donor, biological
sample, patient, chromosome, species, or time period when observations within
that unit are dependent. Create the split before window generation, augmentation,
feature selection, or model registration.

`GroupShuffleSplit` selects a fraction of groups rather than a fraction of rows.
`StratifiedGroupKFold` keeps groups disjoint while attempting to preserve class
distributions. [GroupShuffleSplit](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupShuffleSplit.html),
[StratifiedGroupKFold](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.StratifiedGroupKFold.html).
Assert that train, validation, and test group IDs are pairwise disjoint.

The standard scvi-tools `DataSplitter` shuffles observation indices by default.
It also accepts `external_indexing` in train, validation, test order. Pass grouped
indices through `SCVI.train(datasplitter_kwargs={"external_indexing": ...})` when
the estimand is performance on new donors. [DataSplitter external indexing](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.dataloaders.DataSplitter.html),
[SCVI training API](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.model.SCVI.html#scvi.model.SCVI.train).
Keep the test partition outside model selection.

### Sparse and dense batch boundaries

Keep sparse count matrices sparse in storage and during operations that support
sparse inputs. Densify after slicing a bounded batch and only when the selected
model operation requires dense values. Record the source layout, batch shape,
`nnz`, dtype, destination device, and resulting dense allocation.

The scvi-tools `load_sparse_tensor` option is experimental. The standard
`DataSplitter` can densify sparse tensors during batch transfer when the device
cannot hold them. Its documentation states that MPS has no sparse CSR or CSC
tensor support. [DataSplitter sparse transfer](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.dataloaders.DataSplitter.html),
[AnnDataLoader sparse option](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.dataloaders.AnnDataLoader.html).
On MPS and other dense-only paths, budget the dense batch rather than the stored
matrix alone.

The annbatch examples likewise make `.to_dense()` an explicit model-boundary
operation. [annbatch usage](https://github.com/scverse/annbatch#basic-usage-example).
This documents a conversion point, not a universal reason to densify every model
input.

## Route training by model architecture

| Model situation | Start here | Required checks and integration cost |
| --- | --- | --- |
| Probabilistic RNA, CITE-seq, ATAC, or multimodal model | The matching scvi-tools model and its registered count or modality contract. | Confirm model-specific inputs, external split indices, validation history, feature order, and posterior outputs. Routine `setup_anndata` and `train` are documented APIs. Passing a custom `datamodule` to `SCVI.train` is experimental in 1.5.3. [SCVI API](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.model.SCVI.html) |
| Hub-compatible Transformer | Transformers Trainer with a matching model, tokenizer, and data collator. Add PEFT after inspecting the architecture and target modules. | Compare an adapter, a small task head, and full fine-tuning where feasible on identical grouped splits. PEFT integrates adaptation methods with Transformers, but compatibility is model-specific. [Trainer](https://huggingface.co/docs/transformers/main_classes/trainer), [PEFT](https://huggingface.co/docs/peft/main/en/index) |
| Custom PyTorch architecture or training loop | Lightning `LightningModule` and `LightningDataModule`. Use callbacks for checkpoints and early stopping. | Validate one device first. Lightning documents DDP, FSDP, and DeepSpeed strategies, but each needs a separate correctness and resource check. [Lightning Trainer](https://lightning.ai/docs/pytorch/stable/common/trainer.html), [Lightning strategies](https://lightning.ai/docs/pytorch/stable/common/trainer.html#strategy) |
| Native genomics or single-cell foundation model | The author's inference or training interface. | Follow the native tokenizer, preprocessing, checkpoint, and evaluation path. Do not force the model into Trainer, PEFT, or SDPA without evidence that the architecture is compatible. |

Keep the existing PyTorch SDPA route for custom attention. Compare masks, output
shapes, values, and gradients against an eager reference on a small fixture.
The current [BIOXAI guidance](../deployment/agent-payload/BIOXAI.md) already
covers that check.

## Add scalable loading without hiding conversions

### AnnData collections

`annbatch.DatasetCollection` builds a pre-shuffled Zarr-backed collection from
AnnData inputs. `annbatch.Loader` yields contiguous mini-batches without a full
in-memory concatenation. It supports custom loading of selected matrix layers and
`obs` columns. [annbatch repository](https://github.com/scverse/annbatch),
[AnnData tutorial](https://anndata.readthedocs.io/en/stable/tutorials/notebooks/annbatch.html),
[annbatch API](https://annbatch.readthedocs.io/en/latest/api.html).

Use this route for custom models over multiple on-disk AnnData objects. Apply
these contracts:

1. Assign donor or sample splits before creating and shuffling collections.
2. Preserve categorical codes and the feature registry across every input file.
3. Select only required `obs` columns and matrix layers.
4. Tune `chunk_size` and `preload_nchunks` against the access pattern and memory
   budget. Do not add a second worker pool around the loader.
5. Verify row identity, output order, and exact sample coverage during evaluation.

Version 0.3.1 requires Python 3.12 or newer, `anndata[lazy]>=0.12.9`, Dask, and
Zarr 3.1.4 or newer. Optional extras cover in-memory sparse data, PyTorch, JAX,
local Zarr codecs, and CUDA. [annbatch 0.3.1 package metadata](https://pypi.org/pypi/annbatch/0.3.1/json).
The project allows breaking changes in minor releases before 1.0. Pin the exact
version and test collection creation plus one full epoch.

scvi-tools 1.5.3 documents `setup_annbatch` and `AnnbatchDataModule` for model
integration. [scvi annbatch tutorial](https://docs.scvi-tools.org/en/1.5.3/tutorials/notebooks/custom_dl/api_overview_annbatch.html),
[AnnbatchDataModule](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.dataloaders.AnnbatchDataModule.html).
The same release marks `SCVI.train(datamodule=...)` experimental. Keep routine
scvi-tools fits on the standard loader. Use the annbatch integration only with a
version-specific smoke test and a donor-split plan.

### Sequence corpora and variable-length batches

Hugging Face Datasets streaming returns an `IterableDataset`. It supports local
JSONL and Parquet inputs, bounded shuffle buffers, sharding, and iterable
checkpoints. Streaming does not provide random access to an arbitrary example.
[Datasets streaming](https://huggingface.co/docs/datasets/stream).
Use it for supported sequence records. Keep sparse AnnData on the scvi-tools or
annbatch path.

| Batch requirement | Documented choice | Boundary |
| --- | --- | --- |
| Ordinary variable-length Transformer inputs | `DataCollatorWithPadding` pads to the longest sequence in the batch by default. | Preserve the attention mask, label padding, original lengths, and truncation policy. [Data collators](https://huggingface.co/docs/transformers/main_classes/data_collator) |
| Padding-free Transformer inputs | `DataCollatorWithFlattening` concatenates a mini-batch into `[1, total_tokens]`, inserts a label separator, and can return position IDs and FlashAttention boundary arguments. | Use only when the model's attention path handles flattened sequences. Set `position_ids_start` for the architecture and validate sequence isolation against a padded reference. The documentation warns about position offsets for several architectures. [Flattening collator](https://huggingface.co/docs/transformers/main_classes/data_collator#datacollatorwithflattening) |
| Recurrent network inputs | `torch.nn.utils.rnn.pack_padded_sequence` packs padded variable-length tensors and returns a `PackedSequence`. | Use an RNN path that accepts `PackedSequence`. Preserve lengths on the CPU and check the sorting contract. [PyTorch packing API](https://docs.pytorch.org/docs/stable/generated/torch.nn.utils.rnn.pack_padded_sequence.html) |

Split chromosomes, donors, or source records before creating overlapping windows
or packed examples. Record discarded bases, truncated records, special tokens,
and the mapping from every packed segment back to its source record. Padding-free
flattening is a data-layout choice with no claimed speedup in this report.

## Use domain models only for a matching task

The managed AlphaGenome and Genomic Intelligence routes call hosted prediction
APIs. [AlphaGenome API overview](https://www.alphagenomedocs.com/),
[Genomic Intelligence API overview](https://docs.genomicintelligence.ai/).
The candidates below provide documented local interfaces. Hosted inference and
local training need separate privacy, provenance, and reproducibility decisions.

| Candidate | Task fit and execution | Integration decision |
| --- | --- | --- |
| **TranscriptFormer** | Local cell or contextual gene embedding inference from H5AD. The CLI documents backed reads with per-row densification for large inputs. It expects raw counts and Ensembl IDs. [Repository](https://github.com/czi-ai/transcriptformer) | Use for an embedding evaluation against scvi-tools and a simple baseline. PyPI 0.6.1 pins AnnData 0.11.4, Scanpy 1.11.2, PyTorch 2.5.1, and CELLxGENE Census 1.17. These pins conflict with the managed research and Transformer profiles. Use a separate environment. [Package metadata](https://pypi.org/pypi/transcriptformer/json) |
| **STACK** | Local embeddings and in-context generation over cell-by-gene chunks. The native CLI also documents training and frozen-teacher fine-tuning. [Repository](https://github.com/ArcInstitute/stack) | Evaluate when cross-cell context or perturbation response is the target. The project documents sparse HDF5 loading and a tested PyTorch 2.5.1 environment. Code, weights, and outputs carry non-commercial terms. Review the license and keep the run project-scoped. [Runtime](https://github.com/ArcInstitute/stack#system-requirements), [licenses](https://github.com/ArcInstitute/stack#licenses) |
| **Evo 2** | Local DNA likelihoods, embeddings, and generation through Vortex. The authors route training and fine-tuning through Savanna or NVIDIA BioNeMo. NVIDIA also documents a hosted API. [Repository](https://github.com/ArcInstitute/evo2) | Use for a sequence task that needs its StripedHyena 2 architecture or long context. The native runtime targets Linux or WSL2 with CUDA. The 7B models support BF16 without Transformer Engine. The 1B, 20B, and 40B models require FP8 and Hopper. Validate the author's numerical tests on the selected hardware. [Requirements and training](https://github.com/ArcInstitute/evo2#setup) |

Three other candidates need more review before a default route:

- Geneformer documents raw counts, an `ensembl_id` gene attribute, and an
  `n_counts` cell attribute for tokenization. [Geneformer tokenizer](https://geneformer.readthedocs.io/en/latest/geneformer.tokenizer.html).
  Current maintenance and compatibility with Transformers 5.18.0 remain
  unverified in this review.
- The Nucleotide Transformer card documents 6-mer tokenization and local masked
  language model embeddings. It requires `trust_remote_code=True`, and its card
  still instructs users to install Transformers from source. Review and pin the
  custom code, then test the managed release before use. [Model card](https://huggingface.co/InstaDeepAI/nucleotide-transformer-v2-500m-multi-species).
- TEDDY documents local training and model-specific normalization, but its Hub
  history ends on 2025-09-08. [Model card](https://huggingface.co/Merck/TEDDY),
  [Hub history](https://huggingface.co/Merck/TEDDY/commits/main). Reassess it if
  maintenance resumes or a project deliberately pins that artifact.

## Evaluate biological and predictive validity together

### Integration benchmarks

Use `scib-metrics` when the task is single-cell integration. Its `Benchmarker`
compares candidate embeddings in `obsm` using biological-conservation and
batch-correction metrics. Defaults include label conservation, cluster agreement,
local batch mixing, graph connectivity, and principal-component regression.
[Benchmarker API](https://scib-metrics.readthedocs.io/en/stable/generated/scib_metrics.benchmark.Benchmarker.html),
[BioConservation](https://scib-metrics.readthedocs.io/en/stable/generated/scib_metrics.benchmark.BioConservation.html),
[BatchCorrection](https://scib-metrics.readthedocs.io/en/stable/generated/scib_metrics.benchmark.BatchCorrection.html).

Supply normalized, unintegrated `adata.X` for the baseline PCA, a valid HVG mask,
batch and label keys, and each candidate embedding. Include an explicit
unintegrated embedding when available. Retrieve per-metric results with
`get_results(min_max_scale=False)` before considering an aggregate score.
The project documents deviations from the original scIB implementation and says
not to compare their numeric values directly. [scib-metrics scope](https://scib-metrics.readthedocs.io/en/latest/).

Version 0.6.3 requires Python 3.12 or newer and includes JAX, JAXlib, Scanpy,
Numba, and UMAP dependencies. [0.6.3 package metadata](https://pypi.org/pypi/scib-metrics/0.6.3/json).
Evaluate it as an evaluation-only dependency first. Keep its environment and
version recorded with the results.

### Minimum evaluation sequence

1. **Define the estimand and split unit.** State whether the result should
   generalize to new cells, donors, samples, chromosomes, species, or time
   periods. Materialize grouped train, validation, and test IDs before learned
   preprocessing.
2. **Compare on identical splits and features.** Include a simple task baseline,
   an unintegrated representation for integration, and the existing scvi-tools
   route where scientifically appropriate. Keep model selection on validation
   groups.
3. **Report predictive results by independent group.** Give per-donor or
   per-sample class-specific metrics and a macro-summary across groups. Include
   pooled metrics with group counts when cell-level decisions matter. Assess
   calibration when probabilities drive decisions. Repeat with recorded seeds.
4. **Report integration metrics individually.** Cover biological conservation and
   batch correction. Inspect label-aware results and failure cases rather than
   selecting a model from mixing or a UMAP alone.
5. **Check generative fit and scientific endpoints.** SCVI exposes held-out ELBO
   and posterior predictive sampling. Use them for model checking on fixed splits
   and features, then test the biological quantities that motivate the analysis.
   [SCVI evaluation methods](https://docs.scvi-tools.org/en/1.5.3/api/reference/scvi.model.SCVI.html).
6. **Explain only the evaluated output.** Use SHAP to describe a fixed model's
   output with an explicit background population and output index. Validate the
   explanation against the model output. Attribution does not replace predictive
   validation or establish a biological mechanism. [SHAP documentation](https://shap.readthedocs.io/en/latest/).
7. **Persist the complete contract.** Record split IDs, feature order, vocabulary
   and mapping revisions, model and dataset revisions, preprocessing, seeds,
   package versions, hardware, and evaluation code. Use the existing LaminDB
   route when project-level artifact lineage is required.

## Maintenance and maturity evidence

These entries show the release or repository activity reviewed at the cutoff.
They are not upgrade instructions for the managed pins.

| Project | Evidence reviewed | Routing implication |
| --- | --- | --- |
| Transformers | [5.18.0 release](https://github.com/huggingface/transformers/releases/tag/v5.18.0), also the managed pin. | Use the managed Trainer and collator APIs, then check the exact model architecture and remote-code requirement. |
| Lightning | [2.6.6 release](https://github.com/Lightning-AI/pytorch-lightning/releases/tag/2.6.6), including checkpoint-loading security fixes. | Keep the managed custom-training route and load only trusted checkpoints. |
| scvi-tools | Managed pin 1.5.1. [1.5.3 release](https://github.com/scverse/scvi-tools/releases/tag/1.5.3) and [1.5.3 API](https://docs.scvi-tools.org/en/1.5.3/api/index.html) reviewed upstream. | Verify annbatch and split APIs in the actual environment. The custom training datamodule remains experimental in 1.5.3. |
| annbatch | [0.3.1 release](https://github.com/scverse/annbatch/releases/tag/v0.3.1), uploaded 2026-10-06. [Package metadata](https://pypi.org/pypi/annbatch/0.3.1/json). | Active pre-1.0 loader. Pin minor releases and test collection compatibility. |
| scib-metrics | [0.6.3 release](https://github.com/YosefLab/scib-metrics/releases/tag/v0.6.3), uploaded 2026-12-08. [Package metadata](https://pypi.org/pypi/scib-metrics/0.6.3/json). | Current integration-evaluation candidate with a documented benchmark pipeline. |
| TranscriptFormer | PyPI 0.6.1 was uploaded 2025-11-06. A 2026-11-23 [dependency commit](https://github.com/czi-ai/transcriptformer/commit/2ce3b4aa071192202ae30cbc9f91b33c6d8be2ed) reports a PyTorch 2.13.0 bump. | Repository activity is current, but the released dependency set is older and the README constraint differs from the later commit. Validate the selected artifact. |
| STACK | [0.1.3 release](https://github.com/ArcInstitute/stack/releases/tag/v0.1.3), 2026-03-16, plus a 2026-04-28 [default-branch commit](https://github.com/ArcInstitute/stack/commits/main). | Current native candidate with non-commercial terms and a pre-1.0 release line. |
| Evo 2 | 2026-06-19 [default-branch commit](https://github.com/ArcInstitute/evo2/commit/53f195997257c56c00e5ef8d33a54f5baad143a6), including runtime and evaluation changes. | Current native candidate. Hardware and numerical validation are part of adoption. |

## Unresolved questions

- Does the managed scvi-tools 1.5.1 environment pass the intended `external_indexing`
  and `setup_annbatch` workflows on a small real slice? The detailed API review
  here used upstream 1.5.3 documentation.
- What is the safest way to represent donor-disjoint collections with annbatch's
  pre-shuffled layout? The documented `AnnbatchDataModule.set_split` creates
  disjoint ranges, not a documented donor-grouping contract. Build split-specific
  collections or validate another explicit mapping before training.
- Which normalization and vocabulary coverage does each native model receive from
  the intended data? Report out-of-vocabulary rates, duplicate mappings, count
  clipping, retained nonzero values, and empty cells for each donor.
- Does TranscriptFormer's next released environment resolve the difference between
  the 0.6.1 PyTorch pin and the 2026-11-23 dependency commit? Until then, treat
  compatibility with the managed PyTorch 2.14.1 profile as unverified.
- Are Geneformer's current release and tokenizer compatible with Transformers
  5.18.0? Does the Nucleotide Transformer's reviewed remote code support the same
  release and the proposed collator? Both need runtime checks before routing.
- Which STACK or Evo 2 checkpoint fits the target hardware, license, species, and
  scientific task? No local hardware or model-quality comparison was performed.
- Which scib-metrics should be primary for a given atlas design, and how stable are
  they across donors, labels, seeds, and neighborhood choices? The intended study
  needs a declared metric set and biological endpoints rather than a universal
  aggregate target.
