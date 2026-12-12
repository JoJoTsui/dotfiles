# The scoped release update of the Unix adapter.
#
# deployment/release-updates.tsv is the only place that says which release
# components this adapter can advance, what each update needs from the run,
# how it is executed, and which stage of deployment/stages.tsv owns its
# routing. This file validates that data, resolves the selected components of
# one --release-update, and dispatches exactly those handlers through the
# common step dispatcher, so a scoped update takes the same network class and
# proxy policy as the ordinary stage that owns it.
# An ordinary deployment never reads it.
#
# Bash 3.2-compatible.
# shellcheck shell=bash
# shellcheck disable=SC2034 # The resolved selection belongs to the caller.

RELEASE_UPDATE_CATALOG="$DEPLOY_SOURCE/deployment/release-updates.tsv"
RELEASE_UPDATE_PLATFORMS='linux macos wsl'
RELEASE_UPDATE_REQUIREMENTS='full proxy gateway'
RELEASE_UPDATE_STATES='scoped pending manager'

# The selected components of this run, and the stage, handler, and network
# class of each, in table order.
DEPLOY_RELEASE_SELECTED=()
DEPLOY_RELEASE_STAGES=()
DEPLOY_RELEASE_HANDLERS=()
DEPLOY_RELEASE_NETWORKS=()

# A non-empty list of exact vocabulary words, comma-separated, with no empty
# element at either end.
release_update_words_valid() {
    local rest=$1 vocabulary=$2 token
    [ -n "$rest" ] || return 1
    while :; do
        token=${rest%%,*}
        release_in_list "$token" "$vocabulary" || return 1
        [ "$token" != "$rest" ] || return 0
        rest=${rest#*,}
    done
}

# The requirements list is empty, or comma-separated words of the vocabulary.
release_update_requires_valid() {
    local rest=$1 token
    [ -n "$rest" ] || return 0
    while :; do
        token=${rest%%,*}
        release_in_list "$token" "$RELEASE_UPDATE_REQUIREMENTS" || return 1
        [ "$token" != "$rest" ] || return 0
        rest=${rest#*,}
    done
}

release_update_handler_valid() {
    case "$1" in
        -) return 0 ;;
        ''|[!a-z]*|*[!a-z0-9_]*) return 1 ;;
    esac
    return 0
}

# The stage a scoped update borrows its routing from: a Unix record of the
# stage contract, with the Unix handler this adapter runs for it. The stage
# contract is validated before this table is read, so the row exists and its
# network class is one the dispatcher understands.
release_update_stage_selectable() {
    local stage=$1 handler
    deploy_stage_name_valid "$stage" || return 1
    deploy_stage_contract_read "$stage" || return 1
    case "$DEPLOY_STAGE_ROW_PLATFORMS" in
        all|unix) ;;
        *) return 1 ;;
    esac
    handler=$(deploy_stage_handler "$stage") || handler=''
    [ -n "$handler" ] || return 1
    [ "$(type -t "$handler" 2>/dev/null)" = function ] || return 1
    return 0
}

# The table is finite data, read before anything is written. Every row names a
# known component, a platform list this adapter understands, requirements from
# the shared vocabulary, a stage of the contract, a handler of the right shape
# for its state, and a reason. A scoped row must reach a shell function that
# exists here.
validate_release_update_catalog() {
    local catalog=${1:-$RELEASE_UPDATE_CATALOG} line
    local component platforms requires stage handler state seen='' records=0
    [ -f "$catalog" ] || fail 'the release update table is missing'
    [ ! -L "$catalog" ] || fail 'the release update table is a symlink'
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        records=$((records + 1))
        release_split "$line"
        [ "$RELEASE_FIELD_COUNT" -eq 7 ] ||
            fail "invalid release update record (expected 7 columns): $line"
        component=${RELEASE_FIELDS[0]}
        release_known_component "$component" ||
            fail "the release update table names an unknown component: $component"
        platforms=${RELEASE_FIELDS[1]}
        release_update_words_valid "$platforms" "$RELEASE_UPDATE_PLATFORMS" ||
            fail "invalid release update platform list for $component: $platforms"
        requires=${RELEASE_FIELDS[2]}
        release_update_requires_valid "$requires" ||
            fail "invalid release update requirement for $component: $requires"
        stage=${RELEASE_FIELDS[3]}
        handler=${RELEASE_FIELDS[4]}
        release_update_handler_valid "$handler" ||
            fail "invalid release update handler for $component: $handler"
        state=${RELEASE_FIELDS[5]}
        release_in_list "$state" "$RELEASE_UPDATE_STATES" ||
            fail "invalid release update state for $component: $state"
        [ -n "${RELEASE_FIELDS[6]}" ] ||
            fail "missing release update reason for $component"
        if [ "$state" = scoped ]; then
            [ "$handler" != - ] ||
                fail "a scoped release update needs a handler: $component"
            [ "$(type -t "$handler" 2>/dev/null)" = function ] ||
                fail "the release update handler of $component is not a function: $handler"
            release_update_stage_selectable "$stage" ||
                fail "the release update stage of $component is not a Unix stage of this adapter: $stage"
        else
            [ "$handler" = - ] ||
                fail "a release update without a scoped handler must name none: $component"
            [ "$stage" = - ] ||
                fail "a release update without a scoped stage must name none: $component"
        fi
        case ",$seen," in
            *",$component,"*) fail "duplicate release update record: $component" ;;
        esac
        seen="$seen$component,"
    done < "$catalog"
    [ "$records" -gt 0 ] || fail 'the release update table declares no component'
    return 0
}

