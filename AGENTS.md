# AGENTS.md

Read `README.md` for orientation (layout, deployment profiles, coding-agent table).
This file is the operational contract for working in this repo. Each invariant
below is the rule that bites; the mechanism lives in the named doc or test —
read that before changing the mechanism. (Sized by `tests/test_instruction_budget.py`;
the 2026-12-10 audit that shrank this file is in `.scratch/instruction-audit-2026-12-10/`.)

## Model

This repo is a **chezmoi source state** applied to new/test hosts in copy mode.

- The repo is the source of truth. Fold host changes *into it*; never edit a
  target host and consider the job done.
- **Real-home application requires explicit user authorization and successful
  verification first.** Validate in simulated homes and pass the matching native
  deployment gate before applying to an account home (`docs/MACOS_DEPLOYMENT.md`
  for the existing-Mac gate).
- The legacy T9K live tree predates Chezmoi and stays outside ordinary
  deployment; its explicit legacy adapters preserve that boundary.

## Agent skills

Local markdown tracker under `.scratch/` (`docs/agents/issue-tracker.md`), canonical
five-role triage vocabulary (`docs/agents/triage-labels.md`), single-context domain
docs: root `GLOSSARY.md` plus `docs/adr/` (`docs/agents/domain.md`).

## Naming

- `dot_x` → `~/x`; `dot_config/...` → `~/.config/...`; nested names map 1:1.
- Files needing template data end in `.tmpl` (suffix stripped on apply).
- `.chezmoiignore` patterns match **target** names and cover everything not meant
  for `$HOME` (`README.md`, `AGENTS.md`, `bootstrap.sh`, `deployment`, `tests`,
  `docs`, `system`, `clash`, `.vscode-server`).

## Template data

Defined in `.chezmoi.toml.tmpl` from env vars at init (`platform`, `role` default
workstation, `arch`, legacy `class`, `proxyUrl`, `kimiApiKey`). Token defaults are
the literal `REPLACE_ME` — a rendered target containing it is healthy; a committed
real token is an incident (rotate it). Read `docs/DEPLOYMENT_BOUNDARY.md` before
changing selection, planning, state isolation, or installer adapters.

## Secrets

- Never stage `*keys.json`, `auth.json`, `credentials`, `*.pem`, `*.token`
  (gitignored at repo root and globally). Redact live-host config to placeholders
  before copying it in. Codex providers take `env_key` names, not values.
- `~/.config/dotfiles/magpie.env` is device-owned (0600), never committed and never
  sourced by a shell profile; a credential never enters a log, report, or ticket.

## Validating a change (simulated host)

1. Stage commit-worthy changes uncommitted. Apply the **working tree** (never
   `init --apply "$PWD"`, which clones HEAD) into a fresh simulated home for both
   profiles, then delete it:
   `DOTFILES_CHEZMOI_BIN=$(command -v chezmoi) bash bootstrap.sh --source "$PWD" --home "$simulated_home" --class t9k --apply-only`
   and again with `--class linux` in a fresh home.
2. Nushell edits: also run the standalone `nu --config …/config.nu --env-config …/env.nu -c 'print "ok"'`
   with `JOEY/JSHELL/...` unset (`docs/SHARED_SHELL_SETTINGS.md`).
3. Boundary changes: `DOTFILES_TEST_CHEZMOI=$(command -v chezmoi) python3 -m unittest discover -s tests -v`
   must run before claiming application passed. That suite assumes Linux x86_64;
   on macOS run `python tests/native_macos.py --arch aarch64 --role workstation --report <path>`
   instead and treat Linux-suite failures as host scope.
   For fast local iteration on piloted modules only,
   `python3 tests/parallel_unittest.py --jobs 8 tests.test_magpie` shards
   test ids across workers (pilots and exclusions in its docstring).
   Serial discover stays the canonical gate above.

Done when: simulated applies succeed, the nushell check passes if touched,
`git status` shows no secret files, and the commit body explains every changed pair.

## Invariants

- **`.env_core` is POSIX sh and idempotent** (`: "${VAR:=...}"` guards); managed
  paths own the front of PATH via `_dotfiles_prepend_path` (moves, never skips).
- **Shared settings defined once** in `.chezmoidata.toml`; `dot_env_core.tmpl` and
  `env.nu.tmpl` render it — verify both adapters after changing the model. Shell
  proxy helpers resolve the port at call time via `with-proxy`, never from the
  static `proxyUrl`. (`docs/SHARED_SHELL_SETTINGS.md`, `docs/PROXY.md`)
