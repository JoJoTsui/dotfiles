# The stage contract reader for the Bash adapter.
#
# shellcheck shell=bash
# shellcheck disable=SC2034 # The resolved plan belongs to the sourcing bootstrap adapter.
#
# The shared data lives in deployment/stages.tsv. This file owns the Unix
# reader, the validation of the shared records, the map from a stage to the
# Unix handler that runs it, and the resolved plan of this run. The native
# adapter keeps its own reader and its own handlers; both resolve the same
# ordered stages from the same table.
#
# Bash 3.2-compatible for a fresh macOS host.

DEPLOY_STAGE_CONTRACT="$DEPLOY_SOURCE/deployment/stages.tsv"

# The finite vocabulary of run facts a stage can require. A stage names only
# these facts, so an unknown fact is a contract error instead of a stage that
# silently never runs. The native adapter accepts the same names.
DEPLOY_STAGE_FACT_NAMES='source agents full update gateway proxy system login starter targeted area payload skills'

# The Unix handler of every stage this adapter runs. The contract owns the
# identifier, the order, and the network class; this map owns the shell
# function. Validation checks the map in both directions, so a contract
# record without a handler and a handler without a record both stop the
# deployment before anything is written.
DEPLOY_STAGE_HANDLER_MAP='
magpie-snapshot=snapshot_magpie_clients
install-managers=install_managers
install-starter-runtime=install_starter_runtime
prepare-agent-update=prepare_agent_update
refresh-area=refresh_area
apply-source=apply_source
apply-agent-skills=prepare_skill_library
deploy-agent-skills=deploy_agent_skills
update-agent-common-tools=update_agent_common_tools
apply-source.skills=prepare_skill_library
apply-source.agent-payload=deploy_agent_payload
apply-source.skills-prune=prune_managed_skills
apply-source.client-settings=deploy_client_settings
apply-source.macos-discovery=deploy_macos_config
install-installer-tools=install_installer_tools
install-common=install_common
install-agents=install_agents
install-proxy=install_proxy
magpie-apply=magpie_apply
prepare-shell=prepare_shell
configure-system=configure_system
set-login-shell=set_login_shell
'

# The plan of this run, resolved and validated once before the plan is
# printed or the first stage runs: the selected stage identifiers, the Unix
# handler of each, and the network class of each. The dispatch reads only
# these values, so a stage cannot change or lose its routing decision
# halfway through a deployment.
DEPLOY_STAGE_PLAN_COUNT=0
DEPLOY_STAGE_PLAN_IDS=()
DEPLOY_STAGE_PLAN_HANDLERS=()
DEPLOY_STAGE_PLAN_NETWORKS=()

# Split one contract record into DEPLOY_STAGE_FIELDS. The split keeps empty
# fields, so a record with the wrong number of column separators is visible
# instead of being silently repaired.
deploy_stage_split() {
    local rest=$1 field count=0
    DEPLOY_STAGE_FIELDS=()
    while :; do
        field=${rest%%|*}
        DEPLOY_STAGE_FIELDS[$count]=$field
        count=$((count + 1))
        [ "$field" != "$rest" ] || break
        rest=${rest#*|}
    done
    DEPLOY_STAGE_FIELD_COUNT=$count
}

# Whether a value is one of the exact, case-sensitive words of a list. An
# empty value never matches, a value that carries whitespace is not one word,
# and an empty word never enters the vocabulary.
deploy_stage_in_list() {
    case "$1" in
        ''|*[[:space:]]*) return 1 ;;
    esac
    case " $2 " in
        *" $1 "*) return 0 ;;
    esac
    return 1
}

# A stage identifier uses lowercase letters, digits, dots, and dashes.
deploy_stage_name_valid() {
    case "$1" in
        ''|[!a-z0-9]*|*[!a-z0-9.-]*) return 1 ;;
    esac
    return 0
}

# An order is a canonical decimal number: no sign, no padding, no leading
# zero, and at most 2147483647, the largest value the native adapter's Int32
# parse accepts. Both adapters read the same spelling.
deploy_stage_order_valid() {
    case "$1" in
        ''|0*|*[!0-9]*) return 1 ;;
    esac
    # The digit count decides a value beyond the shell's integer range, so an
    # overloaded order is rejected instead of failing arithmetic.
    [ "${#1}" -le 10 ] || return 1
    if [ "${#1}" -eq 10 ] && [ "$1" -gt 2147483647 ]; then
        return 1
    fi
    return 0
}

