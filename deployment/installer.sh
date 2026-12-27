# Installer-owned candidates include Homebrew formulas and casks.
# Homebrew is adopted from the device; this
# deployment never installs it, and a device without it falls through to the
# next installer in the order.
# shellcheck shell=bash
# shellcheck disable=SC2034 # Public bootstrap adapter data.
# The device override reader is a dependency of the version floors below.
source "$DEPLOY_SOURCE/deployment/overrides.sh"

INSTALLER_CATALOG="$DEPLOY_SOURCE/deployment/installer-tools.tsv"
DEPLOY_INSTALLER_TOOLS=()
# Commands a selected agent exposes. The agent launcher stays primary, so
# common exposure leaves these names alone; agents.sh fills this in.
DEPLOY_AGENT_TOOLS=()

installer_selected() {
    [ "$1" = common ] || bundle_selected "$1"
}

installer_tool_matches() {
    [ "$1" = all ] || { case ",$1," in *",$DEPLOY_PLATFORM,"*) return 0 ;; *) return 1 ;; esac; }
}

# The Homebrew the device already has. The deployment adopts the Homebrew the
# device's PATH resolves; it never installs Homebrew itself.
installer_homebrew() {
    local candidate
    for candidate in "${DOTFILES_HOMEBREW_BIN:-}" "$(command -v brew 2>/dev/null || true)"; do
        [ -n "$candidate" ] || continue
        [ -x "$candidate" ] || continue
        printf '%s' "$candidate"
        return 0
    done
    return 1
}

# Version floors are compared numerically, major to minor to patch.
installer_version_at_least() {
    # Catalog validation only needs syntax, and runs once per tool on every plan.
    local pattern='^[0-9]+(\.[0-9]+)*(_[0-9]+)?$'
    if [ "$1" = "$2" ]; then
        [[ $1 =~ $pattern ]]
        return
    fi
    awk -v have="$1" -v want="$2" 'BEGIN {
        sub(/_[0-9]+$/, "", have)
        sub(/_[0-9]+$/, "", want)
        if (have !~ /^[0-9]+(\.[0-9]+)*$/ || want !~ /^[0-9]+(\.[0-9]+)*$/) exit 1
        split(have, h, "."); split(want, w, ".")
        for (i = 1; i <= 3; i++) {
            if (h[i] + 0 > w[i] + 0) exit 0
            if (h[i] + 0 < w[i] + 0) exit 1
        }
        exit 0
    }'
}

installer_tool_version() {
    local brew=$1 kind=$2 package=$3 listing version newest=''
    case "$kind" in
        cask) listing=$("$brew" list --cask --versions "$package" 2>/dev/null) || return 1 ;;
        formula) listing=$("$brew" list --versions "$package" 2>/dev/null) || return 1 ;;
        *) return 1 ;;
    esac
    [ -n "$listing" ] || return 1
    for version in ${listing#* }; do
        if [ -z "$newest" ] || installer_version_at_least "$version" "$newest"; then newest=$version; fi
    done
    [ -n "$newest" ] || return 1
    printf '%s' "$newest"
}

validate_installer_catalog() {
    local catalog=$1 name installer kind package minimum bundle platforms seen=''
    [ -f "$catalog" ] || fail 'installer catalog is missing'
    [ ! -L "$catalog" ] || fail 'installer catalog is a symlink'
    while IFS=$'|\r' read -r name installer kind package minimum bundle platforms; do
        case "$name" in ''|\#*) continue ;; esac
        case ",$seen," in *",$name,"*) fail "duplicate installer catalog entry: $name" ;; esac
        seen="$seen$name,"
        case "$installer" in homebrew) ;; *) fail "unsupported installer for $name: $installer" ;; esac
        case "$kind" in formula|cask) ;; *) fail "unsupported installer package kind for $name: $kind" ;; esac
        installer_version_at_least "$minimum" "$minimum" || fail "invalid minimum version for $name: $minimum"
        case "$bundle" in ''|\#*) fail "installer catalog entry needs a bundle: $name" ;; esac
        case "$platforms" in ''|*[!a-z0-9,]*) fail "invalid installer platforms for $name: $platforms" ;; esac
        if [ "$bundle" = common ]; then
            [ "$kind" = formula ] || fail "common installer needs a formula: $name"
            installer_common_mappings "$name" >/dev/null || fail "unknown common installer environment: $name"
        fi
    done < "$catalog"
}

