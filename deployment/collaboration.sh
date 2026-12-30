#!/usr/bin/env bash
set -euo pipefail

fail() {
    printf 'collaboration blocked: %s\n' "$*" >&2; exit 1
}
pending() {
    printf 'pending: %s\n' "$*"
    result=2
}
result=0
action=${1:-}
with_ego_lite=false
case "$#:$action:${2:-}" in
    1:plan: | 1:install: | 1:status:) ;;
    2:plan:--with-ego-lite | 2:install:--with-ego-lite | 2:status:--with-ego-lite) with_ego_lite=true ;;
    *) fail 'usage: bash deployment/collaboration.sh {plan|install|status} [--with-ego-lite]' ;;
esac

if [ "$action" != plan ]; then
    [ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] ||
        fail 'requires Apple silicon macOS'
    DEPLOY_SOURCE=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
    DEPLOY_PLATFORM=macos
    # shellcheck source=deployment/system.sh
    source "$DEPLOY_SOURCE/deployment/system.sh"
    account=$(native_account_value home) || fail 'cannot resolve the current account home'
    [ -n "$account" ] && [ "${HOME:-}" = "$account" ] && [ "${DEPLOY_HOME:-$HOME}" = "$account" ] &&
        [ -d "$account" ] && [ ! -L "$account" ] || fail 'requires the current account home'
    # shellcheck source=deployment/installer.sh
    source "$DEPLOY_SOURCE/deployment/installer.sh"
else
    printf '%s\n' 'Apple silicon macOS. Missing casks require Homebrew. No app launch or upgrades.'
fi

find_app() {
    local path
    for path in "$@"; do
        if [ -e "$path" ] || [ -L "$path" ]; then
            printf '%s' "$path"; return 0
        fi
    done
    return 1
}