# A required-fact list is empty, or comma-separated words of the vocabulary
# with no empty element and nothing at either end.
deploy_stage_requires_valid() {
    local rest=$1 token
    [ -n "$rest" ] || return 0
    while :; do
        token=${rest%%,*}
        deploy_stage_in_list "$token" "$DEPLOY_STAGE_FACT_NAMES" || return 1
        [ "$token" != "$rest" ] || return 0
        rest=${rest#*,}
    done
}

# The facts this run offers. The names are the shared vocabulary; the native
# adapter maps its own mode onto the same names.
deploy_stage_facts() {
    if [ -n "${DEPLOY_AREA:-}" ]; then
        DEPLOY_STAGE_FACT_SET=area
        if [ "$DEPLOY_AREA" = ego-lite ]; then DEPLOY_STAGE_FACT_SET='area skills'; fi
    elif [ -n "${DEPLOY_STARTER:-}" ]; then
        DEPLOY_STAGE_FACT_SET='starter targeted'
    elif [ -n "$DEPLOY_TARGET_AGENTS" ]; then
        DEPLOY_STAGE_FACT_SET='update targeted skills'
    else
        DEPLOY_STAGE_FACT_SET=source
        if ! "${DEPLOY_WITHOUT_AGENTS:-false}"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET payload"; fi
    fi
    if ! "$DEPLOY_APPLY_ONLY" && ! "${DEPLOY_WITHOUT_AGENTS:-false}"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET agents"; fi
    if ! "$DEPLOY_APPLY_ONLY" && ! "$DEPLOY_AGENTS_ONLY"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET full"; fi
    if "$DEPLOY_MAGPIE_SELECTED"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET gateway"; fi
    if "$DEPLOY_PROXY"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET proxy"; fi
    if "$DEPLOY_SYSTEM_CONFIG"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET system"; fi
    if "$DEPLOY_LOGIN_SHELL"; then DEPLOY_STAGE_FACT_SET="$DEPLOY_STAGE_FACT_SET login"; fi
    return 0
}

# Whether every fact a record requires holds for this run.
deploy_stage_requires_hold() {
    local rest=$1 token
    [ -n "$rest" ] || return 0
    while :; do
        token=${rest%%,*}
        deploy_stage_in_list "$token" "${DEPLOY_STAGE_FACT_SET:-}" || return 1
        [ "$token" != "$rest" ] || return 0
        rest=${rest#*,}
    done
}

# The Unix handler of a stage, from the adapter's own map.
deploy_stage_handler() {
    local entry
    for entry in $DEPLOY_STAGE_HANDLER_MAP; do
        case "$entry" in
            "$1="*) printf '%s' "${entry#*=}"; return 0 ;;
        esac
    done
    return 1
}

# One contract record, read as data after the contract was validated in the
# resolve pass. A scoped release update borrows the routing of the stage that
# advances its component, and the stage's own row owns the platform, the
# required facts, and the network class of that update.
deploy_stage_contract_read() {
    local line
    DEPLOY_STAGE_ROW_FOUND=false
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        deploy_stage_split "$line"
        [ "${DEPLOY_STAGE_FIELDS[0]}" = "$1" ] || continue
        DEPLOY_STAGE_ROW_FOUND=true
        DEPLOY_STAGE_ROW_PLATFORMS=${DEPLOY_STAGE_FIELDS[2]}
        DEPLOY_STAGE_ROW_REQUIRES=${DEPLOY_STAGE_FIELDS[3]}
        DEPLOY_STAGE_ROW_NETWORK=${DEPLOY_STAGE_FIELDS[4]}
        return 0
    done < "$DEPLOY_STAGE_CONTRACT"
    return 1
}

# Whether the resolved plan runs a stage. The selected identifiers have
# already passed the stage-name grammar, so membership is compared exactly.
deploy_stage_plan_has() {
    local id
    for id in ${DEPLOY_STAGE_PLAN_IDS[@]+"${DEPLOY_STAGE_PLAN_IDS[@]}"}; do
        [ "$id" != "$1" ] || return 0
    done
    return 1
}

# The stages the selected mode depends on, whatever a contract row requires.
# A row can stay valid and still be filtered out by facts this run does not
# offer, so the resolved plan keeps the stages the mode cannot work without;
# every other stage stays customizable through its own required facts.
deploy_stage_plan_check() {
    local required='install-managers' stage
    if [ -n "${DEPLOY_AREA:-}" ]; then
        required="$required refresh-area"
    elif [ -n "${DEPLOY_STARTER:-}" ]; then
        required="$required install-starter-runtime prepare-agent-update"
    elif [ -n "$DEPLOY_TARGET_AGENTS" ]; then
        required="$required prepare-agent-update update-agent-common-tools"
    else
        required="$required apply-source"
    fi
    if deploy_stage_in_list skills "${DEPLOY_STAGE_FACT_SET:-}"; then
        required="$required apply-agent-skills deploy-agent-skills"
    fi
    if deploy_stage_in_list agents "${DEPLOY_STAGE_FACT_SET:-}"; then
        required="$required install-agents"
    fi
    for stage in $required; do
        deploy_stage_plan_has "$stage" ||
            fail "the stage contract filters out a stage this run requires: $stage"
    done
}

# Resolve the stages of this run from the contract, validating it in the same
# pass. Every record must be canonical data, a stage this adapter owns must
# have a handler here, and every handler here must have a record that gives
# this adapter its stage. The result is the plan the dispatch runs, and it
# keeps the stages the selected mode depends on, so no stage, handler, or
# network decision is read again after this point.
deploy_stage_resolve() {
    local line records=0 previous_order=0 seen=' ' owned=' ' selected=0
    local stage_name order requires network handler
    [ -f "$DEPLOY_STAGE_CONTRACT" ] || fail 'the stage contract is missing'
    DEPLOY_STAGE_PLAN_IDS=()
    DEPLOY_STAGE_PLAN_HANDLERS=()
    DEPLOY_STAGE_PLAN_NETWORKS=()
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        records=$((records + 1))
        deploy_stage_split "$line"
        [ "$DEPLOY_STAGE_FIELD_COUNT" -eq 6 ] ||
            fail "invalid stage contract record (expected 6 columns): $line"
        stage_name=${DEPLOY_STAGE_FIELDS[0]}
        deploy_stage_name_valid "$stage_name" ||
            fail "invalid stage contract record (stage name '$stage_name')"
        order=${DEPLOY_STAGE_FIELDS[1]}
        deploy_stage_order_valid "$order" ||
            fail "invalid stage contract record (order '$order'): $stage_name"
        [ "$order" -gt "$previous_order" ] ||
            fail "invalid stage contract record (the order must increase): $stage_name"
        previous_order=$order
        case "$seen" in
            *" $stage_name "*) fail "duplicate stage contract record: $stage_name" ;;
        esac
        seen="$seen$stage_name "
        deploy_stage_in_list "${DEPLOY_STAGE_FIELDS[2]}" 'all unix windows' ||
            fail "invalid stage contract record (platform '${DEPLOY_STAGE_FIELDS[2]}'): $stage_name"
        requires=${DEPLOY_STAGE_FIELDS[3]}
        deploy_stage_requires_valid "$requires" ||
            fail "invalid stage contract record (required facts '$requires'): $stage_name"
        network=${DEPLOY_STAGE_FIELDS[4]}
        deploy_stage_in_list "$network" 'proxy direct local' ||
            fail "invalid stage contract record (network '$network'): $stage_name"
        [ -n "${DEPLOY_STAGE_FIELDS[5]}" ] ||
            fail "invalid stage contract record (reason): $stage_name"
        case "${DEPLOY_STAGE_FIELDS[2]}" in
            all|unix)
                handler=$(deploy_stage_handler "$stage_name") ||
                    fail "the stage contract names a stage without a Unix handler: $stage_name"
                owned="$owned$stage_name "
                if deploy_stage_requires_hold "$requires"; then
                    DEPLOY_STAGE_PLAN_IDS[$selected]=$stage_name
                    DEPLOY_STAGE_PLAN_HANDLERS[$selected]=$handler
                    DEPLOY_STAGE_PLAN_NETWORKS[$selected]=$network
                    selected=$((selected + 1))
                fi
                ;;
        esac
    done < "$DEPLOY_STAGE_CONTRACT"
    [ "$records" -gt 0 ] || fail 'the stage contract declares no stage'
    # A handler without a record is a stage this adapter would silently stop
    # running, so the adapter's own set must be covered as well.
    for line in $DEPLOY_STAGE_HANDLER_MAP; do
        stage_name=${line%%=*}
        case "$owned" in
            *" $stage_name "*) ;;
            *) fail "the stage contract does not give the Unix adapter a stage it runs: $stage_name" ;;
        esac
    done
    DEPLOY_STAGE_PLAN_COUNT=$selected
    deploy_stage_plan_check
    return 0
}