print_installer_tools() {
    local name installer kind package minimum bundle platforms separator='' override
    if [ "${DEPLOY_APPLY_ONLY:-false}" = true ] || [ "${DEPLOY_AGENTS_ONLY:-false}" = true ]; then
        printf '[]'
        return
    fi
    printf '['
    while IFS=$'|\r' read -r name installer kind package minimum bundle platforms; do
        case "$name" in ''|\#*) continue ;; esac
        installer_selected "$bundle" || continue
        if [ "$bundle" = common ] && ! common_environment_enabled "$name"; then continue; fi
        installer_tool_matches "$platforms" || continue
        # A device override raises the floor the device accepts.
        override_lookup cli "$name" override
        if [ -n "$override" ]; then minimum=$override; fi
        printf '%s{"name":' "$separator"; json_string "$name"
        printf ',"installer":'; json_string "$installer"
        printf ',"kind":'; json_string "$kind"
        printf ',"package":'; json_string "$package"
        printf ',"minimum":'; json_string "$minimum"
        printf ',"bundle":'; json_string "$bundle"
        printf '}'; separator=,
    done < "$INSTALLER_CATALOG"
    printf ']'
}

# A Homebrew install writes into the Homebrew prefix, and a cask writes an
# application bundle into /Applications. Both are outside the home, so the
# account check keeps them on a real device instead of a simulated one.
installer_real_account_home() {
    local actual_platform account_home
    actual_platform="$(PATH=/usr/bin:/bin detect_platform 2>/dev/null)" || return 1
    [ "$DEPLOY_PLATFORM" = "$actual_platform" ] || return 1
    account_home="$(native_account_value home 2>/dev/null)" || return 1
    [ -n "$account_home" ] && [ "$DEPLOY_HOME" = "$account_home" ]
}

# Device commands may be reused only for native execution. Foreign rendering
# and cross-architecture deployments keep their own Pixi environments.
installer_native_target() {
    [ "$DEPLOY_PLATFORM" = "$(PATH=/usr/bin:/bin detect_platform)" ] || return 1
    local arch
    arch=$(uname -m)
    [ "$arch" != arm64 ] || arch=aarch64
    [ -z "${DEPLOY_ARCH:-}" ] || [ "$DEPLOY_ARCH" = "$arch" ]
}

installer_common_mappings() {
    local environment specifications mappings targets t9k bundle enabled agent_tool
    while IFS=$'|\r' read -r environment specifications mappings targets t9k bundle enabled agent_tool; do
        [ "$environment" != "$1" ] || { printf '%s' "$mappings"; return 0; }
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    return 1
}

installer_common_minimum() {
    local name installer kind package minimum bundle platforms override
    while IFS=$'|\r' read -r name installer kind package minimum bundle platforms; do
        if [ "$name" = "$1" ] && [ "$bundle" = common ]; then
            # A device override raises the floor the device accepts.
            override_lookup cli "$1" override
            if [ -n "$override" ]; then printf '%s' "$override"; else printf '%s' "$minimum"; fi
            return 0
        fi
    done < "$INSTALLER_CATALOG"
    fail "missing common installer floor: $1"
}

installer_command_version() {
    local diagnostic
    diagnostic=$("$1" --version 2>/dev/null) || return 1
    printf '%s\n' "$diagnostic" | sed -nE 's/^[^0-9]*([0-9]+(\.[0-9]+)*).*/\1/p' | head -n 1
}

# Atuin's history importer is verified against one storage schema. Its exact
# version remains owned by the common catalog; other providers keep floors.
installer_common_version_compatible() {
    local name=$1 version=$2 minimum=$3 command=$4 diagnostic pin
    if [ "$name" = atuin ]; then
        pin=$(common_package_pin atuin)
        [ "$version" = "$pin" ] || return 1
        # The generic parser drops suffixes. Check the actual diagnostic too,
        # using the same `atuin <pin>` fields required by the importer.
        diagnostic=$("$command" --version 2>/dev/null) || return 1
        printf '%s\n' "$diagnostic" | awk -v pin="$pin" 'NF { exit !($1 == "atuin" && $2 == pin) }'
    else
        installer_version_at_least "$version" "$minimum"
    fi
}

