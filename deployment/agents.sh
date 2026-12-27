# Agent provider catalog and public plan metadata. Sourcing is read-only.
# The device override reader is a dependency of the client versions below.
source "$DEPLOY_SOURCE/deployment/overrides.sh"

DEPLOY_AGENTS=()
DEPLOY_AGENT_NAMES=()
DEPLOY_ALWAYS_AGENTS=()
DEPLOY_AGENT_DISABLED_AGENTS=()
DEPLOY_AGENT_ROWS=()
DEPLOY_AGENT_ORDER=()
DEPLOY_HERDR_KINDS=()
AGENT_ROW=()

# The provider catalog is the only source of agent installation data. The
# native Windows adapter reads the same records.
AGENT_CATALOG_PATH="deployment/agents/providers.tsv"
AGENT_HERDR_KINDS_PATH="deployment/agents/herdr-kinds.tsv"
AGENT_CATALOG_FIELDS=16

# Catalog records are read once so every later lookup sees the same rows.
agent_catalog_load() {
    local file="$DEPLOY_SOURCE/$AGENT_CATALOG_PATH" line name seen=''
    DEPLOY_AGENT_ROWS=()
    DEPLOY_AGENT_ORDER=()
    [ -f "$file" ] || fail "the agent provider catalog is missing: $AGENT_CATALOG_PATH"
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        DEPLOY_AGENT_ROWS+=("$line")
        name=${line%%|*}
        case "$seen" in
            *"|$name|"*) ;;
            *) DEPLOY_AGENT_ORDER+=("$name"); seen="$seen|$name|" ;;
        esac
    done < "$file"
}

# The Herdr kinds the deployment recognizes. A catalog record may name a kind
# only when this list contains it.
agent_herdr_kinds_load() {
    local file="$DEPLOY_SOURCE/$AGENT_HERDR_KINDS_PATH" line
    DEPLOY_HERDR_KINDS=()
    [ -f "$file" ] || fail "the Herdr kind catalog is missing: $AGENT_HERDR_KINDS_PATH"
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        DEPLOY_HERDR_KINDS+=("$line")
    done < "$file"
}

# The version an install targets. The catalog pin stays the fallback and the
# plan never reaches the network; a hold and the device override are policy.
AGENT_RESOLUTION_PATH="deployment/agents/resolution.tsv"
AGENT_RESOLUTION_FIELDS=4
AGENT_RESOLUTION_ROWS=()
AGENT_RESOLUTION_LOADED=false

agent_resolution_load() {
    local file="$DEPLOY_SOURCE/$AGENT_RESOLUTION_PATH" line fields=()
    AGENT_RESOLUTION_ROWS=()
    [ -f "$file" ] || fail "the agent resolution catalog is missing: $AGENT_RESOLUTION_PATH"
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a fields <<< "$line|"
        [ "${#fields[@]}" = "$AGENT_RESOLUTION_FIELDS" ] ||
            fail "invalid agent resolution record (expected $AGENT_RESOLUTION_FIELDS fields, found ${#fields[@]}): $line"
        AGENT_RESOLUTION_ROWS+=("$line")
    done < "$file"
    AGENT_RESOLUTION_LOADED=true
}

# The resolution record of one agent, or nothing when it has none.
agent_resolution_row() {
    [ "$AGENT_RESOLUTION_LOADED" = true ] || agent_resolution_load
    local name=$1 row
    for row in ${AGENT_RESOLUTION_ROWS[@]+"${AGENT_RESOLUTION_ROWS[@]}"}; do
        case "$row" in "$name|"*) printf '%s' "$row"; return 0 ;; esac
    done
    return 1
}

# The version a hold keeps every device on, if any.
agent_hold_version() {
    local name=$1 row resolve hold
    row=$(agent_resolution_row "$name") || return 0
    resolve=${row#*|}; hold=${resolve#*|}; hold=${hold%%|*}
    [ "$hold" != - ] || return 0
    printf '%s' "$hold"
}

# Whether an install resolves the newest published release of this agent.
agent_resolves_latest() {
    local name=$1 row resolve
    row=$(agent_resolution_row "$name") || return 1
    resolve=${row#*|}; resolve=${resolve%%|*}
    [ "$resolve" = latest ]
}

# The newest published version of one package, or nothing when the registry
# cannot answer. Node owns the request so no npm binary is required. Node's
# fetch ignores the proxy environment unless it is told to read it, so a
# deployment that routes through its own proxy reaches the registry the way
# Bun does; the request is bounded, so an unreachable registry falls back to
# the pin instead of stalling the install.
agent_latest_version() {
    local package=$1 node=$2 latest
    latest=$(NODE_USE_ENV_PROXY=1 "$node" -e '
const pkg = process.argv[1];
fetch("https://registry.npmjs.org/" + pkg.replace("/", "%2f") + "/latest",
      { signal: AbortSignal.timeout(10000) })
  .then((response) => { if (!response.ok) { throw new Error(String(response.status)); } return response.json(); })
  .then((body) => { if (typeof body.version === "string") { process.stdout.write(body.version); } })
  .catch(() => process.exit(1));
' "$package" 2>/dev/null) || latest=''
    # A runtime that cannot answer must not become a version. Only the first
    # stdout line counts, and it must be a dotted release made of the
    # characters a catalog version may carry, so an unrelated line falls back
    # to the pin instead of joining the version.
    latest=${latest%%$'\n'*}
    case "$latest" in
        *[!0-9A-Za-z.+-]*) latest='' ;;
    esac
    case "$latest" in
        [0-9]*.[0-9]*.[0-9]*) ;;
        *) latest='' ;;
    esac
    printf '%s' "$latest"
}

# Split one catalog record into its fields. The fields are positional because
# the record is the shared contract of both bootstrap adapters.
agent_row_split() {
    # Bash read drops the last delimiter. Append one to preserve empty final fields.
    IFS='|' read -r -a AGENT_ROW <<< "$1|"
}

# The records of one agent that can serve the deployment platform, in the
# provider chain order the catalog declares. A device-owned agent version
# forces a deployment-owned install: an installer-owned provider cannot
# promise an exact version.
agent_viable_rows() {
    local name=$1 row rows=() index other left right swap override
    override=$(override_agent_version "$name")
    for row in "${DEPLOY_AGENT_ROWS[@]}"; do
        [ "${row%%|*}" = "$name" ] || continue
        agent_row_split "$row"
        agent_platform_matches "${AGENT_ROW[7]}" || continue
        case "${AGENT_ROW[1]}" in
            homebrew)
                if [ -n "$override${DEPLOY_STARTER:-}" ]; then continue; fi ;;
        esac
        rows+=("$row")
    done
    for (( index=0; index<${#rows[@]}; index++ )); do
        for (( other=index+1; other<${#rows[@]}; other++ )); do
            agent_row_split "${rows[index]}"; left=${AGENT_ROW[8]}
            agent_row_split "${rows[other]}"; right=${AGENT_ROW[8]}
            if [ "$right" -lt "$left" ]; then
                swap=${rows[index]}
                rows[index]=${rows[other]}
                rows[other]=$swap
            fi
        done
    done
    for (( index=0; index<${#rows[@]}; index++ )); do
        printf '%s\n' "${rows[index]}"
    done
}

# The provider the plan selects first for one agent on this platform.
agent_resolved_row() {
    local name=$1 row
    while IFS= read -r row; do
        [ -n "$row" ] || continue
        printf '%s' "$row"
        return 0
    done <<< "$(agent_viable_rows "$name")"
    return 1
}

# The record of the provider the deployment owns and pins. It carries the
# package or release manifest, the lock, and the runtime floor.
agent_owned_row() {
    local name=$1 row
    for row in "${DEPLOY_AGENT_ROWS[@]}"; do
        case "$row" in
            "$name|bun|"*|"$name|native|"*) printf '%s' "$row"; return 0 ;;
        esac
    done
    return 1
}

agent_selected() {
    local name=$1 selected
    if [ -n "${DEPLOY_TARGET_AGENTS:-}" ]; then
        case " $DEPLOY_TARGET_AGENTS " in
            *" $name "*) return 0 ;;
            *" dsh-tui "*) [ "$name" = dsh ]; return ;;
        esac
        return 1
    fi
    for selected in ${DEPLOY_ALWAYS_AGENTS[@]+"${DEPLOY_ALWAYS_AGENTS[@]}"} ${DEPLOY_AGENTS[@]+"${DEPLOY_AGENTS[@]}"}; do
        [ "$selected" != "$name" ] || return 0
    done
    return 1
}

# Short installation names remain stable when package names change.
agent_canonical_name() {
    case "$1" in
        kimi-code) printf 'kimi' ;;
        claude-code) printf 'claude' ;;
        minimax-code) printf 'minimax' ;;
        *) printf '%s' "$1" ;;
    esac
}

agent_known() {
    local name
    for name in ${DEPLOY_AGENT_NAMES[@]+"${DEPLOY_AGENT_NAMES[@]}"}; do
        [ "$name" != "$1" ] || return 0
    done
    return 1
}

# Whether one agent's catalog switch is on. The disabled list is built while
# the catalog is validated from the switch every record of the agent shares.
agent_enabled() {
    local name=$1 item
    if [ -n "${DEPLOY_STARTER:-}" ] && [ "$name" != "$DEPLOY_STARTER" ]; then return 1; fi
    for item in ${DEPLOY_AGENT_DISABLED_AGENTS[@]+"${DEPLOY_AGENT_DISABLED_AGENTS[@]}"}; do
        [ "$item" != "$name" ] || return 1
    done
    return 0
}

# Whether the provider catalog declares this agent at all, whatever the
# selection of this run is.
agent_catalog_has() {
    local name=$1 item
    for item in "${DEPLOY_AGENT_ORDER[@]}"; do
        [ "$item" != "$name" ] || return 0
    done
    return 1
}

# Whether one agent owns a Bun record. A Bun install is the only provider
# whose version the deployment resolves from the registry.
agent_owns_bun_record() {
    local name=$1 row
    for row in "${DEPLOY_AGENT_ROWS[@]}"; do
        case "$row" in "$name|bun|"*) return 0 ;; esac
    done
    return 1
}

