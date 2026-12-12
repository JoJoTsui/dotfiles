# Profile selection; no filesystem mutation, package installation, or auth.
# Sourced by bootstrap.sh; keep compatible with the system Bash 3.2 on macOS.
# shellcheck disable=SC2034 # Variables are the sourced bootstrap adapter contract.

parse_profile() {
    case "$1" in
        t9k) PROFILE_PLATFORM=linux; PROFILE_ROLE=remote-compute ;;
        linux-workstation|linux-remote-compute|macos-workstation|macos-remote-compute|wsl-workstation|wsl-remote-compute|windows-workstation|windows-remote-compute)
            PROFILE_PLATFORM=${1%%-*}; PROFILE_ROLE=${1#*-} ;;
        *) fail "invalid profile '$1'; use <linux|macos|wsl|windows>-<workstation|remote-compute> or t9k" ;;
    esac
}

parse_class() {
    case "$1" in
        t9k) parse_profile t9k ;;
        linux) parse_profile linux-workstation ;;
        win) parse_profile windows-workstation ;;
        *) fail "invalid legacy class '$1'; use t9k, linux, or win" ;;
    esac
}

detect_platform() {
    case "$(uname -s)" in
        Linux)
            if [ -n "${WSL_DISTRO_NAME:-}${WSL_INTEROP:-}" ] || [[ "$(uname -r)" = *[Mm]icrosoft* ]]; then
                printf 'wsl'
            else
                printf 'linux'
            fi ;;
        Darwin) printf 'macos' ;;
        MINGW*|MSYS*|CYGWIN*) printf 'windows' ;;
        *) fail 'cannot detect platform; select --platform explicitly' ;;
    esac
}

resolve_profile() {
    local preset=''
    DEPLOY_PLATFORM=''
    DEPLOY_ROLE=workstation
    # A CLI preset owns both dimensions. Component flags only suppress the
    # inherited dimension they replace; unresolved environment conflicts fail.
    if [ -z "$CLI_CLASS$CLI_PROFILE" ] && { [ -z "$CLI_PLATFORM" ] || [ -z "$CLI_ROLE" ]; }; then
        if [ -n "${DOTFILES_CLASS:-}" ]; then
            parse_class "$DOTFILES_CLASS"
            preset=$DOTFILES_CLASS
            DEPLOY_PLATFORM=$PROFILE_PLATFORM; DEPLOY_ROLE=$PROFILE_ROLE
        fi
        if [ -n "${DOTFILES_PROFILE:-}" ]; then
            parse_profile "$DOTFILES_PROFILE"
            preset=$DOTFILES_PROFILE
            if [ -n "${DOTFILES_CLASS:-}" ] &&
                [[ ( -z "$CLI_PLATFORM" && "$DEPLOY_PLATFORM" != "$PROFILE_PLATFORM" ) ||
                   ( -z "$CLI_ROLE" && "$DEPLOY_ROLE" != "$PROFILE_ROLE" ) ]]; then
                fail 'conflicting DOTFILES_PROFILE and DOTFILES_CLASS'
            fi
            DEPLOY_PLATFORM=$PROFILE_PLATFORM; DEPLOY_ROLE=$PROFILE_ROLE
        fi
    fi
    DEPLOY_PLATFORM="${DOTFILES_PLATFORM:-$DEPLOY_PLATFORM}"
    DEPLOY_ROLE="${DOTFILES_ROLE:-$DEPLOY_ROLE}"
    if [ -n "$CLI_CLASS" ]; then
        parse_class "$CLI_CLASS"
        preset=$CLI_CLASS
        DEPLOY_PLATFORM=$PROFILE_PLATFORM; DEPLOY_ROLE=$PROFILE_ROLE
    fi
    if [ -n "$CLI_PROFILE" ]; then
        parse_profile "$CLI_PROFILE"
        if [ -n "$CLI_CLASS" ] && [ "$DEPLOY_PLATFORM-$DEPLOY_ROLE" != "$PROFILE_PLATFORM-$PROFILE_ROLE" ]; then
            fail 'conflicting --profile and --class'
        fi
        DEPLOY_PLATFORM=$PROFILE_PLATFORM; DEPLOY_ROLE=$PROFILE_ROLE
        preset=$CLI_PROFILE
    fi
    if [ -n "$CLI_CLASS$CLI_PROFILE" ]; then
        [ -z "$CLI_PLATFORM" ] || [ "$CLI_PLATFORM" = "$DEPLOY_PLATFORM" ] || fail 'conflicting platform and profile/class selections'
        [ -z "$CLI_ROLE" ] || [ "$CLI_ROLE" = "$DEPLOY_ROLE" ] || fail 'conflicting role and profile/class selections'
    fi
    DEPLOY_PLATFORM="${CLI_PLATFORM:-$DEPLOY_PLATFORM}"
    DEPLOY_ROLE="${CLI_ROLE:-$DEPLOY_ROLE}"
    if [ -z "$DEPLOY_PLATFORM" ]; then DEPLOY_PLATFORM="$(detect_platform)"; fi
    case "$DEPLOY_PLATFORM" in linux|macos|wsl|windows) ;; *) fail "invalid platform '$DEPLOY_PLATFORM'" ;; esac
    case "$DEPLOY_ROLE" in workstation|remote-compute) ;; *) fail "invalid role '$DEPLOY_ROLE'" ;; esac
    DEPLOY_ARCH="${CLI_ARCH:-${DOTFILES_ARCH:-$(uname -m)}}"
    case "$DEPLOY_ARCH" in
        x86_64|amd64) DEPLOY_ARCH=x86_64 ;;
        arm64|aarch64) DEPLOY_ARCH=aarch64 ;;
        *) fail "unsupported architecture '$DEPLOY_ARCH'" ;;
    esac
    [ "$DEPLOY_PLATFORM-$DEPLOY_ARCH" != windows-aarch64 ] || fail 'Windows ARM is outside the supported architecture matrix'
    DEPLOY_PROFILE="$DEPLOY_PLATFORM-$DEPLOY_ROLE"
    DEPLOY_T9K_JOBS=0
    if [ "$DEPLOY_PROFILE" = linux-remote-compute ] && [[ "$preset" = t9k || "$CLI_CLASS" = t9k ]]; then
        DEPLOY_T9K_JOBS=1
    fi
    DEPLOY_MIRROR=${DOTFILES_MIRROR:-tuna}
    case "$DEPLOY_MIRROR" in tuna|upstream) ;; *) fail 'invalid DOTFILES_MIRROR; use tuna or upstream' ;; esac
    case "$DEPLOY_PROFILE" in
        linux-remote-compute) DEPLOY_CLASS=t9k ;;
        windows-*) DEPLOY_CLASS=win ;;
        *) DEPLOY_CLASS=linux ;;
    esac
}

