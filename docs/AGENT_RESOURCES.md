# Agent resource budget

Agents run builds, test matrices, and parallel jobs. Inside Docker or Kubernetes
the visible CPU count is the host's, while the cgroup quota is what the task may
use. Measure first, then cap parallelism and memory.

## Detect the budget

Run the [resource probe](../dot_local/lib/dotfiles/resource_budget.py) on the
execution host. Include the scheduler's grants when you have them:

```sh
python3 "$HOME/.local/lib/dotfiles/resource_budget.py" --task-cpus 4 --task-memory-bytes 8589934592
```

Use `child_parallelism` for tool-level worker limits and `usable_memory_bytes`
for memory planning. The probe reads the visible cgroup controller mount and
reports CPU affinity separately from the host's visible CPU count. Supply
`--cgroup-root` when the job mounts its controller files elsewhere. The
scheduler grant still applies if the container cannot see its full hierarchy.

## Memory ceiling

The probe reports current memory use next to the limit, so a container that is
already at its ceiling is visible before a build starts.

| Field | Meaning |
| --- | --- |
| `cgroup_memory_usage_bytes` | Current use, page cache included |
| `cgroup_memory_headroom_bytes` | Limit minus current use |
| `cgroup_memory_unreclaimable_bytes` | Anonymous plus shared memory, which the kernel cannot reclaim without swap |
| `cgroup_memory_file_bytes` | Page cache, which the kernel reclaims first |
| `cgroup_memory_limit_hits` | Times the container reached the ceiling |
| `cgroup_memory_oom_kills` | Processes the kernel killed for memory |

Keep `cgroup_memory_unreclaimable_bytes` plus the peak of new work under 80
percent of `cgroup_memory_limit_bytes`. Stop and report when
`cgroup_memory_headroom_bytes` is under 10 percent of the limit. A rising
`cgroup_memory_limit_hits` with no kill means the container is stalling on
reclaim. The [T9K pod limits](../dot_local/share/dotfiles/t9k-automation/README.md#pod-limits)
section shows a pod that sat at its ceiling.

## Signals and checks

- Container: `/.dockerenv`, `/run/.containerenv`, `KUBERNETES_SERVICE_HOST`, or
  `docker|kubepods|containerd` in `/proc/1/cgroup`. A cgroup-v2 pod may show only
  `0::/`.
- CPU throttling: `/sys/fs/cgroup/cpu.stat` (`nr_throttled`, `throttled_usec`),
  or `/sys/fs/cgroup/cpu/cpu.stat` on v1.
- Contention: `/proc/pressure/cpu`, `/proc/pressure/memory`, `/proc/pressure/io`.
- Disk: `df -h .` and `du -sh` before large builds or downloads.
- Physical macOS: `sysctl -n hw.ncpu`, `sysctl -n hw.memsize`, `vm_stat`.

## Caps

| tool | cap |
| --- | --- |
| make | `MAKEFLAGS=-j$N` |
| cargo | `cargo -j $N` |
| pytest | `pytest -n $N` |
| pixi | `--concurrent-solves N`, `--concurrent-downloads N` on the operation |
| OpenMP / BLAS | `OMP_NUM_THREADS=N`, `OPENBLAS_NUM_THREADS=N`, `MKL_NUM_THREADS=N` |
| Node | `NODE_OPTIONS=--max-old-space-size=<MB>` |

Use the probe's worker count for `N`. Reduce load after throttling or an
out-of-memory kill.
