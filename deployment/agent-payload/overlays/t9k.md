## T9K remote jobs

Before preparing, submitting, monitoring, or diagnosing a T9K job, read
`~/.local/share/dotfiles/t9k-automation/README.md`. Check `--print` for absolute
worker paths to the script, working directory, runtime, inputs and PVC outputs.
Run the server-side dry-run before submitting.

Assume a fresh non-login worker. Set up the project environment in the job
script, link only missing prerequisites and verify paths, tools and limits
before starting work. Use shared A40 or A100 GPUs for GPU jobs and sample
GPU utilization during execution. Verify exit codes, terminal status and PVC
artifacts.