verify_app() {
    local path=$1 info="$1/Contents/Info.plist" identifier exe binary
    [ -d "$path" ] && [ ! -L "$path" ] || return 1
    identifier=$(plutil -extract CFBundleIdentifier raw -o - "$info") || return 1
    [ "$identifier" = "$2" ] || [ "$identifier" = "${3:-$2}" ] || return 1
    codesign --verify --deep --strict "$path" || return 1
    codesign --verify "-R=anchor apple generic and identifier \"$identifier\"" "$path" || return 1
    exe=$(plutil -extract CFBundleExecutable raw -o - "$info") || return 1
    case "$exe" in '' | */*) return 1 ;; esac
    binary="$path/Contents/MacOS/$exe"
    [ -f "$binary" ] && [ -x "$binary" ] || return 1
    case "$(file -b "$binary")" in *Mach-O*arm64*) ;; *) return 1 ;; esac
}

verify_orca_cli() {
    local contents="$1/Contents" version cli output
    version=$(plutil -extract CFBundleShortVersionString raw -o - "$contents/Info.plist") || return 1
    cli="$contents/Resources/bin/orca"
    [ -f "$cli" ] && [ -x "$cli" ] && [ ! -L "$cli" ] || return 1
    output=$("$cli" --version 2>/dev/null) || return 1
    [[ $output =~ ^([Oo]rca(-ide)?[[:blank:]]+)?v?([0-9]+\.[0-9]+\.[0-9]+)$ ]] &&
        [ "${BASH_REMATCH[3]}" = "$version" ]
}

application() {
    local bundle=$1 provider=$2 path brew state=reused
    if [ "$action" = plan ]; then
        printf 'Verify or install %s via %s (%s)\n' "$bundle" "$provider" "$3"
        return
    fi
    local managed="$HOME/.local/share/dotfiles/orca/current/Orca.app"
    local paths=("$HOME/Applications/$bundle" "/Applications/$bundle")
    if [ "$bundle" = Orca.app ]; then paths=("$managed" "${paths[@]}"); fi
    if ! path=$(find_app "${paths[@]}"); then
        if [ "$action" = status ]; then
            pending "$bundle is missing"; return
        fi
        if [ "$bundle" = Orca.app ]; then
            bash "$DEPLOY_SOURCE/$provider" install || fail "cannot install $bundle"
        else
            brew=$(installer_homebrew) || fail "Homebrew is required for $bundle"
            HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_UPGRADE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 \
                "$brew" install --cask "$provider" || fail "cannot install $bundle"
        fi
        path=$(find_app "${paths[@]}") || fail "$bundle is still missing after installation"
        state=installed
    fi
    verify_app "$path" "$3" "${4:-}" 2>/dev/null ||
        fail "preserving $path. Check the app identity, signature and arm64 executable"
    if [ "$path" = "$managed" ]; then
        bash "$DEPLOY_SOURCE/$provider" status || fail 'check the managed Orca installation'
    elif [ "$bundle" = Orca.app ]; then
        verify_orca_cli "$path" || fail "preserving $path. Check the desktop version and bundled CLI"
    fi
    printf '%s %s\n' "$state" "$path"
    if [ "$bundle" = Orca.app ]; then printf 'Launch Orca manually with open %q\n' "$path"; fi
}

application magpie.app magpie com.yetone.magpie
application Orca.app deployment/orca.sh com.stablyai.orca
application ChatGPT.app chatgpt com.openai.codex
application Feishu.app feishu com.bytedance.lark com.electron.lark

if [ "$action" = plan ]; then
    printf '%s\n' 'Prepare the Ego Lite launcher, settings and companion skill.'
    if "$with_ego_lite"; then
        printf '%s\n' 'Install or reuse the Ego Lite GUI and check its bundled ego-browser.'
    else
        printf '%s\n' 'Add --with-ego-lite to include the GUI.'
    fi
    printf '%s\n' \
        'Reuse OpenCode or run bash bootstrap.sh --starter opencode.' \
        'Add orca-minimax.js for Orca structured chats. Preserve different files.' \
        'Check minimax-cn/DeepSeek-Flash on the existing local Magpie gateway.' \
        'Confirm sign-ins and Dot access separately. Windows remains the only receiver.'
    exit 0
fi

ego_lite() {
    local launcher="$HOME/.local/bin/dotfiles-ego-lite" path
    if [ "$action" = install ]; then
        bash "$DEPLOY_SOURCE/bootstrap.sh" --area ego-lite || fail 'cannot prepare Ego Lite support'
    fi
    for path in "$launcher" "$HOME/.config/dotfiles/ego-lite.json" \
        "$HOME/.local/lib/dotfiles/"{ego_lite,ego_native}.py \
        "$HOME"/{.agents,.claude,.minimax}/skills/ego-lite/SKILL.md; do
        if [ ! -f "$path" ]; then
            pending "Check Ego Lite support at $path and rerun install"
            return
        fi
        while [ "$path" != "$HOME" ]; do
            if [ -L "$path" ]; then
                pending "Review the linked Ego Lite path at $path"
                return
            fi
            path=${path%/*}
        done
    done
    if [ ! -x "$launcher" ]; then
        pending "Check execute permissions on $launcher"
    elif "$with_ego_lite"; then
        if ! "$launcher" "$action"; then
            if [ "$action" = install ]; then fail 'check Python, Ego Lite and its bundled ego-browser'; fi
            pending 'Check Python and Ego Lite. Use install --with-ego-lite to add a missing app.'
        fi
    else
        printf '%s\n' 'Ego Lite support files present. Use --with-ego-lite to include the GUI.'
    fi
}
ego_lite

opencode_path() {
    local path
    path=$(PATH="$HOME/.local/bin:$HOME/.bun/bin:$PATH" type -P opencode) || return 1
    [ -f "$path" ] && [ -x "$path" ] && printf '%s' "$path"
}

plugins="$HOME/.config/opencode/plugins"
target="$plugins/orca-minimax.js"
plugin="$DEPLOY_SOURCE/deployment/orca/orca-minimax.js"
for dir in "$HOME/.config" "$HOME/.config/opencode" "$plugins"; do
    if [ -L "$dir" ] || { [ -e "$dir" ] && [ ! -d "$dir" ]; }; then
        fail "preserving $dir"
    fi
done
if [ -L "$target" ] || [ -e "$target" ]; then
    if [ -L "$target" ] || [ ! -f "$target" ] || ! cmp -s "$plugin" "$target"; then
        fail "preserving $target. Review the local plugin before continuing"
    fi
fi

if client=$(opencode_path); then
    printf 'reused OpenCode %s\n' "$client"
elif [ "$action" = status ]; then
    pending 'OpenCode is missing'
else
    bash "$DEPLOY_SOURCE/bootstrap.sh" --starter opencode || fail 'OpenCode starter failed'
    client=$(opencode_path) || fail 'OpenCode is still missing after the starter'
    printf 'installed OpenCode %s\n' "$client"
fi

if ! listeners=$(lsof -nP -iTCP:3425 -sTCP:LISTEN -Fn 2>/dev/null | sed -n 's/^n//p') || [ -z "$listeners" ]; then
    pending 'Open Magpie, serve on 127.0.0.1:3425 and rerun install. The listener must be visible to lsof.'
    exit "$result"
fi
if [ "$listeners" != '127.0.0.1:3425' ]; then
    fail 'Check Magpie. Collaboration requires only 127.0.0.1:3425 on this port.'
fi

if [ -f "$target" ]; then
    printf 'reused %s\n' "$target"
elif [ "$action" = status ]; then
    pending "missing $target"
else
    mkdir -p "$plugins"
    temp=$(mktemp "$plugins/.orca-minimax.XXXXXXXX")
    trap 'rm -f "$temp"' EXIT
    cat "$plugin" >"$temp"
    if ! ln "$temp" "$target" || ! cmp -s "$plugin" "$target"; then
        fail "cannot publish $target"
    fi
    printf 'installed %s\n' "$target"
fi

if ! jq_bin=$(PATH="$HOME/.pixi/bin:$PATH" type -P jq); then
    pending 'jq is needed to verify the local MiniMax model catalog'
elif curl -q --noproxy '*' --fail --silent --max-time 5 --max-redirs 0 \
    --write-out '\n%{http_code}' http://127.0.0.1:3425/v1/models 2>/dev/null |
    "$jq_bin" -es '
        length == 2 and .[1] == 200 and (.[0].data |
            type == "array" and ([.[] | select(.id == "minimax-cn/DeepSeek-Flash")] |
                length == 1 and (.[0] |
                    .display_name == "DeepSeek V4.1 Flash 1214" and .tool_call == true and
                    (.reasoning_levels | type == "array" and index("max") != null))))
    ' >/dev/null 2>&1; then
    printf '%s\n' 'Local Magpie catalog lists MiniMax DeepSeek V4.1 Flash 1214 with tools and max effort.'
else
    pending 'Check the existing gateway on 127.0.0.1:3425, MiniMax China sign-in and DeepSeek-Flash with tools and max effort.'
fi
printf '%s\n' 'Sign-ins, Dot authorization and delivery are unverified. Windows remains the only receiver.'
exit "$result"