installer_owned_launcher() {
    local header
    header=$(LC_ALL=C head -c 80 "$1" 2>/dev/null) || return 1
    # The agent launcher is managed too: a command an agent owns keeps the
    # agent's launcher primary, and a deselected agent's launcher is replaced
    # rather than reported as a device file.
    case $header in
        *'# Managed by dotfiles common installer.'*|*'# Managed by dotfiles;'*) return 0 ;;
    esac
    return 1
}

# Whether a selected agent exposes this command. agents.sh records the
# commands of the selected provider, so common exposure does not shadow them.
installer_agent_owns_command() {
    local command=$1 owned
    for owned in ${DEPLOY_AGENT_TOOLS[@]+"${DEPLOY_AGENT_TOOLS[@]}"}; do
        [ "$owned" = "$command" ] && return 0
    done
    return 1
}

# Resolve every exposure together. Formula libexec/bin contains Python's
# unversioned commands and may also contain npm/npx.
installer_common_paths() {
    local mappings=$1 prefix=$2 mapping command target primary='' pip_version directory candidate
    local search_paths=()
    local saved_ifs=$IFS
    INSTALLER_COMMANDS=()
    INSTALLER_PATHS=()
    IFS=,
    for mapping in $mappings; do
        command=${mapping%%=*}
        if [ -n "$prefix" ]; then
            target="$prefix/bin/${mapping#*=}"
            [ -x "$target" ] || target="$prefix/libexec/bin/${mapping#*=}"
        else
            # Bootstrap prepends managed launchers. Continue past them to the
            # device provider instead of treating reapply as a missing command.
            target=''
            IFS=: read -r -a search_paths <<< "$PATH"
            for directory in "${search_paths[@]}"; do
                case "$directory" in /*) ;; *) continue ;; esac
                candidate="$directory/${mapping#*=}"
                case "$candidate" in "$PIXI_HOME/bin/"*) continue ;; esac
                [ -f "$candidate" ] && [ -x "$candidate" ] || continue
                if installer_owned_launcher "$candidate"; then continue; fi
                target=$candidate
                break
            done
            [ -n "$target" ] || { IFS=$saved_ifs; return 1; }
            if [ -n "$primary" ] && [ "$(dirname "$target")" != "$(dirname "$primary")" ]; then
                IFS=$saved_ifs; return 1
            fi
        fi
        case "$target" in /*) ;; *) IFS=$saved_ifs; return 1 ;; esac
        [ -x "$target" ] || { IFS=$saved_ifs; return 1; }
        INSTALLER_COMMANDS+=("$command")
        INSTALLER_PATHS+=("$target")
        [ -n "$primary" ] || primary=$target
        # Python's group includes a separately pinned pip dependency.
        if [ "$command" = pip ]; then
            pip_version=$(installer_command_version "$target") || { IFS=$saved_ifs; return 1; }
            installer_version_at_least "$pip_version" "$(common_package_pin pip)" || { IFS=$saved_ifs; return 1; }
        fi
    done
    IFS=$saved_ifs
    INSTALLER_VERSION=$(installer_command_version "$primary")
    [ -n "$INSTALLER_VERSION" ]
}

installer_common_launcher() {
    local command=$1 target=$2 destination="$HOME/.local/bin/$1" temporary quoted script mode
    [ "$destination" != "$target" ] || return 0
    [ ! -L "$destination" ] || fail "common launcher is a symlink: $destination"
    quoted=${target//\'/\'\\\'\'}
    printf -v script '#!/bin/sh\n# Managed by dotfiles common installer.\nexec '\''%s'\'' "$@"' "$quoted"
    if [ -e "$destination" ]; then
        # The here-string supplies the launcher's final newline. Compare all
        # bytes and permissions before leaving an existing launcher in place.
        if [ -f "$destination" ] && cmp -s "$destination" - <<< "$script"; then
            case "$OSTYPE" in
                darwin*) mode=$(/usr/bin/stat -f %Lp "$destination") || mode='' ;;
                *) mode=$(stat -c %a "$destination") || mode='' ;;
            esac
            [ "$mode" != 755 ] || return 0
        fi
        installer_owned_launcher "$destination" || fail "common launcher would replace a device file: $destination"
    fi
    temporary=$(mktemp "$HOME/.local/bin/.common.XXXXXX")
    if ! { printf '%s\n' "$script" > "$temporary" &&
        chmod 755 "$temporary" && mv -f "$temporary" "$destination"; }; then
        rm -f "$temporary"
        fail "cannot expose common command: $command"
    fi
}

installer_resolve_common() {
    local name=$1 package=$2 minimum=$3 brew prefix mappings index
    installer_native_target || return 1
    mappings=$(installer_common_mappings "$name") || return 1
    INSTALLER_PROVIDER=adopted
    if ! installer_common_paths "$mappings" '' ||
        ! installer_common_version_compatible "$name" "$INSTALLER_VERSION" "$minimum" "${INSTALLER_PATHS[0]}"; then
        brew=$(installer_homebrew) || return 1
        INSTALLER_PROVIDER=homebrew
        if ! installer_tool_version "$brew" formula "$package" >/dev/null; then
            installer_real_account_home || return 1
            installer_install "$brew" formula "$package" || return 1
        fi
        prefix=$("$brew" --prefix "$package") || return 1
        installer_common_paths "$mappings" "$prefix" || return 1
        installer_common_version_compatible "$name" "$INSTALLER_VERSION" "$minimum" "${INSTALLER_PATHS[0]}" || return 1
    fi
    for ((index=0; index<${#INSTALLER_COMMANDS[@]}; index++)); do
        installer_common_launcher "${INSTALLER_COMMANDS[$index]}" "${INSTALLER_PATHS[$index]}"
    done
}

# Retire launchers this installer wrote for commands the catalog no longer
# exposes (for example npm/npx after the nodejs mapping narrowed to node).
# Only files carrying the common-installer header are removed; agent
# launchers and device files are never touched.
installer_retire_common_launchers() {
    local environment specifications mappings targets t9k bundle enabled agent_tool mapping saved_ifs candidate command exposed=' '
    while IFS=$'|\r' read -r environment specifications mappings targets t9k bundle enabled agent_tool; do
        case "$environment" in ''|\#*) continue ;; esac
        common_t9k_excluded "$t9k" && continue
        common_optional_selected "$bundle" || continue
        common_target_matches "$targets" || continue
        saved_ifs=$IFS; IFS=,
        for mapping in $mappings; do
            exposed="$exposed${mapping%%=*} "
        done
        IFS=$saved_ifs
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    # Mihomo is installed by the common stage outside the Pixi catalog, so its
    # owned launcher is not retired with stale catalog commands.
    if [ "$DEPLOY_PLATFORM" != windows ]; then
        exposed="$exposed mihomo "
    fi
    for candidate in "$HOME/.local/bin"/*; do
        [ -f "$candidate" ] && [ ! -L "$candidate" ] || continue
        command=${candidate##*/}
        case "$exposed" in *" $command "*) continue ;; esac
        if head -c 4096 "$candidate" 2>/dev/null | grep -aq -m 1 '# Managed by dotfiles common installer\.'; then
            rm -f "$candidate"
        fi
    done
}