# One table row of a component.
release_update_row() {
    local line
    RELEASE_UPDATE_ROW_FOUND=false
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        release_split "$line"
        [ "${RELEASE_FIELDS[0]}" = "$1" ] || continue
        RELEASE_UPDATE_ROW_FOUND=true
        RELEASE_UPDATE_ROW_COMPONENT=${RELEASE_FIELDS[0]}
        RELEASE_UPDATE_ROW_PLATFORMS=${RELEASE_FIELDS[1]}
        RELEASE_UPDATE_ROW_REQUIRES=${RELEASE_FIELDS[2]}
        RELEASE_UPDATE_ROW_STAGE=${RELEASE_FIELDS[3]}
        RELEASE_UPDATE_ROW_HANDLER=${RELEASE_FIELDS[4]}
        RELEASE_UPDATE_ROW_STATE=${RELEASE_FIELDS[5]}
        RELEASE_UPDATE_ROW_REASON=${RELEASE_FIELDS[6]}
        return 0
    done < "$RELEASE_UPDATE_CATALOG"
    return 1
}

# A row's platform list is comma-separated, so membership is compared on the
# same spelling rather than through the space-separated vocabulary list.
release_update_platform_matches() {
    case ",$1," in
        *",$DEPLOY_PLATFORM,"*) return 0 ;;
    esac
    return 1
}

# The run facts an update row requires. These mirror the stage contract's
# facts for the stages the handlers belong to.
release_update_fact_holds() {
    case "$1" in
        full)
            [ -z "$DEPLOY_TARGET_AGENTS" ] && ! "$DEPLOY_APPLY_ONLY" && ! "$DEPLOY_AGENTS_ONLY"
            ;;
        proxy)
            "$DEPLOY_PROXY" && [ -z "$DEPLOY_TARGET_AGENTS" ] &&
                ! "$DEPLOY_APPLY_ONLY" && ! "$DEPLOY_AGENTS_ONLY"
            ;;
        gateway)
            "$DEPLOY_MAGPIE_SELECTED"
            ;;
        *)
            return 1
            ;;
    esac
}

release_update_requires_hold() {
    local rest=$1 token
    [ -n "$rest" ] || return 0
    while :; do
        token=${rest%%,*}
        release_update_fact_holds "$token" || return 1
        [ "$token" != "$rest" ] || return 0
        rest=${rest#*,}
    done
}

# Whether one named component is part of this run's resolved selection.
release_update_selected() {
    local component
    for component in ${DEPLOY_RELEASE_SELECTED[@]+"${DEPLOY_RELEASE_SELECTED[@]}"}; do
        [ "$component" != "$1" ] || return 0
    done
    return 1
}

# Whether a selected stage of this run borrows the proxy network class. The
# stage contract owns that class, and the scoped preflight uses it to validate
# the same managed proxy destinations an ordinary run validates.
release_update_routes_through_proxy() {
    local network
    for network in ${DEPLOY_RELEASE_NETWORKS[@]+"${DEPLOY_RELEASE_NETWORKS[@]}"}; do
        [ "$network" != proxy ] || return 0
    done
    return 1
}

# Refuse one requested component before the table-wide selection pass. The
# refusal names the row's own reason, so a component this adapter cannot
# advance never silently becomes a full deployment.
release_update_require_selectable() {
    local component=$1
    if ! release_update_row "$component"; then
        fail "the release update for $component is not available on $DEPLOY_PLATFORM"
    fi
    release_update_platform_matches "$RELEASE_UPDATE_ROW_PLATFORMS" ||
        fail "the release update for $component is not available on $DEPLOY_PLATFORM"
    release_row "$component" "$(release_target)" ||
        fail "the release policy has no $(release_target) row for $component"
    case "$RELEASE_UPDATE_ROW_STATE" in
        scoped)
            release_update_requires_hold "$RELEASE_UPDATE_ROW_REQUIRES" ||
                fail "the release update for $component needs a $RELEASE_UPDATE_ROW_REQUIRES run"
            ;;
        *)
            fail "$component: $RELEASE_UPDATE_ROW_REASON"
            ;;
    esac
}

