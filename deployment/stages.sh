# The stage contract reader for the Bash adapter.
#
# The shared data lives in deployment/stages.tsv. This file owns the Unix
# reader, the validation of the shared records, and the map from a stage to
# the Unix handler that runs it. The native adapter keeps its own reader and
# its own handlers; both resolve the same ordered stages from the same table.
#
# Bash 3.2-compatible for a fresh macOS host.

DEPLOY_STAGE_CONTRACT="$DEPLOY_SOURCE/deployment/stages.tsv"

# The finite vocabulary of run facts a stage can require. A stage names only
# these facts, so an unknown fact is a contract error instead of a stage that
# silently never runs. The native adapter accepts the same names.
DEPLOY_STAGE_FACT_NAMES='source agents full update gateway proxy system login'

# The fields of the record that was read last.
DEPLOY_STAGE_FIELD_COUNT=0
DEPLOY_STAGE_FIELD_STAGE=''
DEPLOY_STAGE_FIELD_ORDER=''
DEPLOY_STAGE_FIELD_PLATFORMS=''
DEPLOY_STAGE_FIELD_REQUIRES=''
DEPLOY_STAGE_FIELD_NETWORK=''
DEPLOY_STAGE_FIELD_REASON=''

# Split one contract record into its fields. A record has exactly six
# columns; the count tells the caller whether the record is well formed.
deploy_stage_split() {
    local line=${1%$'\r'} old_ifs=$IFS globbing=''
    case "$-" in *f*) globbing='set -f' ;; esac
    set -f
    IFS='|'
    # The record is split on the column separator, so the fields are words
    # here and not one quoted argument.
    # shellcheck disable=SC2086
    set -- $line
    IFS=$old_ifs
    set +f
    if [ -n "$globbing" ]; then set -f; fi
    DEPLOY_STAGE_FIELD_COUNT=$#
    DEPLOY_STAGE_FIELD_STAGE=''
    DEPLOY_STAGE_FIELD_ORDER=''
    DEPLOY_STAGE_FIELD_PLATFORMS=''
    DEPLOY_STAGE_FIELD_REQUIRES=''
    DEPLOY_STAGE_FIELD_NETWORK=''
    DEPLOY_STAGE_FIELD_REASON=''
    if [ "$#" -ge 1 ]; then DEPLOY_STAGE_FIELD_STAGE=$1; fi
    if [ "$#" -ge 2 ]; then DEPLOY_STAGE_FIELD_ORDER=$2; fi
    if [ "$#" -ge 3 ]; then DEPLOY_STAGE_FIELD_PLATFORMS=$3; fi
    if [ "$#" -ge 4 ]; then DEPLOY_STAGE_FIELD_REQUIRES=$4; fi
    if [ "$#" -ge 5 ]; then DEPLOY_STAGE_FIELD_NETWORK=$5; fi
    if [ "$#" -ge 6 ]; then DEPLOY_STAGE_FIELD_REASON=$6; fi
}

# Whether a named fact is one this adapter understands.
deploy_stage_fact_known() {
    case " $DEPLOY_STAGE_FACT_NAMES " in
        *" $1 "*) return 0 ;;
        *) return 1 ;;
    esac
}

# Whether the named fact holds for this run.
deploy_stage_fact_holds() {
    case " ${DEPLOY_STAGE_FACT_SET:-} " in
        *" $1 "*) return 0 ;;
        *) return 1 ;;
    esac
}

# Every fact a stage requires must be one of the finite vocabulary.
deploy_stage_requires_known() {
    local rest=$1 token
    while [ -n "$rest" ]; do
        token=${rest%%,*}
        if [ "$token" = "$rest" ]; then rest=''; else rest=${rest#*,}; fi
        deploy_stage_fact_known "$token" || return 1
    done
    return 0
}

# The facts this run offers. The names are the shared vocabulary; the native
# adapter maps its own mode onto the same names.
deploy_stage_facts() {
    DEPLOY_STAGE_FACT_SET=''
    if [ -z "$DEPLOY_TARGET_AGENT" ]; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET source"; fi
    if ! "$DEPLOY_APPLY_ONLY"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET agents"; fi
    if ! "$DEPLOY_APPLY_ONLY" && ! "$DEPLOY_AGENTS_ONLY"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET full"; fi
    if [ -n "$DEPLOY_TARGET_AGENT" ]; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET update"; fi
    if "$DEPLOY_MAGPIE_SELECTED"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET gateway"; fi
    if "$DEPLOY_PROXY"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET proxy"; fi
    if "$DEPLOY_SYSTEM_CONFIG"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET system"; fi
    if "$DEPLOY_LOGIN_SHELL"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET login"; fi
    return 0
}

# The Unix handler of a stage. The handler stays with this adapter; the
# contract owns the identifier, the order, and the network class.
deploy_stage_handler() {
    case "$1" in
        magpie-snapshot) printf 'snapshot_magpie_clients' ;;
        install-managers) printf 'install_managers' ;;
        prepare-agent-update) printf 'prepare_agent_update' ;;
        apply-source) printf 'apply_source' ;;
        apply-source.skills) printf 'prepare_skill_library' ;;
        apply-source.agent-payload) printf 'deploy_agent_payload' ;;
        apply-source.skills-prune) printf 'prune_managed_skills' ;;
        apply-source.client-settings) printf 'deploy_client_settings' ;;
        apply-source.macos-discovery) printf 'deploy_macos_config' ;;
        install-installer-tools) printf 'install_installer_tools' ;;
        install-common) printf 'install_common' ;;
        install-agents) printf 'install_agents' ;;
        install-proxy) printf 'install_proxy' ;;
        magpie-apply) printf 'magpie_apply' ;;
        prepare-shell) printf 'prepare_shell' ;;
        configure-system) printf 'configure_system' ;;
        set-login-shell) printf 'set_login_shell' ;;
        *) return 1 ;;
    esac
}