# Fallback commands use the same macOS launcher paths as adopted commands.
# Existing Pixi registry entries remain available for rollback and device aliases.
installer_expose_common() {
    [ "$DEPLOY_PLATFORM" = macos ] || return 0
    local scope=${1:-} environment specifications mappings targets t9k bundle enabled agent_tool mapping saved_ifs ready temporary
    local installed='|' state="$XDG_STATE_HOME/dotfiles/installer-tools.lock.tsv"
    if [ -f "$state" ]; then
        while IFS='|' read -r environment _ || [ -n "$environment" ]; do
            installed="$installed$environment|"
        done < "$state"
    fi
    while IFS=$'|\r' read -r environment specifications mappings targets t9k bundle enabled agent_tool; do
        case "$environment" in ''|\#*) continue ;; esac
        common_row_enabled "$enabled" "$environment" "$agent_tool" || continue
        if [ "$scope" = agent-tools ] && [ "$agent_tool" != yes ]; then continue; fi
        common_t9k_excluded "$t9k" && continue
        common_optional_selected "$bundle" || continue
        common_target_matches "$targets" || continue
        case "$installed" in *"|$environment|"*) continue ;; esac
        saved_ifs=$IFS; IFS=,
        for mapping in $mappings; do
            [ -x "$PIXI_HOME/bin/${mapping%%=*}" ] || fail "required command not exposed by Pixi: ${mapping%%=*}"
            # An agent owns its command's launcher; the Pixi binary stays an
            # independent fallback under PIXI_HOME/bin instead of a PATH winner.
            installer_agent_owns_command "${mapping%%=*}" && continue
            installer_common_launcher "${mapping%%=*}" "$PIXI_HOME/bin/${mapping%%=*}"
        done
        IFS=$saved_ifs
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    installer_retire_common_launchers
    ready="$XDG_STATE_HOME/dotfiles/common-tools.ready"
    [ ! -L "$ready" ] || fail 'common readiness marker is a symlink'
    temporary=$(mktemp "$ready.XXXXXX")
    printf '1\n' > "$temporary"
    mv -f "$temporary" "$ready"
}

