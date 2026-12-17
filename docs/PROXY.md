# Headless proxy

The dotfiles tree owns a loopback Mihomo instance for headless Linux, WSL, and
similar hosts. Nothing routes through it unless a command opts in.

## What is managed

| Path | Owner |
| --- | --- |
| `~/.local/share/mihomo/bin/mihomo` | bootstrap, common Unix binary from the verified release policy and device record |
| `~/.local/bin/mihomo` | bootstrap, common Unix launcher |
| `~/.local/share/mihomo/subscriptions.tsv` | deployment/refresh, mode 0600, ordered primary/fallback catalog |
| `~/.local/share/mihomo/subscription-url` | legacy single-URL fallback, mode 0600, from `MIHOMO_SUBSCRIPTION_URL` |
| `~/.local/share/mihomo/profiles/config.yaml` | `refresh-profile.sh` |
| `~/.local/share/dotfiles/proxy/scripts/` | chezmoi, executable |
| `~/.config/systemd/user/mihomo.service` | chezmoi, opt-in start |
| `~/.local/bin/with-proxy`, `~/.local/bin/direct` | chezmoi |

## Install

Create the ordered catalog as device data, never in Git. In this checkout its
source location is `dot_local/share/dotfiles/proxy/secrets/subscriptions.tsv`;
`.gitignore` and `.chezmoiignore` keep it out of the index and rendered home.
Each non-comment line is a label, one literal tab, then its subscription URL:

```text
良心云	<primary subscription URL>
Gaom	<fallback subscription URL>
Fubq	<fallback subscription URL>
Dengx	<fallback subscription URL>
```

Keep that order and mode `0600`. Deployment copies it to
`~/.local/share/mihomo/subscriptions.tsv`; `refresh-profile.sh` can also
materialize that copy. On another host, create the runtime file directly with
the same format and permissions. `DEPLOY_PROXY_CATALOG_SOURCE` can select a
different regular source file during an isolated deployment. Without that
override, the checkout source catalog is read only when the target home is
the native account home; simulated homes, rehearsal projections, and tests
ignore it and use a runtime catalog or the legacy fallback instead.

```bash
chmod 600 dot_local/share/dotfiles/proxy/secrets/subscriptions.tsv
bash bootstrap.sh --proxy
```

The legacy interface remains available when no catalog exists:

```bash
export MIHOMO_SUBSCRIPTION_URL='https://...'
bash bootstrap.sh --proxy
```

An explicit `SUBSCRIPTION_URL_FILE` or `SUBSCRIPTION_CATALOG_FILE` selects that
format for a direct refresh. Otherwise the runtime catalog wins, followed by
the ignored source catalog, then the legacy runtime URL.

A full Unix deployment installs the verified Mihomo release for the target and
exposes it as `~/.local/bin/mihomo`. This common binary installation creates no
subscription, profile, route, service, or running process. An ordinary apply
reuses the accepted release; it does not advance it.

On Linux and WSL, `--proxy` reuses that common binary and refreshes its profile.
The binary and its installation receipt are recorded before profile refresh.
See the [release catalog](../deployment/releases.tsv) and
[release tests](../tests/test_proxy_releases.py) for the supported assets and
verification. Use `--proxy` or `DOTFILES_PROXY=true` with a full deployment.

The managed service belongs to Linux and WSL: its payload, systemd unit, and
supervisor assume that environment. macOS installs the common native binary and
launcher but applies none of that service payload, and `--proxy` fails there
with that reason. The temporary deployment instance can
use a native build on macOS when the source scripts and a `python3` are
available; otherwise it downloads directly. Its temporary profile keeps the
subscription's proxies and groups but strips remote rule providers, GeoIP
rules, and subscription DNS so a fresh home starts without downloading
geodata, routing deployment traffic through `GLOBAL` instead. The profile's
default `GLOBAL` node is used without probing every subscription node. The
Codex launcher still asks
`with-proxy --if-available`, which uses whatever proxy the device runs (Clash
Verge on macOS) and otherwise starts direct.

Destination validation refuses symlinks in every proxy path the deployment
writes. The device-owned `~/.local/share/mihomo/releases/` tree is the one
exception: legacy installers keep versioned virtualenvs there, whose Python
entry points are normally symlinks. The `releases` directory itself must still
be a real directory inside the selected home.

