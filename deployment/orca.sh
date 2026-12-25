#!/usr/bin/env bash
# Standalone user install. Ordinary dotfiles apply never starts a runtime.
set -euo pipefail

fail() { printf 'dotfiles: orca: %s\n' "$*" >&2; exit 1; }
DEPLOY_SOURCE=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
DEPLOY_HOME=${DEPLOY_HOME:-${HOME:?}}
case "$DEPLOY_HOME" in /*) ;; *) fail 'use an absolute account home' ;; esac
[ "$DEPLOY_HOME" != / ] && [ -d "$DEPLOY_HOME" ] || fail 'invalid home'
# shellcheck source=deployment/releases.sh
source "$DEPLOY_SOURCE/deployment/releases.sh"
RELEASE_CATALOG="$DEPLOY_SOURCE/deployment/orca/releases.tsv"
action=${1:-install}
case "$action" in
    status|install) ;;
    update) RELEASE_UPDATE=all ;;
    *) fail 'usage: orca.sh {install|update|status}' ;;
esac
[ "$#" -le 1 ] || fail 'unexpected arguments'
platform=''
case "$(uname -s)" in
    Linux)
        case "$(uname -r)" in
            *[Mm][Ii][Cc][Rr][Oo][Ss][Oo][Ff][Tt]*) platform=wsl ;;
            *) if [ -n "${WSL_DISTRO_NAME:-}${WSL_INTEROP:-}" ]; then platform=wsl; else platform=linux; fi ;;
        esac ;;
    Darwin) platform=macos ;;
    *) fail 'use x64 Linux, Apple silicon macOS, or deployment/orca.ps1 for x64 Windows' ;;
esac
case "$platform" in
    wsl)
        launcher="$DEPLOY_HOME/.local/bin/orca-ide"
        bridge="$DEPLOY_HOME/.local/share/orca/orca-wsl-bridge.ps1"
        [ "$action" = status ] ||
            fail 'WSL uses the Orca desktop WSL CLI bridge; register it in Orca Settings -> General -> Orca CLI'
        [ -f "$launcher" ] && [ ! -L "$launcher" ] && [ -x "$launcher" ] ||
            fail "WSL CLI is not registered at $launcher; register it from Orca Settings -> General -> Orca CLI"
        [ -f "$bridge" ] && [ ! -L "$bridge" ] ||
            fail "WSL CLI bridge is missing at $bridge; register it from Orca Settings -> General -> Orca CLI"
        grep -Fxq '# Orca managed WSL CLI launcher' "$launcher" ||
            fail "preserving unmanaged $launcher"
        grep -Fxq '# Orca managed WSL CLI PowerShell bridge' "$bridge" ||
            fail "preserving unmanaged $bridge"
        printf 'orca wsl-cli (%s)\n' "$launcher"
        exit 0
        ;;
    linux) DEPLOY_PLATFORM=linux; command_name=orca-ide; entry=bin/orca-ide ;;
    macos) DEPLOY_PLATFORM=macos; command_name=orca; entry=Orca.app/Contents/Resources/bin/orca ;;
    *) fail 'use x64 Linux, Apple silicon macOS, or deployment/orca.ps1 for x64 Windows' ;;
esac
component=orca
DEPLOY_ARCH=$(uname -m)
target=$(release_target)
validate_release_catalog "$RELEASE_CATALOG"
release_row "$component" "$target" || fail "unsupported target $target"
root="$DEPLOY_HOME/.local/share/dotfiles/$component"
payload="$root/current"
launcher="$DEPLOY_HOME/.local/bin/$command_name"
marker='# Managed by dotfiles Orca installer.'
release_require_regular_destination "$launcher" "$DEPLOY_HOME"
release_require_regular_destination "$root/.publish.flock" "$DEPLOY_HOME"
[ ! -L "$payload" ] || fail 'the installation is a symlink'
if [ -e "$launcher" ]; then
    grep -Fxq "$marker" "$launcher" || fail "preserving unmanaged $launcher"
fi

verify_sha256() {
    [ "$(release_sha256 "$1")" = "$2" ] || fail 'publisher SHA-256 mismatch'
}

probe() {
    local exe=$1 diagnostic
    [ -x "$exe" ] && [ ! -L "$exe" ] || return 1
    diagnostic=$("$exe" --version) || return 1
    release_probe_matches "$2" "$diagnostic" "$RELEASE_ROW_PROBE" ||
        { printf 'Unexpected Orca CLI version: %.100s\n' "$diagnostic" >&2; return 1; }
    "$exe" serve --help >/dev/null
}

write_launcher() {
    local temp
    mkdir -p "${launcher%/*}"
    temp=$(mktemp "$launcher.XXXXXX")
    # Generate a fixed home-relative path. No user-supplied path becomes shell code.
    {
        printf '#!/bin/sh\n%s\n' "$marker"
        printf 'exec "%s/.local/share/dotfiles/%s/current/%s" "$@"\n' "\$HOME" "$component" "$entry"
    } >"$temp"
    chmod 755 "$temp"
    mv -f "$temp" "$launcher"
}

scratch='' mounted='' accepted=false published=false
cleanup() {
    if [ -n "$mounted" ]; then hdiutil detach "$mounted" >/dev/null || :; fi
    if ! $accepted && [ -n "$scratch" ]; then
        if $published; then mv "$payload" "$scratch/rejected" || return 1; fi
        if [ -d "$scratch/previous" ]; then mv "$scratch/previous" "$payload" || return 1; fi
    fi
    [ -z "$scratch" ] || rm -rf -- "$scratch"
    release_lock_release "$root/.publish"
}

if [ "$action" != status ]; then
    release_state_dir >/dev/null
    mkdir -p "$root"
    release_lock_acquire "$root/.publish" 5 || fail 'another installation is publishing'
    trap cleanup EXIT
    trap 'exit 1' HUP INT TERM
fi

release_record_read "$component" "$target"
occupied=0 live=0
if [ -e "$payload" ]; then
    occupied=1
    $RELEASE_RECORD_FOUND && [ -d "$payload" ] || fail "preserving unmanaged $payload"
    if [ -f "$payload/$entry" ] && [ ! -L "$payload/$entry" ] &&
        [ "$(release_sha256 "$payload/$entry")" = "$RELEASE_RECORD_LEAF" ] &&
        probe "$payload/$entry" "$RELEASE_RECORD_VERSION"; then live=1; fi
fi
if [ "$action" = status ]; then
    [ "$live" = 1 ] && [ -x "$launcher" ] || fail 'installation is missing or unhealthy'
    printf '%s %s (%s)\n' "$component" "$RELEASE_RECORD_VERSION" "$launcher"
    exit 0
fi

release_plan "$component" "$live" "$RELEASE_RECORD_VERSION" "$live" "$occupied"
case "$RELEASE_STATUS" in
    reuse) write_launcher; printf 'Reusing %s %s\n' "$component" "$RELEASE_VERSION"; exit 0 ;;
    cold|update|repair) ;;
    *) fail "$RELEASE_REASON" ;;
esac
scratch=$(mktemp -d "$root/.staging.XXXXXXXX")
archive="$scratch/${RELEASE_ARTIFACT##*/}"
if [ "$RELEASE_STATUS" = repair ]; then
    release_download "$RELEASE_ARTIFACT" "$archive"
    release_verify_recorded "$RELEASE_EVIDENCE" "$archive"
    evidence=$RELEASE_EVIDENCE
