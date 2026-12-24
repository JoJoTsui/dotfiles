# Python, Rust, long jobs and memory

Follow the project's manifest, lockfile, supported toolchain and tests first.
This guide records the shared engineering defaults for 2026. A project rule
wins when it is more specific.

## Project environments

Apply this selection in every repository. Inspect the manifests in the main
worktree before choosing a runtime.

### Agent procedure for combined uv and Pixi projects

When a repository uses both managers, follow these steps in order.

1. Resolve the main worktree with `git worktree list --porcelain`. Set
   `main_worktree` to its absolute path, `UV_PROJECT_ENVIRONMENT` to
   `$main_worktree/.venv`, and `pixi_manifest` to the main `pixi.toml` or the
   main `pyproject.toml` containing `[tool.pixi]`.
2. Prepare both environments from the main worktree only.
   ```bash
   export UV_PROJECT_ENVIRONMENT="$main_worktree/.venv"
   uv sync --locked --project "$main_worktree"
   pixi install --manifest-path "$pixi_manifest" --locked
   ```
   A sibling worktree never creates `.venv` or `.pixi`.
3. Run Python with the uv interpreter. Run a command that needs Pixi tools or
   libraries through Pixi while preserving that interpreter.
   ```bash
   pixi run --manifest-path "$pixi_manifest" --locked -x \
     "$UV_PROJECT_ENVIRONMENT/bin/python" path/to/script.py
   ```
4. For an interactive Bash shell, evaluate
   `pixi shell-hook --manifest-path "$pixi_manifest" --locked`, then prepend
   `$UV_PROJECT_ENVIRONMENT/bin` to `PATH`. Verify `command -v python` and
   `python -c 'import sys; print(sys.executable)'` before running work.
5. Install Python packages into the uv project. Declare compiled libraries and
   non-Python executables in Pixi. Keep Pixi `site-packages` out of
   `PYTHONPATH`. A package available only through Pixi means the whole program
   runs with Pixi's Python.
6. For a remote job, mount the main worktree and pass `DOTFILES_JOB_MAIN_ROOT`.
   Pass `DOTFILES_JOB_VENV` when uv owns Python. Pass
   `DOTFILES_JOB_PIXI_MANIFEST` when Pixi supplies tools or system libraries.
   The worker must use the uv interpreter through `pixi run -x` when both managers
   are present. Missing project environments fail setup. `/opt/conda` and
   image Python are never fallback runtimes.

## Python

- Keep project metadata and tool settings in `pyproject.toml`. Keep dependencies
  in the project's lockfile. Use `uv run --locked` in checks that must not
  change the lock, and use the project's environment for imports and tests.
- A `pyproject.toml` project uses uv as its Python environment manager. Let that
  manifest own the Python
  environment. Resolve the main worktree with `git worktree list --porcelain`,
  set `UV_PROJECT_ENVIRONMENT` to its absolute `.venv` path, and use
  `uv run --project "$main_worktree" --locked ...`. Do not create a separate
  `.venv` in an agent worktree. If the main worktree, manifest or required
  environment is unavailable, stop and report it
  instead of selecting a system Python or an untracked conda environment.
- Use Ruff for formatting and linting. Use the project's type checker, such as
  `ty`, mypy or pyright. Type and validate data at I/O boundaries, then keep
  internal functions narrow and typed.
- Prefer small modules with explicit inputs and return values. Keep side effects
  at the edges. Use iterators, chunked reads and bounded queues for large data.
  Treat `list(...)`, `.collect()`, `.toarray()` and full-file reads as memory
  decisions that need a measured bound.
- Profile a representative workload before changing an algorithm or moving code
  to Rust. Record wall time, CPU time, peak RSS, I/O and output parity. Use
  `fast-anything` only for a profiled pure hot function, and verify every
  recorded call before enabling the port.
- Use asynchronous code for concurrent I/O when the project already supports it.
  Use processes or bounded native worker pools for CPU work. Set worker and
  thread counts from the resource probe instead of the host's visible CPU count.

## Rust

- Keep the workspace layout and toolchain policy in `Cargo.toml` and
  `rust-toolchain.toml` when the project uses one. Commit `Cargo.lock` for
  applications and follow the project's lock policy for libraries. Avoid
  unreviewed global Cargo installs.