agent_platform_matches() {
    case ",$1," in *,all,*) return 0 ;; esac
    case ",$1," in
        *,unix,*) [ "$DEPLOY_PLATFORM" != windows ] && return 0 ;;
    esac
    case ",$1," in *",$DEPLOY_PLATFORM,"*) return 0 ;; esac
    return 1
}

# An invalid catalog record stops the deployment before it creates any state
# or file, and the message names the offending record.
validate_agent_catalog() {
    local row name provider package package_kind version policy commands platforms order selection
    local herdr minimum trusted lock diagnostic enabled platform kind kinds='' seen=''
    local agent herdr_mode selection_mode enabled_mode orders count owned
    for kind in ${DEPLOY_HERDR_KINDS[@]+"${DEPLOY_HERDR_KINDS[@]}"}; do
        kinds="$kinds|$kind|"
    done
    for row in "${DEPLOY_AGENT_ROWS[@]}"; do
        agent_row_split "$row"
        [ "${#AGENT_ROW[@]}" = "$AGENT_CATALOG_FIELDS" ] ||
            fail "invalid agent provider catalog record (expected $AGENT_CATALOG_FIELDS fields, found ${#AGENT_ROW[@]}): $row"
        name=${AGENT_ROW[0]}; provider=${AGENT_ROW[1]}; package=${AGENT_ROW[2]}
        package_kind=${AGENT_ROW[3]}; version=${AGENT_ROW[4]}; policy=${AGENT_ROW[5]}
        commands=${AGENT_ROW[6]}; platforms=${AGENT_ROW[7]}; order=${AGENT_ROW[8]}
        selection=${AGENT_ROW[9]}; herdr=${AGENT_ROW[10]}; minimum=${AGENT_ROW[11]}
        trusted=${AGENT_ROW[12]}; lock=${AGENT_ROW[13]}; diagnostic=${AGENT_ROW[14]}
        enabled=${AGENT_ROW[15]}
        case "$name" in
            ''|*[!A-Za-z0-9._-]*) fail "invalid agent provider catalog record (agent name): $row" ;;
        esac
        case "$provider" in
            bun|native|homebrew) ;;
            *) fail "invalid agent provider catalog record (unknown provider '$provider'): $row" ;;
        esac
        case "$policy" in
            exact|floor) ;;
            *) fail "invalid agent provider catalog record (unknown version policy '$policy'): $row" ;;
        esac
        case "$platforms" in
            ''|,*|*,|*[!A-Za-z0-9,]*)
                fail "invalid agent provider catalog record (platforms): $row" ;;
        esac
        for platform in ${platforms//,/ }; do
            case "$platform" in
                all|unix|windows|linux|macos|wsl) ;;
                *) fail "invalid agent provider catalog record (unsupported platform '$platform'): $row" ;;
            esac
        done
        case "$order" in
            ''|*[!0-9]*) fail "invalid agent provider catalog record (order): $row" ;;
        esac
        [ "$order" -ge 1 ] || fail "invalid agent provider catalog record (order starts at 1): $row"
        case "$selection" in
            selectable|always) ;;
            *) fail "invalid agent provider catalog record (unknown selection '$selection'): $row" ;;
        esac
        case "$enabled" in
            yes|no) ;;
            *) fail "invalid agent provider catalog record (unknown enabled switch '$enabled'): $row" ;;
        esac
        case "$commands" in
            ''|,*|*,|*[!A-Za-z0-9,._-]*)
                fail "invalid agent provider catalog record (commands): $row" ;;
        esac
        case "$version" in
            ''|*[!0-9A-Za-z.+-]*) fail "invalid agent provider catalog record (version): $row" ;;
        esac
        if [ "$herdr" != '-' ]; then
            case "$kinds" in
                *"|$herdr|"*) ;;
                *) fail "invalid agent provider catalog record (unknown Herdr kind '$herdr'): $row" ;;
            esac
        fi
        case "$seen" in
            *"|$name|$provider|"*) fail "duplicate agent provider catalog record ($name/$provider): $row" ;;
        esac
        seen="$seen|$name|$provider|"
        case "$provider" in
            bun)
                [ -n "$package" ] || fail "invalid agent provider catalog record (missing package): $row"
                [ "$package_kind" = '-' ] ||
                    fail "invalid agent provider catalog record (a Bun record has no package kind): $row"
                [ "$policy" = exact ] ||
                    fail "invalid agent provider catalog record (a deployment-owned provider keeps an exact pin): $row"
                [ -f "$DEPLOY_SOURCE/$lock" ] || fail "missing supported Bun lock for $name: $lock"
                case "$minimum" in
                    ''|*[!0-9.]*) fail "invalid agent provider catalog record (minimum Node): $row" ;;
                esac
                [ "$diagnostic" = '-' ] ||
                    fail "invalid agent provider catalog record (a Bun record accepts a containing diagnostic): $row"
                ;;
            native)
                [ -n "$package" ] || fail "invalid agent provider catalog record (missing native release): $row"
                [ "$package_kind" = '-' ] ||
                    fail "invalid agent provider catalog record (a native record has no package kind): $row"
                [ "$policy" = exact ] ||
                    fail "invalid agent provider catalog record (a deployment-owned provider keeps an exact pin): $row"
                case "$lock" in
                    https://*) ;;
                    *) fail "invalid agent provider catalog record (native release manifest must use HTTPS): $row" ;;
                esac
                case "$diagnostic" in
                    *'{version}'*) ;;
                    *) fail "invalid agent provider catalog record (native diagnostic must report {version}): $row" ;;
                esac
                ;;
            homebrew)
                [ -n "$package" ] || fail "invalid agent provider catalog record (missing Homebrew package): $row"
                case "$package_kind" in
                    formula|cask) ;;
                    *) fail "invalid agent provider catalog record (unknown Homebrew package kind '$package_kind'): $row" ;;
                esac
                [ "$policy" = floor ] ||
                    fail "invalid agent provider catalog record (an installer-owned provider carries a floor): $row"
                ;;
        esac
    done
    # Every agent declares one Herdr kind and one selection mode, offers at
    # least one provider that can serve this platform, and owns exactly one
    # deployment-owned record.
    DEPLOY_AGENT_NAMES=()
    DEPLOY_ALWAYS_AGENTS=()
    DEPLOY_AGENT_DISABLED_AGENTS=()
    for name in "${DEPLOY_AGENT_ORDER[@]}"; do
        herdr_mode=''; selection_mode=''; enabled_mode=''; orders=''; count=0; owned=0
        for row in "${DEPLOY_AGENT_ROWS[@]}"; do
            [ "${row%%|*}" = "$name" ] || continue
            agent_row_split "$row"
            if [ -z "$herdr_mode" ]; then
                herdr_mode=${AGENT_ROW[10]}; selection_mode=${AGENT_ROW[9]}
                enabled_mode=${AGENT_ROW[15]}
            fi
            case "${AGENT_ROW[1]}" in
                bun|native) owned=$((owned + 1)) ;;
            esac
            [ "${AGENT_ROW[10]}" = "$herdr_mode" ] ||
                fail "agent provider catalog records disagree on the Herdr kind of $name: $row"
            [ "${AGENT_ROW[9]}" = "$selection_mode" ] ||
                fail "agent provider catalog records disagree on the selection of $name: $row"
            [ "${AGENT_ROW[15]}" = "$enabled_mode" ] ||
                fail "agent provider catalog records disagree on the enabled switch of $name: $row"
            agent_platform_matches "${AGENT_ROW[7]}" || continue
            count=$((count + 1))
            case "$orders" in
                *"|${AGENT_ROW[8]},"*) fail "agent provider catalog records share the order ${AGENT_ROW[8]} of $name: $row" ;;
            esac
            orders="$orders|${AGENT_ROW[8]},"
        done
        [ "$count" -gt 0 ] || fail "agent $name has no provider that can serve $DEPLOY_PLATFORM"
        [ "$owned" -eq 1 ] || fail "agent $name must declare exactly one deployment-owned provider"
        case "$selection_mode" in
            selectable) DEPLOY_AGENT_NAMES+=("$name") ;;
            always)
                if [ "$enabled_mode" = yes ]; then
                    DEPLOY_ALWAYS_AGENTS+=("$name")
                fi ;;
        esac
        if [ "$enabled_mode" = no ]; then
            DEPLOY_AGENT_DISABLED_AGENTS+=("$name")
        fi
    done
}

resolve_agent_selection() {
    local selection="${DOTFILES_AGENTS:-all}" requested canonical item name row
    local requested_agents=() normalized=()
    if "${DEPLOY_WITHOUT_AGENTS:-false}" || [ -n "${DEPLOY_AREA:-}" ]; then
        DEPLOY_ALWAYS_AGENTS=()
        DEPLOY_AGENTS=()
        return 0
    fi
    if "$CLI_AGENTS_SET"; then selection=$CLI_AGENTS; fi
    if "${DEPLOY_AGENT_UPDATE:-false}" && [ "$selection" != all ]; then
        DEPLOY_AGENT_NAMES=("${DEPLOY_AGENT_ORDER[@]}")
    fi
    case "$selection" in
        all)
            # The catalog switch controls the default all selection. A
            # switched-off agent can still be named explicitly in the list.
            normalized=()
            for name in ${DEPLOY_AGENT_NAMES[@]+"${DEPLOY_AGENT_NAMES[@]}"}; do
                if agent_enabled "$name"; then normalized+=("$name"); fi
            done ;;
        none) ;;
        ''|,*|*,|*,,*) fail 'invalid agent selection: use all, none, or a comma-separated named list' ;;
        *)
            IFS=, read -r -a requested_agents <<< "$selection"
            for requested in "${requested_agents[@]}"; do
                canonical=$(agent_canonical_name "$requested")
                agent_known "$canonical" ||
                    fail "unknown agent: $requested (choose ${DEPLOY_AGENT_NAMES[*]})"
                normalized+=("$canonical")
            done ;;
    esac
    # Stable catalog ordering deduplicates aliases and repeated names.
    for name in "${DEPLOY_AGENT_NAMES[@]}"; do
        for item in ${normalized[@]+"${normalized[@]}"}; do
            if [ "$item" = "$name" ]; then DEPLOY_AGENTS+=("$name"); break; fi
        done
    done
    if [ -n "${DEPLOY_STARTER:-}" ]; then
        DEPLOY_TARGET_AGENTS=$DEPLOY_STARTER
    elif "${DEPLOY_AGENT_UPDATE:-false}" && [ "${#DEPLOY_AGENTS[@]}" -gt 0 ]; then
        DEPLOY_TARGET_AGENTS="${DEPLOY_AGENTS[*]}"
        # Always-installed tools follow their own catalog switch during a
        # targeted update, just as they follow it during a full install.
        for name in ${DEPLOY_ALWAYS_AGENTS[@]+"${DEPLOY_ALWAYS_AGENTS[@]}"}; do
            case " $DEPLOY_TARGET_AGENTS " in
                *" $name "*) ;;
                *) DEPLOY_TARGET_AGENTS="$DEPLOY_TARGET_AGENTS $name" ;;
            esac
        done
    fi
    # The commands of every selected agent, taken from the provider the plan
    # selects on this platform.
    for name in "${DEPLOY_AGENT_ORDER[@]}"; do
        agent_selected "$name" || continue
        row=$(agent_resolved_row "$name")
        [ -n "$row" ] || continue
        agent_row_split "$row"
        IFS=, read -r -a requested_agents <<< "${AGENT_ROW[6]}"
        DEPLOY_TOOLS+=("${requested_agents[@]}")
        DEPLOY_AGENT_TOOLS+=("${requested_agents[@]}")
    done
}

