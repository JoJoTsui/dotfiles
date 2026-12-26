# Optional bundle verification

The current optional catalog has 43 direct package pins in 43 environments:
12 in `bio`, four in `bio-extra`, 25 in `developer`, one in `desktop`, and one
in `gpu`. `developer-portable` is a compatibility/configuration selector with
no package rows; all former portable packages are common defaults on their
declared targets. Common and developer environment ownership is disjoint, and
fnm is absent from every active package group.

The common catalog has 76 environments and 77 direct package pins. Yazi,
7-Zip, Poppler, FFmpeg, Chafa, ImageMagick and resvg are common on all
targets. Linux and WSL also install `file`. See [preview checks](../YAZI.md).
The curl entry is gated behind `bio-extra`, alongside Salmon, Sambamba, KMC and
GDC Client. Bundle selection is independent of host role, and common defaults
select no optional bundle.

## Forward-looking pin policy

Follow project locks first. Prefer Pixi global with `conda-forge` and
`bioconda` for bioinformatics CLIs. Select the newest compatible release for
the target and verify the exact installed executable. If Pixi lacks the desired
release, use a verified upstream binary or a language-native installer with an
exact locked version in an authorized prefix. Keep Python libraries in project
environments and Rust library dependencies in `Cargo.lock`.

The current catalog includes fastp 1.4.0, minimap2 2.31, Aardvark 1.3.0,
optional GDC Client 2.7.0, optional Salmon 2.13.0, and curl 8.24.0 behind
`bio-extra`. See [CLI pins and installation](../HIGH_PERFORMANCE_BIOINFORMATICS.md#cli-pins-and-installation)
for the release-note decisions. The earlier 34-environment bio resolution was
for the previous 17-environment catalog and does not validate the revised
split or pins. It was resolution only; no Linux executables were installed or
run. Counts and execution evidence below describe their dated catalog states,
not proof that the updated inventory was installed.

On 2026-12-16, the maintained `test_package_resolution.py` check used Pixi
0.83.0 to produce a real candidate lock for every generated common and optional
bundle environment on every declared target profile, including optional
common-catalog curl. This was dependency resolution in an isolated temporary
workspace, not installation or native/foreign executable evidence. Rclone stays
at 1.76.0 because the 1.76.1 registry release currently has macOS artifacts
only, while 1.76.0 covers every declared target.

Firefox is disabled in the current catalog. Selecting `--bundles desktop`
installs Zed without Firefox, and source application always ignores the legacy
Firefox launcher. Existing device installations are preserved. Firefox results
below are historical evidence, not current installation instructions.

## Checks performed

The public-boundary tests exercise explicit selection overriding environment
input, early unsupported/invalid rejection without state creation, actual
copy-mode application of the complete selected inventory and gated payloads,
exact package/channel/prerequisite plans, device-registry preservation, and
non-uninstalling deselection. Plans for all 14 accepted profile combinations
have no optional bundle packages or default curl. `fetchChromSizes --help` is
harmless; its managed transport is the `bio-extra` common-catalog curl over
HTTPS.

On 2026-10-13, Pixi 0.81.0 produced a real workspace lock for 100 independent
tool/subdir environments covering all 78 logical tools. These comprise
Linux x86-64/ARM64 bio and GPU, Linux x86-64 developer, and Linux x86-64,
macOS Intel/Apple silicon, and Windows x86-64 desktop. Linux package subdirs
also supply the declared WSL inventory. The solver used explicit named
platform baselines of glibc 2.28 and macOS 14.2. WSL runtime behavior remains
separate. Published artifact metadata alone was not counted as resolution.

The resolution artifacts and solver output were retained outside source state
under `/tmp/dotfiles-implementation/bundle-resolution`. They are generated
evidence, not a Pixi global installation lock. Exact direct pins remain in
`deployment/bundle-tools.tsv`; global installation can still choose different
builds or transitive dependencies. Repeat the maintained resolution check after
changing those pins.

The first real Linux install exposed every requested command, preserved the
unrelated test tool and all bundles after deselection, and passed representative
bio/GPU/developer/Zed diagnostics. Firefox's version diagnostic found a missing
Linux X11 runtime library; that red result led to pinned Linux GTK/X11/audio/
D-Bus dependencies and a process-scoped user launcher. The corrected test then
passed both complete bundle installation and reapplication with `none`,
including samtools/seqkit, NVTOP, Firefox, Zed, sd/ShellCheck, Herdr/Zellij, the
DuckDB Python API, and bio-helper diagnostics. All 78 tool environments and
their selected exposures were installed in the separate Linux home. The known
pending-agent failure after those successful stages was kept distinct from
full-bootstrap completion. Actual GPU telemetry and graphical workloads are
not established by installing a package or running its version diagnostic.

After merging the completed shell and adapters, the same isolated test
passed full bootstrap twice with `--agents none`, including default CodeGraph
installation and managed shell preparation. Combined source/shell/agent/bundle
discovery passed 34 checks, with six separately reported opt-in verification
skips. This supplies actual Linux execution evidence for the combined slice.

## Native bundle execution

The default native runners install common defaults only, so optional bundle
selection had its own dedicated slot added rather than doubling the matrices. A
`desktop` job runs per native platform, passing `--bundles desktop` into
`bootstrap` and checking that the selection reaches the native plan and that
each matching exposure resolves to a managed file inside the temporary device
home.

On 2026-10-14 at commit `b64fedb` both slots passed:

- **macOS** (Apple silicon, workstation): run
  [38566605510](https://github.com/JoJoTsui/dotfiles/actions/runs/38566605510).
  `firefox --version` returned `Mozilla Firefox 157.0.1`.
- **Windows** (x86-64, workstation): run
  [38566605610](https://github.com/JoJoTsui/dotfiles/actions/runs/38566605610).

The exposed `zed` command accepted `--help` (`The Zed CLI binary.`) but refused
`--version` on a session-less runner. A graphical session is a host prerequisite
that `bundles.tsv` declares never to be provisioned implicitly, so the checks
accept the first harmless diagnostic a command runs and record which one it
was; a command that accepts neither still fails. The Intel macOS, remote-compute,
WSL and ARM cells are not claimed by these slots.

## Repeatable checks

Use Python 3.11 or newer for complete TOML registry assertions, a real isolated
Chezmoi binary, and the pinned Pixi binary. Ordinary deterministic checks:

```bash
DOTFILES_TEST_CHEZMOI=/path/to/chezmoi python3 -m unittest discover -s tests -p test_bundles.py -v
```

The foreign solver starts from public plans and saves its generated workspace,
real lock, and diagnostics in an optional retained temporary directory:

```bash
DOTFILES_TEST_BUNDLE_RESOLUTION=1 \
DOTFILES_TEST_PIXI=/path/to/pixi \
DOTFILES_TEST_BUNDLE_RESOLUTION_ROOT=/tmp/dotfiles-bundle-resolution \
python3 -m unittest discover -s tests -p test_bundle_resolution.py -v
```

The network/native test installs the full selected set in its own home, checks
common and selected Pixi exposures during bootstrap, runs representative
harmless diagnostics for common, bio, bio-extra, GPU, desktop and developer
commands, and reapplies with `none` to prove preservation:

```bash
DOTFILES_TEST_BUNDLE_INSTALL=1 \
DOTFILES_TEST_BUNDLE_HOME=/tmp/dotfiles-bundle-native/home \
python3 -m unittest discover -s tests -p test_bundle_install.py -v
```

`DOTFILES_TEST_BUNDLE_SELECTION=bio,gpu` can select a smaller native sample.
Supplied native-test managers through `DOTFILES_TEST_PIXI` and
`DOTFILES_TEST_CHEZMOI` must be under `/tmp`; the source executables are read
only. The fixture copies just the supplied Pixi binary into its designated
managed bin so fresh shells discover it; it shares no writable installed
prefix. All writable package/XDG/cache state follows the separate test home. Logs for
both application attempts stay in that home. The test never imports history,
authenticates accounts, starts daemons, changes drivers/capabilities, or indexes
user projects. Historical pre-ticket-04 midpoint evidence remains separate
from the combined full-bootstrap result above.

## Runtime prerequisites and remaining evidence

- GPU: compatible visible hardware and driver telemetry interfaces; WSL also
  depends on its Windows host driver. Ordinary user bootstrap changes neither.
- Desktop: an actual graphical session and compatible graphics; macOS 14.2 or
  newer, or WSLg/an explicitly configured WSL display.
- Developer: glibc 2.28 or newer; kernel/container permissions can limit
  bubblewrap. Cloud accounts, project SDKs, Rust toolchains, Lark services,
  Headroom's optional local service, and reference datasets are set up on use.
- Native macOS/Windows bundle execution has passed for `desktop` as recorded
  above; a graphical session and compatible graphics remain host prerequisites
  this deployment never provisions, and actual WSL, ARM and GUI telemetry checks
  stay separate from a solver result or a package install.

Primary pin and constraint inputs were the published package records, including
[Bioconda tgv](https://api.anaconda.org/package/bioconda/tgv),
[Bioconda samtools](https://api.anaconda.org/package/bioconda/samtools),
[KMC](https://api.anaconda.org/package/bioconda/kmc),
[Zed](https://api.anaconda.org/package/conda-forge/zed), and
[Firefox](https://api.anaconda.org/package/conda-forge/firefox).
The retained extras also use primary records for
[ShellCheck](https://api.anaconda.org/package/conda-forge/shellcheck),
[shfmt](https://api.anaconda.org/package/conda-forge/go-shfmt),
[sd](https://api.anaconda.org/package/conda-forge/sd), and
[curl](https://api.anaconda.org/package/conda-forge/curl).
[NVTOP's upstream requirements](https://github.com/Syllo/nvtop) distinguish
telemetry facilities from package installation.
