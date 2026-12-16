#!/usr/bin/env bash
set -euo pipefail

INSTALL_ROOT=${INSTALL_ROOT:-"${HOME}/.local/share/mihomo"}
PROFILE_PATH=${PROFILE_PATH:-"$INSTALL_ROOT/profiles/config.yaml"}
# The deployment passes the managed release from both call sites: the service
# refresh and the temporary deployment instance keep separate install roots,
# but they validate with the same managed binary.
MIHOMO_VALIDATOR=${MIHOMO_VALIDATOR:-"$INSTALL_ROOT/bin/mihomo"}

# The repository copy carries the executable_ prefix; the deployed copy does
# not. REPO_ROOT is the proxy payload root in either layout.
SCRIPT_PATH=$(readlink -f "$0" 2>/dev/null || printf '%s' "$0")
SCRIPT_DIR=$(cd "$(dirname "$SCRIPT_PATH")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
REPO_SUBSCRIPTION_URL_FILE="$REPO_ROOT/secrets/subscription-url"
REPO_SUBSCRIPTION_CATALOG_FILE="$REPO_ROOT/secrets/subscriptions.tsv"
RUNTIME_SUBSCRIPTION_URL_FILE_DEFAULT="$INSTALL_ROOT/subscription-url"
RUNTIME_SUBSCRIPTION_CATALOG_FILE_DEFAULT="$INSTALL_ROOT/subscriptions.tsv"

umask 077

# A destination that is not a regular file cannot be atomically replaced.
# Check it before fetching or staging anything.
if [ -e "$PROFILE_PATH" ] || [ -L "$PROFILE_PATH" ]; then
    if [ ! -f "$PROFILE_PATH" ] || [ -L "$PROFILE_PATH" ]; then
        echo "Refusing to publish over $PROFILE_PATH: the destination is not a regular file." >&2
        exit 1
    fi
fi

# An explicitly supplied file selects its format. Otherwise prefer the ordered
# runtime catalog, then the ignored source catalog, and finally the legacy URL.
use_catalog=false
if [[ -n ${SUBSCRIPTION_CATALOG_FILE:-} ]]; then
    use_catalog=true
elif [[ -n ${SUBSCRIPTION_URL_FILE:-} ]]; then
    :
elif [[ -r "$RUNTIME_SUBSCRIPTION_CATALOG_FILE_DEFAULT" ]]; then
    SUBSCRIPTION_CATALOG_FILE=$RUNTIME_SUBSCRIPTION_CATALOG_FILE_DEFAULT
    use_catalog=true
elif [[ -r "$REPO_SUBSCRIPTION_CATALOG_FILE" ]]; then
    SUBSCRIPTION_CATALOG_FILE=$REPO_SUBSCRIPTION_CATALOG_FILE
    use_catalog=true
else
    SUBSCRIPTION_URL_FILE=$RUNTIME_SUBSCRIPTION_URL_FILE_DEFAULT
fi

# Materialize device secrets at the runtime root, never through chezmoi. Git
# does not preserve 0600, so enforce it again on existing runtime copies.
if $use_catalog; then
    if [[ $SUBSCRIPTION_CATALOG_FILE == "$REPO_SUBSCRIPTION_CATALOG_FILE" &&
          ! -e $RUNTIME_SUBSCRIPTION_CATALOG_FILE_DEFAULT ]]; then
        install -d -m 0750 "$INSTALL_ROOT"
        install -m 0600 "$SUBSCRIPTION_CATALOG_FILE" "$RUNTIME_SUBSCRIPTION_CATALOG_FILE_DEFAULT"
        SUBSCRIPTION_CATALOG_FILE=$RUNTIME_SUBSCRIPTION_CATALOG_FILE_DEFAULT
    fi
    if [[ ! -r $SUBSCRIPTION_CATALOG_FILE ]]; then
        echo "Create $SUBSCRIPTION_CATALOG_FILE as a mode-0600 label<TAB>URL catalog, then rerun." >&2
        exit 1
    fi
    if [[ $SUBSCRIPTION_CATALOG_FILE == "$RUNTIME_SUBSCRIPTION_CATALOG_FILE_DEFAULT" ]]; then
        chmod 0600 "$SUBSCRIPTION_CATALOG_FILE"
    fi
else
    if [[ ! -r $RUNTIME_SUBSCRIPTION_URL_FILE_DEFAULT && -r $REPO_SUBSCRIPTION_URL_FILE ]]; then
        install -d -m 0750 "$INSTALL_ROOT"
        install -m 0600 "$REPO_SUBSCRIPTION_URL_FILE" "$RUNTIME_SUBSCRIPTION_URL_FILE_DEFAULT"
    fi
    SUBSCRIPTION_URL_FILE=${SUBSCRIPTION_URL_FILE:-"$RUNTIME_SUBSCRIPTION_URL_FILE_DEFAULT"}
    if [[ ! -r $SUBSCRIPTION_URL_FILE ]]; then
        echo "Create $SUBSCRIPTION_URL_FILE with the subscription URL (mode 0600), then rerun." >&2
        exit 1
    fi
    if [[ $SUBSCRIPTION_URL_FILE == "$RUNTIME_SUBSCRIPTION_URL_FILE_DEFAULT" ]]; then
        chmod 0600 "$SUBSCRIPTION_URL_FILE"
    fi
fi

# Read the environment override first. The tracked startup file is parsed as
# data, never sourced, and supplies the default only when no override exists.
region=${MIHOMO_PREFER_REGION:-}
if [[ -z $region ]]; then
    startup_env=${STARTUP_ENV:-"$REPO_ROOT/config/startup.env"}
    if [[ -r $startup_env ]]; then
        while IFS='=' read -r key value; do
            if [[ $key == MIHOMO_PREFER_REGION ]]; then
                region=$value
            fi
        done < "$startup_env"
    fi
fi
region=${region:-us}
case $region in
    us|jp) ;;
    *) echo "Unsupported MIHOMO_PREFER_REGION: $region (use us or jp)." >&2; exit 1 ;;
