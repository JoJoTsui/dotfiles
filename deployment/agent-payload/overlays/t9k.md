## T9K remote jobs

Before preparing, submitting, monitoring, or diagnosing a T9K job, read
`~/.local/share/dotfiles/t9k-automation/README.md`. Prefer submitting compute
work as a job over running it in the submitting pod while project quota
allows. Report a quota limit and get the user's authorization before using
`--force` or `--skip-quota-check`.

A submitted job runs in a fresh non-login worker with its own `$HOME`, `/tmp`
and shell state. Check `--print` for absolute worker paths under mounted PVCs
such as `/t9k/mnt/...`, set up the environment in the job script from a
trusted `~/.env_core`, project `env.sh`, or a mounted venv or conda
environment, link only missing prerequisites and verify paths, tools and
limits before starting work. Run the server-side dry-run before submitting.
Use shared A40 or A100 GPUs for GPU jobs, sample GPU utilization during
execution, and verify exit codes, terminal status and PVC artifacts.

The mounts differ by tens of times in I/O speed. Put the working directory,
checkpoints and I/O-heavy inputs on the SSD mount `/t9k/mnt/joey`, and copy
what a teammate needs to the shared `/t9k/mnt/WorkSpace`. See "Storage on the
mounts" in the README.

The host can reboot at any time and kills every process in the pod. Only
`/tmp` and the rest of the container's writable layer are lost. Use `/tmp`
only for scratch you can lose, back it up to a mount at every checkpoint, and
always duplicate long-running work on a persistent mount.

Every pod has a hard cgroup memory ceiling, and page cache counts against it.
Run `python3 "$HOME/.local/lib/dotfiles/resource_budget.py"` before a build or
a large read, and stop when `cgroup_memory_headroom_bytes` is under 10 percent
of `cgroup_memory_limit_bytes`. See "Pod limits" in the README.
