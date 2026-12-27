# Canonical desired-tool inventory shared by planning and source rendering.
# shellcheck disable=SC2034 # Sourced adapter contract.
# The device override reader is a dependency of the catalog pins below.
source "$DEPLOY_SOURCE/deployment/overrides.sh"

PIXI_VERSION=0.83.0
RUSTUP_VERSION=1.29.2
DEPLOY_TOOLS=(pixi chezmoi rustup)
if [ "$DEPLOY_PLATFORM" = windows ]; then
    # Required bootstrap exceptions; installed by the native adapter.
    DEPLOY_TOOLS+=(bun bunx atuin hx jq)
else
    # The verified native binary is common; proxy configuration remains opt-in.
    DEPLOY_TOOLS+=(mihomo)
fi

common_target_matches() {
    [ "$1" = all ] && return 0
    [ "$1" = unix ] && { [ "$DEPLOY_PLATFORM" != windows ]; return; }
    case ",$1," in
        *",$DEPLOY_PLATFORM,"*) return 0 ;;
        *) return 1 ;;
    esac
}

# The t9k profile runs on the host that serves the pvc endpoint itself, so a
# row marked `no` in the t9kJobs column is never planned or installed there.
common_t9k_excluded() {
    case "${1:-}" in
        no) [ "${DEPLOY_T9K_JOBS:-0}" = 1 ] ;;
        ''|yes) return 1 ;;
        *) fail "invalid common catalog t9kJobs value: $1" ;;
    esac
}

# A common row may own an optional package without making it a default. Bundle
# selection is parsed after this file, so inspect the same canonical CLI/env
# inputs here; bundles.sh validates the selection before any plan or write.
common_optional_selected() {
    local bundle=${1:-} selection
    [ -n "$bundle" ] || return 0
    selection=${DOTFILES_BUNDLES:-none}
    if [ "${CLI_BUNDLES_SET:-false}" = true ]; then selection=$CLI_BUNDLES; fi
    case ",$selection," in *",$bundle,"*) return 0 ;; *) return 1 ;; esac
}

# The catalog's quick switch. Missing columns default to yes so older fixture
# catalogs remain readable.
common_row_enabled() {
    local enabled=${1:-yes}
    if [ "${2:-}" = codex ] && { "${DEPLOY_WITHOUT_AGENTS:-false}" || "${DEPLOY_SKIP_PIXI_CODEX:-false}"; }; then return 1; fi
    if [ "${3:-}" = yes ] && "${DEPLOY_WITHOUT_AGENTS:-false}"; then return 1; fi
    [ -n "$enabled" ] || enabled=yes
    case "$enabled" in
        yes) return 0 ;;
        no) return 1 ;;
        *) fail "invalid common catalog enabled switch: $enabled" ;;
    esac
}

# Whether one common environment is enabled in the catalog. An environment
# missing from the catalog is treated as enabled for compatibility.
common_environment_enabled() {
    local want=$1 environment specifications mappings targets t9k bundle enabled agent_tool
    while IFS=$'|\r' read -r environment specifications mappings targets t9k bundle enabled agent_tool; do
        case "$environment" in ''|\#*) continue ;; esac
        if [ "$environment" = "$want" ]; then
            common_row_enabled "$enabled" "$environment" "$agent_tool"
            return
        fi
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    return 0
}

while IFS=$'|\r' read -r common_env common_specs common_exposed common_targets common_t9k common_bundle common_enabled common_agent_tool; do
    case "$common_env" in ''|\#*) continue ;; esac
    case "$common_agent_tool" in ''|yes|no) ;; *) fail "invalid common catalog agent-tool switch: $common_agent_tool" ;; esac
    common_row_enabled "$common_enabled" "$common_env" "$common_agent_tool" || continue
    common_t9k_excluded "$common_t9k" && continue
    common_optional_selected "$common_bundle" || continue
    if common_target_matches "$common_targets"; then
        saved_ifs=$IFS; IFS=,
        for common_mapping in $common_exposed; do
            common_command=${common_mapping%%=*}
            DEPLOY_TOOLS+=("$common_command")
        done
        IFS=$saved_ifs
    fi
done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
unset common_env common_specs common_exposed common_targets common_t9k common_bundle common_enabled common_agent_tool common_mapping common_command saved_ifs

common_python_spec() {
    local environment specifications mappings targets t9k bundle enabled agent_tool specification saved_ifs
    while IFS=$'|\r' read -r environment specifications mappings targets t9k bundle enabled agent_tool; do
        case "$environment" in ''|\#*) continue ;; esac
        saved_ifs=$IFS; IFS=,
        for specification in $specifications; do
            if [ "${specification%%==*}" = python ]; then
                printf '%s' "$specification"
                IFS=$saved_ifs
                return
            fi
        done
        IFS=$saved_ifs
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    fail 'common tool catalog must declare the Python bootstrap pin'
}

common_package_pin() {
    local environment specifications mappings targets t9k bundle enabled agent_tool specification saved_ifs override
    while IFS=$'|\r' read -r environment specifications mappings targets t9k bundle enabled agent_tool; do
        saved_ifs=$IFS; IFS=,
        for specification in $specifications; do
            if [ "${specification%%==*}" = "$1" ]; then
                # A device override replaces the catalog pin for this tool.
                override_lookup tool "$1" override
                if [ -n "$override" ]; then printf '%s' "$override"; else printf '%s' "${specification#*==}"; fi
                IFS=$saved_ifs; return 0
            fi
        done
        IFS=$saved_ifs
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    fail "common catalog has no package $1"
}

print_common_packages() {
    local environment specifications mappings targets t9k bundle enabled agent_tool separator='' item inner_separator saved_ifs version override
    printf '['
    while IFS=$'|\r' read -r environment specifications mappings targets t9k bundle enabled agent_tool; do
        case "$environment" in ''|\#*) continue ;; esac
        common_row_enabled "$enabled" "$environment" "$agent_tool" || continue
        common_t9k_excluded "$t9k" && continue
        common_optional_selected "$bundle" || continue
        common_target_matches "$targets" || continue
        printf '%s{"environment":' "$separator"; json_string "$environment"
        printf ',"dependencies":{'
        inner_separator=''; saved_ifs=$IFS; IFS=,
        for item in $specifications; do
            # A device override replaces the catalog pin for this tool.
            override_lookup tool "${item%%==*}" override
            if [ -n "$override" ]; then version=$override; else version=${item#*==}; fi
            printf '%s' "$inner_separator"; json_string "${item%%==*}"
            printf ':'; json_string "==$version"; inner_separator=,
        done
        printf '},"exposed":{'; inner_separator=''
        for item in $mappings; do
            printf '%s' "$inner_separator"; json_string "${item%%=*}"
            printf ':'; json_string "${item#*=}"; inner_separator=,
        done
        IFS=$saved_ifs
        printf '}}'; separator=,
    done < "$DEPLOY_SOURCE/deployment/common-tools.tsv"
    printf ']'
}
