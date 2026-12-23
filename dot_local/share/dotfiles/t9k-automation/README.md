# T9K remote jobs

Run `~/.local/bin/t9k-run-job` from the T9K pod with Bash, the host's
`kubectl`, and `python3` for quota checks. It uses the kubeconfig in
`~/.local/share/dotfiles/t9k-automation` for the in-cluster API and reads the
pod's mounted service-account token and CA at runtime. Use
the `aim-xzy` project and keep the token in its mounted file.

Prefer submitting compute work as a job over running it in the submitting pod
while project quota allows. When the quota check refuses a job, report the
limit and reduce the request or wait; do not override it with `--force` or
`--skip-quota-check` without the user's authorization.

## Prepare and submit

1. Use the managed `~/.local/bin/t9k-run-job` launcher from the T9K profile.
   It uses managed Python under `DOTFILES_COMMON_BIN` or `~/.pixi/bin` for
   quota checks and the host-provided `kubectl` for the cluster API. Verify both
   with `command -v` before submission. Map each path to the worker image or a
   [mounted PVC](#launcher-defaults).
   Check the script (`-s`), existing working directory (`-w`), environment,
   inputs and a fresh output directory. Follow symlink targets too. A path
   available only on the submitting pod, including its `/tmp`, will be missing.
   Use absolute paths as the worker sees them. Keep inputs read-only.
   Pick the mounts with [Storage on the mounts](#storage-on-the-mounts) and
   size the limits with [Pod limits](#pod-limits).
   Choose CPU and memory limits and a short, unique DNS-label job name.
2. For each job, put the environment check at the start of the worker script.
   Follow the [worker environment checks](#worker-environment-and-links)
   below and decide how to capture GPU samples before submission. Use
   `-g 0` for CPU-only work. For GPU work, request the smallest useful number
   of shared GPUs. Prefer the known `a40` queue. Use shared A100s when needed
   if an A100 queue is confirmed for the project. Pass its name with `-q`.
   Use `--standalone-gpu` only when the user requests dedicated GPUs.
3. Inspect `--print` locally. Compare `workingDir`, `command`, `args`, `env`
   and `volumeMounts` against the worker paths. Check whether the selected
   image supplies tools that aren't mounted. Keep credentials out of
   arguments, `--env` and manifests. Run `--dry-run` for quota and server
   admission. Neither check runs the script or verifies files in the image.
4. Submit only when authorized, within project quota and after the dry-run
   succeeds. The launcher checks admission again, then waits and prints recent
   logs by default. Use `--no-wait` to monitor GPU work from the submitting
   shell. If creation times out or monitoring fails, look up that name before
   retrying. Escalate quota or permission failures before overriding a check.

For a CPU task, run this preview in Bash on the submitting pod. Replace
`project_main` and `project_worktree` with the worker's mounted main worktree
and task worktree. Prepare `project_main/.venv` from its `pyproject.toml` with
`uv sync --locked` before submission. The example uses the `worker.sh` below
and an existing `runs/` directory. Launcher flags go before `--` and script
arguments follow it.

```bash
name="task-$(date -u +%Y%m%d-%H%M%S)"
project_main="/t9k/mnt/joey/project-main"
project_worktree="/t9k/mnt/joey/project-worktree"
job=("$HOME/.local/bin/t9k-run-job" -n "$name" -s "$project_worktree/worker.sh"
     -w "$project_worktree" --env "JOB_ROOT=$project_worktree"
     --env "DOTFILES_JOB_MAIN_ROOT=$project_main"
     --env "DOTFILES_JOB_VENV=$project_main/.venv"
     # Add --env "DOTFILES_JOB_PIXI_MANIFEST=$project_main/pixi.toml"
     # or --env "DOTFILES_JOB_PIXI_MANIFEST=$project_main/pyproject.toml"
     # when Pixi is configured for tools or system libraries.
     -g 0 --cpu-limit 2 --mem-limit 4Gi)
args=(-- "$project_worktree/data/input.tsv" "$project_worktree/runs/$name")
"${job[@]}" --print "${args[@]}"
```

In the same shell, reuse the name, mounts, resources and arguments for
server validation. This reserves no quota and creates no job.

```bash
"${job[@]}" --dry-run "${args[@]}"
```

For an authorized submission after validation, run `"${job[@]}" "${args[@]}"`.

## Storage on the mounts

The five default PVCs are CephFS mounts. `/t9k/mnt/joey` is in the `k8s-ssd`
namespace and the other four are in `k8s-hdd`. `/t9k/mnt/omics` and
`/t9k/mnt/scllm` are other mounts of the same shared filesystem as
`/t9k/mnt/WorkSpace`.

The table shows the median of 5 repeats with the range in brackets. The probe
ran on 2026-12-19 from the notebook pod on node a45 with a 64 MiB file, 1 MiB
sequential blocks, 500 random 4 KiB operations per phase, one thread, queue
depth 1 and O_DIRECT. The run took 39 minutes and had no errors. The node
load average was 16 at the start and 18 at the end.

| Mount | PVC and backing | Size (free) | Shared with teammates | Survives a reboot | Sequential write (MiB/s) | Sequential read (MiB/s) | Random write (IOPS) | Random read (IOPS) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `/tmp` in the container | none, node disk | 6.9T (5.2T) | no | no | 3300 (2970–3420) | 1450 (1390–1480) | 33500 (29900–36100) | 11400 (11100–11400) |
| `/t9k/mnt/joey` | `ssd-joey`, SSD | 4.0T (855G) | no | yes | 157 (152–162) | 185 (175–193) | 293 (290–294) | 895 (690–896) |
| `/t9k/mnt/hdd` | `obs-xuzy`, HDD | 7.5T (1.7T) | no | yes | 3.0 (3.0–3.7) | 8.4 (8.3–10.9) | 3.0 (2.9–3.1) | 17 (16–19) |
| `/t9k/mnt/WorkSpace` | `neoantigen`, HDD | 2.1P (1.2P) | yes | yes | 2.9 (2.6–3.3) | 8.3 (7.1–9.1) | 2.9 (2.6–3.3) | 13 (11–16) |

The slowest single operation was 2.16 s for a 4 KiB random write on
`/t9k/mnt/hdd`. On the SSD mount the slowest was 0.04 s. The probe bypasses
the page cache with O_DIRECT. Buffered I/O is faster in bursts and charges the
pod's memory limit, as [Pod limits](#pod-limits) describes.

Every path under the five mounts is on a network volume and keeps its data.
The host is not stable and can reboot at any time. A reboot kills every
process in the pod. It also wipes the container's writable layer, which holds
`/tmp` and every path outside the mounts, and empties the memory-backed
`/dev/shm`.

Rules:

- Put the working directory, checkpoints and I/O-heavy inputs on
  `/t9k/mnt/joey`. It was 22 to 100 times faster than the HDD mounts and it
  survives a reboot.
- Use the container's `/tmp` only for scratch you can lose. It was 8 to 114
  times faster than the SSD mount, a reboot wipes it, and a worker cannot see
  the submitter's `/tmp`.
- Back up anything you keep on `/tmp` to a persistent mount at every
  checkpoint, and before any step that would take long to redo. A reboot can
  land between two writes.
- Always duplicate long-running work on a persistent mount while it runs. Use
  `/t9k/mnt/hdd` for a private duplicate and `/t9k/mnt/WorkSpace` for one a
  teammate must see. Both are slow and both survive a reboot.
  `/t9k/mnt/joey` is persistent too and faster. A reboot kills the process, so
  the duplicate is what the work resumes from.
- Copy the results a teammate needs to `/t9k/mnt/WorkSpace`. It has the most
  space and the slowest random reads.
- `/t9k/mnt/joey` and `/t9k/mnt/hdd` are not shareable with teammates. Do not
  leave anything there that someone else must read.
- A job that reads inputs from an HDD mount pays that cost on every read.
  Stage the inputs on `/t9k/mnt/joey` first when a job reads them more than
  once.
- Small synchronous writes on the HDD mounts are the worst case at 3 IOPS.
  Buffer them or write them to the SSD mount.

These numbers move with cluster load. Re-run the probe before you size a job
around them:

```bash
python3 "$HOME/.local/share/dotfiles/t9k-automation/storage_probe.py" \
  /t9k/mnt/joey /t9k/mnt/hdd /t9k/mnt/WorkSpace
```

The run that produced this table is recorded under
`~/.local/state/dotfiles/t9k-automation/storage-probe-2026-12-19/` on the
notebook pod.

## Worker environment and links

With `-s`, the launcher runs `bash PATH` in the worker. Use a script for
setup and quoting. The inline `-c` option splits its command on spaces.
Assume a fresh home, a non-login shell and no activated environment. The
submitter's `$HOME`, `/tmp` and shell state are not present. Pass the script,
working directory, inputs and a fresh output directory as absolute paths
visible in the worker under mounted PVCs or the image (see
[launcher defaults](#launcher-defaults)). Set up the runtime inside
`worker.sh`. Source the project `env.sh` first when present. To reproduce the
notebook host's managed CLI environment, set `DOTFILES_JOB_ENV_ROOT` in that
file to a persistent PVC directory prepared for the worker image. The script
sets `HOME`, `PIXI_HOME`, `DOTFILES_COMMON_BIN` and `PATH` from that root, then
checks every tool named by `DOTFILES_JOB_REQUIRED_TOOLS`. To restore the
submission host's link-based layout, also set `DOTFILES_JOB_LINK_HOME` to the
mounted `deployment/legacy/link-home.sh`. The script runs it with
`--links-only --skip-privileged` before sourcing the linked `.env_core`. Set
`DOTFILES_JOB_LINK_SOURCE` when the live tree is not the parent of that script,
and use `DOTFILES_JOB_LINK_GROUPS` to select a smaller manifest group. This
creates only user-owned links. It skips `/etc` links, runtime installers and
other steps that can require sudo, even when sudo is installed. Pre-stage those
requirements in the worker image or persistent environment instead of waiting
for a password. For a project with `pyproject.toml`, use the mounted
uv-managed environment selected below and check that its interpreter's
symlink target and required libraries exist in the worker image. A Pixi-only
project runs its Python through the mounted Pixi manifest. If both manifests
are present, use Pixi for missing binaries or system libraries while keeping
the uv interpreter as the Python runtime. Do not substitute `/opt/conda` or
the image's Python. Keep scratch files on the worker, and write anything that
must survive a reboot to a mounted PVC.

This example expects `task.py` to accept `--input` and `--out`. Add the
project's required imports and version checks before creating the output
directory. Use `command -v` to verify any external tools after setup.

```bash
#!/usr/bin/env bash
set -euo pipefail
root=${JOB_ROOT:?pass --env JOB_ROOT=/mounted/project}
input=${1:?missing input path}
out=${2:?missing output path}
[[ $root = /* && $PWD -ef $root ]] || { echo "Check -w and JOB_ROOT" >&2; exit 1; }
[[ $input = /* && $out = /* ]] || { echo "Use absolute worker paths" >&2; exit 1; }
if [[ -f $root/env.sh ]]; then source "$root/env.sh"; fi
if [[ -n ${DOTFILES_JOB_ENV_ROOT:-} ]]; then
    mkdir -p "$DOTFILES_JOB_ENV_ROOT/home"
    export HOME="$DOTFILES_JOB_ENV_ROOT/home"
    export XDG_CONFIG_HOME="$HOME/.config"
    export XDG_DATA_HOME="$HOME/.local/share"
    export XDG_STATE_HOME="$HOME/.local/state"
    export XDG_CACHE_HOME="$HOME/.cache"
    export PIXI_HOME="$DOTFILES_JOB_ENV_ROOT/.pixi"
    export DOTFILES_COMMON_BIN="$PIXI_HOME/bin"
    export PATH="$DOTFILES_COMMON_BIN:$PATH"
    if [[ -n ${DOTFILES_JOB_LINK_HOME:-} ]]; then
        link_home=$DOTFILES_JOB_LINK_HOME
        [[ -f $link_home && -r $link_home ]] || {
            echo "Missing link-home script: $link_home" >&2
            exit 1
        }
        link_args=(--links-only --skip-privileged --home "$HOME")
        if [[ -n ${DOTFILES_JOB_LINK_SOURCE:-} ]]; then
            link_args+=(--source "$DOTFILES_JOB_LINK_SOURCE")
        fi
        if [[ -n ${DOTFILES_JOB_LINK_GROUPS:-} ]]; then
            link_args+=(--groups "$DOTFILES_JOB_LINK_GROUPS")
        fi
        bash "$link_home" "${link_args[@]}"
    fi
    if [[ -f $HOME/.env_core ]]; then source "$HOME/.env_core"; fi
elif [[ -f $HOME/.env_core ]]; then
    source "$HOME/.env_core"
fi
main_root=${DOTFILES_JOB_MAIN_ROOT:-$root}
[[ $main_root = /* ]] || { echo "DOTFILES_JOB_MAIN_ROOT must be absolute: $main_root" >&2; exit 1; }
pixi_manifest=${DOTFILES_JOB_PIXI_MANIFEST:-}
if [[ -z $pixi_manifest && -f $main_root/pixi.toml ]]; then
    pixi_manifest=$main_root/pixi.toml
fi
if [[ -n $pixi_manifest ]]; then
    [[ $pixi_manifest = /* && -f $pixi_manifest ]] || {
        echo "Missing Pixi manifest: $pixi_manifest" >&2
        exit 1
    }
    command -v pixi >/dev/null || {
        echo "Missing Pixi for project manifest: $pixi_manifest" >&2
        exit 1
    }
fi
venv=${DOTFILES_JOB_VENV:-}
python=
if [[ -n $venv ]]; then
    [[ -f $main_root/pyproject.toml ]] || {
        echo "DOTFILES_JOB_VENV requires main worktree pyproject.toml: $main_root" >&2
        exit 1
    }
    [[ $venv = /* ]] || { echo "DOTFILES_JOB_VENV must be absolute: $venv" >&2; exit 1; }
    python="$venv/bin/python"
    [[ -x $python ]] || {
        echo "Missing uv-managed runtime: $python; refusing conda/image fallback" >&2
        exit 1
    }
    case "$python" in
        /opt/conda/*) echo "Refusing conda runtime: $python" >&2; exit 1 ;;
    esac
elif [[ -z $pixi_manifest ]]; then
    echo "Set DOTFILES_JOB_VENV for uv or DOTFILES_JOB_PIXI_MANIFEST for Pixi" >&2
    exit 1
fi
for file in "$root/task.py" "$input"; do
    [[ -f $file && -r $file ]] || { echo "Unreadable file: $file" >&2; exit 1; }
done
if [[ -n $python ]]; then
    export UV_PROJECT_ENVIRONMENT="$venv"
    export VIRTUAL_ENV="$venv"
    export PATH="$venv/bin:$PATH"
fi
for tool in ${DOTFILES_JOB_REQUIRED_TOOLS:-}; do
    if [[ -n ${DOTFILES_COMMON_BIN:-} && -x $DOTFILES_COMMON_BIN/$tool ]]; then
        continue
    fi
    if [[ -n $python && -x $venv/bin/$tool ]]; then
        continue
    fi
    if [[ -n $pixi_manifest ]]; then
        pixi run --manifest-path "$pixi_manifest" --locked bash -lc \
            'command -v "$1" >/dev/null' _ "$tool" && continue
        echo "Missing Pixi project tool: $tool" >&2
        exit 1
    fi
    tool_path=$(command -v "$tool" || true)
    case "$tool_path" in
        /opt/conda/*) tool_path= ;;
    esac
    if [[ -n $tool_path ]]; then
        continue
    fi
    [[ -n $tool_path ]] || { echo "Missing project tool: $tool" >&2; exit 1; }
done
runtime=${python:-"pixi run python"}
printf 'workdir=%s main_root=%s runtime=%s pixi_manifest=%s input=%s output=%s\n' "$PWD" "$main_root" "$runtime" "${pixi_manifest:-none}" "$input" "$out"
if [[ -n $python ]]; then
    if [[ -n $pixi_manifest ]]; then
        pixi run --manifest-path "$pixi_manifest" --locked -x "$python" \
            -c 'import sys; print(sys.executable, sys.version)'
    else
        "$python" -c 'import sys; print(sys.executable, sys.version)'
    fi
else
    pixi run --manifest-path "$pixi_manifest" --locked python \
        -c 'import sys; print(sys.executable, sys.version)'
fi
df -h -- "$(dirname "$out")"
mkdir -- "$out"
if [[ -n $python ]]; then
    if [[ -n $pixi_manifest ]]; then
        exec pixi run --manifest-path "$pixi_manifest" --locked -x "$python" \
            "$root/task.py" --input "$input" --out "$out"
    fi
    exec "$python" "$root/task.py" --input "$input" --out "$out"
fi
exec pixi run --manifest-path "$pixi_manifest" --locked python \
    "$root/task.py" --input "$input" --out "$out"
```

Before builds or parallel work, run the resource probe with the worker's
Python. For a mounted dotfiles checkout, use its absolute path to
`dot_local/lib/dotfiles/resource_budget.py`. Pass the worker count to the
workload and respect its CPU and memory limits. Read
[Pod limits](#pod-limits) for the memory ceiling and the headroom rule. Check
free space on the output mount. Stop when a required tool, mount or resource
is missing.

When the project provides a check-only setup, run it inside the worker first.
For example, a project may support `scripts/setup.sh --check-only --link-dotfiles`
to preview missing links. Use its documented link step only for missing
prerequisites. Link from a trusted mounted source into the job's private
home or workspace. Preserve existing files, symlinks and project opt-outs.
Prefer read-only mounts for shared tools. Recheck paths and versions after
setup and record them in the job log.

## Pod limits

Every pod runs under a cgroup that caps memory and CPU. The cap is hard. At
the memory cap the kernel first reclaims page cache, which stalls every
process in the pod, and then kills a process when it cannot reclaim enough.
The node has no swap, so anonymous memory is never reclaimed.

Run the probe before a build, a large read or parallel work:

```bash
python3 "$HOME/.local/lib/dotfiles/resource_budget.py"
```

| Field | What it tells you |
| --- | --- |
| `cgroup_memory_limit_bytes` | Ceiling for the container, page cache included |
| `cgroup_memory_usage_bytes` | Current use, page cache included |
| `cgroup_memory_headroom_bytes` | Limit minus current use |
| `cgroup_memory_anon_bytes` | Memory the kernel cannot reclaim |
| `cgroup_memory_shmem_bytes` | Shared memory, including `/dev/shm`. Also not reclaimable |
| `cgroup_memory_unreclaimable_bytes` | Sum of the two fields above |
| `cgroup_memory_file_bytes` | Page cache. The kernel reclaims this first |
| `cgroup_memory_limit_hits` | How often the container reached the ceiling |
| `cgroup_memory_oom_kills` | Processes the kernel killed for memory |
| `cgroup_cpu_quota` | CPUs the container may use in total |

Rules:

- Keep `cgroup_memory_unreclaimable_bytes` plus the peak of the new work under
  80 percent of `cgroup_memory_limit_bytes`. The kernel needs the rest for
  page cache and short spikes.
- Stop and report when `cgroup_memory_headroom_bytes` is under 10 percent of
  the limit. Do not start a build, a download or a parallel job in that state.
- Page cache counts against the limit. Reading a 50 GiB file through the cache
  charges the container for those pages and pushes it to the ceiling. Stream
  large files instead of loading them.
- A rising `cgroup_memory_limit_hits` with no kill means the container is
  already stalling on reclaim. Treat that as stuck, not as healthy.
- Use `child_parallelism` for worker counts and `cgroup_cpu_quota` for thread
  counts. The visible CPU count is the node's 64 cores, not the pod's share.

The percentages are margins to keep, not kernel thresholds.

The notebook pod that this guide was written on has these limits, read from
its Pod spec on 2026-12-19:

| Container | Memory request | Memory limit | CPU request | CPU limit | GPU |
| --- | --- | --- | --- | --- | --- |
| `notebook` | 16Gi | 64Gi | 4 | 24 | 1 shared |
| `pep-proxy` | 100Mi | 200Mi | 10m | 200m | none |

Read the limits of the pod you are in instead of assuming these numbers. The
same day this pod held 63.9 GiB of its 64 GiB limit at 09:20 and 31.4 GiB at
09:31. `cgroup_memory_limit_hits` rose by about 920,000 between those two
readings. It then stayed flat for 11 minutes while page cache refilled from
17.6 GiB to 29.5 GiB. A counter that keeps climbing means the container is at
its ceiling.

A job pod takes its ceiling from `--mem-limit` and `--cpu-limit`. The launcher
defaults to a 500m CPU request, a 500Mi memory request, a 4 CPU limit, a 16Gi
memory limit and a 4Gi memory-backed `/dev/shm` for GPU jobs. Size limits from a
measured peak plus a small margin. Keep requests small so the scheduler can
place the job, and raise limits only to the largest value the workload needs.
The launcher rejects requests or `/dev/shm` that exceed their limits. Project
`aim-xzy` caps requests and limits at 128 CPUs and 384 GiB of memory, with 10
pods, 5 shared GPUs and 4 dedicated GPUs in total. The launcher checks that
before it submits.

An out-of-memory kill shows as `OOMKilled` in the container's terminated
reason. The exit code alone is not enough. Two project jobs killed for memory
on 2026-12-12 and 2026-12-14, with limits of 6Gi and 2Gi, exited with 247 and
1. Size `--mem-limit` from the workload's measured peak plus the shared
memory it uses, and check the reason when a job fails.

## Monitor and verify

Use the same kubeconfig and namespace to inspect status, events, and logs.
For direct `kubectl` commands, add the API hostname to `NO_PROXY` as the
launcher does.

```bash
export NO_PROXY="${NO_PROXY:+$NO_PROXY,}${no_proxy:+$no_proxy,}kubernetes.default.svc"
jobdir="$HOME/.local/share/dotfiles/t9k-automation"
k=(kubectl --kubeconfig "$jobdir/kubeconfig-incluster.yaml" -n aim-xzy)
kind=pytorchtrainingjobs.batch.tensorstack.dev
"${k[@]}" get "$kind" "$name" \
  -o jsonpath='{.status.phase}{"\n"}{.status.tasks[*].replicas[*].containers[*].exitCode}{"\n"}'
"${k[@]}" describe "$kind" "$name"
"${k[@]}" get pods -l "tensorstack.dev/owner-name=$name"
"${k[@]}" get pods -l "tensorstack.dev/owner-name=$name" \
  -o jsonpath='{range .items[*].status.containerStatuses[*]}{.name}{"\t"}{.state.terminated.reason}{"\t"}{.state.terminated.exitCode}{"\n"}{end}'
"${k[@]}" logs -l "tensorstack.dev/owner-name=$name" -c pytorch --tail=200
```

For each GPU job, verify the visible GPU count and model at worker startup.
Use the framework's device check when the workload depends on CUDA. Sample
utilization and memory while the workload is active, with several samples
during steady-state processing when the job runs long enough. For example,
run this in the worker script or use `kubectl exec` against its running Pod.
For short jobs, collect samples in the worker and retain them with the job
logs or output artifacts.

```bash
nvidia-smi --query-gpu=timestamp,index,name,utilization.gpu,memory.used,memory.total \
  --format=csv
```

Record the queue, GPU model and count, and sampled utilization and memory.
On shared GPUs these are device-level readings that may include other jobs.
Use workload throughput or per-process profiler metrics to assess the job's
own performance. If measurements are unavailable, report that explicitly.
For CPU-only jobs record GPU utilization as not applicable.

Inspect the Pod events with `describe pod` for scheduling, PVC, and image-pull
errors. If the service account gets `Forbidden`, use `kubectl auth can-i` with
the same kubeconfig and namespace to identify the missing permission.
Record the job name, phase, container exit code, and terminated reason.
Require `Succeeded`, zero exit codes, no `OOMKilled` reason, and the requested
artifacts on the PVC. Check artifact size, record count, or checksum as
appropriate. Keep the job and logs available for inspection. Delete the job
only when the user authorizes cleanup.

## Launcher defaults

The launcher creates a single-worker TensorStack
`batch.tensorstack.dev/v1beta1` `PyTorchTrainingJob` on queue `a40` at priority
0. It uses the T9K Torch 2.5.0 image, requests 500m CPU and 500Mi memory, and
limits them to 4 CPU and 16Gi. The default is one shared GPU
(`nvidia.com/gpu.shared`) with a 4Gi memory-backed `/dev/shm`. Set larger
limits only after measuring the workload and checking the quota output.
Select the shared-memory size with `--shm`. It counts against Pod memory.
Use `--help` for overrides.

| Default PVC | Mount path |
| --- | --- |
| `ssd-joey` | `/t9k/mnt/joey` |
| `omics-cephfs` | `/t9k/mnt/omics` |
| `scllm-cephfs` | `/t9k/mnt/scllm` |
| `neoantigen` | `/t9k/mnt/WorkSpace` |
| `obs-xuzy` | `/t9k/mnt/hdd` |

For a mount-free inline task, use `--no-default-mounts -w /tmp`. Add a PVC
with `--mount PVC:/path`. Write durable results to a PVC.

References

- [TensorStack PyTorchTrainingJob API](https://t9k.github.io/user-manuals/latest/references/api-reference/pytorchtrainingjob.html)
- [Kubernetes API dry-run](https://kubernetes.io/docs/reference/using-api/api-concepts/#dry-run)
- [Kubernetes service accounts](https://kubernetes.io/docs/concepts/security/service-accounts/)
- [kubectl reference](https://kubernetes.io/docs/reference/generated/kubectl/kubectl-commands/)
- [NVIDIA System Management Interface](https://docs.nvidia.com/deploy/nvidia-smi/)