# Cold bootstrap has no TOML runtime. Read only public scalar rows in the
# selected tables. Never evaluate the catalog or pass device values to awk.
resolve_mirror_environment() {
    DEPLOY_MIRROR_ENV=$(awk -v profile="[mirrors.$DEPLOY_MIRROR]" '
        { sub(/\r$/, "") }
        /^\[/ { section = $0; next }
        /^#/ || !NF { next }
        section == "[mirrorEnv]" {
            if ($0 !~ /^[A-Z][A-Z0-9_]* = "[a-zA-Z]+"$/ || $1 in keys) exit 1
            keys[$1] = substr($3, 2, length($3)-2)
        }
        section == profile && $3 ~ /^"https:\/\// {
            if ($0 !~ /^[a-zA-Z]+ = "https:\/\/[a-zA-Z0-9.,:\/_-]+"$/ || $1 in urls) exit 1
            urls[$1] = substr($3, 2, length($3)-2)
        }
        END {
            if (!(keys["DOTFILES_NPM_REGISTRY"] in urls) || !(keys["RUSTUP_UPDATE_ROOT"] in urls)) exit 1
            for (name in keys) if (keys[name] in urls) print name, urls[keys[name]]
        }
    ' "$DEPLOY_SOURCE/.chezmoidata.toml") || fail 'invalid mirror environment catalog'
}

apply_mirror_environment() {
    local name endpoint
    DEPLOY_NPM_MIRROR=''
    DEPLOY_RUSTUP_MIRROR=''
    while read -r name endpoint; do
        if [ "$DEPLOY_MIRROR" = tuna ]; then
            case "$name" in
                DOTFILES_NPM_REGISTRY) DEPLOY_NPM_MIRROR=$endpoint ;;
                RUSTUP_UPDATE_ROOT) DEPLOY_RUSTUP_MIRROR=$endpoint ;;
            esac
        fi
        if [ -z "${!name:-}" ]; then export "$name=$endpoint"; fi
    done <<< "$DEPLOY_MIRROR_ENV"
}