# The provider-specific fields of one catalog record. The record's provider
# decides which fields exist, so an installer-owned record never carries a
# deployment-owned lock and a deployment-owned record never carries a package
# kind. The caller names the provider, package, package kind, minimum Node,
# and lock or release manifest of the record.
print_agent_provider_fields() {
    local provider=$1 package=$2 kind=$3 minimum=$4 lock=$5
    case "$provider" in
        homebrew)
            printf ',"package":'; json_string "$package"
            printf ',"packageKind":'; json_string "$kind"
            printf ',"manager":"homebrew"' ;;
        bun)
            printf ',"package":'; json_string "$package"
            printf ',"manager":"bun"'
            printf ',"minimumNode":'; json_string "$minimum"
            printf ',"lock":'; json_string "$lock" ;;
        native)
            printf ',"package":null'
            printf ',"manager":"native"'
            printf ',"manifest":'; json_string "$lock" ;;
    esac
}

print_agent_packages() {
    local name row resolved owned provider policy version commands herdr separator='' command
    local exposed_commands=() first=''
    printf '['
    for name in "${DEPLOY_AGENT_ORDER[@]}"; do
        agent_selected "$name" || continue
        resolved=$(agent_resolved_row "$name")
        [ -n "$resolved" ] || continue
        agent_row_split "$resolved"
        provider=${AGENT_ROW[1]}
        policy=${AGENT_ROW[5]}
        commands=${AGENT_ROW[6]}
        herdr=${AGENT_ROW[10]}
        version=$(agent_effective_version "$name" "${AGENT_ROW[4]}")
        printf '%s{"name":' "$separator"; json_string "$name"
        printf ',"provider":'; json_string "$provider"
        printf ',"policy":'; json_string "$policy"
        printf ',"version":'; json_string "$version"
        printf ',"commands":['
        IFS=, read -r -a exposed_commands <<< "$commands"
        first=''
        for command in "${exposed_commands[@]}"; do
            printf '%s' "$first"; json_string "$command"; first=,
        done
        printf ']'
        printf ',"herdr":'
        if [ "$herdr" = '-' ]; then printf 'null'; else json_string "$herdr"; fi
        # The entry describes the provider the plan selects. Its own record
        # decides the fields: a Homebrew record names its package and kind, a
        # Bun record names its package, minimum Node, and lock, and a native
        # record names its release manifest.
        print_agent_provider_fields "$provider" "${AGENT_ROW[2]}" "${AGENT_ROW[3]}" \
            "${AGENT_ROW[11]}" "${AGENT_ROW[13]}"
        # The deployment-owned fallback of an installer-owned provider stays
        # in its own field; it never mixes into the selected provider.
        if [ "$provider" != bun ] && [ "$provider" != native ]; then
            owned=$(agent_owned_row "$name")
            agent_row_split "$owned"
            printf ',"fallback":{"provider":'; json_string "${AGENT_ROW[1]}"
            print_agent_provider_fields "${AGENT_ROW[1]}" "${AGENT_ROW[2]}" "${AGENT_ROW[3]}" \
                "${AGENT_ROW[11]}" "${AGENT_ROW[13]}"
            printf '}'
        fi
        printf '}'
        separator=,
    done
    printf ']'
}

# The version the plan names: the device override, then a hold, then the
# catalog pin. The plan never reaches the network.
agent_effective_version() {
    local name=$1 default=$2 override hold
    override=$(override_agent_version "$name")
    if [ -n "$override" ]; then printf '%s' "$override"; return 0; fi
    hold=$(agent_hold_version "$name")
    if [ -n "$hold" ]; then printf '%s' "$hold"; return 0; fi
    printf '%s' "$default"
}

# The version an install targets: the device override, then a hold, then the
# newest published release, then the catalog pin. The catalog pin and its
# tracked lock remain the fallback when the registry cannot answer.
agent_install_version() {
    local name=$1 package=$2 default=$3 node=$4 override hold latest
    override=$(override_agent_version "$name")
    if [ -n "$override" ]; then printf '%s' "$override"; return 0; fi
    hold=$(agent_hold_version "$name")
    if [ -n "$hold" ]; then printf '%s' "$hold"; return 0; fi
    if [ -z "${DEPLOY_STARTER:-}" ] && agent_resolves_latest "$name"; then
        latest=$(agent_latest_version "$package" "$node")
        if [ -n "$latest" ]; then
            # The repository no longer moves when a device updates, so the log
            # says which version the registry answered with.
            [ "$latest" = "$default" ] ||
                printf 'dotfiles: installing the newest %s %s (catalog pin %s)\n' \
                    "$name" "$latest" "$default" >&2
            printf '%s' "$latest"
            return 0
        fi
        printf 'dotfiles: cannot resolve the newest %s; installing the catalog pin %s\n' \
            "$name" "$default" >&2
    fi
    printf '%s' "$default"
}

# The runtime a Bun-provider launcher may use. An agent without a row keeps
# the Node runtime.
AGENT_RUNTIME_PATH="deployment/agents/runtime.tsv"
AGENT_RUNTIME_FIELDS=3
AGENT_RUNTIME_ROWS=()
AGENT_RUNTIME_LOADED=false

agent_runtime_load() {
    local file="$DEPLOY_SOURCE/$AGENT_RUNTIME_PATH" line fields=()
    AGENT_RUNTIME_ROWS=()
    [ -f "$file" ] || fail "the agent runtime catalog is missing: $AGENT_RUNTIME_PATH"
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a fields <<< "$line|"
        [ "${#fields[@]}" = "$AGENT_RUNTIME_FIELDS" ] ||
            fail "invalid agent runtime record (expected $AGENT_RUNTIME_FIELDS fields, found ${#fields[@]}): $line"
        AGENT_RUNTIME_ROWS+=("$line")
    done < "$file"
    AGENT_RUNTIME_LOADED=true
}

# The runtime of one agent. Agents without a row keep Node.
agent_runtime_for() {
    [ "$AGENT_RUNTIME_LOADED" = true ] || agent_runtime_load
    local name=$1 row runtime
    for row in ${AGENT_RUNTIME_ROWS[@]+"${AGENT_RUNTIME_ROWS[@]}"}; do
        case "$row" in
            "$name|"*)
                runtime=${row#*|}
                printf '%s' "${runtime%%|*}"
                return 0
                ;;
        esac
    done
    printf 'node'
}

# The resolution records the deployment accepts. A repeated or unknown agent, a
# hold on a latest row, and a registry resolution no provider can serve all
# stop the deployment before it writes anything. An agent the table does not
# name keeps the catalog pin, so the provider catalog stays the only record an
# agent needs to reach the plan.
validate_agent_resolution() {
    local row name resolve hold reason seen=''
    agent_resolution_load
    for row in "${AGENT_RESOLUTION_ROWS[@]}"; do
        IFS='|' read -r name resolve hold reason <<< "$row"
        agent_catalog_has "$name" ||
            fail "agent resolution record names an unknown agent: $row"
        case "$seen" in
            *"|$name|"*) fail "duplicate agent resolution record for $name: $row" ;;
        esac
        seen="$seen|$name|"
        case "$resolve" in
            latest|pin) ;;
            *) fail "invalid agent resolution record (resolve must be latest or pin): $row" ;;
        esac
        case "$hold" in
            -) ;;
            ''|*[!0-9A-Za-z.+-]*)
                fail "invalid agent resolution record (hold must be - or an exact version): $row" ;;
        esac
        [ "$hold" = - ] || [ "$resolve" = pin ] ||
            fail "invalid agent resolution record (a hold keeps one exact version, so its row resolves pin): $row"
        [ -n "$reason" ] ||
            fail "invalid agent resolution record (missing reason): $row"
        if [ "$resolve" = latest ]; then
            agent_owns_bun_record "$name" ||
                fail "invalid agent resolution record (only a Bun install resolves the registry): $row"
        fi
    done
}

# A runtime switch is valid only for a known agent with a Bun-provider record.
# The switch selects the top-level JavaScript runtime; Node stays installed for
# the runtime floor and Node-shebang children.
validate_agent_runtime() {
    local row name runtime reason seen=''
    agent_runtime_load
    for row in ${AGENT_RUNTIME_ROWS[@]+"${AGENT_RUNTIME_ROWS[@]}"}; do
        IFS='|' read -r name runtime reason <<< "$row"
        agent_catalog_has "$name" ||
            fail "agent runtime record names an unknown agent: $row"
        case "$seen" in
            *"|$name|"*) fail "duplicate agent runtime record for $name: $row" ;;
        esac
        seen="$seen|$name|"
        case "$runtime" in
            node|bun) ;;
            *) fail "invalid agent runtime record (runtime must be node or bun): $row" ;;
        esac
        if [ "$runtime" = bun ]; then
            agent_owns_bun_record "$name" ||
                fail "invalid agent runtime record (only a Bun-provider agent can use bun): $row"
        fi
        [ -n "$reason" ] ||
            fail "invalid agent runtime record (missing reason): $row"
    done
}

