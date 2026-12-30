# shellcheck shell=bash
# shellcheck disable=SC2034 # The public bootstrap consumes the resolved selectors.

# Read only the scalar fields and simple array emitted by .chezmoi.toml.tmpl.
# Other fields may be private. Never evaluate the file or log its contents.
recover_selection() {
    local config="$DEPLOY_HOME/.config/chezmoi/chezmoi.toml" path saved platform role t9k agents without magpie skip_codex
    for path in "$DEPLOY_HOME" "$DEPLOY_HOME/.config" "$DEPLOY_HOME/.config/chezmoi" "$config"; do
        [ ! -L "$path" ] || fail '--incremental refuses a symlinked configuration'
    done
    [ -f "$config" ] || fail '--incremental requires an existing Chezmoi deployment'
    saved=$(awk '
        { sub(/\r$/, ""); sub(/^[ \t]+/, ""); sub(/[ \t]+$/, "") }
        /^\[/ { active = ($0 == "[data]"); if (active && ++sections > 1) exit 1; next }
        !active || !/^(platform|role|arch|mirror|t9kJobs|bundles|agentSelection|withoutAgents|magpieEnabled|skipPixiCodex)[ \t]*=/ { next }
        {
            key = $0; sub(/[ \t]*=.*/, "", key)
            if (key in data) exit 1
            sub(/^[^=]+=[ \t]*/, "")
            if (key == "bundles") {
                if ($0 !~ /^\[[ \t]*("[a-z0-9-]+"([ \t]*,[ \t]*"[a-z0-9-]+")*)?[ \t]*\]$/) exit 1
                gsub(/[^a-z0-9,-]/, "")
            } else if (key ~ /^(t9kJobs|withoutAgents|magpieEnabled|skipPixiCodex)$/) {
                if ($0 !~ /^(true|false)$/) exit 1
            } else {
                if ($0 !~ /^"[a-z0-9_-]+(,[a-z0-9_-]+)*"$/) exit 1
                gsub(/"/, "")
            }
            data[key] = $0
        }
        END {
            split("platform role arch mirror t9kJobs bundles", required, " ")
            for (i in required) if (!(required[i] in data)) exit 1
            if (data["platform"] !~ /^(linux|wsl|macos)$/ || data["role"] !~ /^(workstation|remote-compute)$/ ||
                data["arch"] !~ /^(x86_64|aarch64)$/ || data["mirror"] !~ /^(tuna|upstream)$/) exit 1
            if (data["t9kJobs"] == "true" && (data["platform"] != "linux" || data["role"] != "remote-compute")) exit 1
            OFS = "|"
            print data["platform"], data["role"], data["arch"], data["mirror"], data["t9kJobs"], data["bundles"], data["agentSelection"], data["withoutAgents"], data["magpieEnabled"], data["skipPixiCodex"]
        }
    ' "$config") || fail 'invalid saved selection for --incremental'
    IFS='|' read -r platform role CLI_ARCH DOTFILES_MIRROR t9k CLI_BUNDLES agents without magpie skip_codex <<<"$saved"
    CLI_PROFILE=$platform-$role
    if [ "$t9k" = true ]; then CLI_PROFILE=t9k; fi
    CLI_BUNDLES=${CLI_BUNDLES:-none}
    CLI_BUNDLES_SET=true
    if [ "$without" = true ] && ! "$CLI_AGENTS_SET"; then DEPLOY_WITHOUT_AGENTS=true; fi
    if [ "$magpie" != true ]; then CLI_NO_MAGPIE=true; fi
    if [ "$skip_codex" = true ]; then DEPLOY_SKIP_PIXI_CODEX=true; fi
    DOTFILES_AGENTS=${agents:-all}
}

resolve_area() {
    local name paths policies extra path
    local -a targets
    while IFS=$'|\r' read -r name paths policies extra; do
        case "$name" in '' | \#*) continue ;; esac
        [ "$name" = "$DEPLOY_AREA" ] || continue
        [ -z "$extra" ] && [ -n "$paths" ] && [ "${#DEPLOY_AREA_PATHS[@]}" -eq 0 ] ||
            fail 'invalid area catalog entry'
        read -r -a targets <<<"$paths"
        for path in "${targets[@]}"; do
            case "$path" in '' | /* | . | .. | ../* | */../* | */.. | *[!a-zA-Z0-9_./-]*) fail 'invalid area target' ;; esac
            DEPLOY_AREA_PATHS+=("$DEPLOY_HOME/$path")
        done
        DEPLOY_AREA_POLICIES=$policies
    done <"$DEPLOY_SOURCE/deployment/areas.tsv"
    [ "${#DEPLOY_AREA_PATHS[@]}" -gt 0 ] || fail 'unknown --area; choose git, starship, yazi or ego-lite'
}

resolve_operation() {
    if "$DEPLOY_AGENTS_ONLY" || "$CLI_RELEASE_UPDATE_SET"; then
        fail 'deployment scope options cannot be combined with agent or release updates'
    fi
    if [ -n "$DEPLOY_STARTER" ]; then
        if "$DEPLOY_APPLY_ONLY" || "$DEPLOY_INCREMENTAL" || "$DEPLOY_WITHOUT_AGENTS" || "$DEPLOY_SKIP_PIXI_CODEX" || "$DEPLOY_SYSTEM_CONFIG" ||
            "$DEPLOY_LOGIN_SHELL" || "$DEPLOY_PROXY" || "$CLI_BUNDLES_SET" || "$CLI_AGENTS_SET"; then
            fail '--starter cannot be combined with other deployment modes, agents or bundles'
        fi
        CLI_AGENTS=$DEPLOY_STARTER
        CLI_AGENTS_SET=true
        CLI_BUNDLES=none
        CLI_BUNDLES_SET=true
        DEPLOY_AGENTS_ONLY=true
    fi
    if [ -n "$DEPLOY_AREA" ]; then
        if [ "$DEPLOY_AREA" = ego-lite ]; then
            if [ -n "$DEPLOY_STARTER" ] || "$CLI_BUNDLES_SET" || "$DEPLOY_SKIP_PIXI_CODEX" ||
                "$DEPLOY_SYSTEM_CONFIG" || "$DEPLOY_LOGIN_SHELL"; then
                fail '--area ego-lite cannot be combined with a starter, bundles, package or system changes'
            fi
            if ! "$DEPLOY_INCREMENTAL"; then
                CLI_BUNDLES=none
                CLI_BUNDLES_SET=true
            fi
        else
            "$DEPLOY_INCREMENTAL" || fail '--area requires --incremental'
        fi
        if "$CLI_AGENTS_SET" || "$DEPLOY_PROXY"; then fail '--area cannot be combined with --agents or --proxy'; fi
        DEPLOY_APPLY_ONLY=true
        resolve_area
    fi
    if "$DEPLOY_INCREMENTAL"; then
        if [ -n "$CLI_PLATFORM$CLI_ROLE$CLI_ARCH$CLI_CLASS$CLI_PROFILE" ] || "$CLI_BUNDLES_SET" ||
            "$DEPLOY_SYSTEM_CONFIG" || "$DEPLOY_LOGIN_SHELL"; then
            fail '--incremental reuses the existing profile and bundles without account or system changes'
        fi
        recover_selection
    fi
    if [ "$DEPLOY_AREA" = ego-lite ] && "$DEPLOY_WITHOUT_AGENTS"; then
        fail '--area ego-lite requires shared agent skills'
    fi
    if "$DEPLOY_WITHOUT_AGENTS" && "$CLI_AGENTS_SET"; then fail '--without-agents conflicts with --agents'; fi
}
