#!/usr/bin/env bash
# Public deployment boundary. Bash 3.2-compatible for fresh macOS hosts.
set -euo pipefail

DEPLOY_SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
DEPLOY_HOME="${HOME:?HOME must be set}"
DEPLOY_HOME_SET=false
DEPLOY_LEGACY_AGENT_HOME=false
DEPLOY_PLAN=false
DEPLOY_APPLY_ONLY=false
DEPLOY_AGENTS_ONLY=false
DEPLOY_AGENT_UPDATE=false
DEPLOY_STARTER=''
DEPLOY_WITHOUT_AGENTS=false
DEPLOY_SKIP_PIXI_CODEX=false
DEPLOY_INCREMENTAL=false
DEPLOY_AREA=''
DEPLOY_AREA_PATHS=()
DEPLOY_AREA_POLICIES=''
DEPLOY_TARGET_AGENTS=''
DEPLOY_TARGET_POLICIES=''
DEPLOY_AGENT_RENDER_DIR=''
DEPLOY_SYSTEM_CONFIG=false
DEPLOY_LOGIN_SHELL=false
DEPLOY_PROXY=false
DEPLOY_MAGPIE=false
CLI_PLATFORM='' CLI_ROLE='' CLI_PROFILE='' CLI_CLASS='' CLI_ARCH=''
CLI_BUNDLES='' CLI_BUNDLES_SET=false
CLI_RELEASE_UPDATE=''
CLI_RELEASE_UPDATE_SET=false
CLI_AGENTS='' CLI_AGENTS_SET=false
CLI_NO_MAGPIE=false
DEPLOY_PLAN_RELEASES=()

