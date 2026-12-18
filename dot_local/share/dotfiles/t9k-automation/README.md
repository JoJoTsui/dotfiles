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

1. Map each path to the worker image or a [mounted PVC](#launcher-defaults).
   Check the script (`-s`), existing working directory (`-w`), environment,
   inputs and a fresh output directory. Follow symlink targets too. A path
   available only on the submitting pod, including its `/tmp`, will be missing.
   Use absolute paths as the worker sees them. Keep inputs read-only.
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
`project` with the worker's mounted project root. The example uses the
`worker.sh` below, an existing `runs/` directory and a project virtual
environment. Launcher flags go before `--` and script arguments follow it.

```bash
name="task-$(date -u +%Y%m%d-%H%M%S)"
project="/t9k/mnt/joey/project"
job=("$HOME/.local/bin/t9k-run-job" -n "$name" -s "$project/worker.sh"
     -w "$project" --env "JOB_ROOT=$project" -g 0 --cpu-limit 2 --mem-limit 4Gi)
args=(-- "$project/data/input.tsv" "$project/runs/$name")
"${job[@]}" --print "${args[@]}"
```

In the same shell, reuse the name, mounts, resources and arguments for
server validation. This reserves no quota and creates no job.

```bash
"${job[@]}" --dry-run "${args[@]}"
```

For an authorized submission after validation, run `"${job[@]}" "${args[@]}"`.

## Worker environment and links

With `-s`, the launcher runs `bash PATH` in the worker. Use a script for
setup and quoting. The inline `-c` option splits its command on spaces.
Assume a fresh home, a non-login shell and no activated environment; the
submitter's `$HOME`, `/tmp` and shell state are not present. Pass the script,
working directory, inputs and a fresh output directory as absolute paths
visible in the worker under mounted PVCs or the image (see
[launcher defaults](#launcher-defaults)). Set up the runtime inside
`worker.sh`. Source a trusted worker `~/.env_core` or project `env.sh` when
present. Use a mounted environment compatible with
the image or an explicit interpreter in the image. Check that the
interpreter's symlink target and required libraries exist there. Keep scratch
files on the worker.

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
if [[ -f $HOME/.env_core ]]; then source "$HOME/.env_core"; fi
if [[ -f $root/env.sh ]]; then source "$root/env.sh"; fi
python="$root/.venv/bin/python"
[[ -x $python ]] || { echo "Missing runtime: $python" >&2; exit 1; }
for file in "$root/task.py" "$input"; do
    [[ -f $file && -r $file ]] || { echo "Unreadable file: $file" >&2; exit 1; }
done
export PATH="$root/.venv/bin:$PATH"
printf 'workdir=%s input=%s output=%s\n' "$PWD" "$input" "$out"
"$python" -c 'import sys; print(sys.executable, sys.version)'
df -h -- "$(dirname "$out")"
mkdir -- "$out"
exec "$python" "$root/task.py" --input "$input" --out "$out"
```

Before builds or parallel work, run the resource probe with the worker's
Python. For a mounted dotfiles checkout, use its absolute path to
`dot_local/lib/dotfiles/resource_budget.py`. Pass the worker count to the
workload and respect its CPU and memory limits. Check free space on the
output mount. Stop when a required tool, mount or resource is missing.

When the project provides a check-only setup, run it inside the worker first.
For example, a project may support `scripts/setup.sh --check-only --link-dotfiles`
to preview missing links. Use its documented link step only for missing
prerequisites. Link from a trusted mounted source into the job's private
home or workspace. Preserve existing files, symlinks and project opt-outs.
Prefer read-only mounts for shared tools. Recheck paths and versions after
setup and record them in the job log.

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
Record the job name, phase, and container exit code. Require `Succeeded`,
zero exit codes, and the requested artifacts on the PVC. Check artifact size,
record count, or checksum as appropriate. Keep the job and logs available
for inspection. Delete the job only when the user authorizes cleanup.

## Launcher defaults

The launcher creates a single-worker TensorStack
`batch.tensorstack.dev/v1beta1` `PyTorchTrainingJob` on queue `a40` at priority
0. It uses the T9K Torch 2.5.0 image, requests 500m CPU and 500Mi memory, and
limits them to 20 CPU and 100Gi. Size limits for the workload. The default is
one shared GPU (`nvidia.com/gpu.shared`) with a 16Gi memory-backed `/dev/shm`.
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
