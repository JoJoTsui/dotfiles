#!/usr/bin/env bash
# Run from the task's isolated worktree. Preview unless explicitly dispatched.
set -euo pipefail

preview() {
    printf '%q ' "$@"
    printf '\n'
}

fail() {
    echo "$1" >&2
    exit 1
}

# The gateway and Workhorse group are the Worker preconditions, not every
# optional gateway route in the full status result.
magpie_preflight() {
    local output status=0 route line rest gateway_ok=false group_ok=false wired=false
    output=$(dotfiles-magpie status 2>/dev/null) || status=$?
    if [ "$status" -eq 0 ]; then return 0; fi
    case "$agent" in
        claude) route='wiring|claude|group/workhorse' ;;
        pi) route='wiring|pi|group/workhorse' ;;
        opencode) route='wiring|opencode|group/advisor' ;;
        mcode) route='wiring|minimax-code|group/workhorse' ;;
        codex-magpie) route='wiring|codex|group/advisor' ;;
        *) return 1 ;;
    esac
    while IFS= read -r line; do
        case "$line" in
            gateway\|*\|answers) gateway_ok=true ;;
            group\|workhorse\|*)
                rest=${line#group|workhorse|}
                if [ -n "$rest" ] && [ "$rest" != missing ]; then group_ok=true; fi ;;
        esac
        if [ "$line" = "$route" ]; then wired=true; fi
    done <<< "$output"
    [ "$gateway_ok" = true ] && [ "$group_ok" = true ] && [ "$wired" = true ]
}

start=false
if [ "${1:-}" = --start ]; then
    start=true
    shift
fi
if [ "$#" != 2 ]; then
    echo 'usage: worker.sh [--start] TASK_ID {claude|pi|opencode|codex|mcode|codex-magpie}' >&2
    exit 2
fi
task=$1 agent=$2
case "$task" in
    '' | -* | *[!a-zA-Z0-9_-]*)
        echo 'invalid task ID' >&2
        exit 2
        ;;
esac
launch=''
case "$agent" in
    claude) model=group/workhorse ;;
    pi | opencode) model=magpie/group/workhorse ;;
    codex) model=gpt-6.1-terra ;;
    mcode) launch='exec mcode --model custom_provider:magpie/group~workhorse' ;;
    codex-magpie) launch='exec codex -p magpie --model group/workhorse' ;;
    *)
        echo 'unverified Orca agent or profile, use the client handoff protocol' >&2
        exit 2
        ;;
esac
case "$OSTYPE" in linux*) cli=orca-ide ;; *) cli=orca ;; esac

if $start; then
    if [ "$agent" != codex ]; then
        magpie_preflight || fail 'Magpie gateway or the selected Workhorse route is not ready'
    fi
    "$cli" status --json >/dev/null
    "$cli" orchestration run-list --json >/dev/null
    "$cli" skills get orchestration --full >/dev/null
fi

if [ -z "$launch" ]; then
    target=(--worktree current --agent "$agent" --model "$model")
else
    create=("$cli" terminal create --worktree current --command "$launch" --json)
    if $start; then
        command -v jq >/dev/null || fail 'terminal dispatch requires jq'
        handle=$("${create[@]}" | jq -ers '
            select(length == 1) | .[0].result.terminal.handle | strings |
            select(test("^term_[a-zA-Z0-9_-]+\\z"))
        ') || fail 'Orca did not confirm a new terminal handle'
    else
        preview "${create[@]}"
        handle=TERMINAL_HANDLE
    fi
    wait_args=("$cli" terminal wait --terminal "$handle" --for tui-idle --timeout-ms 30000 --json)
    if $start; then
        "${wait_args[@]}" | jq -es --arg handle "$handle" '
            length == 1 and (.[0].result.wait |
                .handle == $handle and .condition == "tui-idle" and .satisfied == true and .status == "running")
        ' >/dev/null || fail "Orca did not confirm readiness for $handle"
    else
        preview "${wait_args[@]}"
    fi
    target=(--terminal "$handle")
fi

args=("$cli" orchestration worker-start --task "$task" "${target[@]}" --full --json)
if $start; then
    exec "${args[@]}"
else
    preview "${args[@]}"
fi
