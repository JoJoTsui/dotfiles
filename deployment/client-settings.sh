# Merge client defaults after source application. No agent/runtime dependency:
# the already-required Chezmoi performs format-aware parsing and serialization.

# The client settings policies the gateway migration owns: Claude Code's
# settings, Pi's settings, and OpenCode's agent record. The Magpie step merges
# these files alone, so the gateway step never rewrites another client's
# configuration.
CLIENT_SETTINGS_MAGPIE_POLICIES='claude-settings pi-settings opencode'

# Whether a policy is part of a merge. An empty list selects every policy in
# the catalog; a named list selects only those, so a step can merge the files
# it owns.
client_settings_policy_selected() {
    local policy=$1 policies=$2
    [ -n "$policies" ] || return 0
    case " $policies " in
        *" $policy "*) return 0 ;;
    esac
    return 1
}

# The merger is also a standalone public seam. Bootstrap supplies the canonical
# bundle CSV; a standalone caller without bundle state owns no optional bundle.
client_settings_bundle_selected() {
    local bundle=$1
    [ -n "$bundle" ] || return 0
    case ",${DEPLOY_BUNDLES_CSV:-}," in
        *",$bundle,"*) return 0 ;;
    esac
    return 1
}

# Whether a target's optional owning agent or enabled switch selects it for
# this run. A targeted agent update only touches targets owned by the selected
# agents; a full deployment keeps applying every enabled target.
client_settings_target_scope() {
    local owner=$1 enabled=$2 policy=$3
    if "${DEPLOY_WITHOUT_AGENTS:-false}" && { [ "$owner" != - ] || [ "$policy" = herdr-theme ]; }; then
        return 1
    fi
    case "$enabled" in
        ''|yes) ;;
        no) return 1 ;;
        *) fail "invalid client settings enabled switch '$enabled': $policy" ;;
    esac
    if [ -n "${DEPLOY_TARGET_AGENTS:-}" ]; then
        [ "$owner" != "-" ] || return 1
        case " ${DEPLOY_TARGET_AGENTS} " in
            *" $owner "*) ;;
            *) return 1 ;;
        esac
    fi
    return 0
}

client_settings_policy_enabled() {
    local policy=$1
    if [ "$policy" = orca-settings ]; then
        case "${DEPLOY_PLATFORM:-}:${DEPLOY_ROLE:-}" in
            linux:workstation) [ ! -f "$DEPLOY_HOME/.local/share/dotfiles/orca/current/bin/orca-ide" ] || return 1 ;;
            macos:workstation) ;;
            *) return 1 ;;
        esac
    fi
    if [ "$policy" = codegraph-mcp ] && declare -F agent_enabled >/dev/null 2>&1; then
        agent_enabled codegraph || return 1
    fi
    return 0
}

client_settings_target_path() {
    local target=$1
    if [ "${DEPLOY_PLATFORM:-}" = macos ] && [ "$target" = .config/lazygit/config.yml ]; then
        target='Library/Application Support/lazygit/config.yml'
    fi
    if [ -n "${2:-}" ]; then
        printf -v "$2" '%s/%s' "$DEPLOY_HOME" "$target"
    else
        printf '%s/%s' "$DEPLOY_HOME" "$target"
    fi
}

client_claude_uses_plain_opus() {
    local result
    # Source application already validated and normalized this target. Read it
    # with the same JSONC parser; diagnostics must not expose credential values.
    result=$(DOTFILES_SETTINGS_CLAUDE_TARGET="$HOME/.claude/settings.json" "$DEPLOY_CHEZMOI" \
        --source "$DEPLOY_SOURCE" --destination "$HOME" --config "${DEPLOY_CHEZMOI_CONFIG:-$XDG_CONFIG_HOME/chezmoi/chezmoi.toml}" \
        --no-tty execute-template '{{- $settings := include (env "DOTFILES_SETTINGS_CLAUDE_TARGET") | fromJsonc -}}{{- if and (kindIs "map" $settings) (kindIs "string" (get $settings "model")) (eq (get $settings "model") "opus") -}}true{{- else -}}false{{- end -}}' 2>/dev/null) ||
        fail 'cannot inspect the declared Claude model: .claude/settings.json'
    [ "$result" = true ]
}

