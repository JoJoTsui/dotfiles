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
only=''
usage='usage: bash deployment/collaboration.sh {plan|install|status} [--with-ego-lite | --only {dot|ego-lite|tailscale}]'
case "$action" in plan | install | status) ;; *) fail "$usage" ;; esac
case "$#:${2:-}:${3:-}" in
    1::) ;;
    2:--with-ego-lite:) with_ego_lite=true ;;
    3:--only:dot | 3:--only:ego-lite | 3:--only:tailscale) only=$3 ;;
    *) fail "$usage" ;;
esac

if [ "$action" != plan ]; then
    DEPLOY_SOURCE=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
    # shellcheck source=deployment/profile.sh
    source "$DEPLOY_SOURCE/deployment/profile.sh"
    DEPLOY_PLATFORM=$(detect_platform)
    arch=$(uname -m)
    case "$DEPLOY_PLATFORM:$arch:$only" in
        macos:arm64:* | macos:x86_64:?* | linux:x86_64:tailscale | linux:aarch64:tailscale) ;;
        wsl:*:tailscale) fail 'use -Only tailscale on the Windows host' ;;
        *:*:tailscale) fail 'Tailscale requires a supported Mac or native x86_64 or arm64 Linux' ;;
        *) fail 'requires Apple silicon macOS for collaboration or a supported Mac for --only' ;;
    esac
    # shellcheck source=deployment/system.sh
    source "$DEPLOY_SOURCE/deployment/system.sh"
    account=$(native_account_value home) || fail 'cannot resolve the current account home'
    [ -n "$account" ] && [ "${HOME:-}" = "$account" ] && [ "${DEPLOY_HOME:-$HOME}" = "$account" ] &&
        [ -d "$account" ] && [ ! -L "$account" ] || fail 'requires the current account home'
    if [ "$DEPLOY_PLATFORM" = macos ]; then
        # shellcheck source=deployment/installer.sh
        source "$DEPLOY_SOURCE/deployment/installer.sh"
    fi
elif [ -z "$only" ]; then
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
    case "$(file -b "$binary")" in *Mach-O*"$arch"*) ;; *) return 1 ;; esac
    if [ "${path##*/}" = Tailscale.app ]; then
        [ "$exe" = Tailscale ] && [ ! -L "$binary" ] || return 1
        codesign --verify '-R=anchor apple and identifier "io.tailscale.ipn.macos" or (anchor apple generic and certificate leaf[subject.OU] = "W5364U7YZB")' "$path" || return 1
    fi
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
    if [ "$bundle" = Feishu.app ]; then paths+=("$HOME/Applications/Lark.app" /Applications/Lark.app); fi
    if ! path=$(find_app "${paths[@]}"); then
        if [ "$bundle" = Tailscale.app ] && { type -P tailscale || type -P tailscaled; } >/dev/null; then
            fail 'Found a separate Tailscale CLI or daemon. Review that installation before adding the Mac app.'
        fi
        if [ "$action" = status ]; then
            if [ -n "$only" ]; then
                pending "$bundle is missing. Run bash deployment/collaboration.sh install --only $only"
                exit "$result"
            fi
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
        fail "preserving $path. Check the app identity, signature and $arch executable"
    if [ "$path" = "$managed" ]; then
        bash "$DEPLOY_SOURCE/$provider" status || fail 'check the managed Orca installation'
    elif [ "$bundle" = Orca.app ]; then
        verify_orca_cli "$path" || fail "preserving $path. Check the desktop version and bundled CLI"
    fi
    printf '%s %s\n' "$state" "$path"
    if [ "$bundle" = Tailscale.app ]; then check_tailscale "$path/Contents/MacOS/Tailscale"; fi
    if [ "$bundle" = Orca.app ]; then printf 'Launch Orca manually with open %q\n' "$path"; fi
}

