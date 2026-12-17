# BIOxAI model development

Use this guide for genomics and single-cell model architecture, training, data
representations, and scientific evaluation. Keep file-format and CLI work in
`BIOXAI.md`. Follow the project manifest, lockfile, and tests first. Prefer the
newest compatible dependency during a deliberate update, but preserve a
compatibility pin until a tested migration. Keep Python packages in project
environments.

## Model input contract

- Store measured, unnormalized counts in `adata.layers["counts"]` before
  normalization. Record what `.X`, `.raw`, and every layer contain; `.raw` is a
  snapshot and does not guarantee counts. [AnnData semantics](https://anndata.readthedocs.io/en/stable/generated/anndata.AnnData.raw.html)
- Register the intended count layer explicitly, for example
  `SCVI.setup_anndata(adata, layer="counts", ...)`. Check the selected model's
  likelihood and preprocessing contract rather than inferring it from values.
- Record species, annotation release, stable feature-ID column, model vocabulary
  revision, suffix and mapping policy, feature order, duplicate mappings, and
  out-of-vocabulary rates. Measure retained genes and expression per group.
- Choose the independent unit from the question: donor, sample, patient,
  chromosome, species, source record, or time period. Create disjoint splits
  before windows, augmentation, feature selection, or learned preprocessing.
- Keep sparse data sparse until a model operation requires density. Densify only
  a bounded batch and record source layout, shape, `nnz`, dtype, destination
  device, and resulting allocation. Do not transfer a full matrix to a GPU.

TranscriptFormer expects unnormalized counts, but its automatic input mode checks
`adata.raw.X` before `adata.X`. A `.raw` snapshot containing log-normalized values
can therefore violate its input contract. Use a model-specific input object, or
select `--use-raw=False` only when `.X` contains the required counts; record
clipping and scaling. [Input contract](https://github.com/czi-ai/transcriptformer#input-data-format-and-preprocessing)

## Architecture and training

| Model situation | Start here | Required checks |
| --- | --- | --- |
| Probabilistic RNA, CITE-seq, ATAC, or multimodal omics | The matching scvi-tools model and registered modality/count contract. | Validate inputs, external group splits, feature order, validation history, and posterior outputs. Treat custom datamodule APIs as version-specific. |
| Compatible Hub Transformer | Transformers Trainer with the matching tokenizer and collator; add PEFT after inspecting target modules; use `Unsloth` for memory-efficient fine-tuning of supported models. | Compare adapter, task-head, full fine-tuning and `Unsloth` where feasible on identical splits. Do not assume PEFT or `Unsloth` supports every architecture. |
| Custom PyTorch architecture or loop | Lightning `LightningModule` and `LightningDataModule`, with checkpoint and early-stopping callbacks. | Prove one-device correctness first. Test DDP, FSDP, or DeepSpeed separately and measure end-to-end scaling. [Strategies](https://lightning.ai/docs/pytorch/stable/common/trainer.html#strategy) |
| Domain-specific architecture | The author's native inference or training interface. | Preserve native tokenization, preprocessing, checkpoints, and evaluation. Do not force it into Trainer, PEFT, or SDPA without compatibility evidence. |
| Single-cell optimal transport or mapping | `moscot` with its OTT-JAX stack. | Pin the JAX/OTT stack together. Verify cost matrices, sparsification, device placement and donor-disjoint splits against a simple baseline. |

For custom attention, compare PyTorch SDPA masks, shapes, values, and gradients
against an eager reference on a tiny fixture. Disable dropout for evaluation and
profile the selected backend before claiming an attention-kernel speedup.

## Loading and representations

| Need | Route | Boundary |
| --- | --- | --- |
| Custom models over multiple on-disk AnnData objects | Evaluate `annbatch.Loader` with selected layers and `obs` columns. | Build donor/sample-disjoint collections before pre-shuffling. Preserve categorical codes and feature registries, pin the pre-1.0 API, and test one complete epoch. [annbatch](https://github.com/scverse/annbatch) |
| Supported row-oriented sequence corpora | Hugging Face Datasets streaming with split-aware sharding and bounded shuffle buffers. | Streaming is not random access. Keep sparse AnnData on the scvi-tools or annbatch path. |
| Ordinary variable-length Transformer batches | Start with `DataCollatorWithPadding`. | Preserve masks, label padding, lengths, and truncation policy. |
| Padding-free Transformer batches | Use `DataCollatorWithFlattening` only when the model and attention path support flattened sequences. | Check position offsets and sequence isolation against a padded reference. [Collators](https://huggingface.co/docs/transformers/main_classes/data_collator) |
| Recurrent networks | Use `pack_padded_sequence` only on an RNN path accepting `PackedSequence`. | Preserve CPU lengths and check the sorting contract. |

Split source groups before overlapping windows or packed examples. Record window
boundaries, discarded bases, truncation, special tokens, and the mapping from
every segment back to its source record. Tune chunks and workers against the
actual access pattern without nested worker pools or hidden dense conversions.

## Domain model routes

| Candidate | Appropriate local route | Adoption checks |
| --- | --- | --- |
| TranscriptFormer | Cell or contextual gene embedding inference. | Compare against scvi-tools and a simple baseline; verify counts, Ensembl IDs, vocabulary coverage, and its separate dependency environment. |
| STACK | Cross-cell in-context modeling or native fine-tuning. | Review non-commercial terms, checkpoint and output licenses, sparse-input semantics, hardware, and perturbation endpoints. [STACK](https://github.com/ArcInstitute/stack) |
| Evo 2 | DNA likelihoods, embeddings, generation, or native fine-tuning for a matching sequence task. | Check the native runtime, CUDA/FP8/BF16 requirements, long-context numerics, license, and scientific output. [Evo 2](https://github.com/ArcInstitute/evo2) |

Keep each domain model in a project-specific environment. Geneformer and
Nucleotide Transformer remain compatibility-review candidates, including remote
code and tokenizer checks, rather than defaults. Hosted AlphaGenome and Genomic
Intelligence prediction stays separate from local training and its privacy,
provenance, and reproducibility decisions.

Promote a domain model to a managed skill only after a real slice passes
input-contract checks, a small local run, license review, and independent donor,
sample, or chromosome holdout evaluation. Release activity does not establish a
local speedup or scientific superiority.

## Scientific evaluation

1. Define the estimand and independent split unit. Materialize grouped train,
   validation, and test IDs before learned preprocessing and keep test groups
   outside model selection.
2. Compare models on identical splits and features with a simple task baseline.
   Report predictive metrics per donor/sample and a macro-summary across groups;
   assess calibration when probabilities drive decisions.
3. For single-cell integration, evaluate `scib-metrics` with an unintegrated
   baseline. Inspect biological-conservation and batch-correction metrics
   individually instead of selecting from an aggregate or UMAP alone.
   [Benchmarker](https://scib-metrics.readthedocs.io/en/stable/generated/scib_metrics.benchmark.Benchmarker.html)
4. For probabilistic models, use held-out ELBO and posterior predictive checks on
   fixed splits, then evaluate the biological quantities motivating the study.
5. Use SHAP only after predictive validation, with an explicit background
   population and output index. Attribution does not establish mechanism.
6. Persist split IDs, feature order and vocabulary revisions, preprocessing,
   model and dataset revisions, seeds, package versions, hardware, and evaluation
   code. Use LaminDB when project-level artifact lineage is required.