- **The completion module owns Nu loader publication** (`completions.py`): one
  validated generation per canonical loader, retired only when no loader imports
  it and its bytes prove ownership; prepare scripts never write loaders.
  (`docs/SHARED_SHELL_SETTINGS.md`)
- **macOS runs Zsh, not Bash**: no Bash startup file or runtime on macOS;
  `dot_zprofile` shares `~/.profile` with Bash.
- **Env vars and managed binaries must match** in the same commit (`EDITOR=hx` →
  helix as `hx`; `RUSTUP_*` → rustup step; `pip.conf` → python env; vscode `ty` →
  `ty` env; zellij `default_shell` → `nu-login`).
- **A pinned version has one owner**: catalog version + digests move together;
  `deployment/agents/resolution.tsv` (`latest`/`pin`/`hold`) names install targets.
  (`docs/AGENT_INSTALLATION.md`)
- **A device may own its versions**: `~/.config/dotfiles/versions.tsv` is read,
  never written, by the deployment and wins over pins and holds; catalog stays
  default. (`docs/adr/0010-device-version-overrides.md`)
- **The agent provider catalog owns installation data** (`providers.tsv` +
  `herdr-kinds.tsv`); an invalid record stops deployment before state is created.
- **Managed launchers retire legacy links reversibly**: validate the full target
  set first; recognized Bun-global links go to a recovery batch with `restore.tsv`;
  never follow a symlink inside the live tree.
- **Herdr owns its integration bytes**: run `herdr integration install <kind>`
  (kind from the catalog), never write integration files; every codex install is
  followed by `dotfiles-codex-herdr install`. (`docs/adr/0012-herdr-owned-integrations.md`)
- **MiniMax Code's permission history** is written by the `mcode-permission-record`
  hook: it never answers or denies, exits 0 on every path, writes only redacted
  subjects under the device state dir.
- **Installer order is per platform**: macOS Homebrew→Pixi→native, others
  Pixi→native; Homebrew is adopted, never installed; installer installs run only
  on the real account home. (`docs/adr/0008-installer-order.md`)
- **Rclone owns a remote overlay** (`pvc:` in `.chezmoidata.toml`); device
  `rclone.conf` and keys are preserved; t9k profile excludes it. (`docs/RCLONE.md`)
- **Legacy tool dirs stay off PATH**: `$GIZMO`/`$BIO_GIZMO`/`$NUSHELL_PATH` are
  variables, never prepended; CLIs come from the pixi manifest or declared
  exceptions (`deployment/common-tools.tsv`).
- **Scripts need the `executable_` source prefix** — chezmoi derives the exec bit
  from the name, not the source mode. Enforced by `tests/test_managed_script_names.py`.
- **The exec-nu guard** in `dot_profile`/`dot_bashrc` is POSIX-safe and fires only
  for a real interactive TTY outside a Claude Code session.
- **`env.nu.tmpl` keeps guarded `$env.JOEY? | default` bootstrap + `path add … uniq`**
  so standalone `nu` resolves compatibility variables and `micromamba.nu` uses the
  managed `MAMBA_EXE`, never a legacy tree.
- **JSONC files** (opencode, vscode-server, vscode-win settings) validate as
  JSON-with-comments, not shell.
- **The stage contract (`deployment/stages.tsv`) owns ordered stages** for both
  adapters: plan and dispatch consume the same sequence, contract and handler maps
  must cover each other exactly, and any violation stops deployment before writes.
  (`docs/DEPLOYMENT_BOUNDARY.md`)
- **Every platform plan is read from its own public adapter**; a native report
  names its checkout before testing, publishes only after the shared contract
  succeeded, and an unavailable runner never counts as acceptance.
  (`docs/verification/complete-matrix.md`, `docs/verification/windows.md`)
- **A native fixture states the outcome of its own scenarios**: started-not-passed
  is failed; never-started stays visible with its reason.
- Not applied to `$HOME` (ignored): `system/`, `clash/`, `docs/`, `deployment/`, `tests/`.
- **Legacy home symlinks and file sync are explicit opt-in adapters**
  (`deployment/legacy/link-home.sh`, `apply.sh`); bootstrap never runs them.
  (`docs/LEGACY_HOME_LINKS.md`, `docs/LEGACY_APPLY.md`)
- **Agent payloads use the public bootstrap copier**: bytes come from the upstream
  catalog (`deployment/skills.tsv`), never vendored; device content is preserved.
  (`docs/AGENT_PAYLOAD.md`)