agent_runtime_pin() {
    local environment specifications commands targets item override
    local runtime_specs=()
    while IFS=$'|\r' read -r environment specifications commands targets; do
        case "$environment" in ''|\#*) continue ;; esac
        IFS=, read -r -a runtime_specs <<< "$specifications"
        for item in "${runtime_specs[@]}"; do
            if [ "${item%%==*}" = "$1" ]; then
                override=$(override_tool_version "$1")
                if [ -n "$override" ]; then printf '%s' "$override"; else printf '%s' "${item#*==}"; fi
                return
            fi
        done
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    fail "common catalog must declare the $1 runtime pin"
}

agent_version_at_least() {
    local actual=$1 minimum=$2 actual_parts=() minimum_parts=() index
    IFS=. read -r -a actual_parts <<< "$actual"
    IFS=. read -r -a minimum_parts <<< "$minimum"
    for index in 0 1 2; do
        [ "${actual_parts[$index]:-0}" -ge "${minimum_parts[$index]:-0}" ] || return 1
        [ "${actual_parts[$index]:-0}" -le "${minimum_parts[$index]:-0}" ] || return 0
    done
}

agent_shell_quote() {
    local value=$1
    value=${value//\'/\'\\\'\'}
    printf "'%s'" "$value"
}

# The expected --version output of one provider. A catalog record that reports
# "-" accepts a diagnostic containing the version; every other record states
# the diagnostic with {version} replaced by the version. A deployment-owned
# provider must report exactly that diagnostic; an installer-owned provider
# owns its installed version, so it accepts a diagnostic that contains it.
agent_diagnostic_matches() {
    local version=$1 diagnostic=$2 template=$3 policy=${4:-exact} expected token
    token=${version//./\\.}
    token=${token//+/\\+}
    local version_pattern="(^|[^[:alnum:]_.+-])v?$token([^[:alnum:]_.+-]|$)"
    case "$template" in
        '-') [[ "${diagnostic%%$'\n'*}" =~ $version_pattern ]] ;;
        *'{version}'*)
            expected=${template//\{version\}/$version}
            case "$policy" in
                floor) [[ "${diagnostic%%$'\n'*}" =~ $version_pattern ]] &&
                    case "$diagnostic" in *"$expected"*) return 0 ;; *) return 1 ;; esac ;;
                *) [ "$diagnostic" = "$expected" ] ;;
            esac ;;
        *) return 1 ;;
    esac
}

# The upstream native release carries OS/CPU feature selection. Reuse its
# published manifest and verify the archive digest before executing the
# extracted installer binary; the remote install script itself is not executed.
native_release_platform_key() {
    local os arch
    os=$(uname -s | tr '[:upper:]' '[:lower:]')
    arch=$(uname -m)
    if [ "$os" = darwin ] && [ "$arch" = x86_64 ] &&
        [ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" = 1 ]; then
        arch=arm64
    fi
    [ "$arch" = aarch64 ] && arch=arm64
    [ "$arch" = x86_64 ] && arch=amd64
    # The upstream Linux x64 build needs the same flags as its published
    # baseline archive.
    if [ "$os" = linux ] && [ "$arch" = amd64 ] && ! native_release_cpu_has_flags; then
        arch=amd64-baseline
    fi
    printf '%s %s' "$os" "$arch"
}

native_release_cpu_has_flags() {
    local cpuinfo="${QODERCLI_CPUINFO_PATH:-/proc/cpuinfo}" flags flag
    [ -r "$cpuinfo" ] || return 1
    flags=$(grep -m1 -E '^flags[[:space:]]*:' "$cpuinfo" 2>/dev/null || true)
    [ -n "$flags" ] || return 1
    for flag in sse4_2 popcnt avx avx2 bmi1 bmi2 fma; do
        printf '%s\n' "$flags" |
            grep -Eq "(^|[[:space:]])${flag}($|[[:space:]])" || return 1
    done
}

manifest_string() {
    printf '%s' "$1" |
        sed -n "s/.*\"$2\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p" | head -n1
}

AGENT_LAUNCHER_RECOVERY=''

agent_launcher_recovery_dir() {
    local state batch
    [ -z "$AGENT_LAUNCHER_RECOVERY" ] || return 0
    state="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/agent-launchers"
    [ ! -L "${state%/*}" ] || fail 'the agent launcher recovery parent is a symlink'
    [ ! -L "$state" ] || fail 'the agent launcher recovery directory is a symlink'
    mkdir -p "$state" || fail 'cannot create the agent launcher recovery directory'
    batch=$(mktemp -d "$state/$(date -u +%Y%m%dT%H%M%SZ).XXXXXX") ||
        fail 'cannot create the agent launcher recovery batch'
    chmod 700 "$batch" || fail 'cannot protect the agent launcher recovery batch'
    printf '# path|backup\n' > "$batch/restore.tsv" ||
        fail 'cannot create the agent launcher recovery journal'
    chmod 600 "$batch/restore.tsv" || fail 'cannot protect the agent launcher recovery journal'
    AGENT_LAUNCHER_RECOVERY=$batch
    printf 'dotfiles: agent launcher recovery batch: %s\n' "$batch" >&2
}

agent_backup_launcher() {
    local launcher=$1 relative batch backup
    relative=${launcher#"$HOME"/}
    [ "$relative" != "$launcher" ] || fail "agent launcher is outside the home: $launcher"
    agent_launcher_recovery_dir
    batch=$AGENT_LAUNCHER_RECOVERY
    backup=$batch/$relative
    mkdir -p "$(dirname "$backup")" || fail "cannot prepare launcher recovery for $relative"
    mv "$launcher" "$backup" || fail "cannot back up agent launcher $relative"
    printf '%s|%s\n' "$relative" "$backup" >> "$batch/restore.tsv" ||
        fail "cannot record agent launcher recovery for $relative"
    printf 'dotfiles: backed up legacy agent launcher %s\n' "$relative"
}

# Bun's global installer owns these links before the managed frozen projects
# take over. A link into the same package is therefore safe to retire into the
# recovery batch. A link into any other package remains device-owned.
agent_launcher_needs_adoption() {
    local launcher=$1 package=${2:-} target root
    [ -L "$launcher" ] || return 1
    [ "${DEPLOY_LEGACY_AGENT_HOME:-false}" = true ] && return 0
    [ -n "$package" ] && [ "$package" != '-' ] || return 1
    target=$(agent_physical_path "$launcher") || return 1
    root=$(CDPATH='' cd -P -- "$BUN_INSTALL" 2>/dev/null && pwd -P) || return 1
    case "$target" in
        "$root/install/global/node_modules/$package/"*|\
        "$root/install/global/node_modules/$package-"*) return 0 ;;
    esac
    return 1
}

agent_validate_launcher() {
    local launcher=$1 package=${2:-} header
    if [ -L "$launcher" ]; then
        agent_launcher_needs_adoption "$launcher" "$package" && return 0
        fail "agent launcher is a symlink: $launcher"
    fi
    if [ -e "$launcher" ]; then
        [ -f "$launcher" ] || fail "agent launcher would replace a device file: $launcher"
        header=$(LC_ALL=C head -c 160 "$launcher" 2>/dev/null) || header=''
        case $header in
            *'# Managed by dotfiles;'*) ;;
            # The common installer may have exposed the command first, for
            # example Codex's parallel Pixi copy. The agent launcher is
            # primary, so taking that managed file over is not a collision.
            *'# Managed by dotfiles common installer.'*) ;;
            *) fail "agent launcher would replace a device file: $launcher" ;;
        esac
    fi
}

agent_adopt_launcher() {
    local launcher=$1 package=${2:-}
    if agent_launcher_needs_adoption "$launcher" "$package"; then
        agent_backup_launcher "$launcher"
    fi
}

agent_launcher() {
    local launcher=$1 target=$2
    {
        printf '#!/bin/sh\n# Managed by dotfiles; the native client owns its state root.\n'
        printf 'exec '; agent_shell_quote "$target"; printf ' "$@"\n'
    } > "$launcher"
    chmod 755 "$launcher"
}

