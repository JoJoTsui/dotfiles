# Managed rclone and the PVC remote

Rclone is a common default on every supported platform, including macOS and
native Windows. The repository owns the package selection, the `pvc:` remote
values, and the shell shortcuts. The device owns its SSH keys, `known_hosts`,
other rclone remotes, credentials, and T9K forwarding.

## Installation

`deployment/common-tools.tsv` pins `rclone==1.76.0` for the Pixi fallback on all
platforms. This is the latest Conda release with artifacts for every declared
target: the newer 1.76.1 registry record currently publishes only macOS
artifacts. `deployment/installer-tools.tsv` adopts Homebrew rclone on macOS when
it meets the 1.76.0 floor, including a newer compatible device installation. A
device without a compatible installer command uses the pinned Pixi environment,
including native Windows.

The `t9kJobs` column of `deployment/common-tools.tsv` marks rclone `no`: the t9k
profile never plans or installs it, because the `pvc:` endpoint is the T9K server
itself. That profile also omits the `pvc-pull`/`pvc-push`/`pvc-ls` wrappers,
their library, the Nu module, and the `RCLONE_CONFIG_PVC_*` entries below, so no
rclone surface reaches a t9k home.

## Remote ownership

The shared values in `.chezmoidata.toml` render these environment variables into
both POSIX shells and Nushell:

```text
RCLONE_CONFIG_PVC_TYPE=sftp
RCLONE_CONFIG_PVC_HOST=127.0.0.1
RCLONE_CONFIG_PVC_PORT=23331
RCLONE_CONFIG_PVC_USER=t9kuser
RCLONE_CONFIG_PVC_KEY_FILE=<home>/.ssh/id_ed25519
RCLONE_CONFIG_PVC_KNOWN_HOSTS_FILE=<home>/.ssh/known_hosts
```

Rclone treats these as a remote-specific overlay. The deployment therefore does
not replace `~/.config/rclone/rclone.conf`: other remotes and credentials remain
device-owned, while the managed values take precedence for `pvc:`. The overlay
is available in managed Bash, Zsh, Nushell, and Git Bash sessions. Stock
PowerShell profiles are not managed by this repository.

The remote reaches the notebook through a forwarding process the operator owns.
Before using it, expose the notebook's SSH endpoint on `127.0.0.1:23331` and
ensure the configured private key and `known_hosts` entry exist. The deployment
neither installs nor starts `t9k-pf`, `t9k`, `kubectl`, or another T9K CLI.

`pvc:/t9k/mnt/...` addresses the notebook's mounted storage. It is an SFTP path,
not a direct Kubernetes PVC API connection.

## Shortcuts

The same interface is available as executable wrappers in Bash/Zsh/Git Bash and
as functions in Nushell:

```text
pvc-pull <remote-path> [local-path] [rclone flags...]
pvc-push <local-path> <remote-path> [rclone flags...]
pvc-ls [remote-path] [rclone flags...]
```

Remote paths are relative to `pvc:` and may already include the `pvc:` prefix.
`pvc-pull` defaults the local destination to the current directory. `pvc-ls`
lists directories and defaults to the remote root. Flags are passed through to
rclone, so dry runs and filters keep their native behavior:

```bash
pvc-ls /t9k/mnt --max-depth 1
pvc-pull /t9k/mnt/WorkSpace/data/ngs/results ./results --dry-run
pvc-pull /t9k/mnt/WorkSpace/data/ngs/results ./results --progress
pvc-push ./report.html /t9k/mnt/joey/downloads/ --progress
```

The wrappers use `rclone copy`, not `rclone sync`; they do not delete destination
files. Use `rclone copyto` directly when a single file needs a different
filename.

## Checks

```bash
python3 -m unittest tests.test_rclone -v
```

The suite verifies default selection, macOS/Windows rendering, preservation of
an existing device config, real rclone remote recognition without network
access, native Nu discovery, and argument forwarding through a fake rclone in
Bash, Zsh, and Nu.

The live recognition check needs the release this catalog pins, because an older
rclone has no `config string` subcommand; it skips when the binary on `PATH`
predates that pin, which is the case on a t9k host that never deploys rclone.