- **Proxy provisioning is opt-in and pinned** (`deployment/proxy/mihomo.tsv`);
  the subscription URL is template data, never git. (`docs/PROXY.md`)
- **Proxy launchers share one endpoint decision** in `with-proxy` (precedence,
  health check, `PROXY_HTTP`/`PROXY_SOCKS`/`PROXY_NO`); multi-line overrides are
  refused before any binding is emitted. (`docs/PROXY.md`, `docs/adr/0016-*.md`)
- **The deployment proxy is a process, not a service**: stages declare their
  network class in `stages.tsv`; a user-run proxy is detected and left alone.
- **Desktop Clash Verge catch-all** is owned by the script enhancement
  (`clash/script-enhancement.js`), never the rule editor. (`docs/CLASH.md`)
- **Derived skills keep one upstream pin and one smoke gate** (`skill-layouts.tsv`,
  `skill-smoke.tsv`); both fetch and refresh must pass it before publishing.
- **Skills carry a selection**: `auto` core vs tagged (`caveman`, `lark`,
  `optional`); `find-skills` disabled. (`docs/SKILL_REVIEW.md`)
- **Managed skills are recorded and pruned**: device-created, generated, and
  symlinked skills are preserved and reported, never removed.
- **A copy root is inspected before a skill is written**: never follow a link or
  write through one; recorded directories are deployment-owned, others preserved.
- **The catalog is the only writer of a managed skill root**; the skills CLI
  lockfile is device state — read, never written. (`docs/AGENT_PAYLOAD.md`)
- **The skill review gate is measured**: ≤240-char descriptions, ≤200-line root
  docs unless a reference ships; exceptions in `skill-budget-exceptions.tsv` must
  match measured values. (`docs/SKILL_REVIEW.md`)
- **Worktrunk is the shared worktree tool**; the deployment never reproduces its
  per-client plugin content. (`docs/WORKTRUNK.md`)
- **Client settings merge through bootstrap** into runtime paths Chezmoi excludes;
  the legacy adapter reuses the public copier with confinement and backups.
  (`docs/AGENT_SETTINGS.md`)
- **Magpie owns credentials and generated agent files; the repo owns intent**:
  nine catalogs under `deployment/magpie/` plus the engine. Codex's base
  `config.toml`/`auth.json` stay device-owned and content-guarded; only the
  separate magpie profile is wired. MiniMax advisor = four owned scalars on
  `group/advisor`; Claude advisor is written only via `magpie claude advisor`;
  DSH compaction only via `magpie dsh compact_model`. `supervision.tsv` pairs each
  client (executor must equal its wiring group; supervisor route must be in the
  agent's visible **and** picked lists or the gateway won't serve it):
  native-advisor for MiniMax Code/Claude Code, subagent for OpenCode/Codex.
  The catalog never changes a wiring row — a cheaper executor is a separate edit.
  (`docs/MAGPIE.md`, `docs/adr/0015-*.md`, `docs/adr/0022-*.md`)
- **Caveman uses standalone skills**: no CLI/gateway installed or managed; device
  `~/.caveman` state is never removed as a cleanup side effect. (`docs/CAVEMAN.md`)

## CLI tools

Follow the task mappings and shell-specific rules in
[`deployment/agent-payload/AGENTS.md` → CLI tools](deployment/agent-payload/AGENTS.md#cli-tools).
Check the common/selected bundle catalogs and actual command availability;
retain POSIX/Bash 3.2 compatibility where this deployment boundary requires it.

## Existing-host audits

Accept installed tool versions newer than the repository pin. A newer version
alone requires no deployment alignment or downgrade and does not block restart.
Report older versions, missing commands, configuration drift, and demonstrated
incompatibilities separately. Keep installation pins unchanged during an audit.

## Known rough edges

- Nu's vendor autoload runs for interactive sessions and is omitted by ordinary
  `-c` execution. `dotfiles-shell-prepare` validates generated resources
  explicitly; interactive tests establish prompt/completion discovery.
- `.chezmoi.toml.tmpl` explicitly persists `sourceDir`; bootstrap passes source,
  destination, config, cache, and state paths on both init and apply.
- Legacy live tree (JSHELL) is still symlink-managed and ahead in places this
  source intentionally diverged from (portable paths, GLM-5.3, env_key
  secrets); when folding live changes in, adapt rather than copy verbatim.

## Commits

`[tag]: message`, lowercase imperative, one logical config area per commit,
body summarizing what drifted/changed. Tags in use: `chore`, `shell`, `bash`,
`nu`, `claude`, `agents`, `magpie`, `devops`, `direnv`, `conda`, `clash`.