# Whether a contract record belongs to this run: this adapter owns the
# platform, and every fact the record requires holds.
deploy_stage_selected() {
    local platforms=$1 requires=$2 rest token
    case "$platforms" in
        all|unix) ;;
        *) return 1 ;;
    esac
    [ -n "$requires" ] || return 0
    rest=$requires
    while [ -n "$rest" ]; do
        token=${rest%%,*}
        if [ "$token" = "$rest" ]; then rest=''; else rest=${rest#*,}; fi
        deploy_stage_fact_holds "$token" || return 1
    done
    return 0
}

# The stages this run dispatches, in the order the contract declares.
deploy_stage_ids() {
    local line
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        deploy_stage_split "$line"
        [ "$DEPLOY_STAGE_FIELD_COUNT" -eq 6 ] || continue
        deploy_stage_selected "$DEPLOY_STAGE_FIELD_PLATFORMS" "$DEPLOY_STAGE_FIELD_REQUIRES" || continue
        printf '%s\n' "$DEPLOY_STAGE_FIELD_STAGE"
    done < "$DEPLOY_STAGE_CONTRACT"
}

# The network class of a stage: proxy, direct, or local.
deploy_stage_network() {
    local stage=$1 line
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        deploy_stage_split "$line"
        [ "$DEPLOY_STAGE_FIELD_COUNT" -eq 6 ] || continue
        [ "$DEPLOY_STAGE_FIELD_STAGE" = "$stage" ] || continue
        printf '%s' "$DEPLOY_STAGE_FIELD_NETWORK"
        return 0
    done < "$DEPLOY_STAGE_CONTRACT"
    return 1
}

# Whether a stage reaches the internet through the deployment proxy. The
# contract owns the network class, so the choice is reviewed in one table
# instead of implied by the order of the stages.
deploy_stage_uses_proxy() {
    local stage=$1 network
    network=$(deploy_stage_network "$stage") || return 1
    if [ "$network" = proxy ]; then return 0; fi
    return 1
}

# The contract must be complete and finite before the deployment writes
# anything: every record names a known stage, platform, fact, and network
# class, the order increases, and every stage this adapter can run has a
# handler here.
deploy_stage_contract_validate() {
    local contract="$DEPLOY_STAGE_CONTRACT"
    local line previous_order=0 seen='' records=0
    [ -f "$contract" ] || fail 'the stage contract is missing'
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        records=$((records + 1))
        deploy_stage_split "$line"
        if [ "$DEPLOY_STAGE_FIELD_COUNT" -ne 6 ]; then
            fail "invalid stage contract record (expected 6 columns): $line"
        fi
        case "$DEPLOY_STAGE_FIELD_STAGE" in
            [a-z0-9]*) ;;
            *) fail "invalid stage contract record (stage name): $DEPLOY_STAGE_FIELD_STAGE" ;;
        esac
        case "$DEPLOY_STAGE_FIELD_STAGE" in
            *[!a-z0-9.-]*) fail "invalid stage contract record (stage name): $DEPLOY_STAGE_FIELD_STAGE" ;;
        esac
        case "$DEPLOY_STAGE_FIELD_ORDER" in
            ''|*[!0-9]*) fail "invalid stage contract record (order): $DEPLOY_STAGE_FIELD_STAGE" ;;
        esac
        [ "$DEPLOY_STAGE_FIELD_ORDER" -gt "$previous_order" ] ||
            fail "invalid stage contract record (the order must increase): $DEPLOY_STAGE_FIELD_STAGE"
        previous_order=$DEPLOY_STAGE_FIELD_ORDER
        case " $seen " in
            *" $DEPLOY_STAGE_FIELD_STAGE "*) fail "duplicate stage contract record: $DEPLOY_STAGE_FIELD_STAGE" ;;
        esac
        seen="$seen $DEPLOY_STAGE_FIELD_STAGE"
        case "$DEPLOY_STAGE_FIELD_PLATFORMS" in
            all|unix|windows) ;;
            *) fail "invalid stage contract record (platform '$DEPLOY_STAGE_FIELD_PLATFORMS'): $DEPLOY_STAGE_FIELD_STAGE" ;;
        esac
        case "$DEPLOY_STAGE_FIELD_NETWORK" in
            proxy|direct|local) ;;
            *) fail "invalid stage contract record (network '$DEPLOY_STAGE_FIELD_NETWORK'): $DEPLOY_STAGE_FIELD_STAGE" ;;
        esac
        [ -n "$DEPLOY_STAGE_FIELD_REASON" ] ||
            fail "invalid stage contract record (reason): $DEPLOY_STAGE_FIELD_STAGE"
        deploy_stage_requires_known "$DEPLOY_STAGE_FIELD_REQUIRES" ||
            fail "invalid stage contract record (an unknown fact): $DEPLOY_STAGE_FIELD_STAGE"
        # A stage this adapter can run needs a handler here. A stage another
        # adapter owns stays with that adapter.
        case "$DEPLOY_STAGE_FIELD_PLATFORMS" in
            all|unix)
                deploy_stage_handler "$DEPLOY_STAGE_FIELD_STAGE" >/dev/null ||
                    fail "the stage contract names a stage without a Unix handler: $DEPLOY_STAGE_FIELD_STAGE"
                ;;
        esac
    done < "$contract"
    [ "$records" -gt 0 ] || fail 'the stage contract declares no stage'
    return 0
}