# The verified native release of one agent. The catalog record names the
# release binary, the manifest base, and the expected diagnostic.
install_native_release() {
    local name=$1 version=$2 commands=$3 binary=$4 manifest_base=$5 template=$6
    local root cli entry manifest manifest_json archive scratch url checksum os arch command diagnostic
    local exposed_commands=()
    root="$HOME/.$name"
    cli="$root/bin/$binary/$binary-$version"
    for entry in "$root" "$root/bin" "$root/bin/$binary" "$cli"; do
        [ ! -L "$entry" ] || fail "native agent release path is a symlink: $entry"
    done
    IFS=, read -r -a exposed_commands <<< "$commands"
    for command in "${exposed_commands[@]}"; do
        agent_validate_launcher "$HOME/.local/bin/$command" '-'
    done
    if [ ! -x "$cli" ] || ! diagnostic=$("$cli" --version 2>/dev/null) ||
        ! agent_diagnostic_matches "$version" "$diagnostic" "$template"; then
        set -- $(native_release_platform_key)
        os=$1 arch=$2
        case "$os" in
            linux|darwin) ;;
            *) fail "The $name native installation is unavailable on $os" ;;
        esac
        scratch=$(mktemp -d "$TMPDIR/$name.XXXXXX")
        manifest="$scratch/manifest.json"
        DEPLOY_STEP="install-agents.$name.manifest"
        agent_retry curl -fsSL --connect-timeout 30 --max-time 300 \
            "$manifest_base/$version/manifest.json" -o "$manifest" ||
            fail "cannot download the pinned $name $version manifest"
        manifest_json=$(cat "$manifest")
        [ "$(manifest_string "$manifest_json" latest)" = "$version" ] ||
            fail "$name manifest does not advertise the pinned version $version"
        # The lookup ends in a filter that reports nothing when the manifest
        # carries no entry for the platform. The explicit check below names
        # the missing build, so the lookup must not fail the run first.
        entry=$(printf '%s' "$manifest_json" | tr -d '\n\r\t ' |
            sed 's/},{/}\n{/g' | grep -F "\"os\":\"$os\"" |
            grep -F "\"arch\":\"$arch\"" | head -n1 || true)
        [ -n "$entry" ] || fail "$name $version has no native binary for $os/$arch"
        url=$(manifest_string "$entry" url)
        checksum=$(manifest_string "$entry" sha256)
        case "$url" in https://*) ;; *) fail "$name archive must use HTTPS" ;; esac
        [ "${#checksum}" -eq 64 ] || fail "$name manifest is missing a valid SHA-256 for $os/$arch"
        case "$checksum" in *[!0-9a-f]*) fail "$name manifest has an invalid SHA-256 for $os/$arch" ;; esac
        archive="$scratch/${url##*/}"
        DEPLOY_STEP="install-agents.$name.download"
        download_verified "$url" "$archive" "$checksum"
        DEPLOY_STEP="install-agents.$name.extract"
        tar -xzf "$archive" -C "$scratch" || fail "cannot extract the $name archive"
        [ -f "$scratch/$binary" ] || fail "$name archive did not contain $binary"
        chmod 755 "$scratch/$binary"
        DEPLOY_STEP="install-agents.$name.verify"
        diagnostic=$("$scratch/$binary" --version) ||
            fail "downloaded $name did not report pinned version $version"
        agent_diagnostic_matches "$version" "$diagnostic" "$template" ||
            fail "downloaded $name did not report pinned version $version"
        DEPLOY_STEP="install-agents.$name.install"
        # The verified archive is the installed binary. Upstream's own
        # installer resolves its latest release and would place an unpinned
        # binary, so the deployment places the pinned one itself.
        mkdir -p "$root/bin/$binary"
        cp "$scratch/$binary" "$cli"
        chmod 755 "$cli"
        rm -rf "$scratch"
    fi
    mkdir -p "$HOME/.local/bin"
    # Targets were validated before the release work; retire adoptable links
    # only after the pinned binary is installed and verified.
    for command in "${exposed_commands[@]}"; do
        agent_adopt_launcher "$HOME/.local/bin/$command" '-'
    done
    # A vendor dispatcher may select another installed release. Both managed
    # commands use the verified pin while the device-owned dispatcher survives.
    for command in "${exposed_commands[@]}"; do
        agent_launcher "$HOME/.local/bin/$command" "$cli"
    done
    DEPLOY_STEP="install-agents.$name.diagnostic"
    for command in "${exposed_commands[@]}"; do
        diagnostic=$("$HOME/.local/bin/$command" --version)
        printf '%s\n' "$diagnostic"
        agent_diagnostic_matches "$version" "$diagnostic" "$template" ||
            fail "$command diagnostic did not report pinned version $version"
    done
}

# One attempt of a command that reaches the network can fail on its own.
agent_retry() {
    local attempts=3 attempt=1 status=1 registry=''
    if [ "$1" = --first-registry ]; then registry=$2; shift 2; fi
    while [ "$attempt" -le "$attempts" ]; do
        # The call is guarded: a bare failing command would be ended by the
        # errexit the bootstrap runs with, before the status is captured and
        # the attempt can be retried.
        if [ -n "$registry" ]; then
            bash "$DEPLOY_SOURCE/dot_local/bin/executable_direct" "$@" --registry "$registry" && return 0
            registry=''
            printf '%s\n' 'dotfiles: retrying frozen install with the default registry' >&2
            attempt=$((attempt + 1))
            continue
        fi
        if "$@"; then
            status=0
        else
            status=$?
        fi
        [ "$status" -eq 0 ] && return 0
        attempt=$((attempt + 1))
        [ "$attempt" -le "$attempts" ] && sleep 3
    done
    return "$status"
}

# The Herdr integration kind of one agent. The provider catalog is the only
# source; an agent Herdr does not integrate has no kind at all.
agent_herdr_kind() {
    local name=$1 row kind=''
    for row in "${DEPLOY_AGENT_ROWS[@]}"; do
        [ "${row%%|*}" = "$name" ] || continue
        agent_row_split "$row"
        kind=${AGENT_ROW[10]}
        break
    done
    if [ "$kind" = '-' ]; then kind=''; fi
    printf '%s' "$kind"
    return 0
}

# The Herdr integration state of the selected agents, the generated skill, and
# the state files that record both. Herdr owns the integration bytes; the
# deployment only triggers its installer and verifies the result.
HERDR_KINDS=()
HERDR_AGENTS=()
HERDR_STATE_ROWS=()
HERDR_GENERATED_SKILLS=()

# The managed resume hook. Herdr rewrites the hook file when it reinstalls its
# codex integration, so the managed entry is registered again and placed last.
codex_herdr_register() {
    local hook="$HOME/.local/bin/dotfiles-codex-herdr"
    if [ ! -x "$hook" ]; then
        hook=$(command -v dotfiles-codex-herdr 2>/dev/null || true)
    fi
    [ -n "$hook" ] || fail 'the managed Codex resume hook installer is missing: dotfiles-codex-herdr'
    DOTFILES_CODEX_HOOKS="$HOME/.codex/hooks.json" "$hook" install >/dev/null ||
        fail 'cannot register the managed Codex resume hook'
}