- Run `cargo fmt --check`, `cargo check`, `cargo test` and `cargo clippy` with
  the project's feature and target set. CI may deny warnings. Do not suppress a
  lint without a local reason and a narrow scope.
- Keep one Rust toolchain owner. Follow `rust-toolchain.toml` and rustup when
  the project declares them. When the project declares Rust and native
  libraries in Pixi, run Cargo through
  `pixi run --manifest-path "$pixi_manifest" --locked` and do not mix an
  unrelated rustup compiler into that command.
- Return `Result` for recoverable failures and validate external data once at
  the boundary. Do not use `unwrap` or `expect` for input, network or file
  errors. Borrow slices and strings where ownership is not required. Remove
  needless `clone`, allocation and conversion from hot loops after profiling.
- Stream files with buffered readers and writers. Bound channels and worker
  pools. Cap Rayon and library threads to the execution budget. Benchmark a
  release build with representative data. Compare end-to-end output, peak RSS
  and error behavior before claiming a speedup.

## Python and Rust extensions

- Use PyO3 with maturin for a Rust extension that has a Python API. Keep the
  Python package metadata in `pyproject.toml`, the Rust package metadata in
  `Cargo.toml`, and both lockfiles under the project's policy.
- Keep a mixed project layout with a Python package directory beside
  `Cargo.toml` and `src/lib.rs`. Make the Cargo library name, maturin module
  name and `#[pymodule]` name agree. Keep generated extension files out of Git.
- Convert Python values at the boundary and return `PyResult` for Python-facing
  failures. Use PyO3's `Python<'py>` and `Bound<'py, T>` types. Run Rust-only
  CPU or I/O work inside `Python::detach` when other Python threads need to
  make progress. Do not send GIL-bound Python objects into that closure.
- Build a release wheel with `maturin build --release`, install that wheel in a
  clean project environment, and test the import and public API. Test every
  supported interpreter and platform. Use the `abi3` feature only when the
  supported Python API and minimum version justify it.
- In a mixed PyO3 project, keep Python and maturin in the uv venv. Let Pixi
  provide Cargo, C libraries and other native build tools. Run maturin through
  Pixi with the uv executable path when the build needs those tools.
  ```bash
  pixi run --manifest-path "$pixi_manifest" --locked -x \
    "$UV_PROJECT_ENVIRONMENT/bin/maturin" build --release
  ```
- Pixi binaries remain in Pixi's environment. Expose them with `pixi run` or
  `pixi shell-hook`; do not copy them into `.venv`. Do not add Pixi's
  `site-packages` to the uv interpreter's `PYTHONPATH`.
- Treat free-threaded Python as a separate compatibility target. Test it with
  the matching PyO3 configuration before publishing a wheel for that target.

## DevOps checks

- Run `dotfiles-dev-check status python` and `dotfiles-dev-check status rust`
  before selecting tools. Run `dotfiles-dev-check python` for Ruff and ty. Run
  the project's locked test command separately, such as `uv run --locked pytest`.
- Run `dotfiles-dev-check rust` for rustfmt, offline locked Cargo check and
  test, and Clippy with warnings denied. Install `rust-analyzer` for editor
  checks. If Pixi owns the Rust toolchain, run
  `pixi run --manifest-path "$pixi_manifest" --locked -x dotfiles-dev-check rust`
  so Cargo and its native libraries come from the project environment. Do not
  report static checks as test results.
- Run `dotfiles-dev-check github-actions` on GitHub workflow files when the
  managed actionlint tool is available. Keep action references pinned by
  commit, use the project's lockfiles, and retain artifact checksums or counts
  in CI reports.
- Keep CI commands aligned with local checks. Record skipped checks and the
  reason. Do not add network access to an offline check to make it pass.

## Long-running jobs

Treat the agent turn as the control plane. Do not keep the turn waiting for
training, a cluster job, a large build or another long operation.

1. Create a persistent run directory. Record the command, non-secret
  environment summary, resource snapshot, start time, stdout, stderr, PID or
   job name, and expected artifacts.