validate_client_settings() {
    local format source target policy bundle owner enabled destination value policies=${1:-}
    while IFS=$'|\r' read -r format source target policy bundle owner enabled; do
        case "$format" in ''|\#*) continue ;; json|jsonc|toml|yaml) ;; *) fail "unknown client settings format: $format" ;; esac
        [ -n "$owner" ] || owner=-
        [ -n "$enabled" ] || enabled=yes
        case "$enabled" in yes|no) ;; *) fail "invalid client settings enabled switch '$enabled': $policy" ;; esac
        client_settings_policy_selected "$policy" "$policies" || continue
        case "$bundle" in
            '') ;;
            bio|bio-extra|gpu|desktop|developer|developer-portable) client_settings_bundle_selected "$bundle" || continue ;;
            *) fail "unknown client settings bundle: $bundle" ;;
        esac
        client_settings_target_scope "$owner" "$enabled" "$policy" || continue
        client_settings_policy_enabled "$policy" || continue
        for value in "$source" "$target" "$policy"; do
            case "$value" in ''|/*|..|../*|*/../*|*/..) fail "client settings catalog path must be relative: $value" ;; esac
        done
        client_settings_target_path "$target" destination
        payload_safe_destination "$destination"
        payload_safe_destination "$DEPLOY_HOME/.local/state/dotfiles/client-settings/$policy.json"
        [ ! -e "$destination" ] || [ -f "$destination" ] || fail "client settings target must be a regular file: $target"
        [ ! -e "$DEPLOY_HOME/.local/state/dotfiles/client-settings/$policy.json" ] || [ -f "$DEPLOY_HOME/.local/state/dotfiles/client-settings/$policy.json" ] || fail "client settings baseline must be a regular file: $policy"
        [ -f "$DEPLOY_SOURCE/deployment/client-settings/$source" ] || fail "client settings source is missing: $source"
        [ ! -L "$DEPLOY_SOURCE/deployment/client-settings/$source" ] || fail "client settings source is a symlink: $source"
    done < "$DEPLOY_SOURCE/deployment/client-settings/targets.tsv"
}

# Keep client data out of command arguments and traces. Each selected target
# contributes two NUL-terminated records. "=" keeps the existing file and
# "+" carries the replacement document, including any trailing newlines.
stage_client_settings() (
    set +x
    umask 077
    local stage=$1 count=$2 key kind text
    for ((key=0; key<count; key++)); do
        for kind in baseline config; do
            IFS= read -r -d '' text || return 1
            case "$text" in
                =) continue ;;
                +*) builtin printf '%s' "${text#+}" > "$stage/$key.$kind" || return 1 ;;
                *) return 1 ;;
            esac
        done
    done
    if IFS= read -r -d '' text || [ -n "$text" ]; then return 1; fi
    return 0
)