# One attempt of a network install can fail on its own, so the install is
# attempted again a few times before the deployment gives up.
installer_install() {
    local brew=$1 kind=$2 package=$3 attempt=1 status=1
    while [ "$attempt" -le 3 ]; do
        case "$kind" in
            cask) if "$brew" install --cask "$package"; then status=0; else status=$?; fi ;;
            formula) if "$brew" install "$package"; then status=0; else status=$?; fi ;;
        esac
        [ "$status" -eq 0 ] && return 0
        attempt=$((attempt + 1))
        [ "$attempt" -le 3 ] && sleep 3
    done
    return "$status"
}

install_installer_tools() {
    local name installer kind package minimum bundle platforms brew version state staged override
    [ "$DEPLOY_PLATFORM" = macos ] || return 0
    state="$XDG_STATE_HOME/dotfiles/installer-tools.lock.tsv"
    [ ! -L "$XDG_STATE_HOME/dotfiles" ] || fail 'installer state directory is a symlink'
    mkdir -p "$(dirname "$state")"
    [ ! -L "$state" ] || fail 'installer state is a symlink'
    staged=$(mktemp "$state.XXXXXX")
    while IFS=$'|\r' read -r name installer kind package minimum bundle platforms; do
        case "$name" in ''|\#*) continue ;; esac
        installer_selected "$bundle" || continue
        if [ "$bundle" = common ] && ! common_environment_enabled "$name"; then
            if "${DEPLOY_WITHOUT_AGENTS:-false}" && [ -f "$state" ]; then
                awk -F'|' -v name="$name" '$1 == name' "$state" >> "$staged"
            fi
            continue
        fi
        installer_tool_matches "$platforms" || continue
        # A device override raises the floor the device accepts.
        override_lookup cli "$name" override
        if [ -n "$override" ]; then minimum=$override; fi
        if [ "$bundle" = common ]; then
            DEPLOY_STEP="install-installer-tools.$name"
            if installer_resolve_common "$name" "$package" "$minimum"; then
                printf '%s|%s|%s|%s\n' "$name" "$INSTALLER_PROVIDER" "$INSTALLER_VERSION" "$minimum" >> "$staged"
            else
                printf 'dotfiles: %s: using the pinned Pixi fallback\n' "$name"
            fi
            continue
        fi
        if ! brew=$(installer_homebrew); then
            printf 'dotfiles: %s: no Homebrew on this device; the installer tier is skipped\n' "$name"
            continue
        fi
        if ! version=$(installer_tool_version "$brew" "$kind" "$package"); then
            if ! installer_real_account_home; then
                printf 'dotfiles: %s: Homebrew installs need the real account home; skipped\n' "$name"
                continue
            fi
            DEPLOY_STEP="install-installer-tools.$name"
            installer_install "$brew" "$kind" "$package" ||
                fail "cannot install $name through Homebrew ($package)"
            version=$(installer_tool_version "$brew" "$kind" "$package") ||
                fail "cannot read the installed version of $name"
        fi
        installer_version_at_least "$version" "$minimum" ||
            fail "$name $version is below the catalog minimum $minimum"
        printf '%s|%s|%s|%s\n' "$name" "$installer" "$version" "$minimum" >> "$staged"
    done < "$INSTALLER_CATALOG"
    mv -f "$staged" "$state"
}

validate_installer_catalog "$INSTALLER_CATALOG"