check_tailscale() {
    local state next
    local -a query probe
    probe=("$1" status --json --peers=false)
    if [ "$DEPLOY_PLATFORM" = macos ]; then
        # VPN approval can block the CLI. Stop only the child we started.
        # shellcheck disable=SC2016 # Perl owns the variables below.
        probe=(/usr/bin/perl -e '
            my $pid = fork // exit 1;
            if (!$pid) { exec @ARGV; exit 1 }
            $SIG{ALRM} = sub { kill "KILL", $pid };
            alarm 5;
            waitpid($pid, 0);
            exit($? != 0);
        ' "${probe[@]}")
        query=(plutil -extract BackendState raw -o - -)
        next='Open Tailscale, review the VPN and extension prompts, then sign in or reconnect and retry status.'
    else
        if type -P jq >/dev/null; then
            query=(jq -er '.BackendState | strings')
        elif type -P python3 >/dev/null; then
            query=(python3 -IS -c 'import json,sys; print(json.load(sys.stdin)["BackendState"])')
        else
            fail 'local Tailscale status requires jq or Python 3'
        fi
        next='Check tailscaled. For a new device, run sudo tailscale up in a private terminal and sign in.'
    fi
    if state=$(TAILSCALE_BE_CLI=1 "${probe[@]}" 2>/dev/null |
        "${query[@]}" 2>/dev/null) && [ "$state" = Running ]; then
        printf '%s\n' 'Tailscale is Running.'
    else
        pending "$next"
    fi
}

linux_tailscale() {
    local cli
    local -a package
    if ! cli=$(type -P tailscale); then
        if [ "$action" = status ]; then
            pending 'Tailscale is missing. Run install --only tailscale.'
            return
        fi
        if [ -x /usr/bin/apt-get ]; then
            package=(/usr/bin/apt-get install --no-upgrade tailscale)
        elif [ -x /usr/bin/dnf ]; then
            package=(/usr/bin/dnf install tailscale)
        elif [ -x /usr/bin/pacman ]; then
            package=(/usr/bin/pacman -S --needed tailscale)
        else
            fail 'install the native package from https://tailscale.com/docs/install/linux and rerun status'
        fi
        system_admin "${package[@]}" ||
            fail 'check configured package sources at https://pkgs.tailscale.com/stable/ before retrying'
        cli=$(type -P tailscale) || fail 'package installation did not provide the Tailscale CLI'
    fi
    check_tailscale "$cli"
}

chatgpt_desktop() {
    application ChatGPT.app chatgpt com.openai.codex
}

ego_lite() {
    local include_gui=$1
    if [ "$action" = plan ]; then
        printf '%s\n' 'Prepare the Ego Lite launcher, settings and companion skill.'
        if "$include_gui"; then
            printf '%s\n' 'Install or reuse the Ego Lite GUI and check its bundled ego-browser.'
        else
            printf '%s\n' 'Add --with-ego-lite to include the GUI.'
        fi
        return
    fi
    local launcher="$HOME/.local/bin/dotfiles-ego-lite" path retry
    if [ "$action" = install ]; then
        bash "$DEPLOY_SOURCE/bootstrap.sh" --area ego-lite || fail 'cannot prepare Ego Lite support'
    fi
    for path in "$launcher" "$HOME/.config/dotfiles/ego-lite.json" \
        "$HOME/.local/lib/dotfiles/"{ego_lite,ego_native}.py \
        "$HOME"/{.agents,.claude,.minimax}/skills/ego-lite/SKILL.md; do
        if [ ! -f "$path" ]; then
            retry='bash bootstrap.sh --area ego-lite'
            if "$include_gui"; then retry='bash deployment/collaboration.sh install --only ego-lite'; fi
            pending "Missing Ego Lite support at $path. Run $retry"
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
    elif "$include_gui"; then
        if ! "$launcher" "$action"; then
            if [ "$action" = install ]; then fail 'check Python, Ego Lite and its bundled ego-browser'; fi
            pending 'Check Python and Ego Lite. Use install --only ego-lite to add a missing app.'
        fi
    else
        printf '%s\n' 'Ego Lite support files present. Use --with-ego-lite to include the GUI.'
    fi
}

case "$only" in
    dot)
        chatgpt_desktop
        printf '%s\n' 'Open ChatGPT and sign in. In your Dot profile, choose Computers > Your computer > Allow access.' \
            'Review and confirm access on this Mac. Keep ChatGPT open. Dot access remains unverified by this command.'
        exit "$result"
        ;;
    ego-lite)
        ego_lite true
        exit "$result"
        ;;
    tailscale)
        if [ "$action" = plan ]; then
            printf '%s\n' 'macOS: reuse the signed app or install the tailscale-app Homebrew cask.' \
                'Native Linux: reuse the CLI or install tailscale with apt, dnf or pacman from configured sources.' \
                'Installation may require administrator approval. Check local status. Sign in yourself.'
        elif [ "$DEPLOY_PLATFORM" = linux ]; then
            linux_tailscale
        else
            application Tailscale.app tailscale-app io.tailscale.ipn.macsys io.tailscale.ipn.macos
        fi
        exit "$result"
        ;;
esac

application magpie.app magpie com.yetone.magpie
application Orca.app deployment/orca.sh com.stablyai.orca
chatgpt_desktop
application Feishu.app feishu com.bytedance.lark com.electron.lark
ego_lite "$with_ego_lite"

if [ "$action" = plan ]; then
    printf '%s\n' \
        'Reuse OpenCode or run bash bootstrap.sh --starter opencode.' \
        'Add orca-minimax.js for Orca structured chats. Preserve different files.' \
        'Check minimax-cn/DeepSeek-Flash on the existing local Magpie gateway.' \
        'Confirm sign-ins and Dot access separately. Windows remains the only receiver.'
    exit 0
fi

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