## Accepted release and repair

`deployment/releases.tsv` is the only install description. It names the
GitHub release listing as the evidence source, so the bytes are bound to the
exact asset the publisher lists for the selected tag. The policy does not pin
a moving version: the device record does.

An ordinary apply reuses healthy accepted bytes without a request. A missing
or modified managed binary is repaired from the accepted archive, from the
device's cached copy when its digest still matches, otherwise from the exact
artifact the receipt names. An accepted release is never advanced by an
ordinary apply, even when the provider publishes a newer one.

`--release-update mihomo` is the explicit path. Only the named install stage
may advance the release; the temporary deployment route always resolves the
accepted identity, so a selected Mihomo transaction never installs itself
through the proxy stage it is about to need. That route reuses a healthy
external endpoint or downloads directly. `deployment/release-updates.tsv` is
the one owner of that decision: its Mihomo row names the `install-proxy`
stage whose network class the update borrows and the handler that advances
the release, so a scoped update runs that handler and nothing else. The
named stage resolves the stable channel, once, and advances only to a
strictly newer release. An equal, older, or unorderable candidate preserves the
accepted installation. A failed candidate, a missing digest, or a failed
record write leaves the previous binary in place and reports the finding.

A device that predates the record is adopted only when
`deployment/release-adoption.tsv` proves the installed executable's digest.
The same row records the release archive's digest, and its reason ends with
the exact publisher archive URL. A legacy repair uses that URL, not a URL
copied from device state: the Linux x86-64 historical file is the
`compatible` build, and the newer `-v1` asset is a different archive with a
different digest. A receipt that names an arbitrary URL, or a file at the
managed path whose bytes no record or historical row proves, is preserved and
reported instead of run or replaced.

The publication hardlinks the accepted executable beside the destination,
renames the staged candidate over the managed path, and writes the receipt
last. A failed record write restores the accepted bytes. A small journal
names the previous bytes, the candidate bytes, and the one backup the
transaction created, so an interrupted replacement is resolved on the next
run: if the receipt names the candidate, only those private leftovers are
removed; otherwise the journaled and digest-proven previous bytes are
restored even when an unaccepted candidate occupies the managed path. A
backup-like device file without the deployment's own journal and receipt is
never consumed.

The managed destination and every parent below the selected home are checked
immediately before a subscription, profile, cache, or binary read or write. A
scoped update does not take the ordinary proxy preflight, so each writer
refuses an aliased path itself. The cache path is proven before its bytes are
hashed. The subscription is staged in an exclusive `mktemp` file born 0600,
so a predictable `.part` cannot collide with a device file and the URL is
private before its first byte is written.

The refresh, its region/routing transforms, the catalog merge when selected,
the node selector, and the profile validator are each proven to be regular
executables of this home before they run; a
named script replaced by an alias is refused while unrelated files in the
directory are left alone. The script directory is resolved once per process,
and cleanup removes only the private stage that process created, after
rechecking its confinement. Reusing an already-running external proxy writes
nothing, and a temporary start without a profile converter installs the
verified binary and then downloads directly.

## Refresh

The refresh fetches every configured subscription, merges and converts the
result, validates it, and only then publishes it. The replacement is staged
beside the profile it replaces, so publication is a rename on one filesystem:

1. The destination must be a regular file. A directory would take the staged
   copy instead of being replaced, so the refresh stops before it fetches
   anything.
2. Catalog rows are fetched in order into one private staging directory. Each
   downloaded profile must carry `mixed-port`, `proxies`, `proxy-groups`, and
   `rules`. A legacy single-URL refresh needs no merge step.
3. 良心云 supplies the base profile and unprefixed primary nodes. Gaom, Fubq,
   and Dengx contribute leaf nodes with `[Gaom]`, `[Fubq]`, and `[Dengx]`
   prefixes. The prefixes make collisions visible and preserve subscription
   priority for runtime selection. Mihomo's implicit `GLOBAL` sees every
   merged leaf; an explicit `GLOBAL` group is extended too.
4. The selected US-only/JP-only restriction and routing policy are applied to
   the staged copy. Every required transform must be a regular executable. If
   the selected region has no nodes, conversion fails rather than silently
   publishing another region.