deploy_client_settings() {
    local format source target policy bundle owner enabled destination stage key keep_plain_opus=${1:-0} magpie_wiring=${2:-0} policies=${3:-}
    local config=${DEPLOY_CHEZMOI_CONFIG:-$XDG_CONFIG_HOME/chezmoi/chezmoi.toml}
    case "$keep_plain_opus" in 0|1) ;; *) fail 'invalid internal Claude model preservation request' ;; esac
    case "$magpie_wiring" in 0|1) ;; *) fail 'invalid internal Magpie client wiring request' ;; esac
    # Only the selected client installer can request the model restoration,
    # and only the magpie step can request the gateway wiring. Ordinary merges
    # do not inherit either request from the caller's environment.
    export DOTFILES_SETTINGS_KEEP_PLAIN_OPUS="$keep_plain_opus"
    if [ "$magpie_wiring" = 1 ]; then
        export DOTFILES_SETTINGS_MAGPIE=true
    else
        export DOTFILES_SETTINGS_MAGPIE=false
    fi
    if declare -F agent_enabled >/dev/null 2>&1; then
        if agent_enabled codegraph; then export DOTFILES_SETTINGS_CODEGRAPH=yes; else export DOTFILES_SETTINGS_CODEGRAPH=no; fi
    else
        export DOTFILES_SETTINGS_CODEGRAPH=yes
    fi
    validate_client_settings "$policies"
    local rows='' baseline_dir="$XDG_STATE_HOME/dotfiles/client-settings" count=0
    local -a destinations baselines directories renderer
    while IFS=$'|\r' read -r format source target policy bundle owner enabled; do
        case "$format" in ''|\#*) continue ;; esac
        [ -n "$owner" ] || owner=-
        [ -n "$enabled" ] || enabled=yes
        client_settings_policy_selected "$policy" "$policies" || continue
        client_settings_bundle_selected "$bundle" || continue
        client_settings_target_scope "$owner" "$enabled" "$policy" || continue
        client_settings_policy_enabled "$policy" || continue
        client_settings_target_path "$target" destination
        destinations[count]=$destination
        directories[count]=${destination%/*}
        baselines[count]="$baseline_dir/$policy.json"
        rows+="${rows:+$'\n'}$format|$source|${destination#"$DEPLOY_HOME"/}|$policy"
        count=$((count + 1))
    done < "$DEPLOY_SOURCE/deployment/client-settings/targets.tsv"
    if [ "$count" -eq 0 ]; then
        unset DOTFILES_SETTINGS_KEEP_PLAIN_OPUS DOTFILES_SETTINGS_MAGPIE DOTFILES_SETTINGS_CODEGRAPH
        return 0
    fi
    stage=$(mktemp -d "$TMPDIR/client-settings.XXXXXX")
    renderer=("$DEPLOY_CHEZMOI" --source "$DEPLOY_SOURCE" --destination "$HOME" --config "$config"
              --no-tty execute-template --file "$DEPLOY_SOURCE/deployment/client-settings/merge.tmpl")
    export DOTFILES_SETTINGS_OUTPUT=batch DOTFILES_SETTINGS_SOURCE="$DEPLOY_SOURCE/deployment/client-settings"
    export DOTFILES_SETTINGS_TARGET="$DEPLOY_HOME" DOTFILES_SETTINGS_BASELINE="$baseline_dir"
    if ! DOTFILES_SETTINGS_ROWS="$rows" "${renderer[@]}" > "$stage/batch" 2> "$stage/parser.log"; then
        # Only a failed batch needs individual renders to identify the bad
        # file. Parser diagnostics can contain private client values.
        while IFS='|' read -r format source target policy; do
            if ! DOTFILES_SETTINGS_ROWS="$format|$source|$target|$policy" "${renderer[@]}" > /dev/null 2> "$stage/parser.log"; then
                rm -rf "$stage"
                fail "cannot merge client config ($format): $target; check its syntax"
            fi
        done <<< "$rows"
        rm -rf "$stage"
        fail 'cannot render the client settings batch'
    fi
    unset DOTFILES_SETTINGS_OUTPUT DOTFILES_SETTINGS_SOURCE DOTFILES_SETTINGS_TARGET DOTFILES_SETTINGS_BASELINE
    unset DOTFILES_SETTINGS_KEEP_PLAIN_OPUS DOTFILES_SETTINGS_MAGPIE DOTFILES_SETTINGS_CODEGRAPH
    if ! stage_client_settings "$stage" "$count" < "$stage/batch"; then
        rm -rf "$stage"
        fail 'cannot stage the complete client settings batch'
    fi
    mkdir -p "$baseline_dir" "${directories[@]}"
    for ((key=0; key<count; key++)); do
        destination=${destinations[key]}
        if [ -f "$stage/$key.config" ]; then
            mv "$stage/$key.config" "$destination"
        fi
        if [ -f "$stage/$key.baseline" ]; then
            mv "$stage/$key.baseline" "${baselines[key]}"
        fi
    done
    rm -rf "$stage"
}

# Whether the gateway migration would change a repo-owned client file. The
# magpie step asks after the gateway answers and before it backs up or changes
# anything, so a current device keeps its files and their modification times.
# The render uses the same merger and the same wiring request as the migration
# itself; it writes no target and no baseline. The comparison is by content:
# a client that rewrote its own file in another format is not a change.
# Returns success when a migration is pending.
client_settings_magpie_pending() {
    local format source target policy bundle owner enabled destination stage key pending=1
    stage=$(mktemp -d "$TMPDIR/client-settings-pending.XXXXXX")
    export DOTFILES_SETTINGS_MAGPIE=true DOTFILES_SETTINGS_KEEP_PLAIN_OPUS=0
    if declare -F agent_enabled >/dev/null 2>&1; then
        if agent_enabled codegraph; then export DOTFILES_SETTINGS_CODEGRAPH=yes; else export DOTFILES_SETTINGS_CODEGRAPH=no; fi
    else
        export DOTFILES_SETTINGS_CODEGRAPH=yes
    fi
    cat > "$stage/normalize.tmpl" <<'TEMPLATE'
{{- (include (env "DOTFILES_SETTINGS_TARGET") | fromJsonc) | toPrettyJson -}}
TEMPLATE
    while IFS=$'|\r' read -r format source target policy bundle owner enabled; do
        case "$format" in ''|\#*) continue ;; esac
        [ -n "$enabled" ] || enabled=yes
        [ "$enabled" = no ] && continue
        if [ -n "$bundle" ] && ! client_settings_bundle_selected "$bundle"; then continue; fi
        case " $CLIENT_SETTINGS_MAGPIE_POLICIES " in *" $policy "*) ;; *) continue ;; esac
        key=$(printf '%s' "$target" | tr '/.' '__')
        export DOTFILES_SETTINGS_FORMAT="$format" DOTFILES_SETTINGS_POLICY="$policy"
        export DOTFILES_SETTINGS_SOURCE="$DEPLOY_SOURCE/deployment/client-settings/$source"
        client_settings_target_path "$target" destination
        export DOTFILES_SETTINGS_TARGET="$destination"
        export DOTFILES_SETTINGS_BASELINE="$XDG_STATE_HOME/dotfiles/client-settings/$policy.json"
        if ! DOTFILES_SETTINGS_OUTPUT=config "$DEPLOY_CHEZMOI" --source "$DEPLOY_SOURCE" --destination "$HOME" --config "$XDG_CONFIG_HOME/chezmoi/chezmoi.toml" --no-tty execute-template --file "$DEPLOY_SOURCE/deployment/client-settings/merge.tmpl" > "$stage/$key.config" 2> "$stage/parser.log"; then
            rm -rf "$stage"
            fail "cannot inspect the Magpie client migration ($format): $target; check its syntax"
        fi
        [ -f "$destination" ] || { pending=0; continue; }
        case "$format" in
            json|jsonc)
                # The live file is read with the same parser the merge uses,
                # so only a content change counts as a pending migration.
                if ! DOTFILES_SETTINGS_OUTPUT=normalized "$DEPLOY_CHEZMOI" --source "$DEPLOY_SOURCE" --destination "$HOME" --config "$XDG_CONFIG_HOME/chezmoi/chezmoi.toml" --no-tty execute-template --file "$stage/normalize.tmpl" > "$stage/$key.live" 2> "$stage/parser.log"; then
                    rm -rf "$stage"
                    fail "cannot read the current client settings ($format): $target"
                fi
                cmp -s "$stage/$key.config" "$stage/$key.live" || pending=0
                ;;
            *)
                cmp -s "$stage/$key.config" "$destination" || pending=0
                ;;
        esac
    done < "$DEPLOY_SOURCE/deployment/client-settings/targets.tsv"
    rm -rf "$stage"
    unset DOTFILES_SETTINGS_FORMAT DOTFILES_SETTINGS_POLICY DOTFILES_SETTINGS_SOURCE DOTFILES_SETTINGS_TARGET DOTFILES_SETTINGS_BASELINE DOTFILES_SETTINGS_KEEP_PLAIN_OPUS DOTFILES_SETTINGS_MAGPIE DOTFILES_SETTINGS_CODEGRAPH
    return "$pending"
}
