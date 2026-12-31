# AGENTS.md

- Adapt live-host paths and providers to this Chezmoi source.
  Linking or syncing the legacy T9K tree (JSHELL) requires explicit opt-in.
- **Real-home application requires explicit user authorization and successful
  verification first.** Validate in simulated homes and pass the matching native
  deployment gate before applying to an account home (`docs/MACOS_DEPLOYMENT.md`
  for the existing-Mac gate).
- Read [the deployment contract](docs/DEPLOYMENT_BOUNDARY.md) before changing
  selection, planning, state isolation, or installer adapters.

## Secrets

- Replace live-host secrets with placeholders before copying settings here.
  Keep credentials out of the index. Treat a committed real token as an
  incident and rotate it.
- `~/.config/dotfiles/magpie.env` is device-owned (0600), never committed and never
  sourced by a shell profile; a credential never enters a log, report, or ticket.

## Validating a change (simulated host)

Stage commit-worthy changes without committing. Check the index for private
files and exercise the working source in fresh Linux and T9K homes with the
[copy-mode test](tests/test_deployment.py). For Nushell changes run the
[standalone startup check](docs/SHARED_SHELL_SETTINGS.md#checks-and-evidence).

Before reporting a deployment boundary change as verified, run the
[serial acceptance suite](README.md#validating-on-a-simulated-host) on Linux
x86_64 or `python tests/native_macos.py --arch aarch64 --role workstation --report <path>`
on Apple silicon. Report unavailable native checks as unverified.

## Invariants

- For shared environment, shell startup or Nu completion changes, consult
  [the shell settings guide](docs/SHARED_SHELL_SETTINGS.md).
- Preserve device-owned version overrides during [pin updates](docs/AGENT_INSTALLATION.md#updating-a-client-cli).
- Use [Herdr's installer](docs/adr/0012-herdr-owned-integrations.md) for its integrations.
- Installer writes require an authorized account-home apply.
- Use the [public bootstrap copier](docs/AGENT_PAYLOAD.md) and pinned catalog
  for managed skills. Preserve device-created and generated skills, symlinks,
  and the device-owned skills CLI lockfile.
- Keep the proxy subscription URL in template data outside Git. Route shell
  callers through the [shared proxy launcher](docs/PROXY.md#one-endpoint-decision).
  Preserve device-owned proxy processes and profiles.
- Use [Worktrunk](docs/WORKTRUNK.md) for shared worktree operations.
- For an owner's request in a local Orca chat, use the
  [outbound commands](docs/ORCA.md#start-from-an-orca-chat) for Feishu,
  Dot and Lark reads. Keep the inbound bot on its owner DM tools.
- [Magpie](docs/MAGPIE.md) owns credentials and generated agent files.
  Treat a change to the executor as a separate decision from changing its supervisor.

## CLI tools

Follow the task mappings and shell-specific rules in
[`deployment/agent-payload/AGENTS.md` → CLI tools](deployment/agent-payload/AGENTS.md#cli-tools).
Check the common/selected bundle catalogs and actual command availability;
retain POSIX/Bash 3.2 compatibility where this deployment boundary requires it.

## Existing-host audits

Accept newer versions without downgrading or blocking restart. Keep pins fixed.
Report older versions, missing commands, drift, and proven incompatibilities separately.

## Commits

Use `[tag]: message` in lowercase imperative. Group each commit by config area
and explain the drift and changes in its body.