esac

# Stage every download in one private directory beside the active profile.
# Nothing replaces the active profile until all subscriptions, transforms, and
# the managed Mihomo validation have succeeded.
PROFILE_DIR=$(dirname "$PROFILE_PATH")
mkdir -p "$PROFILE_DIR"
stage_dir=$(mktemp -d "$PROFILE_DIR/.subscription-stage.XXXXXX")
staged=$(mktemp "$stage_dir/.${PROFILE_PATH##*/}.staged.XXXXXX")
trap 'rm -rf "$stage_dir"' EXIT

# The transforms are mandatory. A profile published without them would carry
# provider-selected regions and rules instead of the managed policy.
require_transform() {
    local name=$1 candidate
    for candidate in "$SCRIPT_DIR/$name" "$SCRIPT_DIR/executable_$name"; do
        if [ -e "$candidate" ] || [ -L "$candidate" ]; then
            if [ ! -f "$candidate" ] || [ ! -x "$candidate" ]; then
                echo "The proxy transform $candidate is not an executable file; the active profile is unchanged." >&2
                exit 1
            fi
            printf '%s' "$candidate"
            return 0
        fi
    done
    echo "The proxy transform $name is missing from $SCRIPT_DIR; the active profile is unchanged." >&2
    exit 1
}

missing_profile_key() {
    local profile=$1 key
    for key in mixed-port proxies proxy-groups rules; do
        if ! grep -Eq "^${key}:" "$profile"; then
            printf '%s' "$key"
            return 0
        fi
    done
    return 1
}

