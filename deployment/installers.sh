# Declarations and installer functions only: sourcing this must never mutate
# files. Later tickets extend these adapters; bootstrap owns selection, state
# isolation, step failures, and working-tree source application.
# shellcheck disable=SC2034 # Plan arrays are consumed by the sourced caller.
source "$DEPLOY_SOURCE/deployment/overrides.sh"
source "$DEPLOY_SOURCE/deployment/common.sh"
source "$DEPLOY_SOURCE/deployment/stages.sh"
source "$DEPLOY_SOURCE/deployment/bundles.sh"
source "$DEPLOY_SOURCE/deployment/installer.sh"
source "$DEPLOY_SOURCE/deployment/managers.sh"
source "$DEPLOY_SOURCE/deployment/releases.sh"
source "$DEPLOY_SOURCE/deployment/release-updates.sh"
source "$DEPLOY_SOURCE/deployment/agents.sh"
source "$DEPLOY_SOURCE/deployment/proxy.sh"
source "$DEPLOY_SOURCE/deployment/shell.sh"
source "$DEPLOY_SOURCE/deployment/history.sh"
source "$DEPLOY_SOURCE/deployment/skills.sh"
source "$DEPLOY_SOURCE/deployment/payload.sh"
source "$DEPLOY_SOURCE/deployment/client-settings.sh"
source "$DEPLOY_SOURCE/deployment/macos.sh"
source "$DEPLOY_SOURCE/deployment/system.sh"
source "$DEPLOY_SOURCE/deployment/magpie.sh"
DEPLOY_ACTIONS=(install-managers apply-source install-installer-tools install-common install-agents prepare-shell)