# Resolve the selected components with the stage, handler, and network class
# of each, in table order.
release_update_resolve() {
    local line component platforms requires stage handler requested=0
    DEPLOY_RELEASE_SELECTED=()
    DEPLOY_RELEASE_STAGES=()
    DEPLOY_RELEASE_HANDLERS=()
    DEPLOY_RELEASE_NETWORKS=()
    case "$DEPLOY_RELEASE_UPDATE" in
        '') fail 'the release update scope is empty' ;;
        all) ;;
        *)
            requested=1
            local saved_ifs=$IFS rest=$DEPLOY_RELEASE_UPDATE token
            IFS=,
            for token in $rest; do
                release_update_require_selectable "$token" || return 1
            done
            IFS=$saved_ifs
            ;;
    esac
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        release_split "$line"
        component=${RELEASE_FIELDS[0]}
        platforms=${RELEASE_FIELDS[1]}
        requires=${RELEASE_FIELDS[2]}
        stage=${RELEASE_FIELDS[3]}
        handler=${RELEASE_FIELDS[4]}
        release_update_platform_matches "$platforms" || continue
        [ "${RELEASE_FIELDS[5]}" = scoped ] || continue
        if [ "$requested" = 1 ]; then
            case ",$DEPLOY_RELEASE_UPDATE," in
                *",$component,"*) ;;
                *) continue ;;
            esac
        else
            release_update_requires_hold "$requires" || continue
        fi
        deploy_stage_contract_read "$stage" ||
            fail "the release update stage of $component is not in the stage contract: $stage"
        DEPLOY_RELEASE_SELECTED=(${DEPLOY_RELEASE_SELECTED[@]+"${DEPLOY_RELEASE_SELECTED[@]}"} "$component")
        DEPLOY_RELEASE_STAGES=(${DEPLOY_RELEASE_STAGES[@]+"${DEPLOY_RELEASE_STAGES[@]}"} "$stage")
        DEPLOY_RELEASE_HANDLERS=(${DEPLOY_RELEASE_HANDLERS[@]+"${DEPLOY_RELEASE_HANDLERS[@]}"} "$handler")
        DEPLOY_RELEASE_NETWORKS=(${DEPLOY_RELEASE_NETWORKS[@]+"${DEPLOY_RELEASE_NETWORKS[@]}"} "$DEPLOY_STAGE_ROW_NETWORK")
    done < "$RELEASE_UPDATE_CATALOG"
    [ "${#DEPLOY_RELEASE_SELECTED[@]}" -gt 0 ] ||
        fail "no release component can be updated by this $DEPLOY_PLATFORM run"
    return 0
}

# Run exactly the selected handlers through the common step dispatcher. The
# dispatcher owns the network class, the deployment proxy, and the step
# reporting, so the scoped update consults the one routing policy the ordinary
# stages use. Each handler owns its own transaction and failure message.
release_update_execute() {
    local index=0 component stage
    while [ "$index" -lt "${#DEPLOY_RELEASE_SELECTED[@]}" ]; do
        component=${DEPLOY_RELEASE_SELECTED[$index]}
        stage=${DEPLOY_RELEASE_STAGES[$index]}
        printf 'dotfiles: release-update: %s\n' "$component"
        run_step "$stage" "${DEPLOY_RELEASE_NETWORKS[$index]}" "${DEPLOY_RELEASE_HANDLERS[$index]}"
        index=$((index + 1))
    done
}