# Herdr ships its own skill for the agents it drives. The deployment
# generates it into the shared tree and refreshes it when the installed
# binary changed; unchanged bytes are never rewritten. The skill belongs to
# every managed skill root, so the copy roots hold it as well.
herdr_generate_skill() {
    local herdr=$1 target="$HOME/.agents/skills/herdr/SKILL.md" directory temporary='' row
    directory=${target%/*}
    if [ -n "$herdr" ]; then
        if temporary=$(mktemp "${TMPDIR:-/tmp}/herdr-skill.XXXXXX" 2>/dev/null) &&
            "$herdr" --skill > "$temporary" 2>/dev/null && [ -s "$temporary" ]; then
            # The generated skill belongs to the managed tree. A symlink at
            # the skill directory or at the file itself would carry the
            # write outside it, so the step refuses the path by name
            # instead of following the link.
            [ ! -L "$directory" ] || fail "the Herdr skill directory is a symlink: $directory"
            [ ! -L "$target" ] || fail "the Herdr skill file is a symlink: $target"
            if [ ! -f "$target" ] || ! cmp -s "$temporary" "$target"; then
                mkdir -p "$directory" || fail "cannot create the Herdr skill directory: $directory"
                cp "$temporary" "$target" || fail "cannot write the Herdr skill: $target"
                chmod 644 "$target" || fail "cannot set the permissions of the Herdr skill: $target"
            fi
        else
            printf 'dotfiles: Herdr did not produce a skill; skipped\n' >&2
        fi
        [ -z "$temporary" ] || rm -f "$temporary"
    fi
    # A generated skill belongs to no catalog row, so the pruning step reads
    # this record instead of the catalog to leave it alone.
    if [ -f "$target" ]; then
        HERDR_GENERATED_SKILLS+=("herdr|.agents/skills|herdr --skill")
        # The other managed roots receive the same generated bytes. The copy
        # never writes through a device entry, and each root is recorded so
        # the pruning step leaves the generated skill alone there too.
        payload_copy_generated_skill herdr "$target" '.agents/skills' 'herdr --skill'
        for row in ${PAYLOAD_GENERATED_SKILL_ROWS[@]+"${PAYLOAD_GENERATED_SKILL_ROWS[@]}"}; do
            HERDR_GENERATED_SKILLS+=("$row")
        done
    fi
    return 0
}

# The observed Herdr state of every selected agent that has a kind.
herdr_state_record() {
    local states=$1 kind state index name
    HERDR_STATE_ROWS=()
    while IFS='|' read -r kind state; do
        [ -n "$kind" ] || continue
        name=''
        for index in "${!HERDR_KINDS[@]}"; do
            if [ "${HERDR_KINDS[$index]}" = "$kind" ]; then
                name=${HERDR_AGENTS[$index]}
                break
            fi
        done
        [ -n "$name" ] || continue
        HERDR_STATE_ROWS+=("$name|$kind|$state")
    done <<< "$states"
}

# The Herdr state of the selected agents, recorded for the drift report.
herdr_state_write() {
    local state="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/herdr.tsv" staged row name
    [ ! -L "${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles" ] || fail 'the agent state directory is a symlink'
    mkdir -p "$(dirname "$state")"
    [ ! -L "$state" ] || fail 'the Herdr state file is a symlink'
    staged=$(mktemp "$state.XXXXXX")
    {
        printf '# agent|kind|state\n'
        if [ -n "${DEPLOY_TARGET_AGENTS:-}" ] && [ -f "$state" ]; then
            while IFS= read -r row || [ -n "$row" ]; do
                name=${row%%|*}
                case "$name" in ''|\#*) continue ;; esac
                agent_selected "$name" && continue
                printf '%s\n' "$row"
            done < "$state"
        fi
        for row in ${HERDR_STATE_ROWS[@]+"${HERDR_STATE_ROWS[@]}"}; do
            printf '%s\n' "$row"
        done
    } > "$staged"
    mv -f "$staged" "$state"
}

# The generated skills the deployment owns. A generated skill comes from a
# tool installed on the device, not from the catalog, so the pruning step
# leaves it alone.
herdr_generated_skills_write() {
    local state="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/generated-skills.tsv" staged row
    [ ! -L "${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles" ] || fail 'the agent state directory is a symlink'
    mkdir -p "$(dirname "$state")"
    [ ! -L "$state" ] || fail 'the generated skill state file is a symlink'
    staged=$(mktemp "$state.XXXXXX")
    {
        printf '# name|root|generator\n'
        for row in ${HERDR_GENERATED_SKILLS[@]+"${HERDR_GENERATED_SKILLS[@]}"}; do
            printf '%s\n' "$row"
        done
    } > "$staged"
    mv -f "$staged" "$state"
}

# Install and repair Herdr's own integrations for the selected managed agents.
# The deployment never writes integration bytes and never touches an agent the
# selection does not own. Herdr absent leaves nothing to do. The generated
# skill belongs to no catalog row, so the agent selection does not gate it.
install_herdr_integrations() {
    local herdr helper name kind state installed=false
    local states=''
    if declare -F common_environment_enabled >/dev/null 2>&1; then
        common_environment_enabled herdr || return 0
    fi
    herdr=$(command -v herdr 2>/dev/null || true)
    # The helper is the managed command the status report and the health
    # check read. The source tree holds the same bytes, so the deployment
    # runs it from there.
    helper="$DEPLOY_SOURCE/dot_local/bin/executable_dotfiles-herdr-status"
    if [ ! -f "$helper" ]; then
        helper="$HOME/.local/bin/dotfiles-herdr-status"
    fi
    [ -f "$helper" ] || fail 'the Herdr status helper is missing: dotfiles-herdr-status'
    HERDR_KINDS=()
    HERDR_AGENTS=()
    for name in "${DEPLOY_AGENT_ORDER[@]}"; do
        agent_selected "$name" || continue
        kind=$(agent_herdr_kind "$name")
        [ -n "$kind" ] || continue
        HERDR_KINDS+=("$kind")
        HERDR_AGENTS+=("$name")
    done
    if [ "${#HERDR_KINDS[@]}" -eq 0 ]; then
        printf 'dotfiles: no selected agent has a Herdr integration\n'
    else
        states=$(bash "$helper" "${HERDR_KINDS[@]}")
        while IFS='|' read -r kind state; do
            [ -n "$kind" ] || continue
            case "$state" in
                current) ;;
                unavailable) continue ;;
                unsupported)
                    printf 'dotfiles: Herdr does not support the %s integration; skipped\n' "$kind" >&2
                    continue ;;
                *)
                    [ -n "$herdr" ] || continue
                    DEPLOY_STEP="install-agents.herdr.$kind"
                    "$herdr" integration install "$kind" || fail "cannot install the Herdr $kind integration"
                    installed=true ;;
            esac
            # Herdr can mark Codex current before the resume hook is written.
            # Reconcile it before proceeding, including when retrying that state.
            if [ "$kind" = codex ]; then
                DEPLOY_STEP=install-agents.herdr.codex-hook
                codex_herdr_register
            fi
        done <<< "$states"
        # The recorded state is the one the deployment left behind, so a
        # repaired integration is never reported as drift.
        if "$installed"; then
            states=$(bash "$helper" "${HERDR_KINDS[@]}")
        fi
        herdr_state_record "$states"
    fi
    if [ -n "${DEPLOY_TARGET_AGENTS:-}" ]; then
        if [ "${#HERDR_KINDS[@]}" -gt 0 ]; then
            DEPLOY_STEP=install-agents.herdr.state
            herdr_state_write
        fi
        return 0
    fi
    # The generated skill belongs to the shared tree, not to the catalog, so
    # it is recorded even when Herdr is no longer installed.
    DEPLOY_STEP=install-agents.herdr.skill
    herdr_generate_skill "$herdr"
    # The state records the live drift, so the status report and the health
    # check read the same facts the deployment saw.
    DEPLOY_STEP=install-agents.herdr.state
    herdr_state_write
    herdr_generated_skills_write
}

# Worktrunk's client plugins report which worktree an agent is using. The
# plugin files are client state; the CLI owns their content, so they are
# installed through it instead of being written from this source.
install_worktrunk_plugins() {
    local wt="${DOTFILES_COMMON_BIN:-$PIXI_HOME/bin}/wt" client
    if declare -F common_environment_enabled >/dev/null 2>&1; then
        common_environment_enabled worktrunk || return 0
    fi
    [ -x "$wt" ] || wt="$PIXI_HOME/bin/wt"
    [ -x "$wt" ] || return 0
    for client in claude codex opencode pi; do
        agent_selected "$client" || continue
        DEPLOY_STEP="install-agents.worktrunk.$client"
        agent_retry env PATH="$HOME/.local/bin:$PATH" "$wt" config plugins "$client" install --yes ||
            fail "cannot install the worktrunk plugin for $client"
    done
}

# Resolve the physical executable so an installer symlink remains separate
# from the two launchers we replace. Bound symlink traversal, including device
# loops.
agent_physical_path() {
    local candidate=$1 directory target hops=0
    while [ "$hops" -lt 40 ]; do
        directory=$(CDPATH= cd -P -- "$(dirname "$candidate")" 2>/dev/null && pwd -P) || return 1
        candidate="$directory/${candidate##*/}"
        if [ ! -L "$candidate" ]; then
            [ -f "$candidate" ] && [ -x "$candidate" ] || return 1
            printf '%s' "$candidate"
            return 0
        fi
        target=$(readlink "$candidate") || return 1
        case "$target" in /*) candidate=$target ;; *) candidate="$directory/$target" ;; esac
        hops=$((hops + 1))
    done
    return 1
}

# The Homebrew command of one agent record. The device must already provide
# the package at or above the catalog floor, and the command must report the
# version the package carries. The deployment adopts that command; it never
# installs or upgrades a Homebrew package. A missing, below-floor, or removed
# package leaves the record unresolved so the chain falls through.
AGENT_HOME_BREW_COMMAND=''
AGENT_HOME_BREW_VERSION=''
agent_homebrew_command() {
    local floor=$1 kind=$2 package=$3 commands=$4 template=$5
    local brew installed version command prefix package_root stable candidate target diagnostic
    local candidates=()
    command=${commands%%,*}
    installer_native_target || return 1
    brew=$(installer_homebrew) || return 1
    installed=$(installer_tool_version "$brew" "$kind" "$package") || return 1
    # A package revision is not part of the version the command reports.
    version=${installed%%_*}
    installer_version_at_least "$version" "$floor" || return 1
    prefix=$("$brew" --prefix 2>/dev/null) || return 1
    case "$prefix" in /*) ;; *) return 1 ;; esac
    stable=''
    case "$kind" in
        formula)
            package_root=$("$brew" --cellar "$package" 2>/dev/null) || return 1
            stable="$prefix/opt/$package"
            candidates=("$stable/bin/$command" "$stable/libexec/bin/$command")
            ;;
        cask)
            package_root=$("$brew" --caskroom "$package" 2>/dev/null) || return 1
            ;;
        *) return 1 ;;
    esac
    candidates+=("$prefix/bin/$command")
    case "$package_root" in /*) ;; *) return 1 ;; esac
    package_root=$(CDPATH= cd -P -- "$package_root" 2>/dev/null && pwd -P) || return 1
    for candidate in "${candidates[@]}"; do
        target=$(agent_physical_path "$candidate") || continue
        # Matching output from a PATH shadow tells us nothing about ownership.
        # Check the installed package's versioned directory before the probe.
        case "$target" in "$package_root/$installed/"*) ;; *) continue ;; esac
        diagnostic=$("$target" --version 2>/dev/null) || continue
        agent_diagnostic_matches "$version" "$diagnostic" "$template" floor || continue
        # A formula's opt path follows its active keg without relying on a
        # global command link that another package can claim.
        if [ -n "$stable" ]; then
            case "$candidate" in "$stable/"*) target=$candidate ;; esac
        fi
        AGENT_HOME_BREW_COMMAND=$target
        AGENT_HOME_BREW_VERSION=$version
        return 0
    done
    return 1
}

# The version of one dependency in a package manifest, read with the managed
# Bun runtime. Prints nothing when the manifest is absent or unreadable.
agent_manifest_version() {
    local bun=$1 manifest=$2 package=$3
    [ -f "$manifest" ] || return 0
    "$bun" -e '
const fs = require("fs");
const [manifest, packageName] = process.argv.slice(1);
try {
    const parsed = JSON.parse(fs.readFileSync(manifest, "utf8"));
    const version = (parsed.dependencies || {})[packageName];
    if (typeof version === "string") { process.stdout.write(version); }
} catch (error) { }
' "$manifest" "$package"
}

# One package manifest with the device-owned version of its agent package.
agent_manifest_pin() {
    local bun=$1 source=$2 destination=$3 package=$4 version=$5
    "$bun" -e '
const fs = require("fs");
const [source, destination, packageName, version] = process.argv.slice(1);
const manifest = JSON.parse(fs.readFileSync(source, "utf8"));
const dependencies = manifest.dependencies || {};
if (!(packageName in dependencies)) { throw new Error("unknown package " + packageName); }
dependencies[packageName] = version;
manifest.dependencies = dependencies;
fs.writeFileSync(destination, JSON.stringify(manifest, null, 2) + "\n");
' "$source" "$destination" "$package" "$version"
}

# The device-owned project material of one overridden agent: its manifest and
# the lock that resolves it. The lock is generated once and reused, so every
# later install of that version stays frozen and identical.
agent_override_material() {
    local name=$1 package=$2 version=$3 bun=$4
    local state_dir="$XDG_STATE_HOME/dotfiles/agents/$name"
    local scratch temporary declared
    mkdir -p "$state_dir"
    [ ! -L "$state_dir" ] || fail "the agent override state is a symlink: $state_dir"
    declared=$(agent_manifest_version "$bun" "$state_dir/package.json" "$package")
    if [ "$declared" = "$version" ] && [ -f "$state_dir/bun.lock" ]; then
        return 0
    fi
    scratch=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-agent-override.XXXXXX")
    if ! agent_manifest_pin "$bun" "$DEPLOY_SOURCE/deployment/agents/$name/package.json" \
        "$scratch/package.json" "$package" "$version"; then
        rm -rf "$scratch"
        fail "cannot prepare the overridden manifest for $package"
    fi
    DEPLOY_STEP="install-agents.$name.override-lock"
    if ! agent_retry env npm_config_global=false pnpm_config_global=false npm_config_location=project \
        "$bun" install --cwd "$scratch" --lockfile-only --ignore-scripts; then
        rm -rf "$scratch"
        fail "cannot resolve the device-owned $name version $version"
    fi
    if [ ! -f "$scratch/bun.lock" ]; then
        rm -rf "$scratch"
        fail "Bun did not write the lock for the overridden $name"
    fi
    temporary=$(mktemp "$state_dir/.package.json.XXXXXX")
    cp "$scratch/package.json" "$temporary"
    mv -f "$temporary" "$state_dir/package.json"
    temporary=$(mktemp "$state_dir/.bun.lock.XXXXXX")
    cp "$scratch/bun.lock" "$temporary"
    mv -f "$temporary" "$state_dir/bun.lock"
    rm -rf "$scratch"
}

# Bun's global registry can keep a copy of a managed client, for example after
# an unsuccessful `bun add -g`. The managed launcher owns the command, so such
# a copy never runs; it only drifts from the pin. Report the leftover with the
# command that removes it instead of deleting a device-owned package.
agent_global_copy_warning() {
    local package=$1 bun=$2 command=$3 manifest details version bins extra
    manifest="$BUN_INSTALL/install/global/node_modules/$package/package.json"
    [ -f "$manifest" ] || return 0
    details=$("$bun" -e 'const fs=require("fs");try{const m=JSON.parse(fs.readFileSync(process.argv[1],"utf8"));const b=m.bin||{};const names=typeof b==="string"?[require("path").basename(b)]:Object.keys(b);process.stdout.write(String(m.version||"")+"\t"+names.join(" "))}catch(e){}' "$manifest" 2>/dev/null) || details=''
    version=${details%%$'\t'*}
    bins=${details#*$'\t'}
    printf 'dotfiles: %s@%s is also installed in the Bun global registry; the managed launcher owns %s\n' \
        "$package" "${version:-unknown}" "$command"
    extra=''
    for bin in $bins; do
        [ "$bin" = "$command" ] && continue
        extra="$extra $bin"
    done
    if [ -n "$extra" ]; then
        printf 'dotfiles: the global copy also provides%s, which no managed launcher owns\n' "$extra"
    fi
    printf 'dotfiles: optional cleanup after reviewing extra commands: bun remove -g %s\n' "$package"
}

# The two managed launchers of one provider. The same selected executable is
# available to older shell PATHs.
agent_install_launchers() {
    local name=$1 version=$2 commands=$3 entrypoint_dir=$4 entrypoint_file=$5
    local comment=$6 node=$7 bun=$8 template=$9 policy=${10:-exact} prepend_path=${11:-}
    local package=${12:-} runtime=${13:-node}
    local command launcher diagnostic entrypoint path_prefix exposed_commands=()
    IFS=, read -r -a exposed_commands <<< "$commands"
    for command in "${exposed_commands[@]}"; do
        agent_validate_launcher "$BUN_INSTALL/bin/$command" "$package"
        agent_validate_launcher "$HOME/.local/bin/$command" "$package"
    done
    mkdir -p "$BUN_INSTALL/bin" "$HOME/.local/bin"
    # All targets are valid before any link moves. A later collision therefore
    # cannot leave an earlier launcher backed up without its replacement.
    for command in "${exposed_commands[@]}"; do
        agent_adopt_launcher "$BUN_INSTALL/bin/$command" "$package"
        agent_adopt_launcher "$HOME/.local/bin/$command" "$package"
    done
    path_prefix="$(dirname "$node"):$(dirname "$bun")"
    [ -z "$prepend_path" ] || path_prefix="$prepend_path:$path_prefix"
    for command in "${exposed_commands[@]}"; do
        launcher="$BUN_INSTALL/bin/$command"
        if [ -n "$entrypoint_file" ]; then
            entrypoint=$entrypoint_file
        else
            entrypoint="$entrypoint_dir/$command"
        fi
        [ -x "$entrypoint" ] || fail "$name did not expose $command"
        {
            printf '#!/bin/sh\n# Managed by dotfiles; %s.\n' "$comment"
            printf 'PATH='; agent_shell_quote "$path_prefix"; printf ':"$PATH"\nexport PATH\n'
            if [ "$command" = codex ]; then
                # An external caller such as with-proxy bypasses the shell's
                # codex function. A shared daemon reports all its threads to
                # the pane that started it, so set the local TUI default here.
                cat "$DEPLOY_SOURCE/deployment/agents/codex-herdr-terminal.sh" || fail 'cannot render the Codex terminal launcher'
            fi
            if [ "$runtime" = bun ]; then
                printf 'exec '; agent_shell_quote "$bun"; printf ' '; agent_shell_quote "$entrypoint"; printf ' "$@"\n'
            else
                printf 'exec '; agent_shell_quote "$entrypoint"; printf ' "$@"\n'
            fi
        } > "$launcher"
        chmod 755 "$launcher"
        # Omitted agents never reach this loop and retain their launchers.
        cp "$launcher" "$HOME/.local/bin/$command"
        chmod 755 "$HOME/.local/bin/$command"
        DEPLOY_STEP="install-agents.$name.diagnostic"
        diagnostic=$("$launcher" --version)
        printf '%s\n' "$diagnostic"
        agent_diagnostic_matches "$version" "$diagnostic" "$template" "$policy" ||
            fail "$name diagnostic did not report version $version"
    done
}

install_fast_anything_source() {
    local version=$1 binary=$2 directory scratch diagnostic path cargo
    local cargo_command=()
    directory=${binary%/*}
    for path in "${directory%/*}" "$directory" "$binary"; do
        [ ! -L "$path" ] || fail "Fast Anything build path is a symlink: $path"
    done
    if [ -x "$binary" ] &&
        diagnostic=$("$binary" --version 2>&1) && [ "$diagnostic" = "fast-anything $version" ]; then
        return 0
    fi

    DEPLOY_STEP=install-agents.fast-anything.source
    for path in "$CARGO_HOME" "$CARGO_HOME/bin" "$RUSTUP_HOME"; do
        [ ! -L "$path" ] || fail "Fast Anything toolchain path is a symlink: $path"
    done
    if [ -x "$CARGO_HOME/bin/rustup" ]; then
        if ! "$CARGO_HOME/bin/rustup" run stable cargo --version >/dev/null 2>&1; then
            "$CARGO_HOME/bin/rustup" toolchain install stable --profile minimal --no-self-update ||
                fail 'cannot install the Rust toolchain for Fast Anything'
        fi
        cargo_command=("$CARGO_HOME/bin/rustup" run stable cargo)
    elif cargo=$(command -v cargo) && "$cargo" --version >/dev/null 2>&1; then
        cargo_command=("$cargo")
    else
        fail 'the Fast Anything package is incompatible with this glibc; its source build requires Cargo and a C toolchain'
    fi

    [ ! -d "$binary" ] || fail "Fast Anything build path is a directory: $binary"
    mkdir -p "$directory"
    scratch=$(mktemp -d "$directory/.build.XXXXXX")
    printf 'dotfiles: building Fast Anything %s for the host glibc\n' "$version"
    if ! CARGO_TARGET_DIR="$scratch/target" "${cargo_command[@]}" install --locked --root "$scratch" --version "=$version" fast-anything ||
        ! diagnostic=$("$scratch/bin/fast-anything" --version 2>&1) ||
        [ "$diagnostic" != "fast-anything $version" ]; then
        rm -rf "$scratch"
        fail "Fast Anything $version source build did not produce a compatible executable"
    fi
    if ! mv -f "$scratch/bin/fast-anything" "$binary"; then
        rm -rf "$scratch"
        fail "cannot publish Fast Anything $version"
    fi
    rm -rf "$scratch"
}

# The frozen Bun project of one agent. The catalog record names the package,
# the lock, and the runtime floor.
install_bun_agent() {
    local name=$1 version=$2 catalog_version=$3 minimum=$4 package=$5 commands=$6
    local bun=$7 node=$8 node_version=$9
    local project command prepend_path='' exposed_commands=() probe_path diagnostic
    local entrypoint='' comment='Bun installs the frozen project' check_glibc=false probe_error_fd=2
    AGENT_BUN_PROVIDER=bun
    case "$DEPLOY_PLATFORM:$name" in
        linux:fast-anything|wsl:fast-anything) check_glibc=true; probe_error_fd=3 ;;
    esac
    agent_version_at_least "${node_version#v}" "$minimum" ||
        fail "Node $node_version does not satisfy $name >=$minimum"
    project="$BUN_INSTALL/managed/$name"
    # The headless dsh-tui adapter locates DSH by resolving the first `dsh` on
    # PATH to a JavaScript entry. The managed ~/.local/bin/dsh launcher is a
    # shell script that execs a shim, so the adapter rejects it. Point only the
    # dsh-tui/dst launchers at the managed DSH project's bin first, where the
    # genuine `dsh` JS entry lives. Node/Bun stay after it for tool resolution,
    # an explicit DSH_TUI_CLI_DSH_BIN is left untouched, and an absent DSH
    # project simply leaves other PATH entries available for discovery.
    if [ "$name" = dsh-tui ]; then
        prepend_path="$BUN_INSTALL/managed/dsh/node_modules/.bin"
    fi
    for command in "$project" "$project/node_modules" "$project/package.json" "$project/bun.lock"; do
        [ ! -L "$command" ] || fail "managed Bun project is a symlink: $command"
    done
    [ -f "$DEPLOY_SOURCE/deployment/agents/$name/bun.lock" ] || fail "missing supported Bun lock for $name"
    mkdir -p "$project" "$BUN_INSTALL/bin"
    if [ "$version" = "$catalog_version" ]; then
        cp "$DEPLOY_SOURCE/deployment/agents/$name/package.json" "$project/package.json"
        cp "$DEPLOY_SOURCE/deployment/agents/$name/bun.lock" "$project/bun.lock"
    else
        # The device owns this agent's version. Its manifest and lock are
        # generated once into device state, then installed frozen.
        agent_override_material "$name" "$package" "$version" "$bun"
        cp "$XDG_STATE_HOME/dotfiles/agents/$name/package.json" "$project/package.json"
        cp "$XDG_STATE_HOME/dotfiles/agents/$name/bun.lock" "$project/bun.lock"
    fi
    DEPLOY_STEP="install-agents.$name.install"
    # Only mirror packages whose integrity is already fixed by the lock.
    # Respect private registries without opening any device configuration.
    local retry=(agent_retry)
    if [ -n "${DEPLOY_NPM_MIRROR:-}" ] &&
        [ -z "${NPM_CONFIG_REGISTRY:-}${npm_config_registry:-}${BUN_CONFIG_REGISTRY:-}" ] &&
        [ ! -e "$HOME/.npmrc" ] && [ ! -e "$HOME/.bunfig.toml" ] &&
        [ ! -e "$XDG_CONFIG_HOME/.bunfig.toml" ] && [ ! -e "$project/.npmrc" ] && [ ! -e "$project/bunfig.toml" ]; then
        retry+=(--first-registry "$DEPLOY_NPM_MIRROR")
    fi
    local frozen=(env npm_config_global=false pnpm_config_global=false
        npm_config_location=project "$bun" install --cwd "$project" --frozen-lockfile)
    "${retry[@]}" "${frozen[@]}"
    IFS=, read -r -a exposed_commands <<< "$commands"
    if [ -n "${DEPLOY_TARGET_AGENTS:-}" ]; then
        # A frozen install can report no changes when only its bin is broken.
        # Force a reinstall of this project only when the live bin fails.
        probe_path="${prepend_path:+$prepend_path:}$PATH"
        for command in "${exposed_commands[@]}"; do
            if [ ! -x "$project/node_modules/.bin/$command" ] ||
                ! diagnostic=$(PATH="$probe_path" "$project/node_modules/.bin/$command" --version 3>/dev/null 2>&"$probe_error_fd") ||
                ! agent_diagnostic_matches "$version" "$diagnostic" -; then
                printf 'dotfiles: repairing the installed %s package before rebuilding its launchers\n' "$name"
                "${retry[@]}" "${frozen[@]}" --force
                break
            fi
        done
    fi
    if "$check_glibc"; then
        diagnostic=$("$project/node_modules/.bin/fast-anything" --version 2>&1) || true
        case "$diagnostic" in
            *"version \`GLIBC_"*" not found"*)
                # The loader can emit this diagnostic and still exit zero.
                entrypoint="$project/cargo/$version/fast-anything"
                install_fast_anything_source "$version" "$entrypoint"
                AGENT_BUN_PROVIDER=cargo
                comment='Cargo builds the compatible Fast Anything binary' ;;
        esac
    fi
    local runtime
    runtime=$(agent_runtime_for "$name")
    if [ "$runtime" = bun ] && [ "$AGENT_BUN_PROVIDER" != bun ]; then
        runtime=node
    fi
    agent_install_launchers "$name" "$version" "$commands" "$project/node_modules/.bin" "$entrypoint" \
        "$comment" "$node" "$bun" "-" exact "$prepend_path" "$package" "$runtime"
    agent_global_copy_warning "$package" "$bun" "${exposed_commands[0]}"
}

# The observed provider and version of every selected agent. The state names
# what the device runs; the catalog stays the source of the plan. The floor is
# the lowest version the deployment accepts, so a deployment-owned provider
# records its exact pin there.
AGENT_STATE_ROWS=()
agent_state_record() {
    local name=$1 provider=$2 version=$3 floor=$4
    AGENT_STATE_ROWS+=("$name|$provider|$version|$floor")
}

# Whether this run recorded one agent.
agent_state_recorded() {
    local name=$1 row
    for row in ${AGENT_STATE_ROWS[@]+"${AGENT_STATE_ROWS[@]}"}; do
        [ "${row%%|*}" = "$name" ] && return 0
    done
    return 1
}

agent_state_write() {
    local state="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/agents.lock.tsv" staged row name
    [ ! -L "${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles" ] ||
        fail 'the agent state directory is a symlink'
    mkdir -p "$(dirname "$state")"
    [ ! -L "$state" ] || fail 'the agent state file is a symlink'
    staged=$(mktemp "$state.XXXXXX")
    # The state records every agent the device runs. A run that installs only
    # part of the selection replaces its own rows and keeps the rest, so a
    # narrow apply does not erase what it did not look at.
    if [ -f "$state" ]; then
        while IFS= read -r row || [ -n "$row" ]; do
            [ -n "$row" ] || continue
            name=${row%%|*}
            agent_state_recorded "$name" && continue
            printf '%s\n' "$row" >> "$staged"
        done < "$state"
    fi
    for row in ${AGENT_STATE_ROWS[@]+"${AGENT_STATE_ROWS[@]}"}; do
        printf '%s\n' "$row" >> "$staged"
    done
    mv -f "$staged" "$state"
}

install_agents() {
    local common_bin="${DOTFILES_COMMON_BIN:-$PIXI_HOME/bin}"
    local bun="${DOTFILES_BUN_BIN:-$common_bin/bun}" node="${DOTFILES_NODE_BIN:-$common_bin/node}"
    if [ -z "${DOTFILES_BUN_BIN:-}" ] && [ ! -x "$bun" ]; then bun="$PIXI_HOME/bin/bun"; fi
    if [ -z "${DOTFILES_NODE_BIN:-}" ] && [ ! -x "$node" ]; then node="$PIXI_HOME/bin/node"; fi
    local bun_pin node_pin node_version name row provider commands package version catalog_version
    local minimum template installed claude_keep_plain_opus=0 package_kind=''
    local observed='' owned_row bun_package=''
    DEPLOY_STEP=install-agents.runtime
    case "$bun" in /*) ;; *) fail 'Bun binary override must be absolute' ;; esac
    case "$node" in /*) ;; *) fail 'Node binary override must be absolute' ;; esac
    bun_pin=$(agent_runtime_pin bun); node_pin=$(agent_runtime_pin nodejs)
    [ -x "$bun" ] || fail 'agent installation requires managed Bun; use common bootstrap first or DOTFILES_BUN_BIN'
    [ -x "$node" ] || fail 'agent installation requires managed Node; use common bootstrap first or DOTFILES_NODE_BIN'
    node_version=$("$node" --version)
    if [ "$DEPLOY_PLATFORM" = macos ]; then
        bun_pin=$(installer_common_minimum bun)
        node_pin=$(installer_common_minimum nodejs)
        agent_version_at_least "$("$bun" --version)" "$bun_pin" || fail "Bun must satisfy the common runtime floor $bun_pin"
        agent_version_at_least "${node_version#v}" "$node_pin" || fail "Node must satisfy the common runtime floor $node_pin"
    elif [ "${DEPLOY_LEGACY_AGENT_HOME:-false}" = true ]; then
        # The existing legacy host may own a newer compatible runtime. Keep the
        # frozen package pins while allowing that device-owned toolchain.
        agent_version_at_least "$("$bun" --version)" "$bun_pin" || fail "Bun must satisfy version $bun_pin or newer"
        agent_version_at_least "${node_version#v}" "$node_pin" || fail "Node must satisfy version $node_pin or newer"
    else
        [ "$("$bun" --version)" = "$bun_pin" ] || fail "Bun must match the common runtime pin $bun_pin"
        [ "$node_version" = "v$node_pin" ] || fail "Node must match the common runtime pin $node_pin"
    fi
    # JS package shebangs and lifecycle scripts run with the compatible Node.
    export PATH="$(dirname "$node"):$(dirname "$bun"):$PATH"
    if agent_selected claude && { [ -z "${DEPLOY_TARGET_AGENTS:-}" ] || [ -f "$HOME/.claude/settings.json" ]; }; then
        DEPLOY_STEP=install-agents.claude.model-snapshot
        if client_claude_uses_plain_opus; then claude_keep_plain_opus=1; fi
    fi
    for name in "${DEPLOY_AGENT_ORDER[@]}"; do
        agent_selected "$name" || continue
        installed=''
        while IFS= read -r row; do
            [ -n "$row" ] || continue
            agent_row_split "$row"
            provider=${AGENT_ROW[1]}
            commands=${AGENT_ROW[6]}
            package=${AGENT_ROW[2]}
            package_kind=${AGENT_ROW[3]}
            minimum=${AGENT_ROW[11]}
            template=${AGENT_ROW[14]}
            catalog_version=${AGENT_ROW[4]}
            if [ "$provider" = bun ]; then
                version=$(agent_install_version "$name" "$package" "$catalog_version" "$node")
            else
                version=$(agent_effective_version "$name" "$catalog_version")
            fi
            case "$provider" in
                bun)
                    install_bun_agent "$name" "$version" "$catalog_version" "$minimum" "$package" "$commands" \
                        "$bun" "$node" "$node_version"
                    provider=$AGENT_BUN_PROVIDER
                    observed=$version
                    installed=1 ;;
                native)
                    install_native_release "$name" "$version" "$commands" "$package" "${AGENT_ROW[13]}" "$template"
                    observed=$version
                    installed=1 ;;
                homebrew)
                    DEPLOY_STEP="install-agents.$name.adopt"
                    # The device's Homebrew owns the installed version. The
                    # deployment adopts a package at or above the floor and
                    # never installs or upgrades one.
                    if agent_homebrew_command "$version" "$package_kind" "$package" "$commands" "$template"; then
                        printf 'dotfiles: adopted %s %s from %s\n' "$name" "$AGENT_HOME_BREW_VERSION" "$AGENT_HOME_BREW_COMMAND"
                        owned_row=$(agent_owned_row "$name")
                        agent_row_split "$owned_row"
                        bun_package=${AGENT_ROW[2]}
                        agent_install_launchers "$name" "$AGENT_HOME_BREW_VERSION" "$commands" '' "$AGENT_HOME_BREW_COMMAND" \
                            "Homebrew provides the command" "$node" "$bun" "$template" floor '' "$bun_package"
                        observed=$AGENT_HOME_BREW_VERSION
                        installed=1
                    fi ;;
            esac
            if [ -n "$installed" ]; then
                agent_state_record "$name" "$provider" "$observed" "$catalog_version"
                break
            fi
        done <<< "$(agent_viable_rows "$name")"
        [ -n "$installed" ] || fail "no provider could supply the agent $name"
    done
    agent_state_write
    if [ -z "${DEPLOY_STARTER:-}" ]; then
        install_worktrunk_plugins
        # Herdr owns its integration bytes. Run it before the settings merge.
        DEPLOY_STEP=install-agents.herdr
        install_herdr_integrations
    fi
    # Client installers can add plugin settings in their own formatting. Finish
    # through the existing merger so the first and later applies agree.
    DEPLOY_STEP=install-agents.client-settings
    if [ -z "${DEPLOY_TARGET_AGENTS:-}" ] || [ -n "$DEPLOY_TARGET_POLICIES" ]; then
        deploy_client_settings "$claude_keep_plain_opus" 0 "${DEPLOY_TARGET_POLICIES:-}"
    fi
    # Retire common-installer launchers for commands the catalog no longer
    # exposes, so a narrowed mapping (npm/npx, pnpm) leaves no stale shim.
    if [ -z "${DEPLOY_TARGET_AGENTS:-}" ] && declare -F installer_retire_common_launchers >/dev/null 2>&1; then
        installer_retire_common_launchers
    fi
}

agent_catalog_load
agent_herdr_kinds_load
validate_agent_catalog
validate_agent_resolution
validate_agent_runtime
resolve_agent_selection