5. The converted profile is checked again and validated with the managed
   Mihomo binary (`mihomo -t -f`), so a configuration Mihomo cannot load
   never replaces the working one.
6. The validated profile is renamed over the active one.

A failed fetch, merge, conversion, or validation leaves the active profile
exactly as it was. In particular, one unavailable fallback subscription does
not silently publish a reduced catalog: the last working profile remains in
use and a later refresh can publish a complete replacement. Fallback here is
node-level runtime failover, not a partially downloaded profile. The staging
directory and its credentials are removed on every exit.

The deployment passes the same managed binary to both refresh call sites: the
service refresh and the temporary deployment instance keep separate install
roots, but both validate with the release the deployment installed.

The refresh keeps its diagnostics secret-safe. Every catalog URL is redacted
from a fetch error, and the validator's own message is not relayed, because a
parse error quotes the value it rejected and a profile carries proxy
credentials.

## The deployment proxy

The [stage catalog](../deployment/stages.tsv) declares routing for Unix phases.
Native Windows downloads skill archives directly. A subscribed Unix deployment
runs a temporary proxy on its own ports and profile. Preserve existing clients,
profiles, and controllers. Without a subscription, deployment can reuse an
answering local proxy and otherwise downloads directly.

Keep the cold binary installer compatible with Bash 3.2. It runs before managed
Python and Pixi. Creating the temporary profile needs `python3` and the
converter scripts. If a verified binary or a profile is unavailable, deployment
downloads directly. See the [bootstrap proxy tests](../tests/test_proxy_bootstrap_helpers.py).

### US-only and Japan-only nodes

`MIHOMO_PREFER_REGION` is the one switch used by refresh, supervised startup,
controller selection, and the temporary deployment instance. The tracked
default is `us`; an environment value overrides `config/startup.env`.

For a persistent switch, edit
`~/.local/share/dotfiles/proxy/config/startup.env` and set either value:

```bash
MIHOMO_PREFER_REGION=us
# or
MIHOMO_PREFER_REGION=jp
```

Then refresh and restart the existing user service:

```bash
~/.local/share/dotfiles/proxy/scripts/refresh-profile.sh
systemctl --user restart mihomo.service
```

When running the supervisor directly instead, export the same override for
both refresh and supervisor processes. Do not set it only for refresh: the
restarted supervisor must use the same region. A restart without a refresh
cannot recover nodes that the previous region filter removed.

US matching covers 🇺🇸, 美国, US, United States, and
America; Japan matching covers 🇯🇵, 日本, JP, JPN, Japan, Tokyo, and Osaka.
Subscription prefixes are ignored for region matching. Local and China
destinations stay direct; everything else uses `GLOBAL` in the selected region.

Within that region, the controller first measures every unprefixed 良心云 leaf
and selects the lowest-latency one that actually serves traffic. Only when no
primary node works does it try Gaom, then Fubq, then Dengx, choosing the fastest
working node within the first subscription that has one. A faster fallback
therefore never displaces a healthy primary. `MIHOMO_SUBSCRIPTION_ORDER`
records this order and can be changed with a custom catalog. Groups are never
candidates, because pinning a selector to another group would measure that
group's choice rather than a leaf node.

The periodic health check keeps a currently working route stable. On a full
selection after failure, primary-first order is applied again. If an
unfiltered, hand-edited profile contains other regions, they are considered
only after the requested region fails; refreshed and supervised profiles are
restricted to the requested region.

A node's name states a region; it does not state where the traffic leaves.
`MIHOMO_EXIT_COUNTRY` makes that a requirement: the helper asks an outside
service, through the proxy, which country the exit is in, and rejects a node
whose exit answers another country. The country is checked after the route
answers, so an outage at that service leaves the exit unverified instead of
calling a working route dead. `MIHOMO_PREFER_NODES` names nodes to try first,
in order, and this explicit choice wins over subscription order and latency.
The route probe is retried once, because the supervisor acts on it every few
minutes and one dropped request must not replace a working route with an
unmeasured one.

The temporary instance builds **its own** profile with the same region switch.
The long-standing service keeps its own profile untouched during that temporary
build, and the deployment never takes over its controller.

The service and the temporary instance share one binary and one accepted
receipt under the selected home. The instance never takes over the service's
profile or its controller.

