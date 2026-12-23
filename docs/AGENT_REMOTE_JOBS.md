# Shared hosts, remote jobs, and bounded search

t9k hosts are shared containers with a project tree mounted under `/t9k`. Local
and remote execution differ in ways an agent must account for.

## Local vs remote

| | local shell | remote runner |
| --- | --- | --- |
| dotfiles | linked into `$HOME` by the legacy relinker | fresh `$HOME`, nothing linked |
| shell | may source `.env_core` | non-login, no rc files |
| `PATH` | usually includes `~/.local/bin`, `~/.pixi/bin`; verify | operator `PATH` only, if exported |
| resources | host view, cgroup may still cap | cgroup of the execution container |
| scratch | operator tree | must be created on the execution host |

For T9K jobs, prefer submitting compute work as a cluster job while project
quota allows and report quota limits before overriding the check. Follow the
[worker environment and links section](../dot_local/share/dotfiles/t9k-automation/README.md#worker-environment-and-links)
for absolute worker paths and environment setup inside the fresh worker. Use
the project's opt-in link step after its check-only run. Link missing
prerequisites from an authorized, trusted mount and keep existing home
entries and project opt-outs. Use read-only paths or task-owned caches for
other remote work. The
[storage table](../dot_local/share/dotfiles/t9k-automation/README.md#storage-on-the-mounts)
shows how far the mounts differ in speed, and the
[pod limits section](../dot_local/share/dotfiles/t9k-automation/README.md#pod-limits)
shows the memory ceiling a container runs under.

- For T9K, use the managed `~/.local/bin/t9k-run-job` launcher and managed
  Python for quota checks. Verify `kubectl` on the submitting host.
- Verify the environment: `command -v` the tools you need, then source
  `.env_core` or the project's `env.sh` when present. A non-login shell does not
  do it for you.
- Every repository chooses its project manager from its main-worktree manifest.
  A `pyproject.toml` project uses one uv-managed `.venv`, created with
  `uv sync --locked` and shared by sibling worktrees through
  `UV_PROJECT_ENVIRONMENT`. A `pixi.toml` project or a `pyproject.toml` with
  `[tool.pixi]` uses `pixi run --manifest-path "$pixi_manifest" --locked ...`,
  where `pixi_manifest` is the main worktree's Pixi manifest. When both are
  present, uv remains the Python runtime and Pixi supplies missing binaries
  and system libraries. Pass `DOTFILES_JOB_MAIN_ROOT`,
  `DOTFILES_JOB_VENV` when uv is present, and `DOTFILES_JOB_PIXI_MANIFEST`
  when Pixi is used. Pixi binaries are exposed through `pixi run` or its shell
  hook, not copied into `.venv`. Keep Pixi `site-packages` out of the uv
  interpreter. Do not fall back to `/opt/conda` or the image's Python.
- A T9K worker starts with a fresh home. Set `DOTFILES_JOB_ENV_ROOT` in the
  project `env.sh` only when a compatible managed environment exists on a
  persistent mount. If the submission host uses the legacy symlink layout, set
  `DOTFILES_JOB_LINK_HOME` to the mounted `deployment/legacy/link-home.sh`.
  The worker runs it with `--links-only --skip-privileged` before sourcing
  `.env_core`, which skips system-owned changes and interactive sudo. Keep CPU
  and memory requests small and set limits from the measured peak plus a small
  margin.
- Pass environment over `ssh` explicitly. Quote absolute paths: an unquoted `~`
  can expand on the remote shell, while a double-quoted command still evaluates
  variables. Do not put secrets in argv; read them on the remote side.
- Create scratch directories on the execution host, keep inputs read-only, and
  return the remote exit status.
- Multi-stage pipelines use `set -o pipefail` in bash or zsh, or check each
  stage's status where it is unavailable.
- The execution host may be a container: apply the granted cgroup budget there,
  not on the submit host.

## Bounded search

t9k mounts are network-backed. A recursive search over them can take minutes and
burn the task budget.

1. If `.codegraph/` or `graphify-out/graph.json` exists, query the graph first.
2. Otherwise bound every text search:

   ```bash
   timeout 15s rg -n 'pattern' path
   timeout 10s rg --files -g '*.py' path
   timeout 15s rg -n 'pattern' path --max-count 20
   ```

   `timeout` is not portable: macOS may only have `gtimeout`, and Git Bash maps
   `timeout` to a keypress tool. Without it, use `rg --max-count` and tighter
   path scoping.

3. Scope to the repository or a subdirectory. Never scan `/t9k`, use
   `--no-ignore`, or search `$HOME`.
4. Inside a git repository, `git grep -n` and `git ls-files` are usually faster
   than a filesystem walk.
5. A timeout is a signal to narrow the query. Ask before building an index;
   retrying the same search wider wastes the budget.
6. Run long graph queries with a timeout too (`timeout 60s codegraph explore ...`,
   `timeout 60s graphify query ...`).