starter_runtime_path() {
    local package=$1 command=$2 override=$3 candidate pin version
    local common="$DEPLOY_HOME/.pixi/bin"
    if [ "$DEPLOY_PLATFORM" = macos ]; then common="$DEPLOY_HOME/.local/bin"; fi
    if [ -n "$override" ]; then
        case "$override" in /*) ;; *) fail "$command binary override must be absolute" ;; esac
        [ -f "$override" ] && [ -x "$override" ] || fail "$command binary override is not executable"
        printf '%s' "$override"
        return
    fi
    pin=$(agent_runtime_pin "$package")
    for candidate in "$common/$command" "$DEPLOY_HOME/.pixi/bin/$command" "$DEPLOY_HOME/.local/share/dotfiles/starter/bin/$command"; do
        [ -f "$candidate" ] && [ -x "$candidate" ] || continue
        # A plan must never launch an executable from the target home.
        if "$DEPLOY_PLAN"; then printf '%s' "$candidate"; return; fi
        version=$("$candidate" --version 2>/dev/null) || continue
        if [ "$DEPLOY_PLATFORM" = macos ]; then
            agent_version_at_least "${version#v}" "$(installer_common_minimum "$package")" || continue
        elif [ "${version#v}" != "$pin" ]; then
            continue
        fi
        printf '%s' "$candidate"
        return
    done
    return 0
}

resolve_starter_runtime() {
    DOTFILES_BUN_BIN=$(starter_runtime_path bun bun "${DOTFILES_BUN_BIN:-}")
    DOTFILES_NODE_BIN=$(starter_runtime_path nodejs node "${DOTFILES_NODE_BIN:-}")
}

install_managers() {
    if [ -n "${DEPLOY_STARTER:-}" ]; then
        DEPLOY_STEP=install-managers.runtime
        resolve_starter_runtime
        if [ -z "$DOTFILES_BUN_BIN" ] || [ -z "$DOTFILES_NODE_BIN" ]; then
            DEPLOY_STEP=install-managers.pixi
            install_pixi
        fi
    elif ! "$DEPLOY_APPLY_ONLY" && ! "$DEPLOY_AGENTS_ONLY"; then
        DEPLOY_STEP=install-managers.pixi
        install_pixi
    fi
    DEPLOY_STEP=install-managers.chezmoi
    install_chezmoi
}

# Isolate the two prerequisites from the device registry. An existing
# registry may contain unrelated packages that cannot resolve on this host.
install_starter_runtime() {
    local root="$XDG_DATA_HOME/dotfiles/starter" command package pin
    if [ -n "$DOTFILES_NODE_BIN" ] && [ -n "$DOTFILES_BUN_BIN" ]; then return 0; fi
    prepare_pixi_concurrency
    for command in node bun; do
        case "$command" in
            node) [ -z "$DOTFILES_NODE_BIN" ] || continue; package=nodejs ;;
            bun) [ -z "$DOTFILES_BUN_BIN" ] || continue; package=bun ;;
        esac
        DEPLOY_STEP="install-starter-runtime.$command"
        pin=$(agent_runtime_pin "$package")
        PIXI_HOME="$root" "$DEPLOY_PIXI" global install --environment "$package" --expose "$command" \
            ${DEPLOY_PIXI_CONCURRENCY_ARGS[@]+"${DEPLOY_PIXI_CONCURRENCY_ARGS[@]}"} "$package==$pin"
        if [ "$command" = node ]; then DOTFILES_NODE_BIN="$root/bin/node"; else DOTFILES_BUN_BIN="$root/bin/bun"; fi
    done
}

# Pixi defaults to 50 concurrent downloads and one solve per CPU. The fresh
# native macOS gate supplies a positive bound through DOTFILES_PIXI_CONCURRENCY; ordinary
# deployments leave it unset and keep Pixi's own defaults. Validate once, before
# either Pixi operation, and reuse the documented flags for both of them.
DEPLOY_PIXI_CONCURRENCY_ARGS=()
prepare_pixi_concurrency() {
    local value=${DOTFILES_PIXI_CONCURRENCY-}
    [ -n "$value" ] || return 0
    case $value in
        *[!0-9]*) fail "DOTFILES_PIXI_CONCURRENCY must be a positive integer: $value" ;;
    esac
    [ "$value" -gt 0 ] 2>/dev/null || fail "DOTFILES_PIXI_CONCURRENCY must be a positive integer: $value"
    DEPLOY_PIXI_CONCURRENCY_ARGS=(--concurrent-solves "$value" --concurrent-downloads "$value")
}

# A pinned ephemeral Python runs the merge without first replacing or writing
# the device registry. Pixi owns installation and exposure after that merge.
install_common() {
    DEPLOY_STEP=install-common.merge-manifest
    local provider_arguments=() merge=() selected=() names name
    prepare_pixi_concurrency
    if [ "$DEPLOY_PLATFORM" = macos ]; then provider_arguments=(--providers "$XDG_STATE_HOME/dotfiles/installer-tools.lock.tsv"); fi
    # The device override snapshot is the only version input the merge takes
    # besides the rendered desired manifests.
    DEPLOY_STEP=install-common.version-overrides
    deploy_version_overrides
    merge=("$DEPLOY_PIXI" exec ${DEPLOY_PIXI_CONCURRENCY_ARGS[@]+"${DEPLOY_PIXI_CONCURRENCY_ARGS[@]}"} --spec "$(common_python_spec)" python
        "$DEPLOY_SOURCE/deployment/merge_pixi.py" ${provider_arguments[@]+"${provider_arguments[@]}"}
        --overrides "$XDG_STATE_HOME/dotfiles/version-overrides.json")
    local manifests=("$XDG_CONFIG_HOME/dotfiles/pixi-global.toml" "$XDG_CONFIG_HOME/dotfiles/pixi-bundles.toml" "$PIXI_HOME/manifests/pixi-global.toml")
    DEPLOY_STEP=install-common.merge-manifest
    if "${DEPLOY_WITHOUT_AGENTS:-false}" || "${DEPLOY_SKIP_PIXI_CODEX:-false}"; then
        # Sync would also solve agent packages preserved in a device registry.
        names=$("${merge[@]}" --print-selected "${manifests[@]}")
        while IFS= read -r name; do
            case "$name" in ''|-*|*[!a-zA-Z0-9._-]*) fail 'invalid selected Pixi environment' ;; esac
            selected+=("$name")
        done <<< "$names"
        DEPLOY_STEP=install-common.pixi-sync
        "$DEPLOY_PIXI" global update ${DEPLOY_PIXI_CONCURRENCY_ARGS[@]+"${DEPLOY_PIXI_CONCURRENCY_ARGS[@]}"} "${selected[@]}"
    else
        "${merge[@]}" "${manifests[@]}"
        DEPLOY_STEP=install-common.pixi-sync
        "$DEPLOY_PIXI" global sync ${DEPLOY_PIXI_CONCURRENCY_ARGS[@]+"${DEPLOY_PIXI_CONCURRENCY_ARGS[@]}"}
    fi
    installer_expose_common
    DEPLOY_STEP=install-common.rustup
    install_rustup
    if [ "$DEPLOY_PLATFORM" != windows ]; then
        DEPLOY_STEP=install-common.mihomo
        # The common binary never creates a subscription, profile, route, or
        # service. The optional Linux/WSL proxy stage reuses this release.
        install_proxy_binary ordinary || fail "mihomo: ${PROXY_INSTALL_ERROR:-no verified release}"
        installer_common_launcher mihomo "$(proxy_root)/bin/mihomo"
    fi
    DEPLOY_STEP=install-common.verify-exposure
    if [ "$DEPLOY_PLATFORM" != windows ]; then
        # The launcher lives beside the other native common launchers; on
        # Linux and WSL DOTFILES_COMMON_BIN points at the Pixi bin directory.
        [ -x "$HOME/.local/bin/mihomo" ] || fail 'required common command missing: mihomo'
    fi
    local environment specifications mappings targets t9k bundle enabled agent_tool mapping saved_ifs
    while IFS=$'|\r' read -r environment specifications mappings targets t9k bundle enabled agent_tool; do
        case "$environment" in ''|\#*) continue ;; esac
        common_row_enabled "$enabled" "$environment" "$agent_tool" || continue
        common_t9k_excluded "$t9k" && continue
        common_optional_selected "$bundle" || continue
        common_target_matches "$targets" || continue
        saved_ifs=$IFS; IFS=,
        for mapping in $mappings; do
            # An agent-owned command keeps its launcher for the agent stage;
            # the Pixi copy is the verified fallback until then.
            if installer_agent_owns_command "${mapping%%=*}"; then
                [ -x "$PIXI_HOME/bin/${mapping%%=*}" ] || fail "required common command missing: ${mapping%%=*}"
            else
                [ -x "$DOTFILES_COMMON_BIN/${mapping%%=*}" ] || fail "required common command missing: ${mapping%%=*}"
            fi
        done
        IFS=$saved_ifs
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    DEPLOY_STEP=install-common.verify-bundle-exposure
    verify_bundle_exposure
}
# Reconcile only the enabled common tools marked agent-tool=yes. The device's
# other Pixi environments and launchers stay untouched. A missing managed Pixi
# leaves the old binary in place; a full common install repairs that host.
update_agent_common_tools() {
    local pixi="${DOTFILES_PIXI_BIN:-$PIXI_HOME/bin/pixi}" stage manifest
    local provider_arguments=() override_arguments=()
    prepare_pixi_concurrency
    if [ ! -x "$pixi" ]; then
        printf 'dotfiles: managed Pixi is missing; skipped agent common tools update\n' >&2
        return 0
    fi
    stage=$(mktemp -d "$TMPDIR/agent-tools.XXXXXX")
    manifest="$stage/agent-tools.toml"
    DEPLOY_STEP=update-agent-common-tools.render
    "$pixi" exec ${DEPLOY_PIXI_CONCURRENCY_ARGS[@]+"${DEPLOY_PIXI_CONCURRENCY_ARGS[@]}"} --spec "$(common_python_spec)" python "$DEPLOY_SOURCE/deployment/render_agent_tools.py" \
        --catalog "$DEPLOY_SOURCE/deployment/common-tools.tsv" \
        --platform "$DEPLOY_PLATFORM" --arch "$DEPLOY_ARCH" \
        --t9k "${DEPLOY_T9K_JOBS:-0}" --bundles "${DEPLOY_BUNDLES_CSV:-none}" --output "$manifest" ||
        { rm -rf "$stage"; fail 'cannot render the agent common tool manifest'; }
    if ! grep -q '^\[envs\.' "$manifest"; then
        rm -rf "$stage"
        return 0
    fi
    if [ "$DEPLOY_PLATFORM" = macos ] && [ -f "$XDG_STATE_HOME/dotfiles/installer-tools.lock.tsv" ]; then
        provider_arguments=(--providers "$XDG_STATE_HOME/dotfiles/installer-tools.lock.tsv")
    fi
    DEPLOY_STEP=update-agent-common-tools.version-overrides
    deploy_version_overrides
    override_arguments=(--overrides "$XDG_STATE_HOME/dotfiles/version-overrides.json")
    DEPLOY_STEP=update-agent-common-tools.merge-manifest
    "$pixi" exec ${DEPLOY_PIXI_CONCURRENCY_ARGS[@]+"${DEPLOY_PIXI_CONCURRENCY_ARGS[@]}"} --spec "$(common_python_spec)" python "$DEPLOY_SOURCE/deployment/merge_pixi.py" ${provider_arguments[@]+"${provider_arguments[@]}"} ${override_arguments[@]+"${override_arguments[@]}"} "$manifest" "$PIXI_HOME/manifests/pixi-global.toml" ||
        { rm -rf "$stage"; fail 'cannot merge the agent common tool manifest'; }
    DEPLOY_STEP=update-agent-common-tools.pixi-sync
    "$pixi" global sync ${DEPLOY_PIXI_CONCURRENCY_ARGS[@]+"${DEPLOY_PIXI_CONCURRENCY_ARGS[@]}"} ||
        { rm -rf "$stage"; fail 'cannot sync the agent common tools'; }
    installer_expose_common agent-tools
    rm -rf "$stage"
}
prepare_shell() {
    prepare_managed_shell
    prepare_history
    DEPLOY_STEP=prepare-shell.macos-discovery
    deploy_macos_config
}
