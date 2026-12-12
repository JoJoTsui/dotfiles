# Agent stack preflight

`dotfiles-agent-health` checks dependencies after a reboot or daemon restart.
Run `dotfiles-agent-health --help` for supported checks. The full check probes
the local Mihomo controller and checks for US egress.

```bash
dotfiles-agent-health --clients        # inspect installed clients and Herdr drift
dotfiles-agent-health --codex          # check the Codex launch path
dotfiles-agent-health --before-restore # dependencies only; Herdr can be down
dotfiles-agent-health --probe          # one paid Codex model round trip
```

`--clients` also reports the Herdr integration drift of every managed agent:
the deployment records which agent owns which Herdr kind, and the check reads
the live state from Herdr. The drift is a warning, never a failure: an
outdated integration affects restore and resume, not launch.

`codex-herdr` runs the narrow `--codex` preflight. It skips graph checks and
requires the `with-proxy` launcher. It skips Mihomo readiness when the launcher
supports `--if-available`. A legacy launcher that always proxies still requires
Mihomo readiness. `--before-restore` retains proxy and graph checks even
when combined with `--codex`.

Use `--probe` deliberately. It spends tokens on the active provider. The
[health command](../dot_local/bin/executable_dotfiles-agent-health) owns the
check list and mode selection.

Related: [proxy](PROXY.md), [herdr](HERDR.md), [host bring-up](HOST_UP.md).