fail() {
    printf 'dotfiles: %s\n' "$*" >&2
    if [ -n "${DEPLOY_STEP:-}" ]; then
        printf 'dotfiles: step %s failed (exit 1)\n' "$DEPLOY_STEP" >&2
    fi
    exit 1
}
json_string() {
    local value="$1"
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//$'\n'/\\n}
    value=${value//$'\r'/\\r}
    value=${value//$'\t'/\\t}
    printf '"%s"' "$value"
}
json_array() {
    local separator='' value
    printf '['
    for value in "$@"; do
        printf '%s' "$separator"; json_string "$value"; separator=,
    done
    printf ']'
}
report_failure() {
    local exit_status=$?
    # A command substitution cannot fail the shell that runs it: exiting here
    # would only end the substitution and let the caller continue. Let the
    # caller see the non-zero status and decide, so a guarded lookup stays
    # quiet and an unguarded one still fails the deployment.
    if [ "${BASH_SUBSHELL:-0}" -gt 0 ]; then
        return "$exit_status"
    fi
    printf 'dotfiles: step %s failed (exit %s)\n' "$DEPLOY_STEP" "$exit_status" >&2
    exit "$exit_status"
}
# A step runs with the proxy when the resolved plan says it needs one, and
# without it otherwise. The plan is validated before the first write, so the
# routing decision is never read again here.
run_step() {
    local stage=$1 network=$2 status
    shift 2
    if "$DEPLOY_PLAN"; then
        DEPLOY_STEPS+=("$stage")
        return 0
    fi
    DEPLOY_STEP=$stage
    if [ "${DOTFILES_STEP_TRACE:-0}" = 1 ]; then
        printf 'dotfiles: step %s started\n' "$DEPLOY_STEP" >&2
    fi
    if [ "$network" = proxy ]; then
        deploy_proxy_ensure
        deploy_proxy_env_on
        "$@"
        status=$?
        deploy_proxy_env_off
        return "$status"
    fi
    deploy_proxy_env_off
    "$@"
}

snapshot_magpie_clients() {
    DEPLOY_MAGPIE_BACKUP_SOURCE=$(magpie_snapshot_clients) || fail 'cannot snapshot the client settings before deployment'
}

initialize_source() {
    "$DEPLOY_CHEZMOI" --source "$DEPLOY_SOURCE" --destination "$HOME" --config "$DEPLOY_CHEZMOI_CONFIG" --cache "$XDG_CACHE_HOME/chezmoi" --persistent-state "$DEPLOY_CHEZMOI_STATE" --no-tty --force init --data=false
}

apply_source_files() {
    "$DEPLOY_CHEZMOI" --source "$DEPLOY_SOURCE" --destination "$HOME" --config "$DEPLOY_CHEZMOI_CONFIG" --cache "$XDG_CACHE_HOME/chezmoi" --persistent-state "$DEPLOY_CHEZMOI_STATE" --no-tty --force apply "$@"
}

apply_source() {
    if ! "$DEPLOY_INCREMENTAL"; then initialize_source; fi
    apply_source_files
}

initialize_temporary_source() {
    DEPLOY_AGENT_RENDER_DIR=$(mktemp -d "$TMPDIR/agent-render.XXXXXX")
    DEPLOY_CHEZMOI_CONFIG="$DEPLOY_AGENT_RENDER_DIR/chezmoi.toml"
    DEPLOY_CHEZMOI_STATE="$DEPLOY_AGENT_RENDER_DIR/chezmoistate.boltdb"
    initialize_source
}

refresh_area() {
    local path marker
    if [ "$DEPLOY_AREA" = ego-lite ]; then
        DOTFILES_STARTER=1 DOTFILES_BUNDLES=desktop initialize_temporary_source
        for path in "${DEPLOY_AREA_PATHS[@]}"; do mkdir -p "${path%/*}"; done
    fi
    apply_source_files "${DEPLOY_AREA_PATHS[@]}"
    if [ -n "$DEPLOY_AREA_POLICIES" ]; then deploy_client_settings 0 0 "$DEPLOY_AREA_POLICIES"; fi
    if [ "$DEPLOY_AREA" = ego-lite ]; then
        for path in "${DEPLOY_AREA_PATHS[@]}"; do
            [ -f "$path" ] && [ ! -L "$path" ] || fail "missing Ego Lite file: $path"
        done
        marker=$(mktemp "$XDG_STATE_HOME/dotfiles/ego-lite.enabled.XXXXXX")
        printf 'enabled\n' > "$marker"
        mv -f "$marker" "$XDG_STATE_HOME/dotfiles/ego-lite.enabled"
    fi
}

prepare_agent_update() {
    if [ -n "$DEPLOY_TARGET_POLICIES" ]; then
        # The existing Chezmoi file can describe an older deployment profile.
        # Render selected targets against the current inputs without applying
        # that profile to unrelated files or modifying the device config.
        initialize_temporary_source
    fi
    if agent_selected codex && command -v herdr >/dev/null 2>&1; then
        # The launcher and the resume command it reaches are refreshed
        # together: the launcher passes --no-daemon, and a command that
        # predates that option refuses it, so a restore through a stale
        # command fails. The command belongs to codex alone, so refreshing it
        # here touches no other agent.
        local target targets=("$HOME/.local/bin/dotfiles-codex-herdr"
            "$HOME/.local/bin/codex-herdr" "$HOME/.codex/herdr-codex-resume.sh"
            "$HOME/.local/bin/dotfiles-codex-resume")
        # Refresh the previous stock proxy launcher so raw --if-available
        # sessions also remember their policy. Preserve device-owned copies.
        for target in "$HOME/.local/bin/dotfiles-agent-health" "$HOME/.local/bin/with-proxy"; do
            if [ ! -e "$target" ]; then
                targets+=("$target")
            elif [ "${target##*/}" = with-proxy ] && [ -f "$target" ] && [ ! -L "$target" ] &&
                grep -Fxq "$(proxy_sha256 "$target")" "$DEPLOY_SOURCE/deployment/agents/with-proxy-legacy.sha256"; then
                targets+=("$target")
            fi
        done
        for target in "${targets[@]}"; do payload_safe_destination "$target"; done
        mkdir -p "$HOME/.codex"
        apply_source_files "${targets[@]}"
    fi
}

deploy_steps() {
    # The resolved plan owns the stages, their Unix handlers, and their
    # network classes; this adapter owns the handler implementations.
    local index=0 stage
    while [ "$index" -lt "$DEPLOY_STAGE_PLAN_COUNT" ]; do
        stage=${DEPLOY_STAGE_PLAN_IDS[$index]}
        run_step "$stage" "${DEPLOY_STAGE_PLAN_NETWORKS[$index]}" "${DEPLOY_STAGE_PLAN_HANDLERS[$index]}"
        # The staged skill library is released once the prune has read it.
        if [ "$stage" = apply-source.skills-prune ] && ! "$DEPLOY_PLAN"; then
            cleanup_skill_library
        fi
        index=$((index + 1))
    done
    if ! "$DEPLOY_MAGPIE_SELECTED" && ! "$DEPLOY_PLAN" && [ -z "$DEPLOY_STARTER$DEPLOY_AREA" ]; then
        printf 'dotfiles: magpie: skipped; %s\n' "$DEPLOY_MAGPIE_REASON"
    fi
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --help|-h)
            cat <<'HELP'
Usage: bash bootstrap.sh [options]
  --plan                    Print JSON; do not create files or install tools
  --home PATH               Absolute target home (defaults to HOME)
  --source PATH             Working chezmoi source (defaults to this checkout)
  --platform NAME           linux, macos, wsl, windows; otherwise detected
  --role NAME               workstation (default), remote-compute
  --profile NAME            <platform>-<role> preset, or t9k
  --class NAME              Legacy alias: t9k, linux, win
  --arch NAME               x86_64, aarch64 (amd64/arm64 aliases accepted)
  --bundles LIST            none (default), or comma-separated bio,bio-extra,gpu,desktop,developer,developer-portable
  --agents SELECTION        all (default, enabled catalog agents), none, or a comma-separated list
  --starter pi|opencode     Install one client, its settings and required runtimes only
  --without-agents          Skip agent packages, settings, skills and gateway
  --skip-pixi-codex         Omit only the parallel Pixi Codex package
  --incremental             Reuse the target's profile, bundles and agent policy
  --area git|starship|yazi  With --incremental, refresh only this area's configuration
  --area ego-lite           Install the macOS workstation launcher, shortcuts and skill only
  --system-config           Add managed Bash defaults to the system Bash rc
  --login-shell             Set this account's login shell to the managed Nu launcher
  --apply-only              Apply files with chezmoi; skip tool/agent installers
  --agents-only             Apply files and install agents with an existing toolchain
  --agent-update            Repair selected agents and their dependencies
  --proxy                   Configure the Linux/WSL Mihomo profile; its binary is a common Unix tool
  --no-magpie               Do not wire the Magpie model gateway
  --release-update LIST     Advance only these managed releases (all, or a
                            comma-separated component list) to the resolved
                            stable candidate; an ordinary apply keeps the
                            accepted installation

Environment selectors: DOTFILES_PLATFORM, DOTFILES_ROLE, DOTFILES_PROFILE,
DOTFILES_CLASS, DOTFILES_ARCH, DOTFILES_AGENTS, DOTFILES_BUNDLES, DOTFILES_PROXY,
DOTFILES_MAGPIE, DOTFILES_MIRROR (tuna or upstream).
Explicit flags override environment selectors.
Conflicting explicit preset/component flags are errors.
A targeted --agents-only/--agent-update run on a legacy symlink home prepares
missing managed links, backs up conflicting roots, and uses the canonical live
tree; full deployments and explicit --home targets still require the copy-mode
boundary.
Every state root is scoped to the target home. System Bash configuration and
the account login shell change only with their explicit options; auth, history
imports, and project indexes remain separate actions.
The Magpie model gateway is wired on macOS, Linux, and WSL unless --no-magpie
or DOTFILES_MAGPIE=false turns the step off.
HELP
            exit 0 ;;
        --plan) DEPLOY_PLAN=true; shift ;;
        --apply-only) DEPLOY_APPLY_ONLY=true; shift ;;
        --incremental) DEPLOY_INCREMENTAL=true; shift ;;
        --without-agents) DEPLOY_WITHOUT_AGENTS=true; shift ;;
        --skip-pixi-codex) DEPLOY_SKIP_PIXI_CODEX=true; shift ;;
        --starter)
            [ -z "$DEPLOY_STARTER" ] || fail 'choose one --starter'
            case ${2:-} in pi|opencode) DEPLOY_STARTER=$2 ;; *) fail '--starter requires pi or opencode' ;; esac
            shift 2 ;;
        --area)
            [ -z "$DEPLOY_AREA" ] && [ -n "${2:-}" ] || fail '--area requires one area'
            DEPLOY_AREA=$2; shift 2 ;;
        --agents-only) DEPLOY_AGENTS_ONLY=true; shift ;;
        --agent-update) DEPLOY_AGENTS_ONLY=true; DEPLOY_AGENT_UPDATE=true; shift ;;
        --system-config) DEPLOY_SYSTEM_CONFIG=true; shift ;;
        --proxy) DEPLOY_PROXY=true; shift ;;
        --login-shell) DEPLOY_LOGIN_SHELL=true; shift ;;
        --no-magpie) CLI_NO_MAGPIE=true; shift ;;
        --release-update)
            [ "$#" -ge 2 ] || fail '--release-update requires a component list'
            CLI_RELEASE_UPDATE="$2"; CLI_RELEASE_UPDATE_SET=true; shift 2 ;;
        --home|--platform|--role|--profile|--class|--arch|--source|--agents|--bundles)
            [ "$#" -ge 2 ] || fail "$1 requires a value"
            case "$1" in
                --home) DEPLOY_HOME="$2"; DEPLOY_HOME_SET=true ;;
                --platform) CLI_PLATFORM="$2" ;;
                --role) CLI_ROLE="$2" ;;
                --profile) CLI_PROFILE="$2" ;;
                --class) CLI_CLASS="$2" ;;
                --arch) CLI_ARCH="$2" ;;
                --source) DEPLOY_SOURCE="$2" ;;
                --bundles) CLI_BUNDLES="$2"; CLI_BUNDLES_SET=true ;;
                --agents) CLI_AGENTS="$2"; CLI_AGENTS_SET=true ;;
            esac
            shift 2 ;;
        *) fail "unknown option: $1" ;;
    esac