subscription_names=()
subscription_urls=()
if $use_catalog; then
    tab=$(printf '\t')
    while IFS= read -r line || [[ -n $line ]]; do
        line=${line%$'\r'}
        [[ -n $line && $line != \#* ]] || continue
        name=''
        url=''
        extra=''
        IFS=$tab read -r name url extra <<< "$line"
        if [[ -z $name || -z $url || -n $extra ]]; then
            echo "The subscription catalog must contain exactly label<TAB>URL per line." >&2
            exit 1
        fi
        case $url in
            http://*|https://*) ;;
            *) echo "Invalid subscription URL for $name; the active profile is unchanged." >&2; exit 1 ;;
        esac
        case $url in
            *[[:space:]]*) echo "Invalid whitespace in subscription URL for $name." >&2; exit 1 ;;
        esac
        subscription_names+=("$name")
        subscription_urls+=("$url")
    done < "$SUBSCRIPTION_CATALOG_FILE"
    if [[ ${#subscription_urls[@]} -eq 0 ]]; then
        echo "The subscription catalog is empty; the active profile is unchanged." >&2
        exit 1
    fi
else
    subscription_url=''
    # A valid legacy file can end at EOF immediately after its URL.
    read -r subscription_url < "$SUBSCRIPTION_URL_FILE" || :
    [[ -n $subscription_url ]] || { echo "Subscription URL is empty." >&2; exit 1; }
    case $subscription_url in
        REPLACE_ME*) echo "Subscription URL is still REPLACE_ME." >&2; exit 1 ;;
    esac
    subscription_names=("primary")
    subscription_urls=("$subscription_url")
fi

merge_inputs=()
for ((index = 0; index < ${#subscription_urls[@]}; index++)); do
    name=${subscription_names[$index]}
    subscription_url=${subscription_urls[$index]}
    destination=$staged
    if ((index > 0)); then
        destination=$(mktemp "$stage_dir/fallback.$index.XXXXXX")
    fi
    # Curl errors can quote the URL. Redact every catalog URL, not only the
    # current one, before relaying any diagnostic.
    if ! fetch_output=$(curl --fail --location --silent --show-error \
        --user-agent clash.meta --output "$destination" "$subscription_url" 2>&1); then
        if [[ -n $fetch_output ]]; then
            redacted=$fetch_output
            for secret_url in "${subscription_urls[@]}"; do
                redacted=${redacted//"$secret_url"/[redacted]}
            done
            printf '%s\n' "$redacted" >&2
        fi
        echo "The $name subscription fetch failed; the active profile is unchanged." >&2
        exit 1
    fi
    missing_key=$(missing_profile_key "$destination" || true)
    if [[ -n $missing_key ]]; then
        echo "$name did not return a Clash-compatible profile (missing ${missing_key}:)." >&2
        exit 1
    fi
    merge_inputs+=("$name" "$destination")
done

if $use_catalog; then
    merge_transform=$(require_transform merge-subscriptions.py) || exit 1
    "$merge_transform" "$staged" "${merge_inputs[@]}"
fi

restrict_transform=$(require_transform restrict-proxy-groups.py) || exit 1
policy_transform=$(require_transform apply-us-routing-policy.py) || exit 1
"$restrict_transform" "$region" "$staged"
"$policy_transform" "$staged"

missing_key=$(missing_profile_key "$staged" || true)
if [[ -n $missing_key ]]; then
    echo "Converted profile is missing ${missing_key}:; the active profile is unchanged." >&2
    exit 1
fi

# Validator diagnostics are suppressed because parse errors can quote proxy
# credentials from the profile.
if [ ! -x "$MIHOMO_VALIDATOR" ]; then
    echo "The Mihomo config validator $MIHOMO_VALIDATOR is missing; the active profile is unchanged." >&2
    exit 1
fi
if ! "$MIHOMO_VALIDATOR" -d "$INSTALL_ROOT" -t -f "$staged" >/dev/null 2>&1; then
    echo "The staged profile is not a usable Mihomo configuration; the active profile is unchanged." >&2
    exit 1
fi

chmod 0600 "$staged"
mv -f "$staged" "$PROFILE_PATH"
echo "Refreshed $PROFILE_PATH using ${#subscription_urls[@]} subscription(s) with $region-only nodes"