## Run

Without a service manager, run the supervisor under `zellij`, `tmux`, or the
container entrypoint:

```bash
~/.local/share/dotfiles/proxy/scripts/run-mihomo-supervised.sh
```

With user systemd:

```bash
systemctl --user enable --now mihomo.service
```

The supervisor applies the routing policy after every start, restarts after a
crash, and re-checks the selected node every five minutes.

## Use

```bash
with-proxy codex exec -C . "task"
direct codex exec -C . "task"
```

Run `with-proxy --help` for output modes, overrides, and direct fallback. Use
`--print-url-if-available` when persisting a known endpoint.

Use `with-proxy --print-no-proxy` to inspect the bypass list shared with
bootstrap without probing any ports. `PROXY_NO` overrides the base list.
The launcher ignores inherited `NO_PROXY` and reads `~/.config/dotfiles/mirror`
when `DOTFILES_MIRROR` is unset. The default includes loopback. With
`tuna`, the launcher adds [regional mirrors](MIRRORS.md), Feishu and the
Qoder download host even with a custom base list. For simple mirror-only
transfers such as `curl -fsSL` or `wget -qO-` with explicit HTTP(S) URLs,
it clears the proxy environment before any listener probe. Mixed requests
and commands with other options use the per-host list.
Upstream npm and model endpoints retain the proxy.
Restart existing OpenCode services to pick up a changed route.

### One endpoint decision

`with-proxy` owns that decision, and every shell reads it from there. The
Nushell adapter (`~/.config/nushell/proxy.nu`) and the POSIX helper
(`~/.env_core`) both ask the same launcher, so a session in Nushell and a
session in Bash route the same way.

A caller asks the launcher whether it answers `--if-available` before it uses
the option, because a launcher that does not know the option would exec it as
a command. The Codex launch wrapper does exactly that, so a legacy tree that
keeps its own `with-proxy` keeps the plain proxied route instead of failing.

Session helpers apply bindings after the launcher succeeds. This keeps a
rejected override from changing the session. The [launcher tests](../tests/test_proxy_launch.py)
exercise exit status, child environment, and output for each mode.

In Nushell, `with-proxy`, `direct`, `noproxy`, and `unproxy` are the same four
commands. `noproxy` sets the session variables and `unproxy` clears them.
Nushell's environment is case-insensitive, so a session keeps one spelling per
variable; a launched child receives every spelling, because the shared
launcher applies them in a POSIX environment.

The routing policy follows the source project: local and China destinations go
direct, advertising domains are rejected, and everything
else uses the pinned leaf from the selected US-only/JP-only region. Loopback traffic never reaches the proxy.

### A client that keeps its own service

OpenCode v2 keeps its model traffic in a background service
(`opencode serve --service`) that inherits the environment of the process
that started it. A service started without the proxy variables keeps a direct
route for every model request, so a model whose free tier is region-gated
answers with a country error even when the client itself is proxied.

`dotfiles-opencode` resolves the endpoint through `with-proxy` and runs the
client through it, so the service the client starts inherits the proxied
route:

```bash
dotfiles-opencode                      # the interactive client
dotfiles-opencode run --standalone "task"
```

The launcher asks `with-proxy` whether it answers `--if-available` and uses
that option only when the answer is yes, the way every other adapter does.
A launcher that does not know the option would exec it as a command, so a
legacy tree keeps the plain proxied route instead of failing. With the
managed launcher, a host with no healthy endpoint runs the client direct
and clears the inherited proxy variables, which is the same fallback every
other adapter gets.

A service that is already running keeps the route it was started with. The
launcher says so when the host can answer the question — a Linux host, whose
`/proc` carries the service's environment — and names the command that
restarts it under the proxied environment.

The policy rewriter accepts block collections (including indentless rule lists)
and empty inline `rules: []` / `rule-providers: {}`, with optional header comments.
Nonempty or multiline flow collections, anchored or aliased headers, and
unsupported complex keys report an error and leave that file unchanged.

## Checks

```bash
curl -sS http://127.0.0.1:9090/version
curl -sS http://127.0.0.1:9090/proxies | head
~/.local/share/dotfiles/proxy/scripts/configure-mihomo.py --check
```