else
    RELEASE_RESOLVED_TAG="v$RELEASE_VERSION"
    release_verify_download "$RELEASE_EVIDENCE_TEMPLATE" "$RELEASE_VERSION" "$RELEASE_VERSION" \
        "$RELEASE_TOKEN" "$RELEASE_ARTIFACT" "$archive" >/dev/null ||
        fail "cannot verify $component $RELEASE_VERSION"
    evidence=$(release_evidence_label sha256 "$RELEASE_DIGEST" "$RELEASE_ARTIFACT")
fi

candidate="$scratch/candidate"
mkdir "$candidate"
case "$DEPLOY_PLATFORM" in
    linux) tar -xzf "$archive" -C "$candidate" --strip-components=1 ;;
    macos)
        mkdir "$scratch/mount"
        hdiutil attach -readonly -nobrowse -mountpoint "$scratch/mount" "$archive" >/dev/null
        mounted="$scratch/mount"
        ditto "$mounted/Orca.app" "$candidate/Orca.app"
        hdiutil detach "$mounted" >/dev/null
        mounted=''
        codesign --verify --deep --strict "$candidate/Orca.app"
        ;;
esac
probe "$candidate/$entry" "$RELEASE_VERSION" || fail 'candidate probe failed'
leaf=$(release_sha256 "$candidate/$entry")
if [ -d "$payload" ]; then mv "$payload" "$scratch/previous"; fi
mv "$candidate" "$payload"
published=true
probe "$payload/$entry" "$RELEASE_VERSION" || fail 'installed probe failed'
release_accept "$component" "$RELEASE_ROW_PROVIDER" "$target" "$RELEASE_VERSION" \
    "$RELEASE_ARTIFACT" "$evidence" "$RELEASE_VERSION" "$leaf"
accepted=true
write_launcher
printf 'Installed %s %s (%s)\n' "$component" "$RELEASE_VERSION" "$launcher"
