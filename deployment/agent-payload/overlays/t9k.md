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