done
if [ -z "$DEPLOY_STARTER$DEPLOY_AREA" ] && [ "${DOTFILES_PROXY:-false}" = true ]; then DEPLOY_PROXY=true; fi
if "$DEPLOY_APPLY_ONLY" && "$DEPLOY_AGENTS_ONLY"; then fail '--apply-only and --agents-only conflict'; fi
if "$DEPLOY_AGENT_UPDATE" && "$DEPLOY_SYSTEM_CONFIG"; then
    fail '--system-config cannot be used with --agent-update'
fi
if "$DEPLOY_PROXY" && { "$DEPLOY_APPLY_ONLY" || "$DEPLOY_AGENTS_ONLY"; }; then
    fail '--proxy requires a full deployment with common tools'
fi
if "$DEPLOY_LOGIN_SHELL" && { "$DEPLOY_APPLY_ONLY" || "$DEPLOY_AGENTS_ONLY"; }; then
    fail '--login-shell requires a full deployment with shell preparation'
fi

case "$DEPLOY_HOME" in /*) ;; *) fail "--home must be an absolute path" ;; esac
[ "$DEPLOY_HOME" != / ] || fail '--home cannot be the filesystem root'
DEPLOY_HOME=${DEPLOY_HOME%/}
DEPLOY_SOURCE="$(cd "$DEPLOY_SOURCE" 2>/dev/null && pwd -P)" || fail '--source must be an existing source directory'
[ -f "$DEPLOY_SOURCE/.chezmoi.toml.tmpl" ] || fail '--source must contain the chezmoi source template'
[ "$DEPLOY_HOME" != "$DEPLOY_SOURCE" ] || fail '--home cannot equal --source'
# shellcheck source=deployment/legacy/agent-home.sh
source "$DEPLOY_SOURCE/deployment/legacy/agent-home.sh"
if [ -n "$DEPLOY_STARTER$DEPLOY_AREA" ] || "$DEPLOY_INCREMENTAL" || "$DEPLOY_WITHOUT_AGENTS" || "$DEPLOY_SKIP_PIXI_CODEX"; then
    # shellcheck source=deployment/operations.sh
    source "$DEPLOY_SOURCE/deployment/operations.sh"
    resolve_operation
fi
if [ -z "$DEPLOY_STARTER" ]; then adopt_legacy_agent_home; fi
# shellcheck source=deployment/profile.sh
source "$DEPLOY_SOURCE/deployment/profile.sh"
resolve_profile
if [ "$DEPLOY_AREA" = ego-lite ] && [ "$DEPLOY_PROFILE" != macos-workstation ]; then
    fail '--area ego-lite requires a macOS workstation'
fi
resolve_mirror_environment
# shellcheck source=deployment/installers.sh
source "$DEPLOY_SOURCE/deployment/installers.sh"
# The release policy is finite data: validate it before the plan is printed or
# anything is written, and resolve the optional explicit update scope.
DEPLOY_STEP=release-policy
validate_release_catalog
validate_release_adoption_catalog
DEPLOY_RELEASE_UPDATE=''
if "$CLI_RELEASE_UPDATE_SET"; then
    [ -n "$CLI_RELEASE_UPDATE" ] || fail '--release-update requires at least one component'
    case "$CLI_RELEASE_UPDATE" in
        all) DEPLOY_RELEASE_UPDATE=all ;;
        *',,'*|,*|*,) fail "invalid --release-update list: $CLI_RELEASE_UPDATE" ;;
        *)
            release_scope=''
            release_saved_ifs=$IFS; IFS=,
            for release_name in $CLI_RELEASE_UPDATE; do
                [ -n "$release_name" ] || fail "invalid --release-update list: $CLI_RELEASE_UPDATE"
                release_known_component "$release_name" ||
                    fail "unknown release component in --release-update: $release_name"
                release_scope="$release_scope,$release_name"
            done
            IFS=$release_saved_ifs
            DEPLOY_RELEASE_UPDATE=${release_scope#,}
            ;;
    esac
    if "$DEPLOY_APPLY_ONLY"; then
        fail '--release-update requires a run that installs managers (drop --apply-only)'
    fi
fi
RELEASE_UPDATE=$DEPLOY_RELEASE_UPDATE
if "$DEPLOY_SYSTEM_CONFIG" || "$DEPLOY_LOGIN_SHELL"; then
    case "$DEPLOY_PLATFORM" in linux|wsl|macos) ;; *) fail 'system and login-shell options are unavailable on native Windows' ;; esac
fi
if [ -n "$DEPLOY_AREA" ]; then
    DEPLOY_TOOLS=(chezmoi)
elif "$DEPLOY_APPLY_ONLY"; then
    DEPLOY_ACTIONS=(apply-source)
elif "$DEPLOY_AGENTS_ONLY"; then
    DEPLOY_ACTIONS=(install-managers apply-source install-agents)
    if [ -n "$DEPLOY_TARGET_AGENTS" ]; then
        DEPLOY_ACTIONS=(install-managers prepare-agent-update install-agents)
        if [ -n "$DEPLOY_STARTER" ]; then
            DEPLOY_ACTIONS=(install-managers install-starter-runtime prepare-agent-update install-agents)
            DEPLOY_TOOLS=(chezmoi bun node "${DEPLOY_AGENT_TOOLS[@]}")
        fi
        DEPLOY_TARGET_POLICIES=$(awk -F'|' -v agents=" $DEPLOY_TARGET_AGENTS " '
            index(agents, " " $1 " ") { printf "%s%s", sep, $2; sep = " " }
        ' "$DEPLOY_SOURCE/deployment/client-settings/agent-policies.tsv")
        if [ -n "$DEPLOY_STARTER" ] && [ -z "$DEPLOY_TARGET_POLICIES" ]; then
            fail "missing starter settings for $DEPLOY_STARTER"
        fi
    fi
elif "$DEPLOY_WITHOUT_AGENTS"; then
    DEPLOY_ACTIONS=(install-managers apply-source install-installer-tools install-common prepare-shell)
fi
# The Magpie step is on by default on macOS, Linux, and WSL, and off on
# native Windows. It runs after the agents are installed and before the shell
# is prepared, so the gateway, the agents, and the client settings exist
# before it wires them.
DEPLOY_MAGPIE_REASON='Magpie is not available on native Windows'
case "$DEPLOY_PLATFORM" in
    macos|linux|wsl)
        DEPLOY_MAGPIE=true
        DEPLOY_MAGPIE_REASON='the Magpie step is disabled'
        ;;
esac
if [ "${DOTFILES_MAGPIE:-true}" = false ] || "$CLI_NO_MAGPIE" || "$DEPLOY_WITHOUT_AGENTS"; then
    DEPLOY_MAGPIE=false
    DEPLOY_MAGPIE_REASON='the Magpie step is disabled'
fi
case "$DEPLOY_PLATFORM" in
    macos|linux|wsl)
        if "$DEPLOY_APPLY_ONLY"; then
            DEPLOY_MAGPIE_REASON='--apply-only applies files without the gateway'
        elif "$DEPLOY_AGENTS_ONLY"; then
            DEPLOY_MAGPIE_REASON='--agents-only installs agents without the gateway'
        fi
        ;;
    *)
        DEPLOY_MAGPIE=false
        DEPLOY_MAGPIE_REASON='Magpie is not available on native Windows'
        ;;
esac
DEPLOY_MAGPIE_SELECTED=false
if "$DEPLOY_MAGPIE" && ! "$DEPLOY_APPLY_ONLY" && ! "$DEPLOY_AGENTS_ONLY"; then
    DEPLOY_MAGPIE_SELECTED=true
    actions=()
    for action in "${DEPLOY_ACTIONS[@]}"; do
        actions+=("$action")
        if [ "$action" = install-agents ]; then actions+=(magpie-apply); fi
    done
    DEPLOY_ACTIONS=(${actions[@]+"${actions[@]}"})
fi
if "$DEPLOY_PROXY"; then DEPLOY_ACTIONS+=(install-proxy); fi
if "$DEPLOY_SYSTEM_CONFIG"; then DEPLOY_ACTIONS+=(configure-system); fi
if "$DEPLOY_LOGIN_SHELL"; then DEPLOY_ACTIONS+=(set-login-shell); fi
# The commands a scoped release update actually selects: a component of the
# release policy may also be a tool this deployment installs, and no other
# tool is part of that run.
print_selected_tools() {
    local component tool selected separator=''
    printf '['
    for component in ${DEPLOY_RELEASE_SELECTED[@]+"${DEPLOY_RELEASE_SELECTED[@]}"}; do
        selected=false
        for tool in ${DEPLOY_TOOLS[@]+"${DEPLOY_TOOLS[@]}"}; do
            [ "$tool" != "$component" ] || selected=true
        done
        $selected || continue
        printf '%s' "$separator"; json_string "$component"; separator=,
    done
    printf ']'
}

# The plan JSON. Both the ordinary deployment and a scoped release update
# read the accepted installation through this one printer, so a malformed or
# aliased receipt fails the plan before any field is written.
print_plan_json() {
    local scoped=false plan_pixi_version=''
    [ -z "$DEPLOY_RELEASE_UPDATE" ] || scoped=true
    # An invalid device override is rejected before the plan is printed. A
    # scoped release update does not read the override file, so it validates
    # only the inputs its own stage reads.
    if [ -z "$DEPLOY_RELEASE_UPDATE$DEPLOY_AREA" ]; then validate_version_overrides; fi
    # The accepted installation is read, and its record validated, before any
    # plan field is printed: a malformed or aliased record fails the plan
    # instead of appearing as an empty manager version.
    if [ -n "$DEPLOY_STARTER" ]; then
        resolve_starter_runtime
        if [ -z "$DOTFILES_BUN_BIN" ] || [ -z "$DOTFILES_NODE_BIN" ]; then
            DEPLOY_TOOLS+=(pixi)
            plan_pixi_version=$(release_accepted_version pixi)
        fi
    elif [ -z "$DEPLOY_AREA" ]; then
        plan_pixi_version=$(release_accepted_version pixi)
    fi
    printf '{"platform":'; json_string "$DEPLOY_PLATFORM"
    printf ',"role":'; json_string "$DEPLOY_ROLE"
    printf ',"arch":'; json_string "$DEPLOY_ARCH"
    printf ',"profile":'; json_string "$DEPLOY_PROFILE"
    printf ',"mirror":'; json_string "$DEPLOY_MIRROR"
    printf ',"class":'; json_string "$DEPLOY_CLASS"
    printf ',"t9kJobs":'; if [ "$DEPLOY_T9K_JOBS" = 1 ]; then printf 'true'; else printf 'false'; fi
    printf ',"home":'; json_string "$DEPLOY_HOME"
    printf ',"source":'; json_string "$DEPLOY_SOURCE"
    if [ -n "$DEPLOY_STARTER$DEPLOY_AREA" ] || "$DEPLOY_INCREMENTAL" || "$DEPLOY_WITHOUT_AGENTS" || "$DEPLOY_SKIP_PIXI_CODEX"; then
        printf ',"starter":'; json_string "$DEPLOY_STARTER"
        printf ',"incremental":%s,"withoutAgents":%s' "$DEPLOY_INCREMENTAL" "$DEPLOY_WITHOUT_AGENTS"
        printf ',"skipPixiCodex":%s' "$DEPLOY_SKIP_PIXI_CODEX"
        printf ',"area":'; json_string "$DEPLOY_AREA"
    fi
    # A scoped release update selects only its own components, so its plan
    # reports that selection: the selected commands, and no package, bundle,
    # installer, agent, or override selection, because its stage reads none of
    # them. An ordinary plan keeps reporting the full selection.
    printf ',"tools":'
    if $scoped; then print_selected_tools; else json_array "${DEPLOY_TOOLS[@]}"; fi
    printf ',"packages":'
    if $scoped || "$DEPLOY_AGENTS_ONLY" || [ -n "$DEPLOY_AREA" ]; then printf '[]'; else print_common_packages; fi
    printf ',"bundles":'
    if $scoped; then printf '[]'; else json_array ${DEPLOY_BUNDLES[@]+"${DEPLOY_BUNDLES[@]}"}; fi
    printf ',"bundlePackages":'
    if $scoped || "$DEPLOY_AGENTS_ONLY" || [ -n "$DEPLOY_AREA" ]; then printf '[]'; else print_bundle_packages; fi
    printf ',"installerTools":'
    if $scoped || "$DEPLOY_AGENTS_ONLY" || [ -n "$DEPLOY_AREA" ]; then printf '[]'; else print_installer_tools; fi
    printf ',"bundlePrerequisites":'
    if $scoped || [ -n "$DEPLOY_AREA" ]; then printf '{}'; else print_bundle_prerequisites; fi
    printf ',"agents":'
    if $scoped; then printf '[]'; else json_array ${DEPLOY_AGENTS[@]+"${DEPLOY_AGENTS[@]}"}; fi
    printf ',"agentPackages":'
    if $scoped; then printf '[]'; else print_agent_packages; fi
    printf ',"overrides":'
    if $scoped || [ -n "$DEPLOY_AREA" ]; then printf '[]'; else print_version_overrides; fi
    printf ',"managers":{'
    if [ -n "$plan_pixi_version" ]; then printf '"pixi":'; json_string "$plan_pixi_version"; printf ','; fi
    printf '"chezmoi":'; json_string "$CHEZMOI_VERSION"
    if [ -z "$DEPLOY_AREA$DEPLOY_STARTER" ]; then printf ',"rustup":'; json_string "$RUSTUP_VERSION"; fi
    printf '}'
    printf ',"proxy":'; if "$DEPLOY_PROXY"; then printf 'true'; else printf 'false'; fi
    # The gateway step is part of this run only when the plan selects it: a
    # scoped release update that selects another component runs no gateway
    # step, and neither does a run that applies only files.
    printf ',"magpie":'; if "$DEPLOY_MAGPIE_SELECTED"; then printf 'true'; else printf 'false'; fi
    printf ',"actions":'; json_array "${DEPLOY_ACTIONS[@]}"
    printf ',"steps":'; json_array "${DEPLOY_STEPS[@]}"
    if [ "${#DEPLOY_PLAN_RELEASES[@]}" -gt 0 ]; then
        printf ',"releases":'; json_array "${DEPLOY_PLAN_RELEASES[@]}"
    fi
    printf ',"roots":{"config":'; json_string "$DEPLOY_HOME/.config"
    printf ',"data":'; json_string "$DEPLOY_HOME/.local/share"
    printf ',"state":'; json_string "$DEPLOY_HOME/.local/state"
    printf ',"cache":'; json_string "$DEPLOY_HOME/.cache"
    printf ',"pixi":'; json_string "$DEPLOY_HOME/.pixi"
    printf ',"bun":'; json_string "$DEPLOY_HOME/.bun"
    printf '},"settings":{"mode":"copy","primaryShell":"nu","systemChanges":'
    if "$DEPLOY_SYSTEM_CONFIG" || "$DEPLOY_LOGIN_SHELL"; then printf 'true'; else printf 'false'; fi
    printf ',"loginShellChanges":'
    if "$DEPLOY_LOGIN_SHELL"; then printf 'true'; else printf 'false'; fi
    printf '}}\n'
}

# The stage contract resolves the ordered stages of this run. The facts below
# are what the run offers, and the contract names the facts each stage
# requires. The contract is validated and the plan resolved before the plan is
# printed and before anything is written, so malformed data and a stage this
# adapter cannot run stop the deployment here.
DEPLOY_STEP=stage-contract
deploy_stage_facts
deploy_stage_resolve
if [ -n "$DEPLOY_AREA" ]; then
    DEPLOY_STEP=refresh-area
    for path in "${DEPLOY_AREA_PATHS[@]}"; do
        payload_safe_destination "$path"
        if [ "$DEPLOY_AREA" = ego-lite ] && [ -e "$path" ] && [ ! -f "$path" ]; then
            fail "expected an Ego Lite file: $path"
        fi
    done
    if [ -n "$DEPLOY_AREA_POLICIES" ]; then validate_client_settings "$DEPLOY_AREA_POLICIES"; fi
    if [ "$DEPLOY_AREA" = ego-lite ]; then validate_ego_lite_skills; fi
fi
if [ -n "$DEPLOY_RELEASE_UPDATE" ]; then
    # A scoped release update resolves only its own components. The stage
    # contract still validated the adapter, but the ordinary stages are not
    # this run's plan.
    DEPLOY_STEP=release-update
    validate_release_update_catalog
    release_update_resolve
    DEPLOY_ACTIONS=(release-update)
    # A scoped release update runs only its selected components, so a step it
    # does not select is not this run's prerequisite. The Magpie gateway's
    # real-account probe belongs to a run that selects it, and the user need
    # not opt out of an unrelated step to update a manager.
    if ! release_update_selected magpie; then
        DEPLOY_MAGPIE_SELECTED=false
        DEPLOY_MAGPIE_REASON='a scoped release update runs only its selected components'
    fi
fi
if "$DEPLOY_PLAN"; then
    if [ -n "$DEPLOY_RELEASE_UPDATE" ]; then
        # The plan names the stages the scoped update dispatches, so the plan
        # and the step trace describe the same run.
        DEPLOY_STEPS=(${DEPLOY_RELEASE_STAGES[@]+"${DEPLOY_RELEASE_STAGES[@]}"})
        DEPLOY_PLAN_RELEASES=(${DEPLOY_RELEASE_SELECTED[@]+"${DEPLOY_RELEASE_SELECTED[@]}"})
    else
        DEPLOY_STEPS=()
        deploy_steps
        if [ -n "$DEPLOY_AREA" ]; then DEPLOY_ACTIONS=("${DEPLOY_STEPS[@]}"); fi
    fi
    print_plan_json
    exit 0
fi
# Account and system actions are unavailable to simulated-home applies, even
# when their explicit switches are present. Resolve the passwd home separately
# from HOME so an isolated test environment cannot impersonate the real account.
if "$DEPLOY_SYSTEM_CONFIG" || "$DEPLOY_LOGIN_SHELL"; then
    assert_real_account_home
fi

# A full deployment that selects Magpie probes the gateway's shared loopback
# port. Against a synthetic or foreign home that port belongs to the real
# account, so fail closed before any state is created. The resolver reads the
# current account home from the native account database and compares it with
# the target on the native platform; inherited HOME is never an authority.
if "$DEPLOY_MAGPIE_SELECTED"; then
    if ! installer_real_account_home; then
        fail 'the Magpie gateway step cannot target a simulated or foreign home; re-run with --no-magpie'
    fi
fi

# Refuse pre-existing state directory symlinks before mkdir or installers can
# follow them. This check covers every parent used during state preparation.
[ ! -L "$DEPLOY_HOME" ] || fail "target home is a symlink: $DEPLOY_HOME"
if [ -n "$DEPLOY_RELEASE_UPDATE" ]; then
    # A scoped release update dispatches only its selected stage, so only the
    # roots that stage and the shared route setup write are this run's state.
    # A source, settings, or agent root another step owns stays unrelated.
    state_roots=(.local .local/share .local/state .cache .pixi .pixi/bin)
elif [ -n "$DEPLOY_AREA" ]; then
    state_roots=(.local .local/bin .local/bin/chezmoi .cache .cache/tmp .cache/chezmoi)
    if [ "$DEPLOY_AREA" != ego-lite ]; then state_roots+=(.config/chezmoi/chezmoistate.boltdb); fi
else
    state_roots=(.local .local/bin .local/bin/chezmoi .local/share .local/state .config
        .config/dotfiles .cache .cache/tmp .pixi .pixi/bin)
    if ! "$DEPLOY_WITHOUT_AGENTS"; then
        state_roots+=(.bun .bun/bin .bun/managed .bun/install .bun/install/global)
    fi
    if [ -n "$DEPLOY_STARTER" ]; then
        state_roots+=(.pixi/bin/pixi .cache/pixi .cache/bun .cache/bun/install .local/share/dotfiles
            .local/share/dotfiles/starter .local/share/dotfiles/starter/bin .local/share/dotfiles/starter/envs
            .local/share/dotfiles/starter/manifests .local/share/dotfiles/starter/manifests/pixi-global.toml)
    else
        state_roots+=(.local/run .config/chezmoi)
    fi
    if [ -z "$DEPLOY_TARGET_AGENTS" ]; then
        state_roots+=(.pixi/bin/pixi .pixi/manifests .pixi/manifests/pixi-global.toml .cargo .cargo/bin .rustup)
        if ! "$DEPLOY_WITHOUT_AGENTS"; then
            state_roots+=(.config/opencode .codex .claude .kimi-code .pi .pi/agent .qoder .minimax .minimax-code .minimax-code-install-logs)
        fi
    else
        if agent_selected qoder; then state_roots+=(.qoder); fi
        if agent_selected minimax; then state_roots+=(.minimax .minimax-code .minimax-code-install-logs); fi
    fi
fi
for relative in "${state_roots[@]}"; do
    [ ! -L "$DEPLOY_HOME/$relative" ] || fail "target state root is a symlink: $DEPLOY_HOME/$relative"
done
if [ -z "$DEPLOY_RELEASE_UPDATE$DEPLOY_AREA" ]; then
# An ordinary deployment validates the device inputs of the stages it runs. A
# scoped release update runs one stage, so these inputs belong to a run that
# reads them.
DEPLOY_STEP=apply-source.overrides
validate_version_overrides
if [ -n "$DEPLOY_TARGET_AGENTS" ]; then
    DEPLOY_STEP=prepare-agent-update
    payload_safe_destination "$DEPLOY_HOME/.cache/chezmoi"
    if [ -n "$DEPLOY_TARGET_POLICIES" ]; then validate_client_settings "$DEPLOY_TARGET_POLICIES"; fi
    if [ -z "$DEPLOY_STARTER" ]; then
        DEPLOY_STEP=apply-agent-skills
        validate_skill_catalog
        if [ -z "${DOTFILES_SKILLS_DIR:-}" ]; then
            validate_skill_state "$DEPLOY_HOME/.local/state/dotfiles/skills.lock.tsv"
        fi
        DEPLOY_STEP=deploy-agent-skills
        validate_agent_payload
    fi
else
    if ! "$DEPLOY_WITHOUT_AGENTS"; then
        DEPLOY_STEP=apply-source.skills
        validate_skill_catalog
        if [ -z "${DOTFILES_SKILLS_DIR:-}" ]; then
            validate_skill_state "$DEPLOY_HOME/.local/state/dotfiles/skills.lock.tsv"
        fi
        DEPLOY_STEP=apply-source.agent-payload
        validate_agent_payload
    fi
    DEPLOY_STEP=apply-source.client-settings
    validate_client_settings
    DEPLOY_STEP=apply-source.macos-discovery
    validate_macos_config

    # History databases and credentials remain within the selected device root.
    for relative in .config/atuin .config/atuin/config.toml .local/share/atuin .local/share/atuin/meta.db .local/share/atuin/history.db .local/share/atuin/records.db .local/share/atuin/key .local/share/atuin/session; do
        [ ! -L "$DEPLOY_HOME/$relative" ] || fail "target history state path is a symlink: $DEPLOY_HOME/$relative"
    done
fi
if [ -z "$DEPLOY_STARTER" ]; then
    DEPLOY_STEP=apply-source.proxy-destinations
    validate_proxy_destinations
fi
fi
# A designated home also designates every package-manager and XDG state root.
# Inherited roots cannot route a simulated deployment into the actual host.
export HOME="$DEPLOY_HOME"
export XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export XDG_STATE_HOME="$HOME/.local/state" XDG_CACHE_HOME="$HOME/.cache"
export XDG_RUNTIME_DIR="$HOME/.local/run"
export PIXI_HOME="$HOME/.pixi" PIXI_CACHE_DIR="$HOME/.cache/pixi"
export BUN_INSTALL="$HOME/.bun" BUN_INSTALL_CACHE_DIR="$HOME/.cache/bun/install"
export CARGO_HOME="$HOME/.cargo" RUSTUP_HOME="$HOME/.rustup"
export UV_CACHE_DIR="$HOME/.cache/uv" UV_TOOL_DIR="$HOME/.local/share/uv/tools" UV_TOOL_BIN_DIR="$HOME/.local/bin"
export PIP_CACHE_DIR="$HOME/.cache/pip"
export NPM_CONFIG_USERCONFIG="$HOME/.npmrc" NPM_CONFIG_CACHE="$HOME/.cache/npm"
export npm_config_userconfig="$NPM_CONFIG_USERCONFIG" npm_config_cache="$NPM_CONFIG_CACHE" npm_config_prefix="$HOME/.local"
export ATUIN_CONFIG_DIR="$HOME/.config/atuin" ATUIN_DATA_DIR="$HOME/.local/share/atuin"
export CODEX_HOME="$HOME/.codex"
# Claude's override also relocates its user .claude.json into that directory.
# Normal HOME discovery keeps settings in .claude and user MCP/auth at .claude.json.
unset CLAUDE_CONFIG_DIR
export KIMI_CODE_HOME="$HOME/.kimi-code" PI_CODING_AGENT_DIR="$HOME/.pi/agent"
export OPENCODE_CONFIG_DIR="$HOME/.config/opencode" OPENCODE_CONFIG="$HOME/.config/opencode/opencode.jsonc"
unset OPENCODE_CONFIG_CONTENT OPENCODE_CLI_CONFIG_CONTENT
export MINIMAX_DATA_DIR="$HOME/.minimax" QODER_CONFIG_DIR="$HOME/.qoder"
unset MAVIS_DATA_DIR QODER_HOME QODER_USER_CONFIG_DIR
export HISTFILE="$HOME/.bash_history" TMPDIR="$HOME/.cache/tmp"
export PATH="$HOME/.local/bin:$HOME/.pixi/bin:$HOME/.bun/bin:$CARGO_HOME/bin:$PATH"
export DOTFILES_COMMON_BIN="$PIXI_HOME/bin"
if [ "$DEPLOY_PLATFORM" = macos ]; then export DOTFILES_COMMON_BIN="$HOME/.local/bin"; fi
export DOTFILES_PLATFORM="$DEPLOY_PLATFORM" DOTFILES_ROLE="$DEPLOY_ROLE" DOTFILES_ARCH="$DEPLOY_ARCH"
export DOTFILES_T9K_JOBS="$DEPLOY_T9K_JOBS"
export DOTFILES_BUNDLES="$DEPLOY_BUNDLES_CSV"
export DOTFILES_MIRROR="$DEPLOY_MIRROR"
DOTFILES_AGENT_SELECTION=${DOTFILES_AGENTS:-all}
if "$CLI_AGENTS_SET"; then DOTFILES_AGENT_SELECTION=$CLI_AGENTS; fi
if "$DEPLOY_WITHOUT_AGENTS"; then DOTFILES_AGENT_SELECTION=none; fi
case "$DOTFILES_AGENT_SELECTION" in
    all|none) ;;
    *) DOTFILES_AGENT_SELECTION=$(IFS=,; printf '%s' "${DEPLOY_AGENTS[*]:-}") ;;
esac
export DOTFILES_AGENT_SELECTION DOTFILES_WITHOUT_AGENTS=0 DOTFILES_MAGPIE_ENABLED=0 DOTFILES_STARTER=0 DOTFILES_SKIP_PIXI_CODEX=0
if [ -n "$DEPLOY_STARTER" ]; then export DOTFILES_STARTER=1; fi
if "$DEPLOY_WITHOUT_AGENTS"; then export DOTFILES_WITHOUT_AGENTS=1; fi
if "$DEPLOY_SKIP_PIXI_CODEX"; then export DOTFILES_SKIP_PIXI_CODEX=1; fi
if "$DEPLOY_MAGPIE_SELECTED"; then export DOTFILES_MAGPIE_ENABLED=1; fi
apply_mirror_environment
unset DOTFILES_CLASS DOTFILES_PROFILE

DEPLOY_STEP=prepare-state
trap report_failure ERR
set -E
if [ -n "$DEPLOY_RELEASE_UPDATE" ]; then
    # A scoped update prepares only the scratch root its stage uses. Source,
    # settings, and agent roots belong to an ordinary deployment.
    mkdir -p "$TMPDIR"
elif [ -n "$DEPLOY_STARTER$DEPLOY_AREA" ]; then
    mkdir -p "$HOME/.local/bin" "$TMPDIR"
else
    mkdir -p "$HOME/.local/bin" "$XDG_CONFIG_HOME/chezmoi" "$TMPDIR" "$XDG_RUNTIME_DIR"
    chmod 700 "$XDG_RUNTIME_DIR"
fi
DEPLOY_CHEZMOI_CONFIG="$XDG_CONFIG_HOME/chezmoi/chezmoi.toml"
DEPLOY_CHEZMOI_STATE="$XDG_CONFIG_HOME/chezmoi/chezmoistate.boltdb"
DEPLOY_MAGPIE_BACKUP_SOURCE=''
trap 'cleanup_skill_library; stop_deployment_proxy; if [ -n "$DEPLOY_MAGPIE_BACKUP_SOURCE" ]; then rm -rf "$DEPLOY_MAGPIE_BACKUP_SOURCE"; fi; if [ -n "$DEPLOY_AGENT_RENDER_DIR" ]; then rm -rf "$DEPLOY_AGENT_RENDER_DIR"; fi' EXIT
if [ -n "$DEPLOY_RELEASE_UPDATE" ]; then
    release_update_execute
else
    deploy_steps
fi
if [ -n "$DEPLOY_RELEASE_UPDATE" ]; then
    printf 'dotfiles: updated %s\n' "${DEPLOY_RELEASE_SELECTED[*]}"
elif [ -n "$DEPLOY_STARTER" ]; then
    printf 'dotfiles: configured %s. Run %q\n' "$DEPLOY_STARTER" "$HOME/.local/bin/$DEPLOY_STARTER"
elif [ -n "$DEPLOY_AREA" ]; then
    printf 'dotfiles: refreshed %s for %s\n' "$DEPLOY_AREA" "$DEPLOY_PROFILE"
elif [ -n "$DEPLOY_TARGET_AGENTS" ]; then
    printf 'dotfiles: reconciled %s and dependencies; skipped shared source and unselected client settings\n' "$DEPLOY_TARGET_AGENTS"
elif "$DEPLOY_AGENTS_ONLY"; then
    printf 'dotfiles: applied agent files and selected packages for %s to %s (copy mode)\n' "$DEPLOY_PROFILE" "$HOME"
else
    printf 'dotfiles: applied %s to %s (copy mode)\n' "$DEPLOY_PROFILE" "$HOME"
fi
