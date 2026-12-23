## T9K remote jobs

Before preparing, submitting, monitoring, or diagnosing a T9K job, read
`~/.local/share/dotfiles/t9k-automation/README.md`. Prefer submitting compute
work as a job over running it in the submitting pod while project quota
allows. Report a quota limit and get the user's authorization before using
`--force` or `--skip-quota-check`.

A submitted job runs in a fresh non-login worker with its own `$HOME`, `/tmp`
and shell state. Use the managed `~/.local/bin/t9k-run-job` launcher and its
managed Python for quota checks. Check `--print` for absolute worker paths
under mounted PVCs such as `/t9k/mnt/...`. Set `DOTFILES_JOB_ENV_ROOT` in the
project's `env.sh` when a persistent managed CLI environment was prepared for
the worker image. The worker script then sets `HOME`, `PIXI_HOME`,
`DOTFILES_COMMON_BIN` and `PATH` and verifies `DOTFILES_JOB_REQUIRED_TOOLS`.
Set `DOTFILES_JOB_LINK_HOME` to the mounted legacy `link-home.sh` when the
submission host uses that symlink layout. The worker runs it with
`--links-only --skip-privileged` before sourcing `.env_core`, so it restores
user-owned CLI links without attempting `/etc` changes or an interactive sudo.
Source a trusted worker `.env_core` only after that root is selected. Link only
missing prerequisites and verify paths, tools and limits before starting work.
Run the server-side dry-run before submitting.
Use shared A40 or A100 GPUs for GPU jobs, sample GPU utilization during
execution, and verify exit codes, terminal status and PVC artifacts.

For Python jobs, prepare the environment from the repository's main worktree.
For a `pyproject.toml` project, use `uv sync --locked` and pass its absolute
`.venv` as `DOTFILES_JOB_VENV`. A Pixi-only Python project can omit that
variable and run through its Pixi manifest. When the project also has
`pixi.toml`, run `pixi install --manifest-path <main>/pixi.toml --locked` and
pass that manifest as `DOTFILES_JOB_PIXI_MANIFEST`. When Pixi is configured by
`[tool.pixi]` in `pyproject.toml`, pass the main `pyproject.toml` path instead.
A mixed uv and Pixi project must pass both environment variables. Use the
manifest for missing binaries or system libraries. The worker must keep the uv
interpreter first for Python and use `pixi run --manifest-path ... --locked`
for Pixi tools. Do not use a sibling worktree environment, `/opt/conda`, or an
image Python as a fallback.

The mounts differ by tens of times in I/O speed. Put the working directory,
checkpoints and I/O-heavy inputs on the SSD mount `/t9k/mnt/joey`, and copy
what a teammate needs to the shared `/t9k/mnt/WorkSpace`. See "Storage on the
mounts" in the README.

The host can reboot at any time and kills every process in the pod. Only
`/tmp` and the rest of the container's writable layer are lost. Use `/tmp`
only for scratch you can lose, back it up to a mount at every checkpoint, and
always duplicate long-running work on a persistent mount.

Keep CPU and memory requests small. Set limits from the measured peak plus a
small margin. Do not use project maximums as defaults because large limits can
queue behind jobs that need the resources. Every pod has a hard cgroup memory
ceiling, and page cache counts against it.
Run `python3 "$HOME/.local/lib/dotfiles/resource_budget.py"` before a build or
a large read, and stop when `cgroup_memory_headroom_bytes` is under 10 percent
of `cgroup_memory_limit_bytes`. See "Pod limits" in the README.