2. Submit T9K work with the managed `~/.local/bin/t9k-run-job` launcher. Run
   `--print` and the server-side dry run before `t9k-run-job --no-wait`.
   Read `~/.local/share/dotfiles/t9k-automation/README.md` for paths, quota,
   worker environment, status, logs and artifact checks. A worker has a fresh
   home. Set `DOTFILES_JOB_ENV_ROOT` in the project `env.sh` only when a
   compatible managed environment exists on a persistent mount.
   When the submission host depends on legacy home symlinks, set
   `DOTFILES_JOB_LINK_HOME` to its mounted `deployment/legacy/link-home.sh`.
   The worker runs `--links-only --skip-privileged` before loading `.env_core`,
   so user-owned CLI links return without an interactive sudo step.
   Python jobs must mount the main worktree and pass its absolute path as
   `DOTFILES_JOB_MAIN_ROOT`. When `pyproject.toml` is present, also pass its
   uv-managed `.venv` as `DOTFILES_JOB_VENV` and run that interpreter. When a
   Pixi manifest supplies missing binaries, pass it as
   `DOTFILES_JOB_PIXI_MANIFEST` and use `pixi run --manifest-path ... --locked`.
   A missing project environment is a failed setup.
   Never fall back to `/opt/conda` or an image Python.
3. Run local work detached with a process supervisor such as
   `systemd-run --user` when available, or a task-owned process group with
   redirected logs.
   Keep the PID and exit status in the run directory. Do not use an agent tool
   call as the supervisor.
4. Write a final status file atomically. Include `state`, exit code or scheduler
   reason, start and finish times, duration, peak RSS, resource counters, and
   artifact counts or checksums. Use `watchexec` to watch that file and print a
   completion notice, or use the scheduler's native watch/status command. Do
   not hand-poll in the agent turn.
5. Continue independent unfinished work while the watcher runs. Before the
   agent reports completion, read the status file or scheduler record, inspect
   the logs, check the exit reason, and verify the artifacts. Return the final
   state, duration, resource use, and artifact evidence to the agent or user.
   A missing marker, nonzero exit, `OOMKilled` reason or incomplete artifact is
   a failed run.

## Memory and page cache

- Run `python3 ~/.local/lib/dotfiles/resource_budget.py` on the execution host before
  a build, large read, training job or parallel work. Pass scheduler CPU
  and memory grants when they exist. Use `child_parallelism` and
  `usable_memory_bytes` to set worker and batch limits.
- Keep scheduler requests small. Set T9K limits from the measured peak plus a
  small margin. Do not use project maximums as defaults because large limits
  can queue behind jobs that need the resources.
- Keep `cgroup_memory_unreclaimable_bytes` plus the new work's peak below 80%
  of `cgroup_memory_limit_bytes`. Stop and report when
  `cgroup_memory_headroom_bytes` is below 10% of the limit. Reduce workers,
  batch size, prefetch, threads or `/dev/shm` before retrying.
- Page cache counts against the cgroup limit even when process RSS is low.
  Stream and chunk large reads, avoid repeated full scans, and watch
  `cgroup_memory_file_bytes` and `memory.current`. Do not rely on dropping the
  host page cache. Use bounded queues and backpressure instead.
- Measure the whole process group or job, including nested workers and shared
  memory. Check `df -h` before large outputs. After throttling or an OOM, inspect
  cgroup counters and the scheduler termination reason, then change the bound
  before a retry.

## References

- [Python `venv`](https://docs.python.org/3/library/venv.html)
- [Python Packaging User Guide](https://packaging.python.org/en/latest/specifications/pyproject-toml/)
- [uv locking and syncing](https://docs.astral.sh/uv/concepts/projects/sync/)
- [Ruff](https://docs.astral.sh/ruff/)
- [Cargo profiles](https://doc.rust-lang.org/cargo/reference/profiles.html)
- [Clippy usage](https://doc.rust-lang.org/stable/clippy/usage.html)
- [PyO3 guide](https://pyo3.rs/main/)
- [PyO3 parallelism](https://pyo3.rs/main/parallelism)
- [PyO3 free-threaded Python](https://pyo3.rs/main/free-threading.html)
- [maturin guide](https://www.maturin.rs/)
- [ty type checking](https://docs.astral.sh/ty/type-checking/)
- [watchexec](https://github.com/watchexec/watchexec)
