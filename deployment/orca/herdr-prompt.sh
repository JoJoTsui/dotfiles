#!/usr/bin/env bash
set -o pipefail
exec 2>/dev/null

refuse() {
    echo HERDR_REFUSED
    exit 0
}

[[ $pane =~ ^(w[A-Za-z0-9]+:p[A-Za-z0-9]+)(@([0-9a-f]{12}))?$ ]] || refuse
pane=${BASH_REMATCH[1]}
expected=${BASH_REMATCH[3]}
text=$(printf '%s' "$encoded" | base64 -d) || refuse
[[ -n $text && $text != [[:space:]/!-]* && $text != *[[:cntrl:]]* ]] || refuse

timeout 6 herdr session list --json </dev/null |
    jq -se 'length == 1 and (.[0].sessions | select(type == "array") | map(select(.name == "default")) |
        length == 1 and .[0].running == true)' >/dev/null || refuse

session=$(
    timeout 8 herdr --session default api snapshot </dev/null |
        jq -sje --arg pane "$pane" '
            select(length == 1) | .[0] | (.result.snapshot // .result // .snapshot // .).agents |
            select(type == "array") | map(select(.pane_id == $pane)) |
            select(length == 1) | .[0] | select(.agent_status == "idle") |
            select(.agent | select(type == "string") as $client |
              ["codex", "opencode", "pi", "claude", "kimi", "mcode", "gemini",
               "dsh", "dsh-tui", "qoder", "cursor", "copilot", "aider"] | index($client) != null) |
            if .agent_session.agent == .agent and (.agent_session.value | type == "string")
                and (.agent_session.kind | type == "string" and test("^[a-z][a-z0-9_-]{0,31}\\z"))
                and (.agent_session.value | test("\\S") and (test("[\\x00-\\x1f\\x7f-\\x9f]") | not))
            then .agent + ":" + .agent_session.kind + ":" + .agent_session.value else "" end'
) || refuse

if [[ -n $expected ]]; then
    actual=$(printf '%s' "$session" | sha256sum) || refuse
    if [[ -z $session || ${actual:0:12} != "$expected" ]]; then
        echo HERDR_STALE
        exit 0
    fi
fi

if timeout 10 herdr --session default agent prompt "$pane" "$text" </dev/null |
    jq -se --arg pane "$pane" 'length == 1 and .[0].result.type == "agent_prompted" and
        .[0].result.agent.pane_id == $pane' >/dev/null; then
    echo HERDR_SUBMITTED
else
    echo HERDR_UNKNOWN
fi
