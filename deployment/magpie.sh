# The Magpie model gateway: the deployment's half.
#
# The repository owns the catalogs and the agent wiring. Magpie owns the
# credentials, the accounts, the usage store, and the generated agent
# artifacts. This file validates the catalogs, applies them through the
# Magpie CLI, and reports what the device runs.
#
# Sourcing this file declares functions only. The deployment step calls
# magpie_apply, and ~/.local/bin/dotfiles-magpie calls the same functions from
# the copy of this file that the source application leaves in the home.

# The catalogs, relative to the deployment source.
MAGPIE_CATALOG_SOURCE="deployment/magpie"
# How many timestamped backups the apply keeps.
MAGPIE_BACKUP_KEEP=10
# The gateway the deployment expects. The running gateway reports its own
# address, and this is the fallback.
MAGPIE_GATEWAY_DEFAULT="http://127.0.0.1:3425"
# The Magpie provider presets a catalog row may name. Magpie owns this list,
# so a catalog may not invent a preset.
MAGPIE_PROVIDER_PRESETS="codex opencode-go kimi-code-cn minimax-cn openai zed"
# The reasoning efforts Magpie accepts after a model id. A group member may pin
# one as "role:<effort>".
MAGPIE_EFFORTS="none minimal low medium high xhigh max"
# The device store that holds credentials the deployment may read.
MAGPIE_ENV_FILE=".config/dotfiles/magpie.env"
# The Homebrew cask the deployment adopts, and the lowest app version it
# accepts. The deployment never installs the cask and never upgrades it: the
# operator owns the app, the gateway process, and its login item.
MAGPIE_CASK_NAME="magpie"
MAGPIE_CASK_FLOOR="0.1.4325"
# The platforms that run the native Magpie CLI. The macOS application owns
# the gateway there; a headless host runs the native CLI, and the deployment
# owns its lifecycle with an explicit start instead of a GUI.
MAGPIE_NATIVE_PLATFORMS="linux wsl"
# Where the native CLI is installed, relative to the home. It lives beside
# the engine so the managed command and the deployment step run one binary.
MAGPIE_CLI_RELATIVE=".local/share/dotfiles/magpie/bin/magpie"
# The release catalog that owns the version and the digests that verify it.
MAGPIE_RELEASE_CATALOG_SOURCE="deployment/magpie/releases.tsv"
# How many seconds the deployment waits for a gateway it started to answer.
MAGPIE_START_ATTEMPTS="${MAGPIE_START_ATTEMPTS:-30}"
# How many seconds the deployment waits for a gateway it signalled to exit.
MAGPIE_STOP_ATTEMPTS="${MAGPIE_STOP_ATTEMPTS:-10}"
# The Claude Code auxiliary route the template pins: the cheap background
# aliases and the auto-mode classifier stay on the cheap group while the work
# tiers follow the wired group. A route pinned to one provider's model denies
# every checked action when that account is exhausted, so the route is a
# group: it carries two providers and drains to the next one. It is the
# workhorse group, because a classifier that cannot answer denies every
# checked action, and the Terra family it replaced holds two accounts that
# are both spent.
# Mirrors deployment/client-settings/claude-settings.json.tmpl.
MAGPIE_CLAUDE_AUX_MODEL="group/workhorse"
# DSH's compaction override is a fixed lightweight route. It is deliberately
# not derived from the group the dsh wiring row starts its sessions on: moving
# the session to the stronger tier must not drag background summarisation up with
# it. The wiring row is only a gate, never the value.
MAGPIE_DSH_COMPACT_TARGET="group/workhorse"
# A supervising model is not a choice per device: every device reviews on the
# route `supervision.tsv` names, and the group drains to its second member when
# the first is unavailable. The catalog owns the route, the enabled row, and
# the mechanism; the gates are that row, the client's wiring row, and the
# bootstrap selection. The values below are the catalog's current routes and
# are replaced by the parsed rows whenever the catalogs are loaded, so an apply
# and a status always follow the catalog. They survive here because the
# MiniMax Code editor is also a standalone seam that may run without a catalog
# directory, and a silent empty route would refuse every edit.
MAGPIE_MINIMAX_ADVISOR_TARGET="group/advisor"
MAGPIE_CLAUDE_ADVISOR_ROUTE="group/advisor"

magpie_fail() {
    # The deployment owns the failure vocabulary; a standalone run reports the
    # same line and returns a failing status.
    if command -v fail >/dev/null 2>&1; then
        fail "magpie: $*"
    fi
    printf 'dotfiles: magpie: %s\n' "$*" >&2
    return 1
}

magpie_retry() {
    local attempts=3 attempt=1 status=1
    while [ "$attempt" -le "$attempts" ]; do
        # The call is guarded: a bare failing command would be ended by the
        # errexit the bootstrap runs with, before the status is captured and
        # the attempt can be retried. A release download that ends in a
        # partial transfer is a dropped connection, not a missing asset.
        if "$@"; then
            status=0
        else
            status=$?
        fi
        [ "$status" -eq 0 ] && return 0
        attempt=$((attempt + 1))
        [ "$attempt" -le "$attempts" ] && sleep 3
    done
    return "$status"
}

# The directory the catalogs are read from. The deployment reads the working
# tree; the managed command reads the copy the source application leaves in
# the home.
magpie_catalog_dir() {
    if [ -n "${MAGPIE_CATALOG_DIR:-}" ]; then printf '%s' "$MAGPIE_CATALOG_DIR"; return 0; fi
    if [ -n "${DEPLOY_SOURCE:-}" ] && [ -d "${DEPLOY_SOURCE}/${MAGPIE_CATALOG_SOURCE}" ]; then
        printf '%s' "${DEPLOY_SOURCE}/${MAGPIE_CATALOG_SOURCE}"
        return 0
    fi
    printf '%s' "${HOME}/.config/dotfiles/magpie"
}

# Whether a delimited list holds an item.
magpie_list_contains() {
    case "$1" in
        *"|$2|"*) return 0 ;;
    esac
    return 1
}

# Whether a comma-separated list holds an item.
magpie_csv_contains() {
    case ",$1," in
        *",$2,"*) return 0 ;;
    esac
    return 1
}

# Whether a provider preset is switched off in providers.tsv. A disabled
# provider keeps its rows so flipping the one field back restores its models:
# every model that names the provider is ignored while it is off.
magpie_provider_disabled() {
    magpie_list_contains "${MAGPIE_PROVIDER_DISABLED_IDS:-}" "$1"
}

# Whether a gateway family route is active under the provider switches. A
# family lists the presets that currently expose a model on it; the route is
# inactive only when every one of them is disabled. An empty or unknown list
# keeps the route offered, so the standalone visibility seam without loaded
# families behaves as before.
magpie_family_active() {
    local name=$1 providers provider
    providers=$(magpie_list_value "${MAGPIE_FAMILY_PROVIDERS_ROWS:-}" "$name" 2>/dev/null || true)
    [ -n "$providers" ] || return 0
    local -a provider_list
    IFS=, read -r -a provider_list <<< "$providers"
    for provider in "${provider_list[@]}"; do
        magpie_provider_disabled "$provider" || return 0
    done
    return 1
}

# A picked list with direct models of switched-off providers and gateway
# routes with no enabled provider removed. Group entries stay because group
# resolution applies the same switch to their members.
magpie_picked_effective() {
    local entries=$1 out='' entry provider family
    local -a entry_list
    IFS=, read -r -a entry_list <<< "$entries"
    for entry in "${entry_list[@]}"; do
        [ -n "$entry" ] || continue
        case "$entry" in
            group/*) ;;
            auto/*)
                family=$(magpie_list_value "${MAGPIE_FAMILY_ID_NAMES:-}" "$entry" 2>/dev/null || true)
                if [ -n "$family" ]; then
                    magpie_family_active "$family" || continue
                fi ;;
            *)
                provider=${entry%%/*}
                magpie_provider_disabled "$provider" && continue ;;
        esac
        out="${out:+$out,}$entry"
    done
    printf '%s' "$out"
}

# The value of one "|key=value|" list entry.
magpie_list_value() {
    local list=$1 key=$2 rest
    rest=${list#*"|$key="}
    case "$rest" in
        "$list") return 1 ;;
    esac
    printf '%s' "${rest%%|*}"
}

# A catalog identifier: letters, digits, dots, dashes, and underscores.
magpie_name_ok() {
    case "$1" in
        ''|*[!A-Za-z0-9._-]*) return 1 ;;
    esac
    return 0
}

# A group member, split into its role and its optional reasoning effort. A
# member is "role" or "role:<effort>"; the effort is one of Magpie's
# reasoning levels and is appended to every model id the role resolves to. A
# group reference keeps its own routing, so it carries no effort.
magpie_member_split() {
    local member=$1 role effort
    MAGPIE_MEMBER_ROLE=''
    MAGPIE_MEMBER_EFFORT=''
    case "$member" in
        group/*)
            case "$member" in
                *:*)
                    magpie_fail "a group member cannot carry a reasoning effort: $member"
                    return 1 ;;
            esac
            MAGPIE_MEMBER_ROLE=$member
            return 0 ;;
    esac
    case "$member" in
        *:*)
            role=${member%%:*}
            effort=${member#*:}
            case " $MAGPIE_EFFORTS " in
                *" $effort "*) ;;
                *) magpie_fail "unknown reasoning effort in group member: $member"; return 1 ;;
            esac
            MAGPIE_MEMBER_ROLE=$role
            MAGPIE_MEMBER_EFFORT=$effort
            ;;
        *) MAGPIE_MEMBER_ROLE=$member ;;
    esac
    return 0
}

# A catalog value that looks like a credential is rejected: a catalog names a
# source, never a secret.
magpie_value_is_secret() {
    local value=$1
    case "$value" in
        *-----BEGIN*|*eyJ[A-Za-z0-9_-]*|*glmfix_*|*ghp_*|*gho_*|*github_pat_*|*xoxb-*|*xoxp-*|*AKIA[0-9A-Z]*|*"Bearer "*|*[!A-Za-z]sk-[A-Za-z0-9]*|sk-[A-Za-z0-9]*|*[!A-Za-z]pk-[A-Za-z0-9]*|pk-[A-Za-z0-9]*)
            return 0 ;;
    esac
    # A long opaque token carries no path, colon, or space.
    case "$value" in *[/:\ ]*) return 1 ;; esac
    [ "${#value}" -ge 32 ] || return 1
    case "$value" in *[!A-Za-z0-9_=-]*) return 1 ;; esac
    return 0
}

# One catalog row, split into its fields. A row with the wrong field count is
# rejected by name.
magpie_row_fields() {
    local row=$1 wanted=$2 label=$3 count
    MAGPIE_ROW_FIELDS=()
    IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$row"
    count=${#MAGPIE_ROW_FIELDS[@]}
    if [ "$count" != "$wanted" ]; then
        magpie_fail "$label row needs $wanted fields, found $count: $row"
        return 1
    fi
    return 0
}

# The Magpie CLI. Every external call goes through this helper, so a test can
# substitute a fake binary and record the exact command sequence. Hosts without
# the macOS application run the verified CLI the deployment installed.
magpie_run() {
    if [ -n "${MAGPIE_BIN:-}" ]; then
        "${MAGPIE_BIN}" "$@"
        return $?
    fi
    if magpie_cli_runtime; then
        local cli
        cli=$(magpie_cli_path)
        if [ ! -x "$cli" ]; then
            printf 'dotfiles: magpie: the Magpie CLI is not installed; install it with: dotfiles-magpie install\n' >&2
            return 127
        fi
        "$cli" "$@"
        return $?
    fi
    magpie "$@"
}

# The platform the deployment runs on.
magpie_platform() {
    if [ -n "${DEPLOY_PLATFORM:-}" ]; then printf '%s' "$DEPLOY_PLATFORM"; return 0; fi
    case "$(uname -s)" in
        Darwin) printf 'macos' ;;
        Linux)
            if [ -n "${WSL_DISTRO_NAME:-}${WSL_INTEROP:-}" ]; then printf 'wsl'; else printf 'linux'; fi
            ;;
        *) printf 'unsupported' ;;
    esac
}

# Whether the platform runs the native CLI rather than the macOS application.
magpie_native_platform() {
    case " $MAGPIE_NATIVE_PLATFORMS " in
        *" $(magpie_platform) "*) return 0 ;;
    esac
    return 1
}

# Linux and WSL use the native CLI; a Mac without its app uses it too.
magpie_cli_runtime() {
    magpie_native_platform && return 0
    [ "$(magpie_platform)" = macos ] &&
        [ ! -x "${MAGPIE_APP:-/Applications/magpie.app/Contents/MacOS/magpie}" ]
}

# The native CLI the deployment runs. The override is the seam a test uses
# to point the engine at a fixture binary.
magpie_cli_path() {
    if [ -n "${MAGPIE_CLI_BIN:-}" ]; then printf '%s' "$MAGPIE_CLI_BIN"; return 0; fi
    printf '%s' "$HOME/$MAGPIE_CLI_RELATIVE"
}

# The device state directory the apply records. The state belongs to the home
# the apply runs against, so an inherited XDG path never redirects it.
magpie_state_dir() {
    local state="${XDG_STATE_HOME:-$HOME/.local/state}"
    case "$state" in
        "$HOME"/*) ;;
        *) state="$HOME/.local/state" ;;
    esac
    printf '%s' "$state/dotfiles/magpie"
}

# The digest of one file. A missing file has no digest.
magpie_sha256() {
    local file=$1
    [ -f "$file" ] || return 1
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$file" | awk '{print $1}'
    else
        shasum -a 256 "$file" | awk '{print $1}'
    fi
}

# The Python that parses a configuration with the standard library. The
# candidates are the ones magpie_python resolves, in the same order, and a
# candidate that cannot import tomllib is not a candidate: a configuration is
# read with the standard library or not at all, and a guessed TOML is a
# rerouted thread.
magpie_content_python() {
    local candidate
    local -a candidates=()
    if [ -n "${MAGPIE_PYTHON:-}" ]; then candidates+=("$MAGPIE_PYTHON"); fi
    if [ -n "${DOTFILES_COMMON_BIN:-}" ]; then candidates+=("$DOTFILES_COMMON_BIN/python3"); fi
    if [ -n "${PIXI_HOME:-}" ]; then candidates+=("$PIXI_HOME/bin/python3"); fi
    candidates+=("$(command -v python3 2>/dev/null || true)")
    for candidate in "${candidates[@]}"; do
        [ -n "$candidate" ] || continue
        [ -x "$candidate" ] || continue
        "$candidate" -c 'import tomllib' >/dev/null 2>&1 || continue
        printf '%s' "$candidate"
        return 0
    done
    return 1
}

# The interpreter the content digest uses, resolved once per run. The run
# says once, here, that it fell back to the byte comparison: the byte
# comparison is stricter than the content comparison, so the fallback reports
# every real change and some changes that are not real. A guard that reports
# too much is safe; a guard that reports too little is not.
magpie_content_digest_prepare() {
    [ -n "${MAGPIE_CONTENT_DIGEST_READY:-}" ] && return 0
    MAGPIE_CONTENT_DIGEST_READY=1
    MAGPIE_CONTENT_PYTHON=$(magpie_content_python || true)
    if [ -z "$MAGPIE_CONTENT_PYTHON" ]; then
        printf "dotfiles: magpie: the Codex configuration and the authentication are compared by their bytes; no python3 with the standard library's tomllib module was found\n"
    fi
    return 0
}

# The digest of one file's parsed content, not of its bytes. A device that
# rewrote its own configuration into another layout left the same
# configuration, and the guard must not report that as a change. The digest
# carries its kind: a file that parses at one point and stops parsing at
# another never compares as equal, and a byte digest never equals a content
# digest. The parsed value keeps its types, so a date and the string that
# spells it are two configurations and never one. Nothing of the file leaves
# this function but its digest: the authentication holds a credential, and its
# digest is compared in memory.
magpie_content_digest() {
    local file=$1 format=$2 python digest
    [ -f "$file" ] || { printf ''; return 0; }
    case "$format" in
        toml|json) python=${MAGPIE_CONTENT_PYTHON:-} ;;
        *) return 1 ;;
    esac
    # The prepared interpreter is the one the run resolved. A call without
    # that preparation resolves its own, so the digest is never a byte digest
    # by accident.
    [ -n "$python" ] || python=$(magpie_content_python || true)
    if [ -n "$python" ]; then
        digest=$("$python" - "$file" "$format" <<'PYTHON'
import datetime
import hashlib
import json
import sys

path, format = sys.argv[1], sys.argv[2]


def encode(value):
    """One parsed value as a tagged node.

    Every node is a two-element list whose first element names the type, so
    the encoding is injective: two different configurations never encode to
    the same bytes, and an ordinary table cannot impersonate a tagged node,
    because a table always encodes as a list of key and node pairs and never
    as a mapping. The tags are what keeps a TOML date, a TOML time and a
    TOML datetime apart from the strings that spell them.
    """
    if value is None:
        return ["n", None]
    if isinstance(value, bool):
        return ["b", value]
    if isinstance(value, int):
        return ["i", str(value)]
    if isinstance(value, float):
        return ["f", repr(value)]
    if isinstance(value, str):
        return ["s", value]
    if isinstance(value, datetime.datetime):
        return ["dt", value.isoformat()]
    if isinstance(value, datetime.date):
        return ["d", value.isoformat()]
    if isinstance(value, datetime.time):
        return ["t", value.isoformat()]
    if isinstance(value, dict):
        return ["o", [[key, encode(item)] for key, item in sorted(value.items())]]
    if isinstance(value, (list, tuple)):
        return ["a", [encode(item) for item in value]]
    raise TypeError(type(value).__name__)


try:
    with open(path, "rb") as handle:
        raw = handle.read()
    if format == "toml":
        import tomllib
        value = tomllib.loads(raw.decode("utf-8"))
    else:
        value = json.loads(raw.decode("utf-8"))
except Exception:
    raise SystemExit(1)
canonical = json.dumps(encode(value), sort_keys=True, separators=(",", ":"))
sys.stdout.write("c:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest())
PYTHON
) || digest=''
        if [ -n "$digest" ]; then printf '%s' "$digest"; return 0; fi
    fi
    digest=$(magpie_sha256 "$file") || digest=''
    printf 'b:%s' "$digest"
}

# The release catalog that owns the Magpie CLI version and the digests that
# verify each asset. The deployment reads the working tree; the managed
# command reads the copy the source application leaves in the home.
magpie_release_catalog() {
    if [ -n "${MAGPIE_RELEASE_CATALOG:-}" ]; then printf '%s' "$MAGPIE_RELEASE_CATALOG"; return 0; fi
    if [ -n "${DEPLOY_SOURCE:-}" ] && [ -f "${DEPLOY_SOURCE}/${MAGPIE_RELEASE_CATALOG_SOURCE}" ]; then
        printf '%s' "${DEPLOY_SOURCE}/${MAGPIE_RELEASE_CATALOG_SOURCE}"
        return 0
    fi
    printf '%s' "$HOME/.config/dotfiles/magpie/releases.tsv"
}

# The release target the platform and the architecture use.
magpie_release_target() {
    local arch=${DEPLOY_ARCH:-$(uname -m)}
    case "$arch" in
        x86_64|amd64) arch=amd64 ;;
        aarch64|arm64) arch=arm64 ;;
    esac
    case "$(magpie_platform)" in
        linux|wsl) printf 'linux-%s' "$arch" ;;
        macos) printf 'macos-%s' "$arch" ;;
        *) return 1 ;;
    esac
}

# The pin of one target: version, URL, and digest.
magpie_release_pin() {
    local target=$1 file line name version row_target url sha
    file=$(magpie_release_catalog)
    [ -f "$file" ] || return 1
    while IFS='|' read -r name version row_target url sha || [ -n "$name" ]; do
        case "$name" in ''|\#*) continue ;; esac
        [ "$name" = magpie ] || continue
        [ "$row_target" = "$target" ] || continue
        printf '%s|%s|%s' "$version" "$url" "$sha"
        return 0
    done < "$file"
    return 1
}

# Validate the release catalog. A row without a version, an HTTPS URL, or a
# SHA-256 digest is rejected before any download starts.
magpie_release_validate() {
    local file=${1:-} line name version target url sha seen=' '
    [ -n "$file" ] || file=$(magpie_release_catalog)
    [ -f "$file" ] || { magpie_fail 'the Magpie release catalog is missing'; return 1; }
    [ ! -L "$file" ] || { magpie_fail 'the Magpie release catalog is a symlink'; return 1; }
    while IFS='|' read -r name version target url sha || [ -n "$name" ]; do
        case "$name" in ''|\#*) continue ;; esac
        [ "$name" = magpie ] || { magpie_fail "unknown Magpie release: $name"; return 1; }
        case "$version" in
            ''|*[!0-9.]*) magpie_fail "invalid Magpie release version: $version"; return 1 ;;
        esac
        case "$target" in
            linux-amd64|linux-arm64|macos-amd64|macos-arm64|windows-amd64|windows-arm64) ;;
            *) magpie_fail "invalid Magpie release target: $target"; return 1 ;;
        esac
        case " $seen " in
            *" $target "*) magpie_fail "duplicate Magpie release target: $target"; return 1 ;;
        esac
        seen="$seen$target "
        case "$url" in
            https://*) ;;
            *) magpie_fail "the Magpie release URL must use HTTPS: $target"; return 1 ;;
        esac
        case "$sha" in
            *[!0-9a-f]*|'') magpie_fail "the Magpie release digest must be a lowercase SHA-256: $target"; return 1 ;;
        esac
        if [ "${#sha}" -ne 64 ]; then
            magpie_fail "the Magpie release digest must be 64 hex characters: $target"
            return 1
        fi
    done < "$file"
    return 0
}

# The version the CLI at $1 reports. The command's own exit status is part of
# the answer, so it is returned rather than lost to a pipe: a binary that
# prints the pin but fails --version is not a working CLI. Only the first line
# is used, matching the previous `head -n1` behaviour.
magpie_cli_version() {
    local out status
    out=$("$1" --version 2>/dev/null); status=$?
    printf '%s' "${out%%$'\n'*}"
    return "$status"
}

# Whether the reported version contains the pin as a complete whitespace
# token. A substring match accepts a longer version (0.1.44040 for 0.1.4404)
# or a prerelease built on the pin (0.1.4404-rc1), so compare whole tokens.
magpie_cli_version_matches() {
    local reported want
    reported=$(printf '%s' "$1" | tr '\t\n' '  ')
    want=$2
    case " $reported " in
        *" $want "*) return 0 ;;
    esac
    return 1
}

# Whether the CLI at $1 both runs --version successfully and reports the pin
# at $2. Matching stdout alone is not enough: the command must exit cleanly.
# Used for a cached binary and for a freshly downloaded payload alike.
magpie_cli_version_ok() {
    local version
    version=$(magpie_cli_version "$1") || return 1
    magpie_cli_version_matches "$version" "$2"
}

# The install destination belongs to the device when any component is a link:
# writing the verified bytes through it would corrupt a device file, and
# replacing the link would destroy a device entry. Under the home the whole
# managed path is checked with the lifecycle guard. A fixture override may
# point outside the home, where the leaf and its holding directory are the only
# components the install writes, so the walk stops one level above them and
# never mistakes a system symlink such as /var for a destination component.
magpie_install_destination_safe() {
    local cli=$1 parent
    case "$cli" in
        "$HOME"/*)
            if magpie_path_has_symlink "$cli"; then return 1; fi
            return 0
            ;;
    esac
    parent=$(dirname "$cli") || return 1
    if [ -L "$cli" ] || [ -L "$parent" ]; then return 1; fi
    return 0
}

# Whether the regular file at the CLI path is the pinned bytes. A digest
# match is the only proof that permits executing or reusing an existing CLI:
# the version it reports is data from that file and cannot vouch for itself.
magpie_cli_bytes_match_pin() {
    local cli=$1 sha=$2 actual
    [ -f "$cli" ] && [ ! -L "$cli" ] || return 1
    actual=$(magpie_sha256 "$cli") || return 1
    [ "$actual" = "$sha" ]
}

# Install the native CLI from the pinned release. An existing leaf is either
# the pinned bytes, proven by the catalog digest, or a file this deployment did
# not create: the latter is preserved, never executed, downloaded over, or
# removed. A newly downloaded binary is verified before it is installed, and a
# failed download never touches a working CLI.
magpie_install_cli() {
    local target pin version url sha cli download partial actual staged dir
    magpie_release_validate || return 1
    target=$(magpie_release_target) ||
        { magpie_fail 'no Magpie CLI release is pinned for this platform'; return 1; }
    pin=$(magpie_release_pin "$target") ||
        { magpie_fail "the Magpie release catalog has no row for $target"; return 1; }
    version=${pin%%|*}; pin=${pin#*|}
    url=${pin%%|*}; sha=${pin#*|}
    cli=$(magpie_cli_path)
    # Refuse a symlinked destination, including a dangling link, before
    # creating a directory, running the installed CLI, or replacing the leaf.
    magpie_install_destination_safe "$cli" ||
        { magpie_fail 'the Magpie CLI destination contains a symlink'; return 1; }
    # Any existing leaf — regular file or directory — is unrecognized until
    # its bytes prove they are the pinned release. Fail preserving it rather
    # than executing it for a version string or overwriting it with a download.
    if [ -e "$cli" ] || [ -L "$cli" ]; then
        if ! magpie_cli_bytes_match_pin "$cli" "$sha"; then
            magpie_fail 'the Magpie CLI path holds an unrecognized file; preserving it'
            return 1
        fi
        # The bytes are the pinned release, so --version is safe to run. A
        # digest match with a different reported version, or a --version that
        # fails even when it prints the pin, is not a working CLI; preserve the
        # verified file rather than downloading over it.
        if ! magpie_cli_version_ok "$cli" "$version"; then
            magpie_fail "the Magpie CLI at the install path does not report $version; preserving it"
            return 1
        fi
        printf 'dotfiles: magpie: the CLI %s is installed\n' "$version"
        return 0
    fi
    command -v curl >/dev/null 2>&1 ||
        { magpie_fail 'the Magpie CLI installation requires curl'; return 1; }
    # Download into a private, unique directory. A predictable cache path can
    # be pre-created as a symlink to a device file, and curl writing through it
    # would destroy that file. A fresh directory has no such entry, and its
    # cleanup never touches unrelated cache contents.
    download=$(mktemp -d "${TMPDIR:-/tmp}/magpie-download.XXXXXX") ||
        { magpie_fail 'cannot create a private Magpie download directory'; return 1; }
    partial="$download/magpie-cli-$version-$target"
    if ! magpie_retry curl -fsSL --retry 2 --connect-timeout 15 --max-time 600 -o "$partial" "$url"; then
        rm -rf "$download"
        magpie_fail "cannot download the Magpie CLI $version ($target)"
        return 1
    fi
    # Never act on a symlink or a non-regular file at the download target.
    if [ -L "$partial" ] || [ ! -f "$partial" ]; then
        rm -rf "$download"
        magpie_fail 'the Magpie CLI download is not a regular file'
        return 1
    fi
    actual=$(magpie_sha256 "$partial") || {
        rm -rf "$download"
        magpie_fail 'cannot read the Magpie CLI digest'
        return 1
    }
    if [ "$actual" != "$sha" ]; then
        rm -rf "$download"
        magpie_fail "the Magpie CLI digest does not match the catalog: $target"
        return 1
    fi
    chmod 755 "$partial" || {
        rm -rf "$download"
        magpie_fail 'cannot prepare the Magpie CLI download'
        return 1
    }
    # The digest proves the bytes are the catalog release, so running --version
    # is safe. Require the exact pinned version and a clean exit before the
    # payload is placed; a mismatch cleans only this private download and
    # leaves the destination absent.
    if ! magpie_cli_version_ok "$partial" "$version"; then
        rm -rf "$download"
        magpie_fail "the downloaded Magpie CLI does not report $version"
        return 1
    fi
    dir=$(dirname "$cli")
    mkdir -p "$dir" || {
        rm -rf "$download"
        magpie_fail 'cannot create the Magpie CLI directory'
        return 1
    }
    # The directory may have appeared after the first check. Refuse a link in
    # the finished path before the verified bytes land.
    magpie_install_destination_safe "$cli" ||
        { rm -rf "$download"; magpie_fail 'the Magpie CLI destination contains a symlink'; return 1; }
    # Finish with a rename inside the destination's own filesystem. A move
    # across filesystems copies into the leaf and can leave a half-written CLI
    # if interrupted; mktemp gives the staging leaf an unpredictable name that
    # cannot be pre-seeded as a device link.
    staged=$(mktemp "$dir/.magpie-cli.XXXXXX") || {
        rm -rf "$download"
        magpie_fail 'cannot stage the Magpie CLI download'
        return 1
    }
    if ! cp "$partial" "$staged" || ! chmod 755 "$staged"; then
        rm -f "$staged"
        rm -rf "$download"
        magpie_fail 'cannot stage the Magpie CLI download'
        return 1
    fi
    # The leaf may have been created after the first check. A rename onto a
    # directory would move the staged binary inside it, and a rename onto a
    # file would replace bytes we cannot vouch for. Preserve either one.
    if [ -e "$cli" ] || [ -L "$cli" ]; then
        rm -f "$staged"
        rm -rf "$download"
        magpie_fail 'the Magpie CLI path appeared during installation; preserving it'
        return 1
    fi
    if ! mv "$staged" "$cli"; then
        rm -f "$staged"
        rm -rf "$download"
        magpie_fail 'cannot install the Magpie CLI'
        return 1
    fi
    rm -rf "$download"
    printf 'dotfiles: magpie: the CLI %s is installed\n' "$version"
    return 0
}

# The Python the deployment reads JSON with.
magpie_python() {
    local candidate
    # An unset prefix must contribute no candidate: "${PIXI_HOME:-}/bin/python3"
    # with PIXI_HOME unset is /bin/python3, the host's system interpreter,
    # which would preempt the managed one the caller already put on PATH.
    local -a candidates=()
    if [ -n "${MAGPIE_PYTHON:-}" ]; then candidates+=("$MAGPIE_PYTHON"); fi
    if [ -n "${DOTFILES_COMMON_BIN:-}" ]; then candidates+=("$DOTFILES_COMMON_BIN/python3"); fi
    if [ -n "${PIXI_HOME:-}" ]; then candidates+=("$PIXI_HOME/bin/python3"); fi
    candidates+=("$(command -v python3 2>/dev/null || true)")
    for candidate in "${candidates[@]}"; do
        [ -n "$candidate" ] || continue
        [ -x "$candidate" ] || continue
        printf '%s' "$candidate"
        return 0
    done
    return 1
}


# Magpie's settings file. The app owns it; the deployment reads the picked
# list and writes only the pickedModels block back.
magpie_settings_file() {
    printf '%s/magpie/settings.json' "${XDG_CONFIG_HOME:-$HOME/.config}"
}

# One agent's picked list, as a comma-separated string. Empty when unset.
magpie_picked_current() {
    local agent=$1 settings python
    settings=$(magpie_settings_file)
    [ -f "$settings" ] || { printf ''; return 0; }
    python=$(magpie_python) || return 1
    "$python" - "$settings" "$agent" <<'PYTHON'
import json
import sys

path, agent = sys.argv[1], sys.argv[2]
try:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
except FileNotFoundError:
    data = {}
except Exception:
    raise SystemExit(1)
picked = data.get("pickedModels") if isinstance(data, dict) else None
value = picked.get(agent) if isinstance(picked, dict) else None
if not isinstance(value, list):
    value = []
sys.stdout.write(",".join(str(item) for item in value))
PYTHON
}

# Write every catalog agent's picked list into Magpie's settings. Other keys
# and other agents' picks are preserved; the file is replaced atomically at
# 0600. Magpie has no CLI for an individual pick, so this is the one write the
# deployment makes into Magpie's own store, and only for this key.
magpie_picked_write() {
    local settings python input index status
    settings=$(magpie_settings_file)
    python=$(magpie_python) || return 1
    input=$(mktemp "${TMPDIR:-/tmp}/magpie-picked.XXXXXX") || return 1
    {
        for (( index=0; index<${#MAGPIE_PICKED_AGENT[@]}; index++ )); do
            if [ "${MAGPIE_PICKED_AGENT[index]}" = dsh ] && ! magpie_dsh_compact_selected; then continue; fi
            if magpie_minimax_code_skipped "${MAGPIE_PICKED_AGENT[index]}"; then continue; fi
            if magpie_opencode_skipped "${MAGPIE_PICKED_AGENT[index]}"; then continue; fi
            if magpie_codex_profile_skipped "${MAGPIE_PICKED_AGENT[index]}"; then continue; fi
            printf '%s|%s\n' "${MAGPIE_PICKED_AGENT[index]}" \
                "$(magpie_picked_effective "${MAGPIE_PICKED_MODELS[index]}")"
        done
    } > "$input" || { rm -f "$input"; return 1; }
    "$python" - "$settings" "$input" <<'PYTHON'
import json
import os
import sys
import tempfile

settings, incoming_path = sys.argv[1], sys.argv[2]
incoming = {}
with open(incoming_path, encoding="utf-8") as handle:
    for line in handle:
        line = line.rstrip("\n")
        if not line:
            continue
        agent, models = line.split("|", 1)
        incoming[agent] = [model for model in models.split(",") if model]
data = {}
try:
    with open(settings, encoding="utf-8") as handle:
        data = json.load(handle)
except FileNotFoundError:
    data = {}
except Exception:
    raise SystemExit(1)
if not isinstance(data, dict):
    raise SystemExit(1)
picked = data.get("pickedModels")
if not isinstance(picked, dict):
    picked = {}
picked.update(incoming)
data["pickedModels"] = picked
folder = os.path.dirname(settings)
os.makedirs(folder, mode=0o700, exist_ok=True)
descriptor, temporary = tempfile.mkstemp(prefix="settings.", suffix=".tmp", dir=folder)
try:
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(data, handle, separators=(",", ":"), ensure_ascii=False)
        handle.write("\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, settings)
except BaseException:
    try:
        os.unlink(temporary)
    except OSError:
        pass
    raise
PYTHON
    status=$?
    rm -f "$input"
    return "$status"
}


# Whether the deployment runs against the real account home. The engine also
# runs outside the deployment, so it resolves the account home itself.
magpie_real_account_home() {
    if command -v installer_real_account_home >/dev/null 2>&1; then
        installer_real_account_home
        return $?
    fi
    local account_home
    account_home=$(magpie_account_home) || return 1
    [ -n "$account_home" ] && [ "$HOME" = "$account_home" ]
}

# The home directory of the current account.
magpie_account_home() {
    case "$(uname -s)" in
        Darwin)
            /usr/bin/dscl . -read "/Users/$(/usr/bin/id -un)" NFSHomeDirectory 2>/dev/null |
                /usr/bin/awk '{print $2}'
            ;;
        *)
            getent passwd "$(id -u)" 2>/dev/null | awk -F: '{print $6}'
            ;;
    esac
}

# The provider catalog: role, Magpie provider, key source, required, enabled.
magpie_catalog_providers() {
    local file=$1 line role preset source required enabled
    local variable rest path key
    MAGPIE_PROVIDER_ROLE=(); MAGPIE_PROVIDER_PRESET=(); MAGPIE_PROVIDER_SOURCE=(); MAGPIE_PROVIDER_REQUIRED=(); MAGPIE_PROVIDER_ENABLED=()
    MAGPIE_PROVIDER_ROLES=''
    MAGPIE_PROVIDER_PRESET_ROWS=''
    MAGPIE_PROVIDER_PRESET_IDS=''
    MAGPIE_PROVIDER_ENABLED_IDS=''
    MAGPIE_PROVIDER_DISABLED_IDS=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 5 provider || return 1
        role=${MAGPIE_ROW_FIELDS[0]}; preset=${MAGPIE_ROW_FIELDS[1]}
        source=${MAGPIE_ROW_FIELDS[2]}; required=${MAGPIE_ROW_FIELDS[3]}
        enabled=${MAGPIE_ROW_FIELDS[4]}
        magpie_name_ok "$role" || { magpie_fail "invalid provider role: $role"; return 1; }
        if magpie_list_contains "$MAGPIE_PROVIDER_ROLES" "$role"; then
            magpie_fail "duplicate provider role: $role"
            return 1
        fi
        case " $MAGPIE_PROVIDER_PRESETS " in
            *" $preset "*) ;;
            *) magpie_fail "unknown Magpie provider preset: $preset"; return 1 ;;
        esac
        if magpie_list_contains "$MAGPIE_PROVIDER_PRESET_ROWS" "$preset"; then
            magpie_fail "duplicate Magpie provider preset: $preset"
            return 1
        fi
        case "$source" in
            codex-account) ;;
            plugin-account) ;;
            env:*)
                variable=${source#env:}
                case "$variable" in
                    ''|*[!A-Z0-9_]*) magpie_fail "invalid provider key source: $source"; return 1 ;;
                esac ;;
            json:*)
                rest=${source#json:}
                key=${rest##*:}
                path=${rest%:*}
                case "$path" in
                    '~/'*|/*) ;;
                    *) magpie_fail "invalid provider key source: $source"; return 1 ;;
                esac
                case "$key" in
                    ''|*[!A-Za-z0-9._-]*) magpie_fail "invalid provider key source: $source"; return 1 ;;
                esac ;;
            *) magpie_fail "invalid provider key source: $source"; return 1 ;;
        esac
        case "$required" in
            yes|no) ;;
            *) magpie_fail "invalid provider required flag: $required"; return 1 ;;
        esac
        case "$enabled" in
            yes|no) ;;
            *) magpie_fail "invalid provider enabled flag: $enabled"; return 1 ;;
        esac
        MAGPIE_PROVIDER_ROLE+=("$role"); MAGPIE_PROVIDER_PRESET+=("$preset")
        MAGPIE_PROVIDER_SOURCE+=("$source"); MAGPIE_PROVIDER_REQUIRED+=("$required")
        MAGPIE_PROVIDER_ENABLED+=("$enabled")
        MAGPIE_PROVIDER_ROLES="$MAGPIE_PROVIDER_ROLES|$role|"
        MAGPIE_PROVIDER_PRESET_ROWS="$MAGPIE_PROVIDER_PRESET_ROWS|$role=$preset|"
        MAGPIE_PROVIDER_PRESET_IDS="$MAGPIE_PROVIDER_PRESET_IDS|$preset|"
        case "$enabled" in
            yes) MAGPIE_PROVIDER_ENABLED_IDS="$MAGPIE_PROVIDER_ENABLED_IDS|$preset|" ;;
            no) MAGPIE_PROVIDER_DISABLED_IDS="$MAGPIE_PROVIDER_DISABLED_IDS|$preset|" ;;
        esac
    done < "$file"
    return 0
}

# The model catalog: role, ordered candidate ids, required.
magpie_catalog_models() {
    local file=$1 line role candidates required candidate id provider model
    local -a candidate_list
    MAGPIE_MODEL_ROLE=(); MAGPIE_MODEL_CANDIDATES=(); MAGPIE_MODEL_REQUIRED=()
    MAGPIE_MODEL_ROLES=''
    MAGPIE_MODEL_CANDIDATE_ROWS=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 3 model || return 1
        role=${MAGPIE_ROW_FIELDS[0]}; candidates=${MAGPIE_ROW_FIELDS[1]}; required=${MAGPIE_ROW_FIELDS[2]}
        magpie_name_ok "$role" || { magpie_fail "invalid model role: $role"; return 1; }
        if magpie_list_contains "$MAGPIE_MODEL_ROLES" "$role"; then
            magpie_fail "duplicate model role: $role"
            return 1
        fi
        IFS=, read -r -a candidate_list <<< "$candidates"
        [ "${#candidate_list[@]}" -gt 0 ] || { magpie_fail "model role has no candidate: $role"; return 1; }
        for candidate in "${candidate_list[@]}"; do
            id=$candidate
            case "$candidate" in
                *'?'*) id=${candidate%?} ;;
            esac
            case "$id" in
                */*) provider=${id%%/*}; model=${id#*/} ;;
                *) magpie_fail "invalid model id: $candidate"; return 1 ;;
            esac
            magpie_name_ok "$provider" || { magpie_fail "invalid model id: $candidate"; return 1; }
            magpie_name_ok "$model" || { magpie_fail "invalid model id: $candidate"; return 1; }
        done
        case "$required" in
            yes|no) ;;
            *) magpie_fail "invalid model required flag: $required"; return 1 ;;
        esac
        MAGPIE_MODEL_ROLE+=("$role"); MAGPIE_MODEL_CANDIDATES+=("$candidates"); MAGPIE_MODEL_REQUIRED+=("$required")
        MAGPIE_MODEL_ROLES="$MAGPIE_MODEL_ROLES|$role|"
        MAGPIE_MODEL_CANDIDATE_ROWS="$MAGPIE_MODEL_CANDIDATE_ROWS|$role=$candidates|"
    done < "$file"
    return 0
}

# The explicit context catalog: provider/model, positive token count, and an
# optional comma list of the reasoning levels the model offers.
magpie_catalog_specs() {
    local file=$1 line id context reasoning provider model level count
    local -a level_list
    MAGPIE_SPEC_MODEL=(); MAGPIE_SPEC_CONTEXT=(); MAGPIE_SPEC_REASONING=()
    MAGPIE_SPEC_IDS=''
    MAGPIE_SPEC_CONTEXT_ROWS=''
    MAGPIE_SPEC_REASONING_ROWS=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$line"
        count=${#MAGPIE_ROW_FIELDS[@]}
        case "$count" in
            2|3) ;;
            *) magpie_fail "spec row needs 2 or 3 fields, found $count: $line"; return 1 ;;
        esac
        id=${MAGPIE_ROW_FIELDS[0]}; context=${MAGPIE_ROW_FIELDS[1]}
        reasoning=''
        [ "$count" = 3 ] && reasoning=${MAGPIE_ROW_FIELDS[2]}
        case "$id" in
            */*) provider=${id%%/*}; model=${id#*/} ;;
            *) magpie_fail "invalid model id: $id"; return 1 ;;
        esac
        magpie_name_ok "$provider" || { magpie_fail "invalid model id: $id"; return 1; }
        magpie_name_ok "$model" || { magpie_fail "invalid model id: $id"; return 1; }
        case "$context" in
            ''|*[!0-9]*) magpie_fail "invalid model context for $id"; return 1 ;;
        esac
        [ "$context" -gt 0 ] || { magpie_fail "invalid model context for $id"; return 1; }
        if [ -n "$reasoning" ]; then
            IFS=, read -r -a level_list <<< "$reasoning"
            for level in "${level_list[@]}"; do
                case " $MAGPIE_EFFORTS " in
                    *" $level "*) ;;
                    *) magpie_fail "unknown reasoning level in model spec for $id: $level"; return 1 ;;
                esac
            done
        fi
        if magpie_list_contains "$MAGPIE_SPEC_IDS" "$id"; then
            magpie_fail "duplicate model spec: $id"
            return 1
        fi
        MAGPIE_SPEC_MODEL+=("$id"); MAGPIE_SPEC_CONTEXT+=("$context"); MAGPIE_SPEC_REASONING+=("$reasoning")
        MAGPIE_SPEC_IDS="$MAGPIE_SPEC_IDS|$id|"
        MAGPIE_SPEC_CONTEXT_ROWS="$MAGPIE_SPEC_CONTEXT_ROWS|$id=$context|"
        MAGPIE_SPEC_REASONING_ROWS="$MAGPIE_SPEC_REASONING_ROWS|$id=$reasoning|"
    done < "$file"
    return 0
}

# Whether a group reaches a model role, directly or through a nested group.
# A group that only nests groups which nest nothing has no model role, and a
# cycle of group references reaches none either.
magpie_group_reaches_role() {
    local id=$1 depth=$2 members member member_role
    local -a member_list
    [ "$depth" -le 8 ] || return 1
    members=$(magpie_list_value "$MAGPIE_GROUP_MEMBERS" "$id") || return 1
    IFS=, read -r -a member_list <<< "$members"
    for member in "${member_list[@]}"; do
        magpie_member_split "$member" || return 1
        member_role=$MAGPIE_MEMBER_ROLE
        case "$member_role" in
            group/*) magpie_group_reaches_role "${member_role#group/}" $((depth + 1)) && return 0 ;;
            *) return 0 ;;
        esac
    done
    return 1
}

# The routing group catalog: id, members, routing, stays, listed, purpose, context.
magpie_catalog_groups() {
    local file=$1 line id members routing stays listed purpose context member
    local -a member_list
    MAGPIE_GROUP_ID=(); MAGPIE_GROUP_MEMBER=(); MAGPIE_GROUP_ROUTING=(); MAGPIE_GROUP_STAYS=(); MAGPIE_GROUP_LISTED=(); MAGPIE_GROUP_CONTEXT=()
    MAGPIE_GROUP_IDS=''
    MAGPIE_GROUP_MEMBERS=''
    MAGPIE_GROUP_ROUTING_ROWS=''
    MAGPIE_GROUP_STAYS_ROWS=''
    MAGPIE_GROUP_LISTED_ROWS=''
    MAGPIE_GROUP_CONTEXT_ROWS=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 7 group || return 1
        id=${MAGPIE_ROW_FIELDS[0]}; members=${MAGPIE_ROW_FIELDS[1]}
        routing=${MAGPIE_ROW_FIELDS[2]}; stays=${MAGPIE_ROW_FIELDS[3]}
        listed=${MAGPIE_ROW_FIELDS[4]}; purpose=${MAGPIE_ROW_FIELDS[5]}; context=${MAGPIE_ROW_FIELDS[6]}
        magpie_name_ok "$id" || { magpie_fail "invalid group id: $id"; return 1; }
        if magpie_list_contains "$MAGPIE_GROUP_IDS" "$id"; then
            magpie_fail "duplicate group id: $id"
            return 1
        fi
        IFS=, read -r -a member_list <<< "$members"
        [ "${#member_list[@]}" -gt 0 ] || { magpie_fail "group has no member: $id"; return 1; }
        for member in "${member_list[@]}"; do
            magpie_member_split "$member" || return 1
            magpie_name_ok "${MAGPIE_MEMBER_ROLE#group/}" || { magpie_fail "invalid group member: $member"; return 1; }
        done
        case "$routing" in
            drain) ;;
            *) magpie_fail "unknown routing mode: $routing"; return 1 ;;
        esac
        case "$stays" in
            auto) ;;
            *) magpie_fail "unknown stay mode: $stays"; return 1 ;;
        esac
        case "$listed" in
            yes|no) ;;
            *) magpie_fail "invalid group listed flag: $listed"; return 1 ;;
        esac
        [ -n "$purpose" ] || { magpie_fail "group has no purpose: $id"; return 1; }
        case "$context" in
            smallest) ;;
            *) magpie_fail "unknown group context policy: $context"; return 1 ;;
        esac
        MAGPIE_GROUP_ID+=("$id"); MAGPIE_GROUP_MEMBER+=("$members")
        MAGPIE_GROUP_ROUTING+=("$routing"); MAGPIE_GROUP_STAYS+=("$stays"); MAGPIE_GROUP_LISTED+=("$listed"); MAGPIE_GROUP_CONTEXT+=("$context")
        MAGPIE_GROUP_IDS="$MAGPIE_GROUP_IDS|$id|"
        MAGPIE_GROUP_MEMBERS="$MAGPIE_GROUP_MEMBERS|$id=$members|"
        MAGPIE_GROUP_ROUTING_ROWS="$MAGPIE_GROUP_ROUTING_ROWS|$id=$routing|"
        MAGPIE_GROUP_STAYS_ROWS="$MAGPIE_GROUP_STAYS_ROWS|$id=$stays|"
        MAGPIE_GROUP_LISTED_ROWS="$MAGPIE_GROUP_LISTED_ROWS|$id=$listed|"
        MAGPIE_GROUP_CONTEXT_ROWS="$MAGPIE_GROUP_CONTEXT_ROWS|$id=$context|"
    done < "$file"
    return 0
}

# The gateway routes the deployment offers. The gateway owns these routes:
# their routing, their members and their published id. The deployment names
# them in the pickers and never writes them, so every picker entry is an id
# the gateway serves.
magpie_catalog_families() {
    local file=$1 line name id providers purpose provider
    MAGPIE_FAMILY_NAME=(); MAGPIE_FAMILY_ID=()
    MAGPIE_FAMILY_NAMES=''
    MAGPIE_FAMILY_IDS=''
    MAGPIE_FAMILY_ID_NAMES=''
    MAGPIE_FAMILY_PROVIDERS_ROWS=''
    local -a provider_list
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 4 family || return 1
        name=${MAGPIE_ROW_FIELDS[0]}; id=${MAGPIE_ROW_FIELDS[1]}
        providers=${MAGPIE_ROW_FIELDS[2]}; purpose=${MAGPIE_ROW_FIELDS[3]}
        magpie_name_ok "$name" || { magpie_fail "invalid family name: $name"; return 1; }
        case "$id" in
            */*) ;;
            *) magpie_fail "invalid family id: $id"; return 1 ;;
        esac
        if magpie_list_contains "$MAGPIE_FAMILY_NAMES" "$name"; then
            magpie_fail "duplicate family name: $name"
            return 1
        fi
        if magpie_list_contains "$MAGPIE_FAMILY_IDS" "$id"; then
            magpie_fail "duplicate family id: $id"
            return 1
        fi
        [ -n "$providers" ] || { magpie_fail "family has no providers: $name"; return 1; }
        IFS=, read -r -a provider_list <<< "$providers"
        for provider in "${provider_list[@]}"; do
            magpie_name_ok "$provider" || { magpie_fail "invalid family provider: $provider"; return 1; }
            magpie_list_contains "$MAGPIE_PROVIDER_PRESET_IDS" "$provider" ||
                { magpie_fail "family $name names an undeclared provider: $provider"; return 1; }
        done
        [ -n "$purpose" ] || { magpie_fail "family has no purpose: $name"; return 1; }
        MAGPIE_FAMILY_NAME+=("$name"); MAGPIE_FAMILY_ID+=("$id")
        MAGPIE_FAMILY_NAMES="$MAGPIE_FAMILY_NAMES|$name|"
        MAGPIE_FAMILY_IDS="$MAGPIE_FAMILY_IDS|$id|"
        MAGPIE_FAMILY_ID_NAMES="$MAGPIE_FAMILY_ID_NAMES|$id=$name|"
        MAGPIE_FAMILY_PROVIDERS_ROWS="$MAGPIE_FAMILY_PROVIDERS_ROWS|$name=$providers|"
    done < "$file"
    return 0
}

# The plugin catalog: name, npm package, pinned version, enabled.
magpie_catalog_plugins() {
    local file=$1 line name source version enabled
    MAGPIE_PLUGIN_NAME=(); MAGPIE_PLUGIN_SOURCE=(); MAGPIE_PLUGIN_VERSION=(); MAGPIE_PLUGIN_ENABLED=()
    MAGPIE_PLUGIN_NAMES=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 4 plugin || return 1
        name=${MAGPIE_ROW_FIELDS[0]}; source=${MAGPIE_ROW_FIELDS[1]}
        version=${MAGPIE_ROW_FIELDS[2]}; enabled=${MAGPIE_ROW_FIELDS[3]}
        magpie_name_ok "$name" || { magpie_fail "invalid plugin name: $name"; return 1; }
        if magpie_list_contains "$MAGPIE_PLUGIN_NAMES" "$name"; then
            magpie_fail "duplicate plugin name: $name"
            return 1
        fi
        case "$source" in
            ''|*[!A-Za-z0-9._@/-]*) magpie_fail "invalid plugin source: $source"; return 1 ;;
        esac
        case "$source" in
            @*/?*) ;;
            @*) magpie_fail "invalid plugin source: $source"; return 1 ;;
            */?*) ;;
            */*) magpie_fail "invalid plugin source: $source"; return 1 ;;
        esac
        case "$version" in
            ''|*[!0-9.]*|.*|*.|*..*) magpie_fail "invalid plugin version: $version"; return 1 ;;
        esac
        case "$enabled" in
            yes|no) ;;
            *) magpie_fail "invalid plugin enabled flag: $enabled"; return 1 ;;
        esac
        MAGPIE_PLUGIN_NAME+=("$name"); MAGPIE_PLUGIN_SOURCE+=("$source")
        MAGPIE_PLUGIN_VERSION+=("$version"); MAGPIE_PLUGIN_ENABLED+=("$enabled")
        MAGPIE_PLUGIN_NAMES="$MAGPIE_PLUGIN_NAMES|$name|"
    done < "$file"
    return 0
}

# The agent visibility catalog: agent, names the agent is shown.
magpie_catalog_visible() {
    local file=$1 line agent names name
    local -a name_list
    MAGPIE_VISIBLE_AGENT=(); MAGPIE_VISIBLE_NAMES=()
    MAGPIE_VISIBLE_AGENTS=''
    MAGPIE_VISIBLE_ROWS=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 2 visible || return 1
        agent=${MAGPIE_ROW_FIELDS[0]}; names=${MAGPIE_ROW_FIELDS[1]}
        magpie_name_ok "$agent" || { magpie_fail "invalid visible agent: $agent"; return 1; }
        if magpie_list_contains "$MAGPIE_VISIBLE_AGENTS" "$agent"; then
            magpie_fail "duplicate visible agent: $agent"
            return 1
        fi
        IFS=, read -r -a name_list <<< "$names"
        [ "${#name_list[@]}" -gt 0 ] || { magpie_fail "visible agent has no name: $agent"; return 1; }
        for name in "${name_list[@]}"; do
            magpie_name_ok "$name" || { magpie_fail "invalid visible name: $name"; return 1; }
        done
        MAGPIE_VISIBLE_AGENT+=("$agent"); MAGPIE_VISIBLE_NAMES+=("$names")
        MAGPIE_VISIBLE_AGENTS="$MAGPIE_VISIBLE_AGENTS|$agent|"
        MAGPIE_VISIBLE_ROWS="$MAGPIE_VISIBLE_ROWS|$agent=$names|"
    done < "$file"
    return 0
}

# The per-agent picked model catalog: agent, entries. A group entry is
# group/<id>; a model entry is provider/model.
magpie_catalog_picked() {
    local file=$1 line agent entries entry provider model
    local -a entry_list
    MAGPIE_PICKED_AGENT=(); MAGPIE_PICKED_MODELS=()
    MAGPIE_PICKED_AGENTS=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 2 picked || return 1
        agent=${MAGPIE_ROW_FIELDS[0]}; entries=${MAGPIE_ROW_FIELDS[1]}
        magpie_name_ok "$agent" || { magpie_fail "invalid picked agent: $agent"; return 1; }
        if magpie_list_contains "$MAGPIE_PICKED_AGENTS" "$agent"; then
            magpie_fail "duplicate picked agent: $agent"
            return 1
        fi
        IFS=, read -r -a entry_list <<< "$entries"
        [ "${#entry_list[@]}" -gt 0 ] || { magpie_fail "picked agent has no entry: $agent"; return 1; }
        for entry in "${entry_list[@]}"; do
            case "$entry" in
                group/*)
                    magpie_name_ok "${entry#group/}" ||
                        { magpie_fail "invalid picked group: $entry"; return 1; } ;;
                */*)
                    provider=${entry%%/*}; model=${entry#*/}
                    magpie_name_ok "$provider" ||
                        { magpie_fail "invalid picked provider: $entry"; return 1; }
                    case "$model" in
                        ''|*[!A-Za-z0-9._:/-]*) magpie_fail "invalid picked model: $entry"; return 1 ;;
                    esac ;;
                *)
                    magpie_fail "picked entry is not group/<id> or provider/model: $entry"
                    return 1 ;;
            esac
        done
        MAGPIE_PICKED_AGENT+=("$agent"); MAGPIE_PICKED_MODELS+=("$entries")
        MAGPIE_PICKED_AGENTS="$MAGPIE_PICKED_AGENTS|$agent|"
    done < "$file"
    return 0
}

# The agent wiring catalog: agent, group, owner, enabled, default effort.
magpie_catalog_wiring() {
    local file=$1 line agent group owner enabled effort
    MAGPIE_WIRING_AGENT=(); MAGPIE_WIRING_GROUP=(); MAGPIE_WIRING_OWNER=(); MAGPIE_WIRING_ENABLED=()
    MAGPIE_WIRING_EFFORT=(); MAGPIE_WIRING_ROWS=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 5 wiring || return 1
        agent=${MAGPIE_ROW_FIELDS[0]}; group=${MAGPIE_ROW_FIELDS[1]}
        owner=${MAGPIE_ROW_FIELDS[2]}; enabled=${MAGPIE_ROW_FIELDS[3]}; effort=${MAGPIE_ROW_FIELDS[4]}
        magpie_name_ok "$agent" || { magpie_fail "invalid wiring agent: $agent"; return 1; }
        case "$group" in
            -|group/*) ;;
            *) magpie_fail "invalid wiring group: $group"; return 1 ;;
        esac
        case "$owner" in
            repo|magpie|inherited) ;;
            *) magpie_fail "unknown wiring owner: $owner"; return 1 ;;
        esac
        case "$enabled" in
            yes|no) ;;
            *) magpie_fail "invalid wiring enabled flag: $enabled"; return 1 ;;
        esac
        case "$effort" in
            none|minimal|low|medium|high|xhigh|max) ;;
            -)
                case "$agent" in
                    dsh-tui|minimax-code) ;;
                    *) magpie_fail "wiring agent $agent needs a default effort"; return 1 ;;
                esac ;;
            *) magpie_fail "unknown wiring effort: $effort"; return 1 ;;
        esac
        MAGPIE_WIRING_AGENT+=("$agent"); MAGPIE_WIRING_GROUP+=("$group")
        MAGPIE_WIRING_OWNER+=("$owner"); MAGPIE_WIRING_ENABLED+=("$enabled")
        MAGPIE_WIRING_EFFORT+=("$effort")
        MAGPIE_WIRING_ROWS="$MAGPIE_WIRING_ROWS|$agent=$group=$owner=$enabled|"
    done < "$file"
    return 0
}

# The supervision catalog: the route that does the work, the route that
# reviews it, and the mechanism that connects the two.
magpie_catalog_supervision() {
    local file=$1 line agent executor supervisor mechanism enabled index
    MAGPIE_SUPERVISION_AGENT=(); MAGPIE_SUPERVISION_EXECUTOR=()
    MAGPIE_SUPERVISION_SUPERVISOR=(); MAGPIE_SUPERVISION_MECHANISM=()
    MAGPIE_SUPERVISION_ENABLED=()
    MAGPIE_SUPERVISION_ROWS=''
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        magpie_row_fields "$line" 5 supervision || return 1
        agent=${MAGPIE_ROW_FIELDS[0]}; executor=${MAGPIE_ROW_FIELDS[1]}
        supervisor=${MAGPIE_ROW_FIELDS[2]}; mechanism=${MAGPIE_ROW_FIELDS[3]}
        enabled=${MAGPIE_ROW_FIELDS[4]}
        magpie_name_ok "$agent" || { magpie_fail "invalid supervision agent: $agent"; return 1; }
        case "$executor" in
            group/*)
                magpie_list_contains "$MAGPIE_GROUP_IDS" "${executor#group/}" ||
                    { magpie_fail "supervision agent $agent names an undeclared executor group: ${executor#group/}"; return 1; } ;;
            *)
                magpie_fail "invalid supervision executor: $executor"
                return 1 ;;
        esac
        case "$supervisor" in
            -) ;;
            group/*)
                magpie_list_contains "$MAGPIE_GROUP_IDS" "${supervisor#group/}" ||
                    { magpie_fail "supervision agent $agent names an undeclared supervisor group: ${supervisor#group/}"; return 1; } ;;
            *)
                magpie_fail "invalid supervision supervisor: $supervisor"
                return 1 ;;
        esac
        case "$mechanism" in
            native-advisor|subagent|orchestrator|profile|route-only|none) ;;
            *)
                magpie_fail "unknown supervision mechanism: $mechanism"
                return 1 ;;
        esac
        # The mechanism decides which direction the pair runs. Native advice
        # and reviewer children keep the workhorse executor and put the strong
        # route second. An orchestrator runs its main session on the strong
        # route and delegates work to workhorse children.
        case "$mechanism" in
            native-advisor|subagent)
                case "$supervisor" in
                    group/advisor) ;;
                    -) magpie_fail "supervision agent $agent $mechanism needs a supervisor route"; return 1 ;;
                    *) magpie_fail "supervision agent $agent supervisor must be group/advisor: $supervisor"; return 1 ;;
                esac ;;
            orchestrator)
                case "$supervisor" in
                    group/workhorse) ;;
                    -) magpie_fail "supervision agent $agent orchestrator needs a worker route"; return 1 ;;
                    *) magpie_fail "supervision agent $agent orchestrator worker route must be group/workhorse: $supervisor"; return 1 ;;
                esac
                [ "$executor" = group/advisor ] ||
                    { magpie_fail "supervision agent $agent orchestrator executor must be group/advisor: $executor"; return 1; } ;;
        esac
        case "$enabled" in
            yes|no) ;;
            *)
                magpie_fail "invalid supervision enabled flag: $enabled"
                return 1 ;;
        esac
        if magpie_list_value "$MAGPIE_SUPERVISION_ROWS" "$agent" >/dev/null; then
            magpie_fail "supervision names the agent twice: $agent"
            return 1
        fi
        MAGPIE_SUPERVISION_AGENT+=("$agent"); MAGPIE_SUPERVISION_EXECUTOR+=("$executor")
        MAGPIE_SUPERVISION_SUPERVISOR+=("$supervisor")
        MAGPIE_SUPERVISION_MECHANISM+=("$mechanism")
        MAGPIE_SUPERVISION_ENABLED+=("$enabled")
        MAGPIE_SUPERVISION_ROWS="$MAGPIE_SUPERVISION_ROWS|$agent=$mechanism=$enabled|"
    done < "$file"
    # The routes the adapters use, once the catalog has decided them. A row
    # that names no supervisor route leaves its adapter's route empty.
    if index=$(magpie_supervision_index minimax); then
        MAGPIE_MINIMAX_ADVISOR_TARGET=${MAGPIE_SUPERVISION_SUPERVISOR[index]}
        [ "$MAGPIE_MINIMAX_ADVISOR_TARGET" != '-' ] || MAGPIE_MINIMAX_ADVISOR_TARGET=''
    fi
    if index=$(magpie_supervision_index claude); then
        MAGPIE_CLAUDE_ADVISOR_ROUTE=${MAGPIE_SUPERVISION_SUPERVISOR[index]}
        [ "$MAGPIE_CLAUDE_ADVISOR_ROUTE" != '-' ] || MAGPIE_CLAUDE_ADVISOR_ROUTE=''
    fi
    return 0
}

# The index of one supervision row.
magpie_supervision_index() {
    local agent=$1 index
    for (( index=0; index<${#MAGPIE_SUPERVISION_AGENT[@]}; index++ )); do
        if [ "${MAGPIE_SUPERVISION_AGENT[index]}" = "$agent" ]; then
            printf '%s' "$index"
            return 0
        fi
    done
    return 1
}

# The mechanisms this adapter implements, per client. A mechanism the catalog
# names and no adapter implements writes nothing and reports `unimplemented`.
magpie_supervision_implemented() {
    local agent=$1 mechanism=$2
    case "$agent:$mechanism" in
        minimax:native-advisor|claude:native-advisor|opencode:orchestrator|codex:orchestrator) return 0 ;;
    esac
    return 1
}

# Magpie's own id for a client, when its wiring row uses another name. MiniMax
# Code is `minimax` in the client catalog and `minimax-code` in the gateway.
magpie_supervision_wiring_agent() {
    case "$1" in
        minimax) printf 'minimax-code' ;;
        *) printf '%s' "$1" ;;
    esac
}

# The second route one client's row names: the reviewer for a native advisor
# or reviewer child, or the worker route for an orchestrator.
magpie_supervision_route() {
    local index
    index=$(magpie_supervision_index "$1") || return 1
    [ "${MAGPIE_SUPERVISION_SUPERVISOR[index]}" != '-' ] || return 1
    printf '%s' "${MAGPIE_SUPERVISION_SUPERVISOR[index]}"
}

# Whether one client's supervision pair applies on this run: the row is
# enabled, its mechanism has an adapter here, its wiring row is enabled, and
# the bootstrap selection includes the client. Prints on, gated, or
# unimplemented.
magpie_supervision_gate() {
    local agent=$1 index
    index=$(magpie_supervision_index "$agent") || { printf 'gated'; return 0; }
    [ "${MAGPIE_SUPERVISION_ENABLED[index]}" = yes ] || { printf 'gated'; return 0; }
    magpie_supervision_implemented "$agent" "${MAGPIE_SUPERVISION_MECHANISM[index]}" ||
        { printf 'unimplemented'; return 0; }
    magpie_wiring_enabled "$(magpie_supervision_wiring_agent "$agent")" ||
        { printf 'gated'; return 0; }
    magpie_agent_selected "$agent" || { printf 'gated'; return 0; }
    printf 'on'
}

magpie_routes() {
    local first=0 last index agent state
    if [ "$#" -gt 1 ]; then
        magpie_fail 'usage: dotfiles-magpie routes [client]'
        return 1
    fi
    magpie_catalog_validate "$(magpie_catalog_dir)" || return 1
    last=$(( ${#MAGPIE_SUPERVISION_AGENT[@]} - 1 ))
    if [ "$last" -lt 0 ]; then
        magpie_fail 'supervision catalog has no clients'
        return 1
    fi
    if [ "$#" -eq 1 ]; then
        case "$1" in
            mcode|minimax-code) agent=minimax ;;
            dsh-tui) agent=dsh ;;
            *) agent=$1 ;;
        esac
        first=$(magpie_supervision_index "$agent") || { magpie_fail 'unknown supervision client'; return 1; }
        last=$first
    fi
    for (( index=first; index<=last; index++ )); do
        agent=${MAGPIE_SUPERVISION_AGENT[index]}
        # The offline view reports every catalog client independently of a
        # deployment run's selection.
        state=$(unset DEPLOY_AGENTS; magpie_supervision_gate "$agent") || return 1
        [ "$state" != on ] || state=configured
        printf 'route|%s|%s|%s|%s|%s\n' "$agent" "${MAGPIE_SUPERVISION_EXECUTOR[index]}" \
            "${MAGPIE_SUPERVISION_SUPERVISOR[index]}" "${MAGPIE_SUPERVISION_MECHANISM[index]}" "$state"
    done
}

# Fail when the catalog enables a pair whose mechanism has no adapter here.
# The catalog validator accepts the row, because the intent is allowed to name
# a mechanism this deployment has not built yet; only an apply must refuse it.
magpie_supervision_check_adapters() {
    local index
    for (( index=0; index<${#MAGPIE_SUPERVISION_AGENT[@]}; index++ )); do
        [ "${MAGPIE_SUPERVISION_ENABLED[index]}" = yes ] || continue
        magpie_supervision_implemented "${MAGPIE_SUPERVISION_AGENT[index]}" "${MAGPIE_SUPERVISION_MECHANISM[index]}" && continue
        magpie_fail "supervision agent ${MAGPIE_SUPERVISION_AGENT[index]} names the mechanism ${MAGPIE_SUPERVISION_MECHANISM[index]}, which this deployment does not implement"
        return 1
    done
    return 0
}

# Validate the catalogs against each other. A bad catalog is rejected by
# name before the deployment writes a file.
magpie_catalog_validate() {
    local dir=${1:-}
    [ -n "$dir" ] || dir=$(magpie_catalog_dir)
    local providers="$dir/providers.tsv" models="$dir/models.tsv" specs="$dir/specs.tsv"
    local groups="$dir/groups.tsv" wiring="$dir/wiring.tsv" visible="$dir/visible.tsv"
    local plugins="$dir/plugins.tsv" picked="$dir/picked.tsv"
    local families="$dir/families.tsv" supervision="$dir/supervision.tsv"
    local file line member role candidates candidate id provider agent names name family
    local member_list_text entry executor mechanism enabled wired group owner
    local pair_index pick_index gateway_agent supervisor line_number
    local -a candidate_list member_list name_list entry_list
    for file in "$providers" "$models" "$specs" "$groups" "$wiring" "$visible" "$plugins" "$picked" "$families" "$supervision"; do
        [ -f "$file" ] || { magpie_fail "catalog is missing: ${file##*/}"; return 1; }
        [ ! -L "$file" ] || { magpie_fail "catalog is a symlink: ${file##*/}"; return 1; }
    done
    # No catalog value carries a credential. The scan runs before the shape
    # checks, so a pasted key is reported as a credential.
    for file in "$providers" "$models" "$specs" "$groups" "$wiring" "$visible" "$plugins" "$picked" "$families" "$supervision"; do
        line_number=0
        while IFS= read -r line || [ -n "$line" ]; do
            line_number=$((line_number + 1))
            line=${line%$'\r'}
            case "$line" in ''|\#*) continue ;; esac
            IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$line"
            for member in "${MAGPIE_ROW_FIELDS[@]}"; do
                if magpie_value_is_secret "$member"; then
                    magpie_fail "catalog value looks like a credential: ${file##*/}:$line_number"
                    return 1
                fi
            done
        done < "$file"
    done
    magpie_catalog_providers "$providers" || return 1
    magpie_catalog_models "$models" || return 1
    magpie_catalog_groups "$groups" || return 1
    magpie_catalog_families "$families" || return 1
    magpie_catalog_wiring "$wiring" || return 1
    magpie_catalog_supervision "$supervision" || return 1
    magpie_catalog_visible "$visible" || return 1
    magpie_catalog_picked "$picked" || return 1
    magpie_catalog_specs "$specs" || return 1
    magpie_catalog_plugins "$plugins" || return 1
    # Every model candidate names a declared Magpie provider.
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$line"
        role=${MAGPIE_ROW_FIELDS[0]}; candidates=${MAGPIE_ROW_FIELDS[1]}
        IFS=, read -r -a candidate_list <<< "$candidates"
        for candidate in "${candidate_list[@]}"; do
            case "$candidate" in
                *'?'*) candidate=${candidate%?} ;;
            esac
            provider=${candidate%%/*}
            case " $MAGPIE_PROVIDER_PRESETS " in
                *" $provider "*) ;;
                *) magpie_fail "model role $role names an undeclared provider: $provider"; return 1 ;;
            esac
        done
    done < "$models"
    # Every group member exists, and every group reaches a model role.
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$line"
        id=${MAGPIE_ROW_FIELDS[0]}; member_list_text=${MAGPIE_ROW_FIELDS[1]}
        IFS=, read -r -a member_list <<< "$member_list_text"
        for member in "${member_list[@]}"; do
            magpie_member_split "$member" || return 1
            case "$MAGPIE_MEMBER_ROLE" in
                group/*)
                    if [ "${MAGPIE_MEMBER_ROLE#group/}" = "$id" ]; then
                        magpie_fail "group $id references itself"
                        return 1
                    fi
                    if ! magpie_list_contains "$MAGPIE_GROUP_IDS" "${MAGPIE_MEMBER_ROLE#group/}"; then
                        magpie_fail "group $id names an undeclared group: ${MAGPIE_MEMBER_ROLE#group/}"
                        return 1
                    fi ;;
                *)
                    if ! magpie_list_contains "$MAGPIE_MODEL_ROLES" "$MAGPIE_MEMBER_ROLE"; then
                        magpie_fail "group $id names an unknown model role: $MAGPIE_MEMBER_ROLE"
                        return 1
                    fi ;;
            esac
        done
        if ! magpie_group_reaches_role "$id" 0; then
            magpie_fail "group $id has no model role"
            return 1
        fi
    done < "$groups"
    # Every wired group exists, and an inherited wiring names no group.
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$line"
        agent=${MAGPIE_ROW_FIELDS[0]}; group=${MAGPIE_ROW_FIELDS[1]}; owner=${MAGPIE_ROW_FIELDS[2]}
        if [ "$group" = '-' ]; then
            if [ "$owner" != inherited ]; then
                magpie_fail "agent $agent inherits its wiring but names owner $owner"
                return 1
            fi
            continue
        fi
        if ! magpie_list_contains "$MAGPIE_GROUP_IDS" "${group#group/}"; then
            magpie_fail "agent $agent names an undeclared group: ${group#group/}"
            return 1
        fi
    done < "$wiring"
    # A supervising pair is the client's wiring, not a second opinion about
    # it: an enabled row runs on the group its wiring row names, that row is
    # enabled, and the mechanism has an adapter in this deployment. A pair with
    # no supervisor route can never be enabled, because there is nothing to
    # review on.
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$line"
        agent=${MAGPIE_ROW_FIELDS[0]}; executor=${MAGPIE_ROW_FIELDS[1]}
        mechanism=${MAGPIE_ROW_FIELDS[3]}; enabled=${MAGPIE_ROW_FIELDS[4]}
        case "$mechanism" in
            route-only|none)
                if [ "${MAGPIE_ROW_FIELDS[2]}" != '-' ]; then
                    magpie_fail "supervision agent $agent has no supervisor mechanism but names a route"
                    return 1
                fi
                if [ "$enabled" = yes ]; then
                    magpie_fail "supervision agent $agent cannot be enabled: $mechanism has no supervisor"
                    return 1
                fi
                continue ;;
        esac
        [ "$enabled" = yes ] || continue
        magpie_supervision_implemented "$agent" "$mechanism" || continue
        wired=$(magpie_wiring_group "$(magpie_supervision_wiring_agent "$agent")" || true)
        if [ -z "$wired" ]; then
            magpie_fail "supervision agent $agent is enabled but has no wiring row"
            return 1
        fi
        if [ "$wired" != "$executor" ]; then
            magpie_fail "supervision agent $agent runs on $executor but its wiring row names $wired"
            return 1
        fi
    done < "$supervision"
    # Every narrowed agent is a declared agent, and every name it is shown is a
    # declared group, Magpie provider, or gateway route the deployment offers.
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$line"
        agent=${MAGPIE_ROW_FIELDS[0]}; names=${MAGPIE_ROW_FIELDS[1]}
        if ! magpie_list_value "$MAGPIE_WIRING_ROWS" "$agent" >/dev/null; then
            magpie_fail "visible names an unknown agent: $agent"
            return 1
        fi
        IFS=, read -r -a name_list <<< "$names"
        for name in "${name_list[@]}"; do
            if magpie_list_contains "$MAGPIE_GROUP_IDS" "$name"; then continue; fi
            if magpie_list_contains "$MAGPIE_PROVIDER_PRESET_IDS" "$name"; then continue; fi
            if magpie_list_contains "$MAGPIE_FAMILY_NAMES" "$name"; then continue; fi
            magpie_fail "visible agent $agent names an unknown group, provider or route: $name"
            return 1
        done
    done < "$visible"
    # Every picked agent has a visible row, and every picked entry is a
    # declared group or provider inside that row.
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        IFS='|' read -r -a MAGPIE_ROW_FIELDS <<< "$line"
        agent=${MAGPIE_ROW_FIELDS[0]}; entries=${MAGPIE_ROW_FIELDS[1]}
        names=$(magpie_list_value "$MAGPIE_VISIBLE_ROWS" "$agent") ||
            { magpie_fail "picked names an agent with no visible row: $agent"; return 1; }
        IFS=, read -r -a entry_list <<< "$entries"
        for entry in "${entry_list[@]}"; do
            case "$entry" in
                group/*)
                    id=${entry#group/}
                    if ! magpie_list_contains "$MAGPIE_GROUP_IDS" "$id"; then
                        magpie_fail "picked group is not declared: $entry"
                        return 1
                    fi
                    if ! magpie_csv_contains "$names" "$id"; then
                        magpie_fail "picked group is not visible to $agent: $entry"
                        return 1
                    fi ;;
                *)
                    # A gateway route is picked by the id the gateway
                    # publishes, and it must be visible to the agent by the
                    # name the gateway reports.
                    if magpie_list_contains "$MAGPIE_FAMILY_IDS" "$entry"; then
                        family=$(magpie_list_value "$MAGPIE_FAMILY_ID_NAMES" "$entry")
                        if ! magpie_csv_contains "$names" "$family"; then
                            magpie_fail "picked route is not visible to $agent: $entry"
                            return 1
                        fi
                        continue
                    fi
                    provider=${entry%%/*}
                    if ! magpie_list_contains "$MAGPIE_PROVIDER_PRESET_IDS" "$provider"; then
                        magpie_fail "picked model names an undeclared provider: $entry"
                        return 1
                    fi
                    if ! magpie_csv_contains "$names" "$provider"; then
                        magpie_fail "picked provider is not visible to $agent: $entry"
                        return 1
                    fi ;;
            esac
        done
    done < "$picked"
    for id in "${MAGPIE_SPEC_MODEL[@]}"; do
        provider=${id%%/*}
        if ! magpie_list_contains "$MAGPIE_PROVIDER_PRESET_IDS" "$provider"; then
            magpie_fail "model spec names an undeclared provider: $id"
            return 1
        fi
    done
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        agent=${line%%|*}; entries=${line#*|}
        IFS=, read -r -a entry_list <<< "$entries"
        for entry in "${entry_list[@]}"; do
            case "$entry" in
                group/*|auto/*) continue ;;
            esac
            if ! magpie_list_contains "$MAGPIE_SPEC_IDS" "$entry"; then
                magpie_fail "picked model has no context spec: $entry"
                return 1
            fi
        done
    done < "$picked"
    # The picker check above already requires each selected group to be visible.
    for (( pair_index=0; pair_index<${#MAGPIE_SUPERVISION_AGENT[@]}; pair_index++ )); do
        [ "${MAGPIE_SUPERVISION_ENABLED[pair_index]}" = yes ] || continue
        agent=${MAGPIE_SUPERVISION_AGENT[pair_index]}
        magpie_supervision_implemented "$agent" "${MAGPIE_SUPERVISION_MECHANISM[pair_index]}" || continue
        gateway_agent=$(magpie_supervision_wiring_agent "$agent")
        magpie_wiring_enabled "$gateway_agent" || continue
        supervisor=${MAGPIE_SUPERVISION_SUPERVISOR[pair_index]}
        names=''
        for (( pick_index=0; pick_index<${#MAGPIE_PICKED_AGENT[@]}; pick_index++ )); do
            [ "${MAGPIE_PICKED_AGENT[pick_index]}" = "$gateway_agent" ] || continue
            names=${MAGPIE_PICKED_MODELS[pick_index]}
            break
        done
        if ! magpie_csv_contains "$names" "$supervisor"; then
            magpie_fail "supervision agent $agent requires $supervisor in picked.tsv"
            return 1
        fi
    done
    return 0
}

# The gateway the deployment talks to, and whether it answers.
magpie_gateway_status() {
    MAGPIE_GATEWAY_JSON=$(magpie_run status --json 2>/dev/null) || return 1
    MAGPIE_GATEWAY=$(printf '%s' "$MAGPIE_GATEWAY_JSON" |
        sed -n 's/.*"gateway"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n1)
    # The native CLI reports the address it listens on as "url" or "addr".
    if [ -z "$MAGPIE_GATEWAY" ]; then
        MAGPIE_GATEWAY=$(printf '%s' "$MAGPIE_GATEWAY_JSON" |
            sed -n 's/.*"url"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n1)
    fi
    if [ -z "$MAGPIE_GATEWAY" ]; then
        MAGPIE_GATEWAY=$(printf '%s' "$MAGPIE_GATEWAY_JSON" |
            sed -n 's/.*"addr"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n1)
        [ -n "$MAGPIE_GATEWAY" ] && MAGPIE_GATEWAY="http://$MAGPIE_GATEWAY"
    fi
    [ -n "$MAGPIE_GATEWAY" ] || MAGPIE_GATEWAY="$MAGPIE_GATEWAY_DEFAULT"
    return 0
}

# Whether a status response is a well-formed JSON object that explicitly
# reports the boolean true for "running". A missing key, a false, a string, a
# number, or malformed JSON is not readiness: the gateway must say so itself.
magpie_status_running_true() {
    local json=$1 python
    python=$(magpie_python) || return 1
    printf '%s' "$json" | "$python" -c '
import json
import sys

try:
    data = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
if not isinstance(data, dict) or data.get("running") is not True:
    raise SystemExit(1)
'
}

# Whether the gateway answers. The status report is the source of truth: only
# a well-formed response with boolean "running": true is ready.
magpie_gateway_ready() {
    magpie_gateway_status || return 1
    magpie_status_running_true "$MAGPIE_GATEWAY_JSON" || return 1
    return 0
}

# The directory the native gateway lifecycle owns.
magpie_lifecycle_dir() {
    printf '%s' "$(magpie_state_dir)/gateway"
}

# Whether any component of a path, including the leaf, is a symbolic link.
# `-L` matches a dangling link too, which an existence test would silently
# skip. The walk stops at the home: a symlinked home is the device's own
# boundary, not a component the deployment is about to write through.
magpie_path_has_symlink() {
    local path=$1 parent
    while :; do
        [ -n "$path" ] || return 1
        case "$path" in
            "$HOME"|/|.) return 1 ;;
        esac
        if [ -L "$path" ]; then
            return 0
        fi
        parent=$(dirname "$path") || return 1
        [ "$parent" != "$path" ] || return 1
        path=$parent
    done
}

# The gateway lifecycle must own a plain directory tree. A symlink in a parent
# or at the pid/log leaf belongs to the device: the deployment never writes
# through it, removes it, or trusts a pid it names. Refuse before creating
# directories, appending a log, writing a pid, or signalling a process. Callers
# check this before any lifecycle read or write.
magpie_lifecycle_paths_safe() {
    local lifecycle pid log
    lifecycle=$(magpie_lifecycle_dir) || return 1
    pid="$lifecycle/gateway.pid"
    log="$lifecycle/gateway.log"
    if magpie_path_has_symlink "$lifecycle"; then return 1; fi
    if magpie_path_has_symlink "$pid"; then return 1; fi
    if magpie_path_has_symlink "$log"; then return 1; fi
    return 0
}

# Allocate an unused, deployment-named log for a gateway started while the
# canonical log is occupied. An existing regular file at the canonical log is
# device-owned: start leaves it untouched and uses this fresh name instead. The
# loop skips names that are already occupied. The pid is never renamed: only
# the canonical name is ours to own and to stop, so the result is returned in
# MAGPIE_LIFECYCLE_LOG alone.
magpie_fresh_lifecycle_log() {
    local lifecycle=$1 attempt=0 token log
    MAGPIE_LIFECYCLE_LOG=''
    while [ "$attempt" -lt 100 ]; do
        token="$$-$RANDOM-$RANDOM"
        log="$lifecycle/gateway.$token.log"
        if [ ! -e "$log" ] && [ ! -L "$log" ]; then
            MAGPIE_LIFECYCLE_LOG=$log
            return 0
        fi
        attempt=$((attempt + 1))
    done
    return 1
}

# A fingerprint of a process that stays the same for its lifetime and changes
# when a PID is reused. A bare PID is not ownership: before the deployment
# signals a recorded gateway it compares this fingerprint with the one written
# at start. Linux exposes a high-resolution start time in /proc; macOS reports
# the start wall-clock time through ps.
magpie_process_fingerprint() {
    local pid=$1 stat
    case "$pid" in ''|*[!0-9]*) return 1 ;; esac
    if [ -r "/proc/$pid/stat" ]; then
        stat=$(cat "/proc/$pid/stat" 2>/dev/null) || return 1
        # The comm field is parenthesized and may contain spaces. Strip through
        # its closing ")" so field 22 (starttime, in ticks) becomes token 20.
        stat=${stat##*) }
        set -- $stat
        [ -n "${20:-}" ] || return 1
        printf '%s' "${20}"
        return 0
    fi
    if command -v ps >/dev/null 2>&1; then
        stat=$(ps -o lstart= -p "$pid" 2>/dev/null | tr -d '[:space:]')
        [ -n "$stat" ] || return 1
        printf '%s' "$stat"
        return 0
    fi
    return 1
}

# The pid recorded on the first line of a gateway pid file.
magpie_gateway_pid() {
    sed -n '1p' "$1" 2>/dev/null | tr -d '[:space:]'
}

# Whether the process in a gateway pid file is alive and still the one this
# deployment launched. The second line is the fingerprint written at start; a
# pid file without one, or a process whose fingerprint changed, is not owned.
magpie_gateway_owned() {
    local pid_file=$1 pid token current
    pid=$(magpie_gateway_pid "$pid_file" || true)
    [ -n "$pid" ] || return 1
    token=$(sed -n '2p' "$pid_file" 2>/dev/null | tr -d '[:space:]' || true)
    [ -n "$token" ] || return 1
    current=$(magpie_process_fingerprint "$pid") || return 1
    [ "$current" = "$token" ]
}

# Whether a pid record has exactly the shape this deployment writes (a
# numeric pid, a fingerprint token, and no third line) and names a process
# that is gone. The fingerprint producers are narrow: Linux start ticks are
# all digits, and the macOS `ps` fallback is a space-stripped start time
# that always carries the HH:MM:SS colons. A reboot or a kill leaves such a
# record behind; it proves deployment origin by shape, while a record of
# any other shape stays a device file. A live pid is never stale here,
# owned or reused, and pid 0 (our own process group) is never stale.
magpie_gateway_record_is_stale() {
    local pid_file=$1 pid token
    [ -f "$pid_file" ] && [ ! -L "$pid_file" ] || return 1
    [ -z "$(sed -n '3p' "$pid_file" 2>/dev/null)" ] || return 1
    pid=$(magpie_gateway_pid "$pid_file" || true)
    case "$pid" in ''|0|*[!0-9]*) return 1 ;; esac
    token=$(sed -n '2p' "$pid_file" 2>/dev/null | tr -d '\r' || true)
    case "$token" in
        ''|*[!A-Za-z0-9:]*) return 1 ;;
        *[!0-9]*) case "$token" in *:*) ;; *) return 1 ;; esac ;;
    esac
    kill -0 "$pid" 2>/dev/null && return 1
    return 0
}

# Move a stale deployment record aside under a fresh name, bytes preserved,
# so start can write the canonical pid again. The retired name is never one
# that already exists.
magpie_retire_stale_gateway_pid() {
    local pid_file=$1 pid stamp retired attempt=0
    pid=$(magpie_gateway_pid "$pid_file" || true)
    stamp=$(date +%Y%m%dT%H%M%S)
    retired="$pid_file.stale-$stamp-$$-$RANDOM"
    while [ -e "$retired" ] || [ -L "$retired" ]; do
        attempt=$((attempt + 1))
        [ "$attempt" -lt 100 ] || return 1
        retired="$pid_file.stale-$stamp-$$-$RANDOM-$attempt"
    done
    mv -- "$pid_file" "$retired" || return 1
    printf 'dotfiles: magpie: retired the stale gateway record for process %s to %s\n' "$pid" "$retired"
}

# Start the native gateway. The deployment owns the process: it writes a pid
# file and a log under the state directory. It never installs a systemd unit,
# a login item, or any other service registration, and it never starts a
# desktop application.
magpie_start_gateway() {
    local cli lifecycle pid log old attempt=0
    cli=$(magpie_cli_path)
    if [ ! -x "$cli" ]; then
        magpie_fail 'the Magpie CLI is not installed; install it with: dotfiles-magpie install'
        return 1
    fi
    if magpie_gateway_ready; then
        printf 'dotfiles: magpie: the gateway already answers on %s\n' "$MAGPIE_GATEWAY"
        return 0
    fi
    lifecycle=$(magpie_lifecycle_dir)
    # A symlink anywhere in the lifecycle path is a device boundary. Refuse it
    # before mkdir, the log append, the pid write, or any signal: writing
    # through it would corrupt a device file, and removing it would destroy a
    # device entry. This also rejects dangling links.
    magpie_lifecycle_paths_safe ||
        { magpie_fail 'the Magpie gateway lifecycle path contains a symlink'; return 1; }
    mkdir -p "$lifecycle" ||
        { magpie_fail 'cannot create the Magpie gateway state directory'; return 1; }
    pid="$lifecycle/gateway.pid"
    # Only the canonical pid is ours. A gateway we launched that is still alive
    # but not answering is left alone: starting again would orphan it and
    # overwrite its record. Stop is the only way to retire it, and it
    # establishes ownership the same way.
    if [ -e "$pid" ] || [ -L "$pid" ]; then
        if [ -f "$pid" ] && [ ! -L "$pid" ] && magpie_gateway_owned "$pid"; then
            old=$(magpie_gateway_pid "$pid" || true)
            magpie_fail "the gateway process $old is alive but does not answer; stop it with: dotfiles-magpie stop, then start again"
            return 1
        fi
        # A record this deployment wrote whose process is gone (a reboot or a
        # kill leaves one behind) is retired aside, bytes preserved, so the
        # gateway can start again. Any other record at the canonical name
        # belongs to the device: preserve it, and never launch under a
        # separate pid name, because stop must have one unambiguous record
        # to own and signal.
        if magpie_gateway_record_is_stale "$pid"; then
            magpie_retire_stale_gateway_pid "$pid" ||
                { magpie_fail 'cannot retire the stale Magpie gateway pid file; preserving it'; return 1; }
        else
            magpie_fail 'the Magpie gateway pid file holds an unrecognized record; preserving it'
            return 1
        fi
    fi
    # A pre-existing regular log belongs to the device: preserve its bytes and
    # append this run's output to a fresh, uniquely named log. The pid stays
    # canonical so stop still finds the process.
    log="$lifecycle/gateway.log"
    if [ -e "$log" ] || [ -L "$log" ]; then
        magpie_fresh_lifecycle_log "$lifecycle" ||
            { magpie_fail 'cannot allocate a Magpie gateway log'; return 1; }
        log=$MAGPIE_LIFECYCLE_LOG
    fi
    # The gateway outlives this shell, so it runs detached. The deployment's
    # own proxy instance is not inherited: it stops with the deployment, and
    # a gateway that kept it would reach the vendors through a dead port.
    (
        cd "$HOME" || exit 1
        env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
            -u ALL_PROXY -u all_proxy -u NO_PROXY -u no_proxy -u PROXY \
            nohup "$cli" serve >>"$log" 2>&1 &
        child=$!
        # Record the process we launched, not just its pid. Stop compares this
        # fingerprint before it signals anything, so a reused pid is never
        # mistaken for our gateway.
        stamp=$(magpie_process_fingerprint "$child" || true)
        printf '%s\n%s\n' "$child" "$stamp" > "$pid"
    )
    while [ "$attempt" -lt "$MAGPIE_START_ATTEMPTS" ]; do
        sleep 1
        attempt=$((attempt + 1))
        if magpie_gateway_ready; then
            MAGPIE_GATEWAY_READY=yes
            printf 'dotfiles: magpie: the gateway answers on %s\n' "$MAGPIE_GATEWAY"
            return 0
        fi
    done
    magpie_fail "the Magpie gateway does not answer; its log is $log"
    return 1
}

# Stop the gateway the deployment started. Only the canonical gateway.pid is
# ours to read: device-owned records under other names are never considered and
# cannot block this stop. Ownership comes from the fingerprint recorded at start:
# a pid file without one, or a pid that now names a different process, is never
# signalled. "Stopped" is reported only after the process is confirmed gone.
magpie_stop_gateway() {
    local lifecycle pid recorded attempt=0
    lifecycle=$(magpie_lifecycle_dir)
    # Refuse a symlinked lifecycle path or pid/log leaf before reading, removing,
    # or signalling anything. A device-owned link is preserved.
    magpie_lifecycle_paths_safe ||
        { magpie_fail 'the Magpie gateway lifecycle path contains a symlink'; return 1; }
    pid="$lifecycle/gateway.pid"
    # No canonical record means there is nothing of ours to stop. A device-owned
    # file under another name (gateway-backup.pid, for example) is never read.
    [ -e "$pid" ] || { printf 'dotfiles: magpie: no gateway process is recorded\n'; return 0; }
    if [ ! -f "$pid" ] || [ -L "$pid" ]; then
        magpie_fail 'the Magpie gateway pid file is not a regular file; preserving it'
        return 1
    fi
    recorded=$(magpie_gateway_pid "$pid" || true)
    case "$recorded" in ''|*[!0-9]*)
        magpie_fail 'the gateway pid file does not name a process; not stopping anything'
        return 1 ;;
    esac
    if ! magpie_gateway_owned "$pid"; then
        # A live process named by a record without our fingerprint is not ours:
        # leave both the process and the file untouched.
        if kill -0 "$recorded" 2>/dev/null; then
            magpie_fail 'cannot establish ownership of the recorded gateway process; not stopping it'
            return 1
        fi
        # A stale record naming no live process may belong to the device, so
        # preserve it rather than deleting it.
        printf 'dotfiles: magpie: no gateway process is recorded\n'
        return 0
    fi
    kill "$recorded" 2>/dev/null ||
        { magpie_fail "cannot signal the gateway process $recorded"; return 1; }
    while [ "$attempt" -lt "$MAGPIE_STOP_ATTEMPTS" ]; do
        kill -0 "$recorded" 2>/dev/null || break
        sleep 1
        attempt=$((attempt + 1))
    done
    if kill -0 "$recorded" 2>/dev/null; then
        magpie_fail "the gateway process $recorded is still running"
        return 1
    fi
    rm -f "$pid"
    printf 'dotfiles: magpie: the gateway process %s is stopped\n' "$recorded"
    return 0
}

# Whether a proxy endpoint belongs to the deployment's own temporary proxy
# instance. Ownership is not a property of the port: a proxy the device already
# runs may use one of the deployment's usual ports. Only the exact URL the
# deployment started, while its PID is still recorded, is deployment-owned.
# That instance stops with the deployment, so a gateway must never keep it as
# its permanent proxy; a pre-existing device proxy is preserved even there.
magpie_deployment_proxy_url() {
    local url=$1
    [ -n "${DEPLOY_PROXY_PID:-}" ] || return 1
    [ -n "${DEPLOY_PROXY_URL:-}" ] || return 1
    [ "$url" = "$DEPLOY_PROXY_URL" ]
}

# Ensure the gateway answers. The app owns the gateway when present on macOS;
# otherwise the deployment starts the native gateway and waits for it to answer.
magpie_gateway_ensure() {
    local attempt=0
    MAGPIE_GATEWAY_READY=no
    if magpie_gateway_ready; then
        MAGPIE_GATEWAY_READY=yes
        printf 'dotfiles: magpie: the gateway answers on %s\n' "$MAGPIE_GATEWAY"
        return 0
    fi
    if magpie_cli_runtime; then
        printf 'dotfiles: magpie: the gateway does not answer; starting the native gateway\n'
        if magpie_start_gateway; then
            MAGPIE_GATEWAY_READY=yes
            return 0
        fi
        printf 'dotfiles: magpie: the gateway does not answer; start it with: dotfiles-magpie start\n' >&2
        return 1
    fi
    if magpie_real_account_home; then
        printf 'dotfiles: magpie: the gateway does not answer; opening the Magpie app\n'
        open -a magpie >/dev/null 2>&1 || true
        while [ "$attempt" -lt 30 ]; do
            sleep 1
            attempt=$((attempt + 1))
            if magpie_gateway_ready; then
                MAGPIE_GATEWAY_READY=yes
                printf 'dotfiles: magpie: the gateway answers on %s\n' "$MAGPIE_GATEWAY"
                return 0
            fi
        done
        printf 'dotfiles: magpie: the gateway still does not answer; open the Magpie app and apply again\n' >&2
        return 1
    fi
    printf 'dotfiles: magpie: the gateway does not answer; open the Magpie app with: open -a magpie\n' >&2
    return 1
}

# The proxy endpoint the template names for this device.
magpie_template_proxy() {
    local config="${XDG_CONFIG_HOME:-$HOME/.config}/chezmoi/chezmoi.toml"
    [ -f "$config" ] || return 1
    sed -n 's/^[[:space:]]*proxyUrl[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$config" | head -n1
}

# The proxy endpoint the device resolves at call time.
magpie_with_proxy_url() {
    local helper="$HOME/.local/bin/with-proxy" url=''
    [ -x "$helper" ] || helper=$(command -v with-proxy 2>/dev/null || true)
    [ -n "$helper" ] || return 1
    url=$("$helper" --print-url-if-available 2>/dev/null) || return 1
    [ -n "$url" ] || return 1
    printf '%s' "$url"
}

# The default template endpoint is a placeholder, so resolve it at call time.
# Explicit device endpoints are used as supplied, even on a non-default port.
magpie_proxy_resolve() {
    local url='' template=''
    if [ -n "${MAGPIE_PROXY_URL:-}" ]; then
        printf '%s' "$MAGPIE_PROXY_URL"
        return 0
    fi
    if [ -n "${HTTP_PROXY_URL:-}" ]; then
        printf '%s' "$HTTP_PROXY_URL"
        return 0
    fi
    template=$(magpie_template_proxy || true)
    case "$template" in
        ''|http://127.0.0.1:7890) url=$(magpie_with_proxy_url || true) ;;
        *) url=$template ;;
    esac
    [ -n "$url" ] || return 1
    printf '%s' "$url"
}

# Proxy settings become CLI arguments and report fields. Only a bare
# endpoint can safely travel through those channels.
magpie_public_proxy() {
    local endpoint=$1
    [[ "$endpoint" =~ ^(https?|socks5h?)://[A-Za-z0-9._-]+(:[0-9]+)?/?$ ||
       "$endpoint" =~ ^(https?|socks5h?)://\[[0-9a-fA-F:]+\](:[0-9]+)?/?$ ]]
}

# Whether a version is at least a floor.
magpie_version_at_least() {
    local have=$1 want=$2
    [ -n "$have" ] || return 1
    awk -v have="$have" -v want="$want" 'BEGIN {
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

# The version of the adopted cask, or nothing when the app is not installed.
magpie_cask_version() {
    local version='' root=${MAGPIE_APP_ROOT:-/Applications}
    if command -v brew >/dev/null 2>&1; then
        version=$(brew list --cask --versions "$MAGPIE_CASK_NAME" 2>/dev/null | awk '{print $2}')
        version=${version%%_*}
    fi
    if [ -z "$version" ] && [ -d "$root/${MAGPIE_CASK_NAME}.app" ]; then
        version=$(defaults read "$root/${MAGPIE_CASK_NAME}.app/Contents/Info.plist" \
            CFBundleShortVersionString 2>/dev/null || true)
    fi
    [ -n "$version" ] || return 1
    printf '%s' "$version"
}

# Report the adopted cask. A missing or old app is a warning: the gateway
# may still answer from an earlier install.
magpie_cask_report() {
    local version
    if ! version=$(magpie_cask_version); then
        printf 'dotfiles: magpie: the %s app is not installed; install it with: brew install --cask %s\n' \
            "$MAGPIE_CASK_NAME" "$MAGPIE_CASK_NAME" >&2
        return 1
    fi
    if ! magpie_version_at_least "$version" "$MAGPIE_CASK_FLOOR"; then
        printf 'dotfiles: magpie: the %s app is %s, below the floor %s\n' \
            "$MAGPIE_CASK_NAME" "$version" "$MAGPIE_CASK_FLOOR" >&2
        return 1
    fi
    printf 'dotfiles: magpie: the %s app %s is adopted\n' "$MAGPIE_CASK_NAME" "$version"
    return 0
}

# The proxy the gateway currently uses.
magpie_proxy_current() {
    magpie_run settings get proxy 2>/dev/null || true
}

# Whether Magpie knows one provider.
magpie_provider_present() {
    magpie_run provider "$1" >/dev/null 2>&1
}

# Whether Magpie's store has switched one provider off: off, on, or missing
# when the store or provider entry cannot say. An unreadable store fails
# closed, so apply never guesses the switch state.
magpie_provider_switch_state() {
    local preset=$1 file python
    file="${XDG_CONFIG_HOME:-$HOME/.config}/magpie/providers.json"
    [ -e "$file" ] || { printf 'missing'; return 0; }
    python=$(magpie_python) || return 1
    "$python" - "$file" "$preset" <<'PYTHON'
import json
import sys

path, wanted = sys.argv[1:]
try:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
except FileNotFoundError:
    print("missing")
    raise SystemExit(0)
except Exception:
    raise SystemExit(1)
providers = data.get("providers") if isinstance(data, dict) else None
if not isinstance(providers, list):
    print("missing")
    raise SystemExit(0)
for provider in providers:
    if isinstance(provider, dict) and provider.get("id") == wanted:
        print("off" if provider.get("off") is True else "on")
        raise SystemExit(0)
print("missing")
PYTHON
}

# The ChatGPT account the gateway reports, read once per run: the presence
# check and the allowance measure ask the same question. The read happens in
# the shell that owns the answer, so a later question reuses it.
magpie_account_read() {
    [ "${MAGPIE_ACCOUNT_READ:-}" = yes ] && return 0
    MAGPIE_ACCOUNT_READ=yes
    MAGPIE_ACCOUNT_JSON=$(magpie_run accounts codex --json 2>/dev/null || true)
    return 0
}

# Whether Magpie knows a ChatGPT account for the Codex provider.
magpie_account_present() {
    local accounts
    magpie_account_read
    accounts=$MAGPIE_ACCOUNT_JSON
    [ -n "$accounts" ] || return 1
    case "$accounts" in
        '[]'|'{}'|'') return 1 ;;
    esac
    return 0
}

# The ChatGPT account's allowance, as the gateway reports it: the share left in
# the account's first window and when that window resets. An account the
# gateway cannot read leaves the state empty.
magpie_account_allowance() {
    local accounts python
    magpie_account_read
    accounts=$MAGPIE_ACCOUNT_JSON
    [ -n "$accounts" ] || return 1
    python=$(magpie_python) || return 1
    "$python" - "$accounts" <<'PYTHON'
import json
import sys

try:
    data = json.loads(sys.argv[1])
except Exception:
    raise SystemExit(1)
if not isinstance(data, list) or not data:
    raise SystemExit(1)
windows = data[0].get("windows")
if not isinstance(windows, list) or not windows:
    raise SystemExit(1)
window = windows[0]
remaining = window.get("remaining")
if remaining is None:
    raise SystemExit(1)
resets = window.get("resetsAt") or "unknown"
sys.stdout.write("%s|%s" % (remaining, resets))
PYTHON
}

# The package a plugin spec names: "pkg@1.2.3" and "@scope/pkg@1.2.3" both
# report the package without its version.
magpie_plugin_package() {
    local spec=$1 rest
    case "$spec" in
        @*/*)
            rest=${spec#@}
            case "$rest" in
                *@*) printf '@%s' "${rest%@*}" ;;
                *) printf '%s' "$spec" ;;
            esac ;;
        *@*) printf '%s' "${spec%@*}" ;;
        *) printf '%s' "$spec" ;;
    esac
}

# What Magpie reports for its plugins: one "loaded|<spec>" line for each
# plugin that is on, then one "plugins|<spec>" line for each installed one.
magpie_plugin_state() {
    local output python
    output=$(magpie_run plugin list --json 2>/dev/null) || return 1
    python=$(magpie_python) || return 1
    printf '%s' "$output" | "$python" -c '
import json
import sys

try:
    data = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
# Magpie 0.1.4351 returns [] before a fresh home has any plugins.
if data == []:
    raise SystemExit(0)
if not isinstance(data, dict):
    raise SystemExit(1)
for key in ("loaded", "plugins"):
    for entry in data.get(key) or []:
        spec = entry.get("spec") if isinstance(entry, dict) else None
        if spec:
            print(key + "|" + spec)
'
}

# The state of one plugin package in that list: loaded, plugins, or nothing.
magpie_plugin_state_of() {
    local specs=$1 package=$2 line
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        [ "$(magpie_plugin_package "${line#*|}")" = "$package" ] || continue
        printf '%s' "${line%%|*}"
        return 0
    done <<< "$specs"
    return 0
}

# The models the gateway serves.
magpie_models_fetch() {
    local gateway=$1
    command -v curl >/dev/null 2>&1 || return 1
    curl --noproxy '*' --fail --silent --show-error --connect-timeout 5 --max-time 20 \
        -H 'Authorization: Bearer magpie' "$gateway/v1/models" 2>/dev/null
}

# The model ids of a gateway answer.
magpie_model_ids() {
    printf '%s' "$1" | tr ',' '\n' |
        sed -n 's/.*"id"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p'
}

# The published model ids, in the delimited form the deployment compares.
magpie_published_ids() {
    printf '|%s|' "$(magpie_model_ids "$1" | paste -sd'|' -)"
}

# Whether Magpie knows one group.
magpie_group_present() {
    magpie_run group "$1" >/dev/null 2>&1
}

# A comma list normalized for comparison: no spaces, sorted.
magpie_names_sorted() {
    printf '%s' "$1" | tr ',' '\n' | sed '/^$/d' | sort | paste -sd, -
}

# The names one agent is narrowed to, as `magpie visible <agent>` reports
# them, comma-joined and space-free. An agent shown every model prints
# nothing.
magpie_visible_names() {
    local agent=$1 output line names
    output=$(magpie_run visible "$agent" 2>/dev/null) || return 1
    while IFS= read -r line; do
        case "$line" in
            *" is shown "*)
                names=${line#* is shown }
                # The only-picked banner is not the visibility list; the
                # names line follows it.
                case "$names" in
                    "only the models picked"*) continue ;;
                esac
                printf '%s' "${names// /}"
                return 0 ;;
        esac
    done <<< "$output"
    return 0
}

# The catalog narrowing with names the gateway cannot currently accept removed.
# An optional provider may be absent until the operator signs into its plugin;
# an incomplete group has no members to show, and a route exists only when the
# gateway publishes its model id. The picked catalog keeps those entries so a
# later apply restores them without another repository edit.
magpie_visible_names_for() {
    local names=$1 live=$2 name id models filtered='' family_index
    local -a name_list
    IFS=, read -r -a name_list <<< "$names"
    for name in "${name_list[@]}"; do
        if magpie_list_contains "$MAGPIE_GROUP_IDS" "$name"; then
            models=$(magpie_list_value "$MAGPIE_GROUP_MODELS" "$name" || true)
            [ -n "$models" ] || continue
        elif magpie_list_contains "$MAGPIE_PROVIDER_PRESET_IDS" "$name"; then
            magpie_provider_disabled "$name" && continue
            magpie_list_contains "$MAGPIE_PROVIDER_READY" "$name" || continue
        elif magpie_list_contains "$MAGPIE_FAMILY_NAMES" "$name"; then
            magpie_family_active "$name" || continue
            id=''
            for (( family_index=0; family_index<${#MAGPIE_FAMILY_NAME[@]}; family_index++ )); do
                if [ "${MAGPIE_FAMILY_NAME[family_index]}" = "$name" ]; then
                    id=${MAGPIE_FAMILY_ID[family_index]}
                    break
                fi
            done
            [ -n "$id" ] || continue
            magpie_list_contains "$live" "$id" || continue
        fi
        filtered="${filtered:+$filtered,}$name"
    done
    printf '%s' "$filtered"
}

# The models a group holds, in the order the gateway reports them. The
# member ids of a group as `magpie group <id>` lists them: the token after
# the first bare number on each member line. Magpie puts the first member on
# the `models` line and the rest on continuation lines. A nested group stays
# group/<id>.
magpie_group_models() {
    printf '%s\n' "$1" | awk '
        /^[[:space:]]*(models[[:space:]]+)?[0-9]+[[:space:]]/ {
            for (i = 1; i <= NF; i++) {
                if ($i ~ /^[0-9]+$/) { print $(i + 1); break }
            }
        }' | paste -sd, -
}

# One field of a group's answer, as `magpie group <id>` reports it: the
# routing mode, the stay mode. A field the gateway does not report is empty.
magpie_group_field() {
    printf '%s\n' "$1" | awk -v field="$2" '
        $1 == field { print $2; exit }
    '
}

# One stored group context policy, read without emitting any provider data.
magpie_group_context_current() {
    local id=$1 file python
    file="${XDG_CONFIG_HOME:-$HOME/.config}/magpie/providers.json"
    python=$(magpie_python) || return 1
    "$python" - "$file" "$id" <<'PYTHON'
import json
import sys

path, wanted = sys.argv[1:]
try:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
except FileNotFoundError:
    data = {}
groups = data.get("groups", []) if isinstance(data, dict) else None
if not isinstance(groups, list):
    raise SystemExit(1)
for group in groups:
    if not isinstance(group, dict) or group.get("id") != wanted:
        continue
    context = group.get("context", 0)
    if context is None or context == 0:
        print("largest")
    elif context == -1:
        print("smallest")
    elif isinstance(context, int) and not isinstance(context, bool) and context > 0:
        print(context)
    else:
        raise SystemExit(1)
    break
else:
    print("largest")
PYTHON
}

# One model's effective context and whether its own explicit spec owns it.
magpie_model_context_current() {
    local id=$1 output value own
    output=$(magpie_run model spec "$id" 2>/dev/null) || return 1
    value=$(printf '%s\n' "$output" | awk '$1 == "context" { print $2; exit }')
    own=$(printf '%s\n' "$output" | awk '$1 == "context" && /yours · --context auto/ { print "yes"; exit }')
    case "$value" in
        *k|*K) value=${value%?}; value=$((value * 1000)) ;;
        *m|*M) value=${value%?}; value=$((value * 1000000)) ;;
        ''|*[!0-9]*) return 1 ;;
    esac
    printf '%s|%s\n' "$value" "${own:-no}"
}

# One model's offered reasoning levels and whether its own explicit spec
# narrows them. The value column may hold words ("thinks, no levels"), so it
# ends where the source column starts: at the column gap when the CLI leaves
# one, and at the source column's own opening words when a level list too long
# for the column leaves only a single space.
magpie_model_reasoning_current() {
    local id=$1 output value own
    output=$(magpie_run model spec "$id" 2>/dev/null) || return 1
    value=$(printf '%s\n' "$output" | awk '
        $1 == "reasoning" {
            line = $0
            sub(/^[[:space:]]*reasoning[[:space:]]+/, "", line)
            sub(/[[:space:]][[:space:]]+.*$/, "", line)
            sub(/[[:space:]]+(yours|the vendor.s list|models\.dev).*$/, "", line)
            print line
            exit
        }
    ')
    own=$(printf '%s\n' "$output" | awk '$1 == "reasoning" && /yours · --reasoning auto/ { print "yes"; exit }')
    [ -n "$value" ] || return 1
    printf '%s|%s\n' "$value" "${own:-no}"
}

# Whether a model's current reasoning selection already matches its catalog
# row. An empty row keeps the vendor list; a narrowed selection on it drifts.
magpie_reasoning_matches() {
    local desired=$1 current=$2 own=$3
    if [ -z "$desired" ]; then
        [ "$own" = no ]
        return
    fi
    [ "$own" = yes ] || return 1
    [ "$(magpie_names_sorted "$current")" = "$(magpie_names_sorted "$desired")" ]
}

# The agent-wide effort for direct picks. Managed group members pin their own
# effort; Claude Code and Pi keep this field in the repo-owned settings merge.
magpie_agent_effort_current() {
    local agent=$1 output file python
    case "$agent" in
        codex|opencode|dsh)
            output=$(magpie_run "$agent" effort 2>/dev/null) || return 1
            printf '%s\n' "$output" | awk '
                NF == 0 { next }
                $NF ~ /^(default|none|minimal|low|medium|high|xhigh|max)$/ {
                    print $NF; found = 1; exit
                }
                END { if (!found) exit 1 }
            ' ;;
        claude|pi)
            if [ "$agent" = claude ]; then
                file="$HOME/.claude/settings.json"
            else
                file="$HOME/.pi/agent/settings.json"
            fi
            python=$(magpie_python) || return 1
            "$python" - "$file" "$agent" <<'PYTHON'
import json
import sys

path, agent = sys.argv[1:]
try:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
except FileNotFoundError:
    data = {}
except (OSError, ValueError):
    raise SystemExit(1)
if agent == "claude":
    value = data.get("env", {}).get("CLAUDE_CODE_EFFORT_LEVEL", "default")
else:
    value = data.get("defaultThinkingLevel", "default")
if value not in {"default", "none", "minimal", "low", "medium", "high", "xhigh", "max"}:
    raise SystemExit(1)
print(value)
PYTHON
            ;;
        *) return 1 ;;
    esac
}

# The candidates of one model role whose provider the gateway knows.
magpie_role_servable() {
    local candidates=$1 ready=$2 candidate id provider servable=''
    local -a candidate_list
    IFS=, read -r -a candidate_list <<< "$candidates"
    for candidate in "${candidate_list[@]}"; do
        id=$candidate
        case "$candidate" in
            *'?'*) id=${candidate%?} ;;
        esac
        provider=${id%%/*}
        magpie_provider_disabled "$provider" && continue
        magpie_list_contains "$ready" "$provider" || continue
        servable="$servable$id,"
    done
    printf '%s' "${servable%,}"
}

# The first live candidate for one role whose provider the gateway knows.
magpie_role_models() {
    local role=$1 candidates=$2 live=$3 ready=$4 candidate id bare provider matched=''
    local -a candidate_list
    IFS=, read -r -a candidate_list <<< "$candidates"
    for candidate in "${candidate_list[@]}"; do
        id=$candidate
        case "$candidate" in
            *'?'*) id=${candidate%?} ;;
        esac
        bare=${id#*/}
        provider=${id%%/*}
        magpie_provider_disabled "$provider" && continue
        magpie_list_contains "$ready" "$provider" || continue
        if magpie_list_contains "$live" "$id" || magpie_list_contains "$live" "$bare"; then
            matched="$matched$id,"
            break
        fi
    done
    printf '%s' "${matched%,}"
}

# Whether one model role may resolve to nothing. An optional role
# (models.tsv required=no) is skipped where it is a group member; a
# required role still makes the group incomplete.
magpie_role_optional() {
    local role=$1 index
    for (( index=0; index<${#MAGPIE_MODEL_ROLE[@]}; index++ )); do
        if [ "${MAGPIE_MODEL_ROLE[index]}" = "$role" ]; then
            [ "${MAGPIE_MODEL_REQUIRED[index]}" = no ]
            return $?
        fi
    done
    return 1
}

# Whether every candidate of one model role belongs to a switched-off
# provider. Such a role is skipped by a group even when the role is required:
# the provider switch removes the member from the route.
magpie_role_disabled() {
    local role=$1 index candidates candidate provider active=no
    local -a candidate_list
    for (( index=0; index<${#MAGPIE_MODEL_ROLE[@]}; index++ )); do
        [ "${MAGPIE_MODEL_ROLE[index]}" = "$role" ] || continue
        candidates=${MAGPIE_MODEL_CANDIDATES[index]}
        IFS=, read -r -a candidate_list <<< "$candidates"
        for candidate in "${candidate_list[@]}"; do
            provider=${candidate%%/*}
            magpie_provider_disabled "$provider" || active=yes
        done
        [ "$active" = no ]
        return $?
    done
    return 1
}

# The models one group holds, in order. A member is a model role, a model
# role with a pinned reasoning effort, or another group. A group with an
# unresolved required member is incomplete; an unresolved optional member is
# skipped, so one unavailable optional model cannot keep the rest of a
# group's order from being written.
magpie_group_models_for() {
    local id=$1 depth=${2:-0} members member part models='' status
    local member_role member_effort
    local -a member_list
    [ "$depth" -le 8 ] || return 1
    members=$(magpie_list_value "$MAGPIE_GROUP_MEMBERS" "$id") || return 1
    IFS=, read -r -a member_list <<< "$members"
    for member in "${member_list[@]}"; do
        magpie_member_split "$member" || return 1
        member_role=$MAGPIE_MEMBER_ROLE
        member_effort=$MAGPIE_MEMBER_EFFORT
        case "$member_role" in
            group/*)
                # Keep the reference: Magpie treats the group as one member
                # with its own routing and listed setting. Resolve it first so
                # a reference to a group whose members are unavailable fails,
                # and so does a reference to a group that keeps no member at
                # all once its optional ones are skipped.
                nested=$(magpie_group_models_for "${member_role#group/}" $((depth + 1))) || return 1
                [ -n "$nested" ] || return 1
                part=$member_role
                ;;
            *)
                status=$(magpie_list_value "$MAGPIE_ROLE_STATUS" "$member_role") || return 1
                if [ "$status" != resolved ]; then
                    if magpie_role_disabled "$member_role"; then
                        printf 'dotfiles: magpie: the member %s of %s belongs to a switched-off provider; skipped\n' \
                            "$member_role" "$id" >&2
                        continue
                    fi
                    if magpie_role_optional "$member_role"; then
                        printf 'dotfiles: magpie: the optional member %s of %s is not served; skipped\n' \
                            "$member_role" "$id" >&2
                        continue
                    fi
                    return 1
                fi
                part=$(magpie_list_value "$MAGPIE_ROLE_MODELS" "$member_role") || return 1
                if [ -n "$member_effort" ]; then
                    part=$(printf '%s' "$part" | tr ',' '\n' |
                        sed "s/\$/:$member_effort/" | paste -sd, -)
                fi
                ;;
        esac
        [ -n "$part" ] || return 1
        models="$models$part,"
    done
    printf '%s' "${models%,}"
}

# The groups that are in use: the ones an enabled agent selects and the ones
# an agent's picker lists.
magpie_enabled_groups() {
    local index agent group enabled=''
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        [ "${MAGPIE_WIRING_ENABLED[index]}" = yes ] || continue
        group=${MAGPIE_WIRING_GROUP[index]}
        [ "$group" = '-' ] && continue
        enabled="$enabled|${group#group/}|"
    done
    for (( index=0; index<${#MAGPIE_GROUP_ID[@]}; index++ )); do
        if [ "${MAGPIE_GROUP_LISTED[index]}" = yes ]; then
            enabled="$enabled|${MAGPIE_GROUP_ID[index]}|"
        fi
    done
    printf '%s' "$enabled"
}

# The provider presets the enabled groups use. A provider outside this list
# may be missing without failing the apply.
magpie_enabled_providers() {
    local index group used='' groups
    groups=$(magpie_enabled_groups)
    for (( index=0; index<${#MAGPIE_GROUP_ID[@]}; index++ )); do
        group=${MAGPIE_GROUP_ID[index]}
        magpie_list_contains "$groups" "$group" || continue
        used="$used$(magpie_group_providers "$group" 0)"
    done
    printf '%s' "$used"
}

# The provider presets one group uses, including the groups it holds.
magpie_group_providers() {
    local id=$1 depth=$2 members member role candidates provider used=''
    local member_role
    local -a member_list MAGPIE_LOCAL_CANDIDATES
    [ "$depth" -le 8 ] || return 1
    members=$(magpie_list_value "$MAGPIE_GROUP_MEMBERS" "$id") || return 1
    IFS=, read -r -a member_list <<< "$members"
    for member in "${member_list[@]}"; do
        magpie_member_split "$member" || continue
        member_role=$MAGPIE_MEMBER_ROLE
        case "$member_role" in
            group/*)
                used="$used$(magpie_group_providers "${member_role#group/}" $((depth + 1)))"
                ;;
            *)
                role=$member_role
                candidates=$(magpie_list_value "$MAGPIE_MODEL_CANDIDATE_ROWS" "$role") || continue
                IFS=, read -r -a MAGPIE_LOCAL_CANDIDATES <<< "$candidates"
                for candidate in "${MAGPIE_LOCAL_CANDIDATES[@]}"; do
                    provider=${candidate%%/*}
                    provider=${provider%%\?*}
                    magpie_provider_disabled "$provider" && continue
                    used="$used|$provider|"
                done ;;
        esac
    done
    printf '%s' "$used"
}

# The key source of one provider role.
magpie_provider_source() {
    local role=$1 index
    for (( index=0; index<${#MAGPIE_PROVIDER_ROLE[@]}; index++ )); do
        if [ "${MAGPIE_PROVIDER_ROLE[index]}" = "$role" ]; then
            printf '%s' "${MAGPIE_PROVIDER_SOURCE[index]}"
            return 0
        fi
    done
    return 1
}

# The timestamp of one backup directory.
magpie_backup_stamp() {
    date -u +%Y%m%dT%H%M%SZ
}

# Save the pre-deployment client files in the isolated temporary directory.
# The gateway step uses these bytes only if it actually needs a backup.
magpie_snapshot_clients() (
    local snapshot file rel
    snapshot=$(mktemp -d "${TMPDIR:?}/magpie-clients.XXXXXX") || return 1
    for file in "$HOME/.claude/settings.json" "$HOME/.pi/agent/settings.json" \
        "$HOME/.pi/agent/models.json" "$HOME/.codex/config.toml" \
        "$HOME/.codex/auth.json" "$HOME/.codex/magpie.config.toml" \
        "$HOME/.codex/magpie-models.json" "$HOME/.config/opencode/opencode.jsonc" \
        "$HOME"/.dsh/profiles/*/cordis.patch.yml; do
        [ -f "$file" ] || continue
        rel=${file#"$HOME/"}
        if ! mkdir -p "$snapshot/$(dirname "$rel")" || ! cp -p "$file" "$snapshot/$rel"; then
            rm -rf "$snapshot"
            return 1
        fi
        chmod 600 "$snapshot/$rel" || { rm -rf "$snapshot"; return 1; }
    done
    # MiniMax Code's configuration is device state: MINIMAX_DATA_DIR may point
    # outside the home the client's other files live in.
    file=$(magpie_minimax_config)
    if [ -f "$file" ]; then
        if ! mkdir -p "$snapshot/minimax" || ! cp -p "$file" "$snapshot/minimax/config.yaml"; then
            rm -rf "$snapshot"
            return 1
        fi
        chmod 600 "$snapshot/minimax/config.yaml" || { rm -rf "$snapshot"; return 1; }
    fi
    printf '%s' "$snapshot"
)

# Copy the client files Magpie may touch into a timestamped backup.
magpie_backup_create() (
    local stamp=$1 source_home=${2:-$HOME} root file rel profile count=0 name
    root="$(magpie_state_dir)/backups/$stamp"
    [ ! -L "$root" ] || { magpie_fail "the Magpie backup directory is a symlink: $root"; return 1; }
    mkdir -p "$root" || { magpie_fail "cannot create the Magpie backup directory: $root"; return 1; }
    chmod 700 "$root"
    # Keep each file's path below the home: Claude's and Pi's settings.json
    # share a basename, and one must never overwrite the other.
    for file in "$source_home/.claude/settings.json" "$source_home/.pi/agent/settings.json" \
        "$source_home/.pi/agent/models.json" "$source_home/.codex/config.toml" \
        "$source_home/.codex/auth.json" "$source_home/.codex/magpie.config.toml" \
        "$source_home/.codex/magpie-models.json" "$source_home/.config/opencode/opencode.jsonc"; do
        [ -f "$file" ] || continue
        rel=${file#"$source_home/"}
        mkdir -p "$root/$(dirname "$rel")"
        cp -p "$file" "$root/$rel" || { magpie_fail "cannot back up $file"; return 1; }
    done
    for file in "$source_home"/.dsh/profiles/*/cordis.patch.yml; do
        [ -f "$file" ] || continue
        profile=$(basename "$(dirname "$file")")
        mkdir -p "$root/dsh-$profile"
        cp -p "$file" "$root/dsh-$profile/cordis.patch.yml" || { magpie_fail "cannot back up $file"; return 1; }
    done
    # The advisor step edits the client's own configuration, so the backup
    # keeps the bytes it found before the change.
    file=$(magpie_minimax_backup_config "$source_home")
    if [ -f "$file" ]; then
        mkdir -p "$root/minimax"
        cp -p "$file" "$root/minimax/config.yaml" || { magpie_fail "cannot back up $file"; return 1; }
    fi
    find "$root" -type f -exec chmod 600 {} +
    # Keep the newest backups only.
    for name in $(ls -1 "$(magpie_state_dir)/backups" 2>/dev/null | sort -r); do
        count=$((count + 1))
        case "$name" in
            [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z) ;;
            *) continue ;;
        esac
        if [ "$count" -gt "$MAGPIE_BACKUP_KEEP" ]; then
            rm -rf "$(magpie_state_dir)/backups/$name"
        fi
    done
    printf '%s' "$root"
)

# The official DeepSeek row of one DSH profile patch. The patch is a YAML
# list of entries; the row is the entry whose id is llm-deepseek. The
# deployment reads it and never writes it.
magpie_dsh_official_row() {
    local file=$1
    [ -f "$file" ] || return 1
    awk '
        /^- id: / {
            if (capture) { exit }
            capture = ($0 ~ /^- id: "?llm-deepseek"?$/)
        }
        capture { print }
    ' "$file"
}

# The official DeepSeek row must survive the wiring. Magpie adds its own
# route; the official row keeps its own settings, so the DeepSeek entry in
# DSH's Models page still switches back.
magpie_dsh_verify_official_row() {
    local backup=$1 file profile live before after
    for file in "$backup"/dsh-*/cordis.patch.yml; do
        [ -f "$file" ] || continue
        profile=$(basename "$(dirname "$file")")
        profile=${profile#dsh-}
        live="$HOME/.dsh/profiles/$profile/cordis.patch.yml"
        before=$(magpie_dsh_official_row "$file") ||
            { magpie_fail "cannot read the backed-up DSH profile $profile"; return 1; }
        after=
        if [ -f "$live" ]; then
            after=$(magpie_dsh_official_row "$live") ||
                { magpie_fail "cannot read the current DSH profile $profile"; return 1; }
        fi
        if [ "$before" != "$after" ]; then
            if [ -n "$after" ]; then
                magpie_fail "the official DeepSeek row of the DSH profile $profile changed during the apply"
            else
                magpie_fail "the official DeepSeek row of the DSH profile $profile is missing after the apply"
            fi
            return 1
        fi
    done
    return 0
}

# The state of the official DeepSeek row of every DSH profile, read only.
magpie_dsh_official_state() {
    local file profile before after state
    for file in "$HOME"/.dsh/profiles/*/cordis.patch.yml; do
        [ -f "$file" ] || continue
        profile=$(basename "$(dirname "$file")")
        before=$(magpie_dsh_official_row "$file" || true)
        [ -n "$before" ] || { printf 'dsh-official-row|%s|absent\n' "$profile"; continue; }
        state=present
        for candidate in "$(magpie_state_dir)"/backups/*/dsh-$profile/cordis.patch.yml; do
            [ -f "$candidate" ] || continue
            after=$(magpie_dsh_official_row "$candidate" || true)
            if [ "$before" != "$after" ]; then state=changed; fi
        done
        printf 'dsh-official-row|%s|%s\n' "$profile" "$state"
    done
}

# Whether the public bootstrap's agent selection includes DSH. The bootstrap
# resolves DOTFILES_AGENTS (or --agents) into DEPLOY_AGENTS before it sources
# this engine, so a selection that leaves DSH out must leave its compaction
# field alone. A standalone apply declares no selection: there the wiring row
# is the only gate, which keeps the managed command's existing behaviour.
magpie_dsh_compact_selected() {
    [ "${DEPLOY_AGENTS+x}" = x ] || return 0
    local agent
    for agent in ${DEPLOY_AGENTS[@]+"${DEPLOY_AGENTS[@]}"}; do
        [ "$agent" = dsh ] && return 0
    done
    return 1
}

# The group DSH's compaction uses: the fixed workhorse route, independently of
# the group the DSH session's main wiring row names. The row is only a gate: it
# must be enabled and Magpie-owned. A parked, inherited, or repo-owned row
# leaves the field alone, as does an agent selection that leaves DSH out.
magpie_dsh_compact_group() {
    local index
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        [ "${MAGPIE_WIRING_AGENT[index]}" = dsh ] || continue
        [ "${MAGPIE_WIRING_ENABLED[index]}" = yes ] || continue
        [ "${MAGPIE_WIRING_OWNER[index]}" = magpie ] || continue
        magpie_dsh_compact_selected || return 1
        printf '%s' "$MAGPIE_DSH_COMPACT_TARGET"
        return 0
    done
    return 1
}

# What the pinned CLI reports as DSH's compaction model. The compact_model
# field prints "<agent> compaction model <value>", where the value is
# "magpie/<id>" when set and "default" when unset (magpie v0.1.4404:
# internal/cli/main.go's showField and internal/agent/dsh.go's field). Read it
# through the CLI only, so Magpie's settings stay Magpie's. An unparsable,
# successful answer is not an absent one: fail closed rather than guess at a
# field Magpie owns.
magpie_dsh_compact_current() {
    local output token id provider model
    output=$(magpie_run dsh compact_model 2>/dev/null) || return 1
    [ -n "$output" ] || return 1
    case "$output" in
        *' compaction model '*) ;;
        *) return 1 ;;
    esac
    token=${output##*[[:space:]]}
    case "$token" in
        default) printf '' ;;
        magpie/*)
            id=${token#magpie/}
            provider=${id%%/*}
            model=${id#*/}
            # A Magpie choice is <provider-or-group>/<model>. Reject a bare
            # name, an empty side, and any extra separator.
            [ "$id" != "$provider" ] || return 1
            [ -n "$model" ] || return 1
            magpie_name_ok "$provider" || return 1
            magpie_name_ok "$model" || return 1
            printf '%s' "$id"
            ;;
        *) return 1 ;;
    esac
}

# The MiniMax Code data directory: the deployment's MINIMAX_DATA_DIR when it
# is set, otherwise the account home's .minimax. The directory itself may be a
# link, because the client and Magpie resolve the same path; the configuration
# file inside it may not.
magpie_minimax_data_dir() {
    if [ -n "${MINIMAX_DATA_DIR:-}" ]; then
        printf '%s' "$MINIMAX_DATA_DIR"
        return 0
    fi
    printf '%s/.minimax' "$HOME"
}

# The client's configuration file.
magpie_minimax_config() {
    printf '%s/config.yaml' "$(magpie_minimax_data_dir)"
}

# The configuration a backup reads. A device-owned data directory belongs to
# the device, so it is read directly; without one the file lives in the home
# the snapshot was taken from, and a pre-merge snapshot names it
# minimax/config.yaml.
magpie_minimax_backup_config() {
    local source_home=$1
    if [ -n "${MINIMAX_DATA_DIR:-}" ]; then
        printf '%s/config.yaml' "$MINIMAX_DATA_DIR"
        return 0
    fi
    if [ -f "$source_home/.minimax/config.yaml" ]; then
        printf '%s/.minimax/config.yaml' "$source_home"
        return 0
    fi
    printf '%s/minimax/config.yaml' "$source_home"
}

# Magpie's flat model key: every slash of an id becomes a tilde.
magpie_minimax_flat() {
    printf '%s' "$1" | tr '/' '~'
}

# The client's name for one Magpie model. The client reads a custom provider's
# model as custom_provider:<id>, and Magpie keys its own models mapping by the
# id's flat spelling.
magpie_minimax_client_model() {
    printf 'custom_provider:magpie/%s' "$(magpie_minimax_flat "$MAGPIE_MINIMAX_ADVISOR_TARGET")"
}

# Whether the bootstrap selection leaves MiniMax Code out. The agent provider
# catalog names the agent `minimax`, which is the name a selection carries;
# Magpie's own id for it is `minimax-code`, which is what the catalogs and its
# generated entry use.
magpie_minimax_code_selected() {
    magpie_agent_selected minimax
}

# Whether one wiring, visible, or picked agent is left alone by the selection.
magpie_minimax_code_skipped() {
    [ "${1:-}" = minimax-code ] || return 1
    magpie_minimax_code_selected && return 1
    return 0
}

# Whether an OpenCode row is left alone by an explicit agent selection.
magpie_opencode_skipped() {
    [ "${1:-}" = opencode ] || return 1
    magpie_agent_selected opencode && return 1
    return 0
}

# Whether the MiniMax Code advisor step applies. The catalog's `minimax` row
# decides the route and whether the pair is enabled; its mechanism, the
# Magpie-owned `minimax-code` wiring row, and the selection are the gates.
magpie_minimax_advisor_enabled() {
    [ "$(magpie_supervision_gate minimax)" = on ] || return 1
    [ "$(magpie_wiring_owner minimax-code)" = magpie ] || return 1
    if magpie_list_contains "$MAGPIE_GROUP_IDS" "${MAGPIE_MINIMAX_ADVISOR_TARGET#group/}"; then
        return 0
    fi
    magpie_fail "the MiniMax Code advisor target is not a declared group: $MAGPIE_MINIMAX_ADVISOR_TARGET"
    return 1
}

# Fail with the reason one editor answer carries.
magpie_minimax_config_fail() {
    local answer=$1 fallback=$2
    case "$answer" in
        error\|*) magpie_fail "${answer#error|}" ;;
        *) magpie_fail "$fallback" ;;
    esac
}

# Run the MiniMax Code configuration editor. The deployment's Python has no
# YAML library and this file is partly device-owned, so one
# standard-library-only program owns the parse: it keeps order, comments, and
# blank lines, edits only the scalars the deployment owns, and fails closed on
# every shape it cannot edit safely. The mode names what the caller needs:
#
#   plan           the editor's four scalars would change (changed/unchanged)
#   write          verify the advisor route, then write what plan found
#   route          the generated entry lists the advisor model (present,
#                  absent, disabled, ambiguous)
#   default-model  the file's defaultModel (value|<id>, absent, unreadable)
#   status         the live keys match (on, drift|<key paths>, unreadable)
magpie_minimax_config_run() {
    local mode=$1 python
    python=$(magpie_python) ||
        { printf 'error|editing the MiniMax Code configuration needs a python3\n'; return 1; }
    "$python" - "$mode" "$(magpie_minimax_config)" "$MAGPIE_MINIMAX_ADVISOR_TARGET" <<'PYTHON'
import os
import stat
import sys
import tempfile

OWNED = (
    ("advisor", "enabled", "true"),
    ("advisor", "mode", "tool"),
    ("defaultAdvisor", "enabled", "true"),
    ("defaultAdvisor", "model", None),
)


def emit(token):
    sys.stdout.write(token + "\n")


def fail(reason):
    emit("error|" + reason)
    raise SystemExit(1)


def content(line):
    body = line.rstrip("\r\n")
    return body, line[len(body):]


def split_key(text):
    """One mapping line, split into its key and its inline value."""
    if text[:1] in "\"'":
        quote = text[0]
        index = 1
        while index < len(text):
            char = text[index]
            if quote == "'":
                if char == "'":
                    if index + 1 < len(text) and text[index + 1] == "'":
                        index += 2
                        continue
                    break
            else:
                if char == "\\":
                    index += 2
                    continue
                if char == quote:
                    break
            index += 1
        if index >= len(text):
            return None
        rest = text[index + 1:]
        if not rest.startswith(":"):
            return None
        tail = rest[1:]
        if tail and tail[0] not in " \t":
            return None
        return text[1:index], tail.strip()
    index = text.find(":")
    if index < 0:
        return None
    rest = text[index + 1:]
    if rest and rest[0] not in " \t":
        return None
    key = text[:index].strip()
    if not key:
        return None
    return key, rest.strip()


class Entry:
    __slots__ = ("index", "indent", "key", "value", "path")

    def __init__(self, index, indent, key, value, path):
        self.index = index
        self.indent = indent
        self.key = key
        self.value = value
        self.path = path


def parse(text):
    """Every mapping line with its path. A sequence item hides its children."""
    lines = text.splitlines(keepends=True)
    entries = []
    by_path = {}
    stack = []
    for index, line in enumerate(lines):
        body, _ = content(line)
        stripped = body.lstrip(" \t")
        indent = len(body) - len(stripped)
        if not stripped or stripped.startswith("#"):
            continue
        if stripped in ("---", "..."):
            stack = []
            continue
        if stripped == "-" or stripped.startswith("- "):
            while stack and stack[-1][0] >= indent:
                stack.pop()
            stack.append((indent, "-"))
            continue
        parsed = split_key(stripped)
        if parsed is None:
            continue
        key, value = parsed
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = tuple(item for _, item in stack) + (key,)
        entry = Entry(index, indent, key, value, path)
        entries.append(entry)
        by_path.setdefault(path, []).append(entry)
        if not value:
            stack.append((indent, key))
    return lines, entries, by_path


def unquote(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        inner = value[1:-1]
        if value[0] == "'":
            return inner.replace("''", "'")
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return value


def disabled(value):
    return unquote(value).strip().lower() in ("false", "no", "off")


def block_scalar(value):
    return value[:1] in ("|", ">")


def flow_fields(value):
    """The fields of one flow mapping, or None for another shape."""
    text = value.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return None
    inner = text[1:-1]
    fields = {}
    parts = []
    depth = 0
    quote = None
    start = 0
    for index, char in enumerate(inner):
        if quote:
            if char == quote:
                quote = None
            continue
        if char in "\"'":
            quote = char
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(inner[start:index])
            start = index + 1
    parts.append(inner[start:])
    for part in parts:
        parsed = split_key(part.strip())
        if parsed is None:
            continue
        key, entry_value = parsed
        fields[key] = entry_value
    return fields


def flat_of(target):
    return target.replace("/", "~")


def problems(by_path):
    """The shapes this editor refuses to touch."""
    issues = []
    for key in ("advisor", "defaultAdvisor"):
        tops = by_path.get((key,), [])
        if len(tops) > 1:
            issues.append("the %s block appears more than once" % key)
        elif tops and tops[0].value:
            issues.append("the %s block carries an inline value" % key)
    for parent, child, _ in OWNED:
        found = by_path.get((parent, child), [])
        if len(found) > 1:
            issues.append("%s.%s appears more than once" % (parent, child))
        elif found and block_scalar(found[0].value):
            issues.append("%s.%s carries a block scalar" % (parent, child))
    for path in (("custom_provider",), ("custom_provider", "magpie", "models")):
        if len(by_path.get(path, [])) > 1:
            issues.append("%s appears more than once" % ".".join(path))
    return issues


def route_state(by_path, target):
    flat = flat_of(target)
    models = by_path.get(("custom_provider", "magpie", "models"), [])
    if not models:
        return "absent"
    entry = models[0]
    if entry.value:
        fields = flow_fields(entry.value)
        if fields is None or flat not in fields:
            return "absent"
        nested = flow_fields(fields[flat])
        if nested is not None and disabled(nested.get("enabled", "")):
            return "disabled"
        return "present"
    found = by_path.get(entry.path + (flat,), [])
    if not found:
        return "absent"
    if len(found) > 1:
        return "ambiguous"
    child = found[0]
    if not child.value:
        enabled = by_path.get(child.path + ("enabled",), [])
        if len(enabled) > 1:
            return "ambiguous"
        if enabled and disabled(enabled[0].value):
            return "disabled"
        return "present"
    if child.value.startswith("{"):
        fields = flow_fields(child.value)
        if fields is not None and disabled(fields.get("enabled", "")):
            return "disabled"
    return "present"


def default_model(by_path):
    found = by_path.get(("defaultModel",), [])
    if len(found) != 1:
        return None
    return unquote(found[0].value)


def key_colon(body):
    stripped = body.lstrip(" \t")
    indent = len(body) - len(stripped)
    if stripped[:1] in "\"'":
        quote = stripped[0]
        index = 1
        while index < len(stripped):
            char = stripped[index]
            if quote == "'":
                if char == "'":
                    if index + 1 < len(stripped) and stripped[index + 1] == "'":
                        index += 2
                        continue
                    break
            else:
                if char == "\\":
                    index += 2
                    continue
                if char == quote:
                    break
            index += 1
        return indent + index + 1
    return indent + stripped.index(":")


def inline_comment(rest):
    quote = None
    index = 0
    while index < len(rest):
        char = rest[index]
        if quote:
            if quote == "'" and char == "'":
                quote = None
            elif quote == '"':
                if char == "\\":
                    index += 1
                elif char == '"':
                    quote = None
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or rest[index - 1] in " \t"):
            return rest[index:].rstrip()
        index += 1
    return ""


def rewrite(line, value):
    """One scalar line with its indentation, key, and comment kept."""
    body, newline = content(line)
    colon = key_colon(body)
    rest = body[colon + 1:]
    result = body[:colon + 1] + " " + value
    comment = inline_comment(rest)
    if comment:
        result += " " + comment
    return result + newline


def block_end(lines, top):
    """The last content line of one top-level block."""
    end = top.index
    for index in range(top.index + 1, len(lines)):
        body, _ = content(lines[index])
        stripped = body.lstrip(" \t")
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(body) - len(stripped)
        if indent <= top.indent:
            break
        end = index
    return end


def child_indent(entries, top):
    for entry in entries:
        if (entry.index > top.index and entry.indent > top.indent
                and len(entry.path) == 2 and entry.path[0] == top.key):
            return entry.indent
    return top.indent + 2


def edit(text, target, model):
    """The file with only the four owned scalars added or corrected."""
    lines, entries, by_path = parse(text)
    replacements = {}
    insertions = {}
    appended = []
    for parent in ("advisor", "defaultAdvisor"):
        children = [item for item in OWNED if item[0] == parent]
        tops = by_path.get((parent,), [])
        if not tops:
            appended.append((parent, children))
            continue
        top = tops[0]
        for _, child, value in children:
            expected = model if value is None else value
            found = by_path.get((parent, child), [])
            if found:
                entry = found[0]
                if unquote(entry.value).strip() == expected:
                    continue
                replacements[entry.index] = rewrite(lines[entry.index], expected)
            else:
                insertions.setdefault(block_end(lines, top), []).append(
                    " " * child_indent(entries, top) + child + ": " + expected + "\n")
    out = []
    for index, line in enumerate(lines):
        out.append(replacements.get(index, line))
        out.extend(insertions.get(index, []))
    if appended:
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        for parent, children in appended:
            if out and out[-1].strip():
                out.append("\n")
            out.append(parent + ":\n")
            for _, child, value in children:
                expected = model if value is None else value
                out.append("  " + child + ": " + expected + "\n")
    return "".join(out)


def load(path, required):
    """The file's text and mode, or None when a plan may create it."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        if required:
            fail("the MiniMax Code configuration is missing: " + path)
        return None
    except OSError:
        fail("cannot inspect the MiniMax Code configuration: " + path)
    if not stat.S_ISREG(info.st_mode):
        fail("the MiniMax Code configuration is not a regular file: " + path)
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        fail("cannot read the MiniMax Code configuration: " + path)
    try:
        return raw.decode("utf-8"), info
    except UnicodeDecodeError:
        fail("the MiniMax Code configuration is not UTF-8: " + path)


def store(path, text, info):
    """Write through a temporary file beside the target and rename it."""
    folder = os.path.dirname(path) or "."
    descriptor, temporary = tempfile.mkstemp(prefix=".config.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, stat.S_IMODE(info.st_mode))
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def main(argv):
    if len(argv) != 4:
        fail("usage: config <mode> <path> <target>")
    mode, path, target = argv[1], argv[2], argv[3]
    model = "custom_provider:magpie/" + flat_of(target)
    if mode == "plan":
        loaded = load(path, required=False)
        if loaded is None:
            emit("changed")
            return
        text, _ = loaded
        _, _, by_path = parse(text)
        issues = problems(by_path)
        if issues:
            fail("the MiniMax Code configuration cannot be edited safely: "
                 + "; ".join(issues))
        emit("changed" if edit(text, target, model) != text else "unchanged")
        return
    if mode == "write":
        text, info = load(path, required=True)
        _, _, by_path = parse(text)
        issues = problems(by_path)
        if issues:
            fail("the MiniMax Code configuration cannot be edited safely: "
                 + "; ".join(issues))
        if route_state(by_path, target) != "present":
            fail("the MiniMax Code entry does not list the advisor model: "
                 "custom_provider.magpie.models." + flat_of(target))
        updated = edit(text, target, model)
        if updated == text:
            emit("unchanged")
            return
        store(path, updated, info)
        emit("changed")
        return
    if mode == "route":
        loaded = load(path, required=False)
        if loaded is None:
            emit("absent")
            return
        text, _ = loaded
        _, _, by_path = parse(text)
        if problems(by_path):
            emit("unreadable")
            return
        emit(route_state(by_path, target))
        return
    if mode == "default-model":
        loaded = load(path, required=False)
        if loaded is None:
            emit("absent")
            return
        text, _ = loaded
        _, _, by_path = parse(text)
        value = default_model(by_path)
        emit("unreadable" if value is None else "value|" + value)
        return
    if mode == "status":
        loaded = load(path, required=False)
        if loaded is None:
            emit("unreadable")
            return
        text, _ = loaded
        _, _, by_path = parse(text)
        if problems(by_path):
            emit("unreadable")
            return
        keys = []
        for parent, child, value in OWNED:
            expected = model if value is None else value
            found = by_path.get((parent, child), [])
            if len(found) != 1 or unquote(found[0].value).strip() != expected:
                keys.append(parent + "." + child)
        if route_state(by_path, target) != "present":
            keys.append("custom_provider.magpie.models." + flat_of(target))
        emit("on" if not keys else "drift|" + ",".join(keys))
        return
    fail("unknown mode: " + mode)


try:
    main(sys.argv)
except SystemExit:
    raise
except Exception as problem:  # a parser bug is a refusal, never a partial write
    fail("cannot read the MiniMax Code configuration: %s" % problem)
PYTHON
}

# Whether the advisor step would change the client's configuration. The plan
# runs before the backup, so the pre-change bytes reach it. A missing file is
# not an error here: the wiring that runs first creates it on a fresh device,
# and a device whose entry does not list the advisor is rewired for the same
# reason. Every other shape the editor cannot edit safely fails here, before
# anything is written.
magpie_minimax_advisor_plan() {
    local answer
    answer=$(magpie_minimax_config_run plan) ||
        { magpie_minimax_config_fail "$answer" 'cannot read the MiniMax Code configuration'; return 1; }
    case "$answer" in
        changed|unchanged) printf '%s' "$answer"; return 0 ;;
    esac
    magpie_fail 'cannot read the MiniMax Code configuration'
    return 1
}

# Write the four advisor scalars the deployment owns. The generated entry must
# really list the advisor route: an advisor pointed at a model the client
# cannot resolve is the silent failure this check refuses.
magpie_minimax_advisor_write() {
    local answer
    answer=$(magpie_minimax_config_run write) ||
        { magpie_minimax_config_fail "$answer" 'cannot write the MiniMax Code advisor'; return 1; }
    case "$answer" in
        changed|unchanged) printf '%s' "$answer"; return 0 ;;
    esac
    magpie_fail 'cannot write the MiniMax Code advisor'
    return 1
}

# Whether the generated entry lists the advisor model. Anything but an
# explicit `present` is a reason to rewire, so an unreadable file never hides
# a missing route behind the recorded wiring.
magpie_minimax_advisor_route() {
    local answer
    answer=$(magpie_minimax_config_run route) || return 1
    case "$answer" in
        present) printf 'present' ;;
        *) printf 'absent' ;;
    esac
}

# Magpie is the only writer of its own entry. The getter must answer the exact
# route, and the file's default model must stay Magpie's: a bare id makes the
# pinned CLI delete its entry and write that id instead.
magpie_minimax_verify_wiring() {
    local group=$1 answer default
    # The table getter ends with the configuration path; the model field ends
    # with the route this check compares.
    answer=$(magpie_run minimax-code model 2>/dev/null) || {
        magpie_fail "cannot read the MiniMax Code wiring back; the entry does not name $group"
        return 1
    }
    answer=${answer##*[[:space:]]}
    [ "$answer" = "magpie/$group" ] || {
        magpie_fail "the MiniMax Code getter answers $answer instead of magpie/$group"
        return 1
    }
    default=$(magpie_minimax_config_run default-model) || default=''
    case "$default" in
        value\|custom_provider:magpie/*) ;;
        *) magpie_fail 'the MiniMax Code configuration does not select a Magpie default model'; return 1 ;;
    esac
}

# The live advisor keys as status reports them. Health comes from the client's
# own configuration, never from the recorded intent. Prints "matched|",
# "drifted|<comma key paths>", "unreadable|", or "gated|". It never prints a
# value, because the file holds the official provider's key.
magpie_minimax_advisor_state() {
    local answer
    magpie_minimax_advisor_enabled || { printf 'gated|'; return 0; }
    answer=$(magpie_minimax_config_run status) || { printf 'unreadable|'; return 0; }
    case "$answer" in
        on) printf 'matched|' ;;
        drift\|*) printf 'drifted|%s' "${answer#drift|}" ;;
        *) printf 'unreadable|' ;;
    esac
}

# The client settings file that holds Claude Code's advisor.
magpie_claude_settings() {
    printf '%s/.claude/settings.json' "$HOME"
}

# The live Claude Code advisor route, read from the client's own settings.
# Magpie writes a context suffix beside a model value ("group/advisor[1m]"),
# so one trailing bracket group is stripped before the comparison: it is the
# same route, not a different model. Prints the route, `default`, or fails when
# the file cannot be read.
magpie_claude_advisor_current() {
    local file python
    file=$(magpie_claude_settings)
    [ -f "$file" ] || { printf 'default'; return 0; }
    python=$(magpie_python) || return 1
    "$python" - "$file" <<'PYTHON'
import json
import re
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        data = json.load(handle)
except Exception:
    raise SystemExit(1)
value = data.get("advisorModel") if isinstance(data, dict) else None
if not isinstance(value, str) or not value:
    print("default")
else:
    print(re.sub(r"\[[^\[\]]*\]$", "", value))
PYTHON
}

# Whether the Claude Code pair applies: the catalog's `claude` row is enabled
# on the native advisor, the wiring row is enabled, and the selection includes
# the client.
magpie_claude_advisor_enabled() {
    [ "$(magpie_supervision_gate claude)" = on ] && [ -n "$MAGPIE_CLAUDE_ADVISOR_ROUTE" ]
}

# Whether the advisor step would change the client's settings.
magpie_claude_advisor_plan() {
    local current
    current=$(magpie_claude_advisor_current) ||
        { magpie_fail 'cannot read the Claude Code advisor; not changing it'; return 1; }
    if [ "$current" = "$MAGPIE_CLAUDE_ADVISOR_ROUTE" ]; then
        printf 'unchanged'
    else
        printf 'changed'
    fi
    return 0
}

# Write the advisor through Magpie's own CLI, then verify the file it edited.
# Magpie validates the route against the gateway and owns the write, so the
# deployment never becomes a second writer of this file.
magpie_claude_advisor_write() {
    local planned current
    planned=$(magpie_claude_advisor_plan) || return 1
    magpie_run claude advisor "$MAGPIE_CLAUDE_ADVISOR_ROUTE" >/dev/null ||
        { magpie_fail "cannot set the Claude Code advisor to $MAGPIE_CLAUDE_ADVISOR_ROUTE"; return 1; }
    current=$(magpie_claude_advisor_current) ||
        { magpie_fail 'cannot read the Claude Code advisor after writing it'; return 1; }
    [ "$current" = "$MAGPIE_CLAUDE_ADVISOR_ROUTE" ] ||
        { magpie_fail "the Claude Code advisor did not take $MAGPIE_CLAUDE_ADVISOR_ROUTE"; return 1; }
    printf '%s' "$planned"
}

# The live state status reports for the Claude Code pair.
magpie_claude_advisor_state() {
    local current route
    [ "$(magpie_supervision_gate claude)" = on ] || { printf 'gated|'; return 0; }
    route=$(magpie_supervision_route claude) || { printf 'unreadable|'; return 0; }
    current=$(magpie_claude_advisor_current) || { printf 'unreadable|'; return 0; }
    if [ "$current" = "$route" ]; then
        printf 'matched|'
    elif [ "$current" = default ]; then
        printf 'drifted|absent'
    else
        printf 'drifted|%s' "$current"
    fi
}

# The OpenCode configuration that holds its worker agent record.
magpie_opencode_settings() {
    printf '%s/.config/opencode/opencode.jsonc' "$HOME"
}

# The live OpenCode worker route, read from the subagent record. OpenCode
# reads JSONC, so the parser strips comments outside strings before parsing.
# Magpie's provider prefix and one trailing context suffix are not the route.
# Prints the route or `default`; fails when the file cannot be read.
magpie_opencode_worker_current() {
    local file python
    file=$(magpie_opencode_settings)
    [ -f "$file" ] || { printf 'default'; return 0; }
    python=$(magpie_python) || return 1
    "$python" - "$file" <<'PYTHON'
import json
import re
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        text = handle.read()
except Exception:
    raise SystemExit(1)
kept = []
index = 0
length = len(text)
in_string = False
escaped = False
while index < length:
    character = text[index]
    if in_string:
        kept.append(character)
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == '"':
            in_string = False
        index += 1
        continue
    if character == '"':
        in_string = True
        kept.append(character)
        index += 1
        continue
    if character == "/" and index + 1 < length and text[index + 1] == "/":
        index += 2
        while index < length and text[index] not in "\r\n":
            index += 1
        continue
    if character == "/" and index + 1 < length and text[index + 1] == "*":
        index += 2
        while index + 1 < length and not (text[index] == "*" and text[index + 1] == "/"):
            index += 1
        index = min(index + 2, length)
        continue
    kept.append(character)
    index += 1
try:
    data = json.loads("".join(kept))
except Exception:
    raise SystemExit(1)
agent = data.get("agent") if isinstance(data, dict) else None
record = agent.get("workhorse") if isinstance(agent, dict) else None
model = record.get("model") if isinstance(record, dict) else None
if not isinstance(model, str) or not model:
    print("default")
else:
    model = re.sub(r"\[[^\[\]]*\]$", "", model)
    if model.startswith("magpie/"):
        model = model[len("magpie/"):]
    print(model)
PYTHON
}

# The live state status reports for the OpenCode pair.
magpie_opencode_worker_state() {
    local current route
    [ "$(magpie_supervision_gate opencode)" = on ] || { printf 'gated|'; return 0; }
    route=$(magpie_supervision_route opencode) || { printf 'unreadable|'; return 0; }
    current=$(magpie_opencode_worker_current) || { printf 'unreadable|'; return 0; }
    if [ "$current" = "$route" ]; then
        printf 'matched|'
    elif [ "$current" = default ]; then
        printf 'drifted|absent'
    else
        printf 'drifted|%s' "$current"
    fi
}

# The Codex configuration that holds its workhorse agent definition.
magpie_codex_agents_settings() {
    printf '%s/.codex/agents/workhorse.toml' "$HOME"
}

# The live Codex worker route, read from the agent definition the
# payload copier wrote. Codex spawns the role on the model the file
# names, under the parent session's provider, so the file's `model` is
# the whole contract. Prints the route or `default`; fails when the
# file cannot be read, is a symlink, or is not a regular file.
magpie_codex_worker_current() {
    local file python
    file=$(magpie_codex_agents_settings)
    [ -f "$file" ] || { printf 'default'; return 0; }
    [ ! -L "$file" ] || return 1
    python=$(magpie_python) || return 1
    "$python" - "$file" <<'PYTHON'
import sys

try:
    import tomllib
except ModuleNotFoundError:
    raise SystemExit(1)
try:
    with open(sys.argv[1], "rb") as handle:
        data = tomllib.load(handle)
except Exception:
    raise SystemExit(1)
value = data.get("model") if isinstance(data, dict) else None
if not isinstance(value, str) or not value:
    print("default")
else:
    print(value)
PYTHON
}

# The live state status reports for the Codex pair.
magpie_codex_worker_state() {
    local current route
    [ "$(magpie_supervision_gate codex)" = on ] || { printf 'gated|'; return 0; }
    route=$(magpie_supervision_route codex) || { printf 'unreadable|'; return 0; }
    current=$(magpie_codex_worker_current) || { printf 'unreadable|'; return 0; }
    if [ "$current" = "$route" ]; then
        printf 'matched|'
    elif [ "$current" = default ]; then
        printf 'drifted|absent'
    else
        printf 'drifted|%s' "$current"
    fi
}

# The state the apply records: the providers, the groups with their model
# order, the wiring, the proxy, the DSH compaction group, the MiniMax Code
# advisor, and the guard result.
magpie_state_content() {
    local guard=$1 index role group agent provider recorded enabled
    {
        printf '# Magpie apply state. The deployment owns this file.\n'
        printf '# kind|key|value\n'
        for (( index=0; index<${#MAGPIE_PROVIDER_ROLE[@]}; index++ )); do
            role=${MAGPIE_PROVIDER_ROLE[index]}
            provider=${MAGPIE_PROVIDER_PRESET[index]}
            enabled=${MAGPIE_PROVIDER_ENABLED[index]}
            if [ "$enabled" = no ]; then
                printf 'provider|%s|disabled\n' "$role"
            elif magpie_list_contains "$MAGPIE_PROVIDER_PRESENT" "$provider"; then
                printf 'provider|%s|present\n' "$role"
            else
                printf 'provider|%s|missing\n' "$role"
            fi
        done
        for (( index=0; index<${#MAGPIE_GROUP_ID[@]}; index++ )); do
            group=${MAGPIE_GROUP_ID[index]}
            printf 'group|%s|%s\n' "$group" "$(magpie_list_value "$MAGPIE_GROUP_MODELS" "$group")"
        done
        for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
            agent=${MAGPIE_WIRING_AGENT[index]}
            if [ "$agent" = dsh ] && ! magpie_dsh_compact_selected; then continue; fi
            if magpie_minimax_code_skipped "$agent"; then
                # An excluded apply must retain the last recorded wiring, so a
                # later selection does not read the untouched entry as a
                # fresh one.
                if recorded=$(magpie_recorded_wiring "$(magpie_state_dir)/state.tsv" minimax-code); then
                    printf 'wiring|minimax-code|%s\n' "$recorded"
                fi
                continue
            fi
            if magpie_codex_profile_skipped "$agent"; then
                # An excluded apply must retain the last successful ownership
                # record so selecting Codex again does not create a collision.
                if recorded=$(magpie_recorded_wiring "$(magpie_state_dir)/state.tsv" codex); then
                    printf 'wiring|codex|%s\n' "$recorded"
                fi
                continue
            fi
            if magpie_opencode_skipped "$agent"; then
                if recorded=$(magpie_recorded_wiring "$(magpie_state_dir)/state.tsv" opencode); then
                    printf 'wiring|opencode|%s\n' "$recorded"
                fi
                continue
            fi
            printf 'wiring|%s|%s\n' "$agent" "${MAGPIE_WIRING_GROUP[index]}"
        done
        if ! magpie_dsh_compact_selected; then
            printf 'selection|dsh|excluded\n'
        fi
        if ! magpie_minimax_code_selected; then
            printf 'selection|minimax-code|excluded\n'
        fi
        if ! magpie_agent_selected codex; then
            printf 'selection|codex|excluded\n'
        fi
        if ! magpie_agent_selected claude; then
            printf 'selection|claude|excluded\n'
        fi
        if ! magpie_agent_selected opencode; then
            printf 'selection|opencode|excluded\n'
        fi
        printf 'proxy|current|%s\n' "$MAGPIE_PROXY"
        if [ -n "$MAGPIE_DSH_COMPACT_GROUP" ]; then
            printf 'dsh-compact|%s\n' "$MAGPIE_DSH_COMPACT_GROUP"
        fi
        if [ -n "$MAGPIE_MINIMAX_ADVISOR" ]; then
            printf 'minimax-advisor|%s\n' "$MAGPIE_MINIMAX_ADVISOR"
        fi
        if [ -n "$MAGPIE_CLAUDE_ADVISOR" ]; then
            printf 'claude-advisor|%s\n' "$MAGPIE_CLAUDE_ADVISOR"
        fi
        # One line per applied pair, so a later run can tell "never applied"
        # from "applied and gated".
        for (( index=0; index<${#MAGPIE_SUPERVISION_AGENT[@]}; index++ )); do
            agent=${MAGPIE_SUPERVISION_AGENT[index]}
            [ "$(magpie_supervision_gate "$agent")" = on ] || continue
            printf 'supervision|%s|%s\n' "$agent" "${MAGPIE_SUPERVISION_MECHANISM[index]}"
        done
        printf 'codex-guard|%s\n' "$guard"
    }
}

# Whether the recorded state already describes the desired state.
magpie_state_current() {
    local recorded=$1 desired=$2 left right
    [ -f "$recorded" ] || return 1
    left=$(grep -v '^applied|' "$recorded" 2>/dev/null || true)
    right=$(printf '%s\n' "$desired" | grep -v '^applied|' 2>/dev/null || true)
    [ "$left" = "$right" ]
}

# The wiring the recorded state holds for one agent.
magpie_recorded_wiring() {
    local state=$1 agent=$2 line
    [ -f "$state" ] || return 1
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            "wiring|$agent|"*) printf '%s' "${line#wiring|$agent|}"; return 0 ;;
        esac
    done < "$state"
    return 1
}

# Write the state file through a temporary file.
magpie_state_write() {
    local content=$1 state staged
    state="$(magpie_state_dir)/state.tsv"
    [ ! -L "$(magpie_state_dir)" ] || { magpie_fail 'the Magpie state directory is a symlink'; return 1; }
    mkdir -p "$(magpie_state_dir)" || { magpie_fail 'cannot create the Magpie state directory'; return 1; }
    [ ! -L "$state" ] || { magpie_fail 'the Magpie state file is a symlink'; return 1; }
    staged=$(mktemp "$state.XXXXXX") || { magpie_fail 'cannot stage the Magpie state file'; return 1; }
    {
        printf '%s\n' "$content"
        printf 'applied|%s\n' "$(magpie_backup_stamp)"
    } > "$staged"
    chmod 600 "$staged"
    mv -f "$staged" "$state"
}

magpie_codex_profile_pending_path() {
    printf '%s/codex-profile.pending' "$(magpie_state_dir)"
}

magpie_codex_profile_fingerprint() {
    local file=$1 digest
    [ ! -L "$file" ] || return 1
    if [ -e "$file" ]; then
        [ -f "$file" ] || return 1
        digest=$(set -o pipefail; magpie_sha256 "$file") || return 1
        case "$digest" in ''|*[!0-9a-f]*) return 1 ;; esac
        [ "${#digest}" -eq 64 ] || return 1
        printf '%s\n' "$digest"
    else
        printf 'absent\n'
    fi
}

magpie_codex_profile_snapshot() {
    local profile catalog
    profile=$(magpie_codex_profile_fingerprint "$HOME/.codex/magpie.config.toml") || return 1
    catalog=$(magpie_codex_profile_fingerprint "$HOME/.codex/magpie-models.json") || return 1
    printf 'profile|%s\ncatalog|%s\n' "$profile" "$catalog"
}

# Record the exact files an interrupted first write may retry. A later edit or
# deletion no longer matches this record and is treated as device drift.
magpie_codex_profile_pending_write() {
    local root pending staged snapshot issue
    issue=$(magpie_codex_profile_validate_paths) || { magpie_fail "$issue"; return 1; }
    snapshot=$(magpie_codex_profile_snapshot) ||
        { magpie_fail 'cannot fingerprint the Codex profile and model catalog'; return 1; }
    root=$(magpie_state_dir)
    pending=$(magpie_codex_profile_pending_path)
    [ ! -L "$root" ] || { magpie_fail 'the Magpie state directory is a symlink'; return 1; }
    mkdir -p "$root" || { magpie_fail 'cannot create the Magpie state directory'; return 1; }
    [ ! -L "$pending" ] || { magpie_fail 'the Codex profile pending record is a symlink'; return 1; }
    staged=$(mktemp "$pending.XXXXXX") || { magpie_fail 'cannot stage the Codex profile pending record'; return 1; }
    printf '%s\n' "$snapshot" > "$staged" || {
        rm -f "$staged"; magpie_fail 'cannot write the Codex profile pending record'; return 1;
    }
    chmod 600 "$staged" || { rm -f "$staged"; return 1; }
    mv -f "$staged" "$pending" || { rm -f "$staged"; return 1; }
}

magpie_codex_profile_pending_matches() {
    local pending=$1 snapshot
    [ -f "$pending" ] && [ ! -L "$pending" ] || return 1
    snapshot=$(magpie_codex_profile_snapshot) || return 1
    cmp -s "$pending" <(printf '%s\n' "$snapshot")
}

magpie_codex_profile_pending_clear() {
    local pending
    pending=$(magpie_codex_profile_pending_path)
    [ -e "$pending" ] || [ -L "$pending" ] || return 0
    magpie_codex_profile_preflight || return 1
    rm -f "$pending" || { magpie_fail 'cannot clear the Codex profile pending record'; return 1; }
}

# Read one simple string without printing any neighboring credential. The
# profile schema uses plain quoted values for these keys; malformed or escaped
# values are unreadable rather than guessed.
magpie_codex_toml_string() {
    local file=$1 section=$2 key=$3
    awk -v section="$section" -v key="$key" '
        BEGIN { active = (section == "") }
        /^[[:space:]]*\[/ {
            if (section == "") { exit }
            line = $0
            gsub(/[[:space:]]/, "", line)
            active = (line == "[" section "]")
            next
        }
        active {
            pattern = "^[[:space:]]*" key "[[:space:]]*=[[:space:]]*\""
            if ($0 !~ pattern) { next }
            line = $0
            sub(pattern, "", line)
            if (line !~ /"[[:space:]]*(#.*)?$/) { exit 1 }
            sub(/"[[:space:]]*(#.*)?$/, "", line)
            if (line ~ /["\\]/) { exit 1 }
            print line
            found = 1
            exit
        }
        END { if (!found) { exit 1 } }
    ' "$file"
}

magpie_codex_profile_mode() {
    local mode
    # BSD stat prints the permission here. GNU stat treats -f as a filesystem
    # query and can still exit successfully, so accept only an octal mode.
    mode=$(stat -f '%Lp' "$1" 2>/dev/null) || mode=''
    case "$mode" in
        ''|*[!0-7]*) stat -c '%a' "$1" 2>/dev/null ;;
        *) printf '%s\n' "$mode" ;;
    esac
}

# Live profile health, with no bearer token in the report. This is used after
# writing, on reapplication, and by status so recorded intent is not proof.
magpie_codex_profile_report() {
    local group=$1 profile="$HOME/.codex/magpie.config.toml"
    local catalog="$HOME/.codex/magpie-models.json" python mode value key expected drift=''
    if [ ! -e "$profile" ] && [ ! -e "$catalog" ]; then
        printf 'missing|'
        return 0
    fi
    if [ -L "$profile" ] || [ -L "$catalog" ] || [ ! -f "$profile" ] || [ ! -f "$catalog" ]; then
        printf 'unreadable|'
        return 0
    fi
    for key in model_provider model model_catalog_json; do
        case "$key" in
            model_provider) expected=magpie ;;
            model) expected=$group ;;
            model_catalog_json) expected=magpie-models.json ;;
        esac
        if ! value=$(magpie_codex_toml_string "$profile" '' "$key"); then
            printf 'unreadable|'
            return 0
        fi
        [ "$value" = "$expected" ] || drift="$drift,$key"
    done
    if ! value=$(magpie_codex_toml_string "$profile" model_providers.magpie base_url); then
        printf 'unreadable|'
        return 0
    fi
    [ "$value" = "$MAGPIE_GATEWAY_DEFAULT/v1" ] || drift="$drift,base_url"
    mode=$(magpie_codex_profile_mode "$profile") || mode=unknown
    [ "$mode" = 600 ] || drift="$drift,mode"
    python=$(magpie_python) || { printf 'unreadable|'; return 0; }
    "$python" -c 'import json, sys; json.load(open(sys.argv[1], encoding="utf-8"))' "$catalog" \
        >/dev/null 2>&1 || { printf 'unreadable|'; return 0; }
    if [ -n "$drift" ]; then printf 'drift|%s' "${drift#,}"; else printf 'wired|'; fi
}

magpie_agent_selected() {
    [ "${DEPLOY_AGENTS+x}" = x ] || return 0
    local wanted=$1 agent
    for agent in ${DEPLOY_AGENTS[@]+"${DEPLOY_AGENTS[@]}"}; do
        [ "$agent" = "$wanted" ] && return 0
    done
    return 1
}

# Whether the enabled Magpie-owned Codex row is in the current selection.
magpie_codex_profile_enabled() {
    local index agent
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        if [ "${MAGPIE_WIRING_AGENT[index]}" = codex ]; then
            [ "${MAGPIE_WIRING_OWNER[index]}" = magpie ] &&
                [ "${MAGPIE_WIRING_ENABLED[index]}" = yes ] || return 1
            break
        fi
    done
    magpie_agent_selected codex
}

# Whether an agent's Codex row is skipped by the deployment. Only Codex has
# a separate profile, and it is skipped when that profile is not enabled.
# Every site that skips an agent asks this one question, so the sites
# cannot drift apart.
magpie_codex_profile_skipped() {
    local agent=$1
    [ "$agent" = codex ] || return 1
    magpie_codex_profile_enabled && return 1
    return 0
}

# The Codex home the deployment writes the separate profile into.
magpie_codex_home() {
    printf '%s/.codex' "$HOME"
}

# How many names one file has. The pinned writer writes a file with other
# names in place, so a change through one name changes the other.
magpie_link_count() {
    local file=$1 count
    if count=$(stat -c '%h' "$file" 2>/dev/null) && [ -n "$count" ]; then
        printf '%s' "$count"
        return 0
    fi
    if count=$(stat -f '%l' "$file" 2>/dev/null) && [ -n "$count" ]; then
        printf '%s' "$count"
        return 0
    fi
    return 1
}

# A pre-existing profile is device state until a successful apply records it.
# Check every target before CLI installation or gateway mutation. In particular,
# Magpie's atomic writer follows symlinks, so a link is never an adoption seam.
magpie_codex_profile_validate_paths() {
    local home file links
    home=$(magpie_codex_home)
    # A linked Codex home is another directory: the writer would create the
    # profile there, and the deployment would change a file it does not own.
    if [ -L "$home" ]; then
        printf 'the Codex home is a symlink: %s' "$home"
        return 1
    fi
    if [ -e "$home" ] && [ ! -d "$home" ]; then
        printf 'the Codex home is not a directory: %s' "$home"
        return 1
    fi
    for file in "$home/magpie.config.toml" "$home/magpie-models.json"; do
        [ ! -L "$file" ] || { printf 'the Codex profile path is a symlink: %s' "$file"; return 1; }
        if [ -e "$file" ] && [ ! -f "$file" ]; then
            printf 'the Codex profile path is not a regular file: %s' "$file"
            return 1
        fi
        # The pinned writer writes a file with other names in place, so a
        # change through one name would change the other: a generated file
        # with another name is never an adoption seam.
        if [ -f "$file" ]; then
            # An unreadable link count is not one link: the deployment cannot
            # tell an alias from a single name, so it refuses.
            links=$(magpie_link_count "$file") ||
                { printf 'cannot read the link count of the Codex profile path: %s' "$file"; return 1; }
            case "$links" in
                ''|*[!0-9]*)
                    printf 'cannot read the link count of the Codex profile path: %s' "$file"
                    return 1 ;;
            esac
            if [ "$links" -gt 1 ]; then
                printf 'the Codex profile path has other names: %s' "$file"
                return 1
            fi
        fi
    done
    return 0
}

# The read-only ownership and retry decision shared by apply and status.
# Profile health alone cannot establish ownership or clear a pending write.
magpie_codex_profile_recovery_state() {
    local issue root pending recorded
    issue=$(magpie_codex_profile_validate_paths) || { printf 'blocked|%s' "$issue"; return 0; }
    root=$(magpie_state_dir)
    if [ -L "$root" ] || [ -L "$root/state.tsv" ]; then
        printf 'blocked|the Codex profile ownership record is reached through a symlink'
        return 0
    fi
    pending=$(magpie_codex_profile_pending_path)
    if [ -e "$pending" ] || [ -L "$pending" ]; then
        if magpie_codex_profile_pending_matches "$pending"; then
            printf 'recoverable|pending fingerprints match; rerun apply to finish'
        else
            printf 'blocked|the interrupted Codex profile files do not match their pending record; preserving them'
        fi
    else
        recorded=$(magpie_recorded_wiring "$root/state.tsv" codex || true)
        if [ -z "$recorded" ] && { [ -e "$HOME/.codex/magpie.config.toml" ] ||
                                   [ -e "$HOME/.codex/magpie-models.json" ]; }; then
            printf 'blocked|an unrecorded Codex profile or model catalog already exists; preserving it'
        else
            printf 'ready|'
        fi
    fi
}

magpie_codex_profile_preflight() {
    magpie_codex_profile_enabled || return 0
    local recovery
    recovery=$(magpie_codex_profile_recovery_state)
    case "$recovery" in
        ready\|*|recoverable\|*) return 0 ;;
        blocked\|*) magpie_fail "${recovery#*|}" ;;
        *) magpie_fail 'cannot determine ownership of the Codex profile' ;;
    esac
}

# The scope the pinned CLI reports, read without changing anything. The
# getter prints "<Name> applies to <value>"; an empty value is the ordinary
# integration, shown as "default". An answer the engine cannot read is a
# failure, never a guess, and a getter that failed is a failure even when it
# printed something that looks like an answer.
magpie_codex_scope_read() {
    local output
    output=$(magpie_run codex scope 2>/dev/null) || return 1
    printf '%s\n' "$output" | awk '
        BEGIN { esc = sprintf("%c", 27); found = "" }
        {
            line = $0
            gsub(esc "\\[[0-9;]*m", "", line)
            gsub(/^[ \t]+/, "", line)
            gsub(/[ \t]+$/, "", line)
            count = split(line, parts, /[ \t]+/)
            if (count < 4) { next }
            value = parts[count]
            if (parts[count - 1] != "to" || parts[count - 2] != "applies") { next }
            if (value != "profile" && value != "default") { next }
            if (found == "") { found = value }
            else if (found != value) { conflict = 1 }
        }
        END {
            if (conflict || found == "") { exit 1 }
            print found
        }
    '
}

# Whether the ordinary Codex integration is connected: the base configuration
# names magpie as Codex's provider. The pinned CLI refuses the scope change
# then, so the deployment asks before it changes anything.
magpie_codex_ordinary_connected() {
    local config provider
    config="$(magpie_codex_home)/config.toml"
    [ -f "$config" ] || return 1
    [ ! -L "$config" ] || return 1
    provider=$(magpie_codex_toml_string "$config" '' model_provider 2>/dev/null) || return 1
    [ "$provider" = magpie ]
}

# The scope the pinned CLI selects, checked before the gateway changes. The
# pinned CLI refuses the change while the ordinary Codex integration is
# connected; the deployment reports that and leaves the ordinary integration
# alone, disconnecting and retagging nothing.
magpie_codex_scope_preflight() {
    local before=$1 auth_before=$2 after auth_after scope status=0
    # The digests are the parsed content of the files, so the interpreter is
    # resolved in the shell that owns the comparison, not in a subshell.
    magpie_content_digest_prepare || true
    magpie_codex_profile_enabled || return 0
    scope=$(magpie_codex_scope_read) || {
        magpie_fail 'cannot read the Codex scope; the installed Magpie CLI must report the separate profile scope'
        return 1
    }
    if [ "$scope" = profile ]; then
        MAGPIE_CODEX_SCOPE=profile
        return 0
    fi
    if magpie_codex_ordinary_connected; then
        magpie_fail 'the ordinary Codex integration is connected to the Magpie gateway; the separate profile is not selected and the ordinary integration is left as it is'
        return 1
    fi
    if magpie_run codex scope profile >/dev/null 2>&1; then status=0; else status=$?; fi
    # The guards run whether the setter succeeded or not: a failed command
    # can still have changed the files the deployment promised to preserve.
    after=$(magpie_content_digest "$HOME/.codex/config.toml" toml || true)
    auth_after=$(magpie_content_digest "$HOME/.codex/auth.json" json || true)
    [ "$before" = "$after" ] ||
        { magpie_fail 'the Codex configuration changed while selecting its profile'; return 1; }
    [ "$auth_before" = "$auth_after" ] ||
        { magpie_fail 'the Codex authentication changed while selecting its profile'; return 1; }
    [ "$status" = 0 ] || {
        magpie_fail 'cannot select the separate Codex profile; the ordinary Codex integration is connected or the scope cannot be changed safely; the Codex configuration and authentication are unchanged'
        return 1
    }
    MAGPIE_CODEX_SCOPE=profile
}

# Apply the catalogs to the gateway. The deployment owns the intent; Magpie
# owns the credentials and the generated files.
magpie_apply() {
    local platform dir index role preset source required group agent owner enabled
    local output live known current desired change='' entry used rest variable servable
    local fatal='' missing='' manual='' manual_fatal='' guard='unchanged' backup='' codex_before codex_after codex_auth_before codex_auth_after forced profile_failed
    local id recorded names name version plugin_state state status client_migration=no policies='' report=''
    local desired_reasoning='' reasoning_report='' reasoning_levels='' reasoning_own='' context_drift=no reasoning_drift=no
    local MAGPIE_DSH_COMPACT_GROUP='' MAGPIE_DSH_COMPACT_BEFORE=''
    local MAGPIE_SPEC_BEFORE='' MAGPIE_GROUP_CONTEXT_BEFORE='' MAGPIE_EFFORT_BEFORE='' optimization_rows=''
    # The advisor routes the state records when a step is not gated.
    local MAGPIE_MINIMAX_ADVISOR='' MAGPIE_CLAUDE_ADVISOR='' planned='' written=''
    # The scope the separate Codex profile is selected under, set by the
    # scope preflight before the gateway changes.
    MAGPIE_CODEX_SCOPE=''
    local -a candidate_list
    platform=$(magpie_platform)
    if [ "$platform" != macos ] && ! magpie_native_platform; then
        printf 'dotfiles: magpie: Magpie is not available on this platform; skipped\n'
        return 0
    fi
    dir=$(magpie_catalog_dir)
    DEPLOY_STEP=magpie-apply.catalog
    magpie_catalog_validate "$dir" || return 1
    # A pair the catalog enables and no adapter implements is a promise the
    # deployment cannot keep, so the apply stops by name before it writes.
    # `status` reports the same row as `unimplemented` instead of failing at
    # the catalog, because a finding an operator can read beats a silent stop.
    magpie_supervision_check_adapters || return 1
    magpie_codex_profile_preflight || return 1
    # The guard compares the parsed content of the device's Codex
    # configuration and authentication, so the interpreter that parses them
    # is resolved here, in the shell that owns the comparison.
    magpie_content_digest_prepare || true
    codex_before=$(magpie_content_digest "$HOME/.codex/config.toml" toml || true)
    codex_auth_before=$(magpie_content_digest "$HOME/.codex/auth.json" json || true)
    printf 'dotfiles: magpie: %s provider(s), %s model role(s), %s group(s), %s agent(s) declared\n' \
        "${#MAGPIE_PROVIDER_ROLE[@]}" "${#MAGPIE_MODEL_ROLE[@]}" \
        "${#MAGPIE_GROUP_ID[@]}" "${#MAGPIE_WIRING_AGENT[@]}"

    if [ "$platform" = macos ] && ! magpie_cli_runtime; then
        DEPLOY_STEP=magpie-apply.cask
        magpie_cask_report || true
    else
        # Headless hosts and Macs without the app use the verified native CLI.
        DEPLOY_STEP=magpie-apply.cli
        magpie_install_cli || return 1
    fi

    DEPLOY_STEP=magpie-apply.gateway
    # A deployment can never leave agents newly wired to an unavailable
    # gateway; report the startup command for the selected runtime.
    if ! magpie_gateway_ensure; then
        if magpie_cli_runtime; then
            magpie_fail 'the Magpie gateway does not answer; start it with: dotfiles-magpie start'
        else
            magpie_fail 'the Magpie gateway does not answer; install or open the app and apply again'
        fi
        return 1
    fi

    DEPLOY_STEP=magpie-apply.proxy
    MAGPIE_PROXY=$(magpie_proxy_resolve || true)
    if [ -n "$MAGPIE_PROXY" ] && ! magpie_public_proxy "$MAGPIE_PROXY"; then
        magpie_fail 'use a proxy endpoint without credentials, path, query or fragment'
        return 1
    fi
    MAGPIE_PROXY_TEMPORARY=no
    if [ -n "$MAGPIE_PROXY" ] && magpie_deployment_proxy_url "$MAGPIE_PROXY" >/dev/null; then
        MAGPIE_PROXY_TEMPORARY=yes
    fi
    if [ -n "$MAGPIE_PROXY" ] && [ "$MAGPIE_PROXY_TEMPORARY" = no ]; then
        MAGPIE_PROXY_CURRENT=$(magpie_proxy_current)
        if [ "$MAGPIE_PROXY_CURRENT" != "$MAGPIE_PROXY" ]; then
            change="$change
proxy"
        fi
        printf 'dotfiles: magpie: the providers use the proxy %s\n' "$MAGPIE_PROXY"
    else
        # The deployment's own proxy instance is temporary. The gateway keeps
        # the proxy it already has, because a setting that points at a port
        # which stops with the deployment is worse than no setting at all.
        MAGPIE_PROXY=$(magpie_proxy_current)
        if [ -n "$MAGPIE_PROXY" ]; then
            magpie_public_proxy "$MAGPIE_PROXY" || MAGPIE_PROXY='[redacted]'
            printf 'dotfiles: magpie: the providers keep the proxy %s\n' "$MAGPIE_PROXY"
        else
            printf 'dotfiles: magpie: the providers reach the vendors directly\n'
        fi
        if [ "$MAGPIE_PROXY_TEMPORARY" = yes ]; then
            printf 'dotfiles: magpie: the deployment proxy is temporary; it is not written into the gateway settings\n'
        else
            printf 'dotfiles: magpie: no proxy endpoint available; the gateway proxy is unchanged\n'
        fi
    fi

    DEPLOY_STEP=magpie-apply.plugins
    # An unreadable plugin list is not an absent plugin: the deployment never
    # installs on a guess.
    if ! plugin_state=$(magpie_plugin_state); then
        magpie_fail 'cannot read the Magpie plugin list'
        return 1
    fi
    for (( index=0; index<${#MAGPIE_PLUGIN_NAME[@]}; index++ )); do
        name=${MAGPIE_PLUGIN_NAME[index]}; source=${MAGPIE_PLUGIN_SOURCE[index]}
        version=${MAGPIE_PLUGIN_VERSION[index]}; enabled=${MAGPIE_PLUGIN_ENABLED[index]}
        state=$(magpie_plugin_state_of "$plugin_state" "$source")
        if [ "$state" = loaded ]; then
            printf 'dotfiles: magpie: the plugin %s is loaded\n' "$name"
            continue
        fi
        if [ "$enabled" != yes ]; then
            printf 'dotfiles: magpie: the plugin %s is parked\n' "$name"
            continue
        fi
        if [ "$state" = plugins ]; then
            change="$change
plugin-on:$name"
            printf 'dotfiles: magpie: the plugin %s will be turned on\n' "$name"
        else
            change="$change
plugin-add:$name"
            printf 'dotfiles: magpie: the plugin %s will be installed as npm:%s@%s\n' "$name" "$source" "$version"
        fi
    done

    DEPLOY_STEP=magpie-apply.providers
    MAGPIE_PROVIDER_PRESENT=''
    MAGPIE_PROVIDER_READY=''
    for (( index=0; index<${#MAGPIE_PROVIDER_ROLE[@]}; index++ )); do
        role=${MAGPIE_PROVIDER_ROLE[index]}; preset=${MAGPIE_PROVIDER_PRESET[index]}
        source=${MAGPIE_PROVIDER_SOURCE[index]}; required=${MAGPIE_PROVIDER_REQUIRED[index]}
        enabled=${MAGPIE_PROVIDER_ENABLED[index]}
        if [ "$enabled" = no ]; then
            if magpie_provider_present "$preset"; then
                state=$(magpie_provider_switch_state "$preset") ||
                    { magpie_fail "cannot read the switch state of the Magpie provider $preset"; return 1; }
                if [ "$state" = off ]; then
                    printf 'dotfiles: magpie: the provider %s is disabled and switched off\n' "$role"
                else
                    change="$change
provider-off:$role"
                    printf 'dotfiles: magpie: the provider %s will be switched off\n' "$role"
                fi
            else
                printf 'dotfiles: magpie: the provider %s is disabled\n' "$role"
            fi
            continue
        fi
        if magpie_provider_present "$preset"; then
            state=$(magpie_provider_switch_state "$preset") ||
                { magpie_fail "cannot read the switch state of the Magpie provider $preset"; return 1; }
            if [ "$state" = off ]; then
                change="$change
provider-on:$role"
                printf 'dotfiles: magpie: the provider %s will be switched on\n' "$role"
            else
                printf 'dotfiles: magpie: the provider %s is present\n' "$role"
            fi
            MAGPIE_PROVIDER_PRESENT="$MAGPIE_PROVIDER_PRESENT|$preset|"
            MAGPIE_PROVIDER_READY="$MAGPIE_PROVIDER_READY|$preset|"
            continue
        fi
        if [ "$source" = codex-account ]; then
            if magpie_account_present; then
                MAGPIE_PROVIDER_READY="$MAGPIE_PROVIDER_READY|$preset|"
                change="$change
provider:$role"
                printf 'dotfiles: magpie: the provider %s will be added from the ChatGPT account\n' "$role"
                continue
            fi
            missing="$missing
$role|$preset|$required|codex-account|none"
            continue
        fi
        # The CLI accepts provider keys only in argv, so the operator adds
        # missing key-based presets through the masked Magpie TUI instead.
        case "$source" in
            env:*|json:*)
                manual="$manual
$role|$preset|$source|$required"
                ;;
            *)
                missing="$missing
$role|$preset|$required|$source|none"
                ;;
        esac
    done
    used=$(magpie_enabled_providers)
    if [ -n "$manual" ]; then
        while IFS='|' read -r role preset source required; do
            [ -n "$role" ] || continue
            printf 'dotfiles: magpie: the provider %s needs its key provisioned interactively; add the %s preset with: magpie tui\n' \
                "$role" "$preset" >&2
            # An absent optional provider, or one no enabled group uses, is only
            # reported: the catalog promises its absence does not fail the apply.
            # A required provider an enabled group uses stops the apply here,
            # before any mutation, with the interactive provisioning guidance.
            if [ "$required" = yes ] && magpie_list_contains "$used" "$preset"; then
                manual_fatal=yes
            fi
        done <<< "$manual"
        if [ "$manual_fatal" = yes ]; then
            magpie_fail 'a key passed to magpie provider add is visible to other processes; provision the listed provider(s) interactively in the Magpie TUI with magpie tui, then apply again'
            return 1
        fi
    fi
    if [ -n "$missing" ]; then
        while IFS= read -r entry; do
            [ -n "$entry" ] || continue
            role=${entry%%|*}
            rest=${entry#*|}
            preset=${rest%%|*}
            rest=${rest#*|}
            required=${rest%%|*}
            rest=${rest#*|}
            source=${rest%%|*}
            variable=${rest#*|}
            if [ "$required" = yes ] && magpie_list_contains "$used" "$preset"; then
                fatal="$fatal
$role (source: $source; variable: $variable)"
            else
                printf 'dotfiles: magpie: the provider %s has no credential; source %s\n' "$role" "$source"
            fi
        done <<< "$missing"
    fi

    if [ -n "$fatal" ]; then
        while IFS= read -r entry; do
            [ -n "$entry" ] || continue
            printf 'dotfiles: magpie: the required credential is missing: %s\n' "$entry" >&2
        done <<< "$fatal"
        magpie_fail 'a required model provider has no credential'
        return 1
    fi

    # The separate profile is selected before the gateway changes: the pinned
    # CLI refuses the scope change while the ordinary Codex integration is
    # connected, and the deployment leaves that integration alone.
    DEPLOY_STEP=magpie-apply.codex-scope
    magpie_codex_scope_preflight "$codex_before" "$codex_auth_before" || return 1

    # Model discovery depends on an account provider being registered first.
    # Back up and guard Codex before these credential-free mutations; if a
    # later model check fails the provider changes and backup remain for the
    # next run.
    if printf '%s\n' "$change" | grep -q '^provider'; then
        DEPLOY_STEP=magpie-apply.backup
        backup=$(magpie_backup_create "$(magpie_backup_stamp)" "${DEPLOY_MAGPIE_BACKUP_SOURCE:-$HOME}") || return 1
        printf 'dotfiles: magpie: the client files are backed up in %s\n' "$backup"
        DEPLOY_STEP=magpie-apply.providers
        while IFS= read -r entry; do
            case "$entry" in provider:*|provider-off:*|provider-on:*) ;; *) continue ;; esac
            case "$entry" in
                provider:*)
                    role=${entry#provider:}
                    action=add ;;
                provider-off:*)
                    role=${entry#provider-off:}
                    action=off ;;
                provider-on:*)
                    role=${entry#provider-on:}
                    action=on ;;
            esac
            preset=$(magpie_list_value "$MAGPIE_PROVIDER_PRESET_ROWS" "$role")
            preset=${preset#*=}
            if magpie_run provider "$action" "$preset" >/dev/null; then
                status=0
            else
                status=$?
            fi
            codex_after=$(magpie_content_digest "$HOME/.codex/config.toml" toml || true)
            codex_auth_after=$(magpie_content_digest "$HOME/.codex/auth.json" json || true)
            if [ "$codex_before" != "$codex_after" ]; then
                magpie_fail 'the Codex configuration changed during the apply; the backup is kept'
                return 1
            fi
            if [ "$codex_auth_before" != "$codex_auth_after" ]; then
                magpie_fail 'the Codex authentication changed during the apply; the backup is kept'
                return 1
            fi
            case "$action" in
                add) message="cannot add the Magpie provider $preset" ;;
                off) message="cannot switch off the Magpie provider $preset" ;;
                on) message="cannot switch on the Magpie provider $preset" ;;
            esac
            [ "$status" = 0 ] || { magpie_fail "$message"; return 1; }
            if [ "$action" = add ]; then
                MAGPIE_PROVIDER_PRESENT="$MAGPIE_PROVIDER_PRESENT|$preset|"
                printf 'dotfiles: magpie: the provider %s was added\n' "$preset"
            else
                printf 'dotfiles: magpie: the provider %s was switched %s\n' "$preset" "$action"
            fi
        done <<< "$change"
    fi

    DEPLOY_STEP=magpie-apply.models
    output=$(magpie_models_fetch "$MAGPIE_GATEWAY" || true)
    if [ -z "$output" ]; then
        magpie_fail "cannot read the model list from $MAGPIE_GATEWAY/v1/models"
        return 1
    fi
    live=''
    for id in $(magpie_model_ids "$output"); do
        live="$live|$id|"
    done
    known=$(printf '%s' "$live" | tr '|' '\n' | sed '/^$/d' | tr '\n' ' ')
    MAGPIE_ROLE_MODELS=''
    MAGPIE_ROLE_STATUS=''
    for (( index=0; index<${#MAGPIE_MODEL_ROLE[@]}; index++ )); do
        role=${MAGPIE_MODEL_ROLE[index]}
        candidates=${MAGPIE_MODEL_CANDIDATES[index]}
        required=${MAGPIE_MODEL_REQUIRED[index]}
        if magpie_role_disabled "$role"; then
            printf 'dotfiles: magpie: the model role %s belongs to a switched-off provider; skipped\n' "$role"
            MAGPIE_ROLE_STATUS="$MAGPIE_ROLE_STATUS|$role=unresolved|"
            continue
        fi
        servable=$(magpie_role_servable "$candidates" "$MAGPIE_PROVIDER_READY")
        if [ -z "$servable" ]; then
            printf 'dotfiles: magpie: the model role %s has no provider the gateway knows; skipped\n' "$role"
            MAGPIE_ROLE_STATUS="$MAGPIE_ROLE_STATUS|$role=unresolved|"
            continue
        fi
        current=$(magpie_role_models "$role" "$servable" "$live" "$MAGPIE_PROVIDER_READY")
        if [ -z "$current" ]; then
            if [ "$required" = yes ]; then
                magpie_fail "the model role $role has no model the gateway serves; the gateway serves: ${known// /, }"
                return 1
            fi
            printf 'dotfiles: magpie: the model role %s has no live model; skipped\n' "$role"
            MAGPIE_ROLE_STATUS="$MAGPIE_ROLE_STATUS|$role=unresolved|"
            continue
        fi
        IFS=, read -r -a candidate_list <<< "$candidates"
        for candidate in "${candidate_list[@]}"; do
            case "$candidate" in
                *'?'*)
                    id=${candidate%?}
                    if ! magpie_list_contains "$live" "$id"; then
                        printf 'dotfiles: magpie: the optional model %s is not served; skipped\n' "$id"
                    fi ;;
            esac
        done
        MAGPIE_ROLE_MODELS="$MAGPIE_ROLE_MODELS|$role=$current|"
        MAGPIE_ROLE_STATUS="$MAGPIE_ROLE_STATUS|$role=resolved|"
    done

    DEPLOY_STEP=magpie-apply.specs
    for (( index=0; index<${#MAGPIE_SPEC_MODEL[@]}; index++ )); do
        id=${MAGPIE_SPEC_MODEL[index]}; desired=${MAGPIE_SPEC_CONTEXT[index]}
        desired_reasoning=${MAGPIE_SPEC_REASONING[index]}
        if magpie_provider_disabled "${id%%/*}"; then
            printf 'dotfiles: magpie: the model %s belongs to a switched-off provider; its context spec is skipped\n' "$id"
            continue
        fi
        if ! magpie_list_contains "$live" "$id"; then
            printf 'dotfiles: magpie: the model %s is not served; its context spec is skipped\n' "$id"
            continue
        fi
        report=$(magpie_model_context_current "$id") ||
            { magpie_fail "cannot read the context of model $id"; return 1; }
        current=${report%|*}; own=${report#*|}
        reasoning_report=$(magpie_model_reasoning_current "$id") ||
            { magpie_fail "cannot read the reasoning of model $id"; return 1; }
        reasoning_levels=${reasoning_report%|*}; reasoning_own=${reasoning_report#*|}
        MAGPIE_SPEC_BEFORE="$MAGPIE_SPEC_BEFORE
$id|$current|$own|$reasoning_levels|$reasoning_own"
        context_drift=no
        if [ "$current" != "$desired" ] || [ "$own" != yes ]; then context_drift=yes; fi
        reasoning_drift=no
        if ! magpie_reasoning_matches "$desired_reasoning" "$reasoning_levels" "$reasoning_own"; then
            reasoning_drift=yes
        fi
        if [ "$context_drift" = yes ] || [ "$reasoning_drift" = yes ]; then
            change="$change
model-spec:$id"
        fi
        if [ "$context_drift" = yes ]; then
            printf 'dotfiles: magpie: the model %s will use an explicit context of %s tokens\n' "$id" "$desired"
        else
            printf 'dotfiles: magpie: the model %s has an explicit context of %s tokens\n' "$id" "$desired"
        fi
        if [ "$reasoning_drift" = yes ]; then
            if [ -z "$desired_reasoning" ]; then
                printf 'dotfiles: magpie: the model %s will return to the vendor reasoning levels\n' "$id"
            else
                printf 'dotfiles: magpie: the model %s will use reasoning levels %s\n' "$id" "$desired_reasoning"
            fi
        fi
    done

    # The ChatGPT allowance, measured before a group that drains the account
    # is wired. A spent account is not a failure: the group drains to its next
    # member. The operator must know which member will serve.
    DEPLOY_STEP=magpie-apply.allowance
    allowance=$(magpie_account_allowance || true)
    if [ -n "$allowance" ]; then
        remaining=${allowance%%|*}
        resets=${allowance#*|}
        if [ "$remaining" = 0 ]; then
            printf 'dotfiles: magpie: the ChatGPT account has no allowance left; it resets at %s\n' "$resets"
            printf 'dotfiles: magpie: a group that drains the ChatGPT account will serve its next member until then\n'
        else
            printf 'dotfiles: magpie: the ChatGPT account has %s%% of its allowance left; it resets at %s\n' "$remaining" "$resets"
        fi
    fi

    DEPLOY_STEP=magpie-apply.groups
    MAGPIE_GROUP_MODELS=''
    for (( index=0; index<${#MAGPIE_GROUP_ID[@]}; index++ )); do
        group=${MAGPIE_GROUP_ID[index]}
        desired=$(magpie_group_models_for "$group" || true)
        if [ -z "$desired" ]; then
            printf 'dotfiles: magpie: the group %s is incomplete; one of its members has no credential\n' "$group"
            MAGPIE_GROUP_MODELS="$MAGPIE_GROUP_MODELS|$group=|"
            continue
        fi
        MAGPIE_GROUP_MODELS="$MAGPIE_GROUP_MODELS|$group=$desired|"
        routing=$(magpie_list_value "$MAGPIE_GROUP_ROUTING_ROWS" "$group")
        stays=$(magpie_list_value "$MAGPIE_GROUP_STAYS_ROWS" "$group")
        context=${MAGPIE_GROUP_CONTEXT[index]}
        if magpie_group_present "$group"; then
            output=$(magpie_run group "$group" 2>/dev/null || true)
            current=$(magpie_group_models "$output")
            current_routing=$(magpie_group_field "$output" routing)
            current_stays=$(magpie_group_field "$output" stays)
            current_context=$(magpie_group_context_current "$group") ||
                { magpie_fail "cannot read the context policy of group $group"; return 1; }
            MAGPIE_GROUP_CONTEXT_BEFORE="$MAGPIE_GROUP_CONTEXT_BEFORE
$group|$current_context"
            if [ "$current" != "$desired" ] || [ "$current_routing" != "$routing" ] ||
               [ "$current_stays" != "$stays" ] || [ "$current_context" != "$context" ]; then
                change="$change
group-set:$group"
                printf 'dotfiles: magpie: the group %s will be set to %s\n' "$group" "$desired"
                if [ "$current_routing" != "$routing" ] || [ "$current_stays" != "$stays" ]; then
                    printf 'dotfiles: magpie: the group %s routing is %s and stays is %s; the catalog says %s and %s\n' \
                        "$group" "${current_routing:-unset}" "${current_stays:-unset}" "$routing" "$stays"
                fi
                if [ "$current_context" != "$context" ]; then
                    printf 'dotfiles: magpie: the group %s context is %s; the catalog says %s\n' \
                        "$group" "$current_context" "$context"
                fi
            else
                printf 'dotfiles: magpie: the group %s holds %s\n' "$group" "$desired"
            fi
        else
            change="$change
group-add:$group"
            printf 'dotfiles: magpie: the group %s will be created with %s\n' "$group" "$desired"
        fi
    done

    DEPLOY_STEP=magpie-apply.visible
    for (( index=0; index<${#MAGPIE_VISIBLE_AGENT[@]}; index++ )); do
        agent=${MAGPIE_VISIBLE_AGENT[index]}
        desired=$(magpie_visible_names_for "${MAGPIE_VISIBLE_NAMES[index]}" "$live")
        [ -n "$desired" ] || { magpie_fail "agent $agent has no available visibility names"; return 1; }
        MAGPIE_VISIBLE_NAMES[index]=$desired
        if [ "$agent" = dsh ] && ! magpie_dsh_compact_selected; then continue; fi
        if magpie_minimax_code_skipped "$agent"; then continue; fi
        if magpie_opencode_skipped "$agent"; then continue; fi
        if magpie_codex_profile_skipped "$agent"; then continue; fi
        current=$(magpie_visible_names "$agent" || true)
        if [ "$(magpie_names_sorted "$current")" = "$(magpie_names_sorted "$desired")" ]; then
            printf 'dotfiles: magpie: the agent %s is shown %s\n' "$agent" "$desired"
            continue
        fi
        change="$change
visible:$agent"
        printf 'dotfiles: magpie: the agent %s will be shown %s\n' "$agent" "$desired"
    done

    DEPLOY_STEP=magpie-apply.picked
    for (( index=0; index<${#MAGPIE_PICKED_AGENT[@]}; index++ )); do
        agent=${MAGPIE_PICKED_AGENT[index]}
        desired=$(magpie_picked_effective "${MAGPIE_PICKED_MODELS[index]}")
        if [ "$agent" = dsh ] && ! magpie_dsh_compact_selected; then continue; fi
        if magpie_minimax_code_skipped "$agent"; then continue; fi
        if magpie_opencode_skipped "$agent"; then continue; fi
        if magpie_codex_profile_skipped "$agent"; then continue; fi
        current=$(magpie_picked_current "$agent") ||
            { magpie_fail "cannot read the picked models for $agent"; return 1; }
        if [ "$(magpie_names_sorted "$current")" = "$(magpie_names_sorted "$desired")" ]; then
            printf 'dotfiles: magpie: the agent %s picks %s\n' "$agent" "$desired"
            continue
        fi
        change="$change
picked:$agent"
        printf 'dotfiles: magpie: the agent %s will pick %s\n' "$agent" "$desired"
    done

    DEPLOY_STEP=magpie-apply.efforts
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        agent=${MAGPIE_WIRING_AGENT[index]}; desired=${MAGPIE_WIRING_EFFORT[index]}
        [ "$desired" != - ] || continue
        [ "${MAGPIE_WIRING_ENABLED[index]}" = yes ] || continue
        if [ "$agent" = dsh ] && ! magpie_dsh_compact_selected; then continue; fi
        if magpie_minimax_code_skipped "$agent"; then continue; fi
        if magpie_opencode_skipped "$agent"; then continue; fi
        if magpie_codex_profile_skipped "$agent"; then continue; fi
        case "$agent" in
            claude|pi)
                # Without the merger the apply has no supported writer for
                # these settings; status still reports their current value.
                command -v client_settings_magpie_pending >/dev/null 2>&1 || continue ;;
        esac
        current=$(magpie_agent_effort_current "$agent") ||
            { magpie_fail "cannot read the thinking effort of agent $agent"; return 1; }
        MAGPIE_EFFORT_BEFORE="$MAGPIE_EFFORT_BEFORE
$agent|$current"
        if [ "$current" != "$desired" ]; then
            change="$change
effort:$agent"
            printf 'dotfiles: magpie: the agent %s thinking effort will be %s; it is %s\n' \
                "$agent" "$desired" "$current"
        fi
    done

    DEPLOY_STEP=magpie-apply.wiring
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        agent=${MAGPIE_WIRING_AGENT[index]}; group=${MAGPIE_WIRING_GROUP[index]}
        owner=${MAGPIE_WIRING_OWNER[index]}; enabled=${MAGPIE_WIRING_ENABLED[index]}
        if [ "$agent" = dsh ] && ! magpie_dsh_compact_selected; then continue; fi
        if magpie_minimax_code_skipped "$agent"; then continue; fi
        if magpie_opencode_skipped "$agent"; then continue; fi
        if magpie_codex_profile_skipped "$agent"; then continue; fi
        [ "$enabled" = yes ] || continue
        [ "$owner" = magpie ] || continue
        case "$agent" in
            claude)
                magpie_fail 'the deployment writes the Claude Code settings itself'
                return 1 ;;
        esac
        recorded=$(magpie_recorded_wiring "$(magpie_state_dir)/state.tsv" "$agent" || true)
        # A visibility or picked change rewrites the agent's model list and
        # can reset its default; wire it again after the visible step.
        forced=no
        if printf '%s\n' "$change" | grep -qx "visible:$agent" ||
           printf '%s\n' "$change" | grep -qx "picked:$agent"; then
            forced=yes
        fi
        # Magpie generates Pi's model file when it wires the agent. A missing
        # one means the wiring is gone even when the recorded state still
        # names the group, so the agent is wired again and the file returns.
        if [ "$agent" = pi ] && [ ! -f "$HOME/.pi/agent/models.json" ]; then
            forced=yes
            printf 'dotfiles: magpie: the Pi model file is missing; the agent %s will be wired again\n' "$agent"
        fi
        if [ "$agent" = codex ]; then
            report=$(magpie_codex_profile_report "$group")
            [ "${report%%|*}" = wired ] || forced=yes
        fi
        if [ "$agent" = minimax-code ]; then
            # Magpie generates the agent's provider entry and model list when
            # it wires it. An entry that does not list the advisor route is
            # the shape this deployment does not manage, so the agent is wired
            # again and the entry returns. A missing file is the same case.
            if [ "$(magpie_minimax_advisor_route || true)" != present ]; then
                forced=yes
                printf 'dotfiles: magpie: the MiniMax Code entry does not list the advisor; the agent %s will be wired again\n' "$agent"
            fi
        fi
        # The recorded state is intent from the last successful apply, not the
        # client's live wiring. A client the device (or another tool) rewired
        # since then is repaired even when the record still names the group.
        case "$agent" in
            pi|dsh|opencode|minimax-code)
                if live=$(magpie_agent_live_route "$agent"); then
                    if [ "$live" != "$group" ]; then
                        forced=yes
                        printf 'dotfiles: magpie: the live %s wiring is %s, not %s; the agent will be wired again\n' \
                            "$agent" "${live:-absent}" "$group"
                    fi
                else
                    forced=yes
                    printf 'dotfiles: magpie: cannot read the live %s wiring; the agent will be wired again\n' "$agent"
                fi
                ;;
        esac
        if [ "$recorded" = "$group" ] && [ "$forced" = no ]; then
            printf 'dotfiles: magpie: the agent %s is already wired to %s\n' "$agent" "$group"
            continue
        fi
        if ! printf '%s\n' "$change" | grep -qx "wiring:$agent:$group"; then
            change="$change
wiring:$agent:$group"
        fi
        printf 'dotfiles: magpie: the agent %s will be wired to %s\n' "$agent" "$group"
    done

    DEPLOY_STEP=magpie-apply.minimax-advisor
    # The advisor keys live in the client's own configuration, beside Magpie's
    # generated entry. The step is planned before the backup, so the
    # pre-change bytes are kept, and it runs after the wiring, because the
    # entry it verifies is the one Magpie writes in this same apply. The row
    # and the selection are gates; the target is fixed.
    if magpie_minimax_advisor_enabled; then
        if planned=$(magpie_minimax_advisor_plan); then
            MAGPIE_MINIMAX_ADVISOR=$MAGPIE_MINIMAX_ADVISOR_TARGET
            if [ "$planned" = changed ]; then
                change="$change
minimax-advisor"
                printf 'dotfiles: magpie: the MiniMax Code advisor will use %s\n' \
                    "$(magpie_minimax_client_model)"
            else
                printf 'dotfiles: magpie: the MiniMax Code advisor already uses %s\n' \
                    "$(magpie_minimax_client_model)"
            fi
        else
            return 1
        fi
    fi

    DEPLOY_STEP=magpie-apply.claude-advisor
    # Claude Code's advisor is the other native mechanism: the client reviews
    # its own session on the catalog's second route. Magpie's CLI owns the
    # write and validates the route against the gateway, so the step is planned
    # beside the MiniMax Code one and runs after the groups exist.
    if magpie_claude_advisor_enabled; then
        if planned=$(magpie_claude_advisor_plan); then
            MAGPIE_CLAUDE_ADVISOR=$MAGPIE_CLAUDE_ADVISOR_ROUTE
            if [ "$planned" = changed ]; then
                change="$change
claude-advisor"
                printf 'dotfiles: magpie: the Claude Code advisor will use %s\n' \
                    "$MAGPIE_CLAUDE_ADVISOR_ROUTE"
            else
                printf 'dotfiles: magpie: the Claude Code advisor already uses %s\n' \
                    "$MAGPIE_CLAUDE_ADVISOR_ROUTE"
            fi
        else
            return 1
        fi
    fi

    DEPLOY_STEP=magpie-apply.dsh-compact
    # Lightweight DSH summaries use the fixed workhorse route, not the group
    # the enabled DSH wiring row starts sessions on. The row only gates whether
    # the field is set. The gateway applies the override only to requests it
    # classifies as DSH compaction and leaves them as asked when the group is
    # unavailable or disallowed; the setting alone does not prove a cheaper
    # request. An unreadable field is not an absent one, so fail closed rather
    # than guess.
    if MAGPIE_DSH_COMPACT_GROUP=$(magpie_dsh_compact_group); then
        if ! MAGPIE_DSH_COMPACT_BEFORE=$(magpie_dsh_compact_current); then
            magpie_fail 'cannot read the DeepSeek Harness compaction model; not changing it'
            return 1
        fi
        if [ "$MAGPIE_DSH_COMPACT_BEFORE" = "$MAGPIE_DSH_COMPACT_GROUP" ]; then
            printf 'dotfiles: magpie: DeepSeek Harness compaction already uses %s\n' "$MAGPIE_DSH_COMPACT_GROUP"
        else
            change="$change
dsh-compact"
            printf 'dotfiles: magpie: DeepSeek Harness compaction will use %s\n' "$MAGPIE_DSH_COMPACT_GROUP"
        fi
    fi

    DEPLOY_STEP=magpie-apply.client-settings
    # The repo-owned Claude Code and Pi settings migrate only here: after the
    # gateway answers, and behind the same backup as the gateway's other client
    # changes. A pending migration joins the change list so the backup holds
    # the originals. The deployment boundary owns the merger; a standalone
    # engine leaves these files to the deployment's magpie step.
    if command -v client_settings_magpie_pending >/dev/null 2>&1; then
        policies=${CLIENT_SETTINGS_MAGPIE_POLICIES:-}
        if [ -z "$policies" ]; then
            magpie_fail 'the client settings merger names no Magpie policy'
            return 1
        fi
        if client_settings_magpie_pending; then
            client_migration=yes
            change="$change
client-settings"
            printf 'dotfiles: magpie: the client settings will be wired to the gateway\n'
        else
            printf 'dotfiles: magpie: the client settings need no migration\n'
        fi
    else
        printf 'dotfiles: magpie: the repo-owned client settings are left to the deployment merge\n'
    fi

    # The Codex digest was taken before any provider registration.
    # A visibility- or pick-only run changes no client file, so it takes no
    # backup. The picked list is Magpie's own settings, rewritten atomically
    # for the pickedModels key alone.
    client_change=$(printf '%s\n' "$change" | grep -v '^visible:' | grep -v '^picked:' | grep -v '^$' || true)
    if [ -n "$change" ]; then
        if [ -n "$client_change" ] && [ -z "$backup" ]; then
            DEPLOY_STEP=magpie-apply.backup
            backup=$(magpie_backup_create "$(magpie_backup_stamp)" "${DEPLOY_MAGPIE_BACKUP_SOURCE:-$HOME}") || return 1
            printf 'dotfiles: magpie: the client files are backed up in %s\n' "$backup"
        fi

        DEPLOY_STEP=magpie-apply.proxy
        if printf '%s\n' "$change" | grep -qx 'proxy'; then
            magpie_run settings set proxy "$MAGPIE_PROXY" >/dev/null ||
                { magpie_fail 'cannot set the Magpie proxy'; return 1; }
            printf 'dotfiles: magpie: the proxy was set to %s\n' "$MAGPIE_PROXY"
        fi

        DEPLOY_STEP=magpie-apply.plugins
        for (( index=0; index<${#MAGPIE_PLUGIN_NAME[@]}; index++ )); do
            name=${MAGPIE_PLUGIN_NAME[index]}
            if printf '%s\n' "$change" | grep -qx "plugin-add:$name"; then
                magpie_run plugin add "npm:${MAGPIE_PLUGIN_SOURCE[index]}@${MAGPIE_PLUGIN_VERSION[index]}" >/dev/null ||
                    { magpie_fail "cannot install the Magpie plugin $name"; return 1; }
                printf 'dotfiles: magpie: the plugin %s was installed\n' "$name"
            elif printf '%s\n' "$change" | grep -qx "plugin-on:$name"; then
                magpie_run plugin on "$name" >/dev/null ||
                    { magpie_fail "cannot turn on the Magpie plugin $name"; return 1; }
                printf 'dotfiles: magpie: the plugin %s was turned on\n' "$name"
            fi
        done

        DEPLOY_STEP=magpie-apply.optimization-backup
        if [ -n "$backup" ] &&
           [ -n "$MAGPIE_SPEC_BEFORE$MAGPIE_GROUP_CONTEXT_BEFORE$MAGPIE_EFFORT_BEFORE" ]; then
            # Model own=no means restore with model spec <id> --context auto;
            # reasoning-own=no means restore with --reasoning auto.
            # Group largest maps to group set <id> context=largest. Agent
            # default maps to <agent> effort default; Claude and Pi restore
            # from their settings backups instead.
            optimization_rows=''
            while IFS='|' read -r id current own reasoning_levels reasoning_own; do
                if [ -n "$id" ]; then optimization_rows="${optimization_rows}model|$id|$current|$own|$reasoning_levels|$reasoning_own"$'\n'; fi
            done <<< "$MAGPIE_SPEC_BEFORE"
            while IFS='|' read -r id current; do
                if [ -n "$id" ]; then optimization_rows="${optimization_rows}group|$id|$current"$'\n'; fi
            done <<< "$MAGPIE_GROUP_CONTEXT_BEFORE"
            while IFS='|' read -r id current; do
                if [ -n "$id" ]; then optimization_rows="${optimization_rows}effort|$id|$current"$'\n'; fi
            done <<< "$MAGPIE_EFFORT_BEFORE"
            (umask 077; : >> "$backup/optimization.tsv") ||
                { magpie_fail 'cannot create the private Magpie optimization record'; return 1; }
            printf '%s\n' '# model|id|tokens|own|levels|reasoning-own; group|id|context; effort|agent|value' \
                "${optimization_rows%$'\n'}" >> "$backup/optimization.tsv" ||
                { magpie_fail 'cannot record the previous Magpie model and agent settings'; return 1; }
            chmod 600 "$backup/optimization.tsv" ||
                { magpie_fail 'cannot protect the previous Magpie model and agent settings'; return 1; }
        fi

        DEPLOY_STEP=magpie-apply.specs
        for (( index=0; index<${#MAGPIE_SPEC_MODEL[@]}; index++ )); do
            id=${MAGPIE_SPEC_MODEL[index]}; desired=${MAGPIE_SPEC_CONTEXT[index]}
            desired_reasoning=${MAGPIE_SPEC_REASONING[index]}
            if printf '%s\n' "$change" | grep -qx "model-spec:$id"; then
                if [ -n "$desired_reasoning" ]; then
                    magpie_run model spec "$id" --context "$desired" --reasoning "$desired_reasoning" >/dev/null ||
                        { magpie_fail "cannot set the context of model $id"; return 1; }
                else
                    magpie_run model spec "$id" --context "$desired" --reasoning auto >/dev/null ||
                        { magpie_fail "cannot set the context of model $id"; return 1; }
                fi
                printf 'dotfiles: magpie: the model %s context was set to %s tokens\n' "$id" "$desired"
            fi
        done

        DEPLOY_STEP=magpie-apply.groups
        for (( index=0; index<${#MAGPIE_GROUP_ID[@]}; index++ )); do
            group=${MAGPIE_GROUP_ID[index]}
            desired=$(magpie_list_value "$MAGPIE_GROUP_MODELS" "$group")
            [ -n "$desired" ] || continue
            routing=$(magpie_list_value "$MAGPIE_GROUP_ROUTING_ROWS" "$group")
            stays=$(magpie_list_value "$MAGPIE_GROUP_STAYS_ROWS" "$group")
            listed=$(magpie_list_value "$MAGPIE_GROUP_LISTED_ROWS" "$group")
            context=${MAGPIE_GROUP_CONTEXT[index]}
            if printf '%s\n' "$change" | grep -qx "group-add:$group"; then
                magpie_run group add "$group" "models=$desired" "routing=$routing" "stays=$stays" "listed=$listed" "context=$context" >/dev/null ||
                    { magpie_fail "cannot create the Magpie group $group"; return 1; }
                printf 'dotfiles: magpie: the group %s was created\n' "$group"
            elif printf '%s\n' "$change" | grep -qx "group-set:$group"; then
                magpie_run group set "$group" "models=$desired" "routing=$routing" "stays=$stays" "listed=$listed" "context=$context" >/dev/null ||
                    { magpie_fail "cannot update the Magpie group $group"; return 1; }
                printf 'dotfiles: magpie: the group %s was updated\n' "$group"
            fi
        done

        DEPLOY_STEP=magpie-apply.picked
        if printf '%s\n' "$change" | grep -q '^picked:'; then
            magpie_picked_write ||
                { magpie_fail 'cannot write the picked models into Magpie settings'; return 1; }
            printf 'dotfiles: magpie: the picked models were written\n'
        fi

        DEPLOY_STEP=magpie-apply.visible
        for (( index=0; index<${#MAGPIE_VISIBLE_AGENT[@]}; index++ )); do
            agent=${MAGPIE_VISIBLE_AGENT[index]}
            # A picked change also refreshes the agent's list, so a group or
            # model ticked after the last apply reaches the gateway.
            if ! printf '%s\n' "$change" | grep -qx "visible:$agent" &&
               ! printf '%s\n' "$change" | grep -qx "picked:$agent"; then
                continue
            fi
            names=${MAGPIE_VISIBLE_NAMES[index]}
            magpie_run visible "$agent" "$names" >/dev/null ||
                { magpie_fail "cannot narrow the agent $agent to $names"; return 1; }
            printf 'dotfiles: magpie: the agent %s is shown %s\n' "$agent" "$names"
        done

        DEPLOY_STEP=magpie-apply.wiring
        while IFS= read -r entry; do
            case "$entry" in
                wiring:*) ;;
                *) continue ;;
            esac
            agent=${entry#wiring:}; group=${agent#*:}; agent=${agent%:*}
            if [ "$agent" = codex ]; then
                # The scope was selected in the preflight, before the gateway
                # changes; a profile is never written for another scope.
                [ "$MAGPIE_CODEX_SCOPE" = profile ] ||
                    { magpie_fail 'the separate Codex profile is not selected'; return 1; }
                magpie_codex_profile_preflight || return 1
                magpie_codex_profile_pending_write || return 1
                if [ ! -e "$HOME/.codex/magpie.config.toml" ]; then
                    # A device without a Codex home gets one of its own,
                    # private: the deployment creates the directory it writes
                    # the profile into, and never widens an existing one.
                    if [ ! -d "$HOME/.codex" ]; then
                        (umask 077; mkdir -p "$HOME/.codex") ||
                            { magpie_fail 'cannot create the private Codex home'; return 1; }
                    fi
                    (umask 077; set -C; : > "$HOME/.codex/magpie.config.toml") ||
                        { magpie_fail 'cannot create the private Codex profile'; return 1; }
                fi
                [ ! -L "$HOME/.codex/magpie.config.toml" ] &&
                    [ -f "$HOME/.codex/magpie.config.toml" ] ||
                    { magpie_fail 'the Codex profile is not a regular file'; return 1; }
                # The profile carries the gateway bearer credential, so it is
                # private before the writer runs: a profile that a device
                # chmod, a copy, or an older run left at another mode never
                # receives the credential while another user can read it.
                chmod 600 "$HOME/.codex/magpie.config.toml" ||
                    { magpie_fail 'cannot protect the Codex profile before it is written'; return 1; }
                magpie_codex_profile_pending_write || return 1
                if magpie_run codex "$group" >/dev/null; then status=0; else status=$?; fi
                profile_failed=0
                magpie_codex_profile_pending_write || profile_failed=1
                codex_after=$(magpie_content_digest "$HOME/.codex/config.toml" toml || true)
                codex_auth_after=$(magpie_content_digest "$HOME/.codex/auth.json" json || true)
                if [ "$codex_before" != "$codex_after" ]; then
                    magpie_fail 'the Codex configuration changed during profile wiring'
                    profile_failed=1
                fi
                if [ "$codex_auth_before" != "$codex_auth_after" ]; then
                    magpie_fail 'the Codex authentication changed during profile wiring'
                    profile_failed=1
                fi
                [ "$profile_failed" = 0 ] || return 1
                [ "$status" = 0 ] || {
                    report=$(magpie_codex_profile_report "$group")
                    if [ "${report%%|*}" = unreadable ]; then
                        magpie_fail "cannot wire the Codex profile to $group; the recorded Codex profile cannot be read and is preserved"
                    else
                        magpie_fail "cannot wire the Codex profile to $group"
                    fi
                    return 1
                }
                chmod 600 "$HOME/.codex/magpie.config.toml" ||
                    { magpie_fail 'cannot protect the Codex profile'; return 1; }
                report=$(magpie_codex_profile_report "$group")
                [ "${report%%|*}" = wired ] ||
                    { magpie_fail 'the Codex profile did not retain the requested provider, model, catalog, gateway, and private mode'; return 1; }
            else
                if [ "$agent" = minimax-code ]; then
                    # Magpie's field value for this agent carries the magpie/
                    # prefix. A bare id is read as a model that is not
                    # Magpie's, and the pinned CLI then deletes its own entry
                    # and writes that id as defaultModel.
                    magpie_run minimax-code "magpie/$group" >/dev/null ||
                        { magpie_fail "cannot wire the agent $agent to $group"; return 1; }
                    magpie_minimax_verify_wiring "$group" || return 1
                else
                    magpie_run "$agent" "$group" >/dev/null ||
                        { magpie_fail "cannot wire the agent $agent to $group"; return 1; }
                fi
            fi
            printf 'dotfiles: magpie: the agent %s is wired to %s\n' "$agent" "$group"
        done <<< "$change"

        DEPLOY_STEP=magpie-apply.efforts
        for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
            agent=${MAGPIE_WIRING_AGENT[index]}; desired=${MAGPIE_WIRING_EFFORT[index]}
            case "$agent" in
                codex|opencode|dsh) ;;
                *) continue ;;
            esac
            if ! printf '%s\n' "$change" | grep -qx "effort:$agent" &&
               ! printf '%s\n' "$change" | grep -qx "wiring:$agent:.*"; then
                continue
            fi
            current=$(magpie_agent_effort_current "$agent") ||
                { magpie_fail "cannot recheck the thinking effort of agent $agent after wiring"; return 1; }
            if [ "$current" != "$desired" ]; then
                magpie_run "$agent" effort "$desired" >/dev/null ||
                    { magpie_fail "cannot set the thinking effort of agent $agent"; return 1; }
                printf 'dotfiles: magpie: the agent %s thinking effort was set to %s\n' "$agent" "$desired"
            fi
        done

        DEPLOY_STEP=magpie-apply.minimax-advisor
        # The advisor runs after the wiring loop, because the entry it
        # verifies is the one Magpie wrote in this apply.
        if printf '%s\n' "$change" | grep -qx 'minimax-advisor'; then
            if written=$(magpie_minimax_advisor_write); then
                [ "$written" = changed ] ||
                    printf 'dotfiles: magpie: the MiniMax Code advisor needed no change\n'
                printf 'dotfiles: magpie: the MiniMax Code advisor uses %s\n' \
                    "$(magpie_minimax_client_model)"
            else
                return 1
            fi
        fi

        DEPLOY_STEP=magpie-apply.claude-advisor
        # The advisor runs after the wiring loop too, because Magpie validates
        # the route against the gateway that serves the group it just created.
        if printf '%s\n' "$change" | grep -qx 'claude-advisor'; then
            if written=$(magpie_claude_advisor_write); then
                [ "$written" = changed ] ||
                    printf 'dotfiles: magpie: the Claude Code advisor needed no change\n'
                printf 'dotfiles: magpie: the Claude Code advisor uses %s\n' \
                    "$MAGPIE_CLAUDE_ADVISOR_ROUTE"
            else
                return 1
            fi
        fi

        DEPLOY_STEP=magpie-apply.dsh-compact
        if printf '%s\n' "$change" | grep -qx 'dsh-compact'; then
            # Magpie's own CLI writes its compaction field and preserves the
            # rest of its settings. The previous value is the reversible
            # record, kept beside the other pre-change backups at 0600.
            if [ -n "$backup" ]; then
                printf '%s\n' "$MAGPIE_DSH_COMPACT_BEFORE" > "$backup/dsh-compact-model.txt" ||
                    { magpie_fail 'cannot record the previous DeepSeek Harness compaction model'; return 1; }
                chmod 600 "$backup/dsh-compact-model.txt" ||
                    { magpie_fail 'cannot protect the previous DeepSeek Harness compaction model'; return 1; }
            fi
            magpie_run dsh compact_model "$MAGPIE_DSH_COMPACT_GROUP" >/dev/null ||
                { magpie_fail 'cannot set the DeepSeek Harness compaction model'; return 1; }
            printf 'dotfiles: magpie: DeepSeek Harness compaction uses %s\n' "$MAGPIE_DSH_COMPACT_GROUP"
        fi

        DEPLOY_STEP=magpie-apply.client-settings
        if [ "$client_migration" = yes ]; then
            deploy_client_settings 0 1 "$policies" ||
                { magpie_fail 'cannot wire the client settings to the gateway'; return 1; }
            printf 'dotfiles: magpie: the client settings are wired to the gateway\n'
        fi
    fi

    DEPLOY_STEP=magpie-apply.dsh
    if [ -n "$backup" ]; then
        magpie_dsh_verify_official_row "$backup" || return 1
        printf 'dotfiles: magpie: the official DeepSeek row of every DSH profile is unchanged\n'
    fi

    DEPLOY_STEP=magpie-apply.codex-guard
    codex_after=$(magpie_content_digest "$HOME/.codex/config.toml" toml || true)
    codex_auth_after=$(magpie_content_digest "$HOME/.codex/auth.json" json || true)
    if [ "$codex_before" != "$codex_after" ]; then
        guard='changed'
        magpie_fail 'the Codex configuration changed during the apply; the backup is kept'
        return 1
    fi
    if [ "$codex_auth_before" != "$codex_auth_after" ]; then
        guard='changed'
        magpie_fail 'the Codex authentication changed during the apply; the backup is kept'
        return 1
    fi
    printf 'dotfiles: magpie: the Codex configuration and authentication are unchanged\n'

    DEPLOY_STEP=magpie-apply.state
    magpie_codex_profile_preflight || return 1
    content=$(magpie_state_content "$guard")
    if magpie_state_current "$(magpie_state_dir)/state.tsv" "$content"; then
        printf 'dotfiles: magpie: the recorded state is current; nothing was written\n'
    else
        magpie_state_write "$content" || return 1
        printf 'dotfiles: magpie: the state was recorded in %s\n' "$(magpie_state_dir)/state.tsv"
    fi
    if magpie_codex_profile_enabled; then
        magpie_codex_profile_pending_clear || return 1
    fi

    magpie_apply_summary
    return 0
}

# What the device runs, in one report.
magpie_apply_summary() {
    local index role group agent preset supervised enabled
    printf 'dotfiles: magpie: the gateway is %s\n' "$MAGPIE_GATEWAY"
    printf 'dotfiles: magpie: the proxy is %s\n' "$MAGPIE_PROXY"
    for (( index=0; index<${#MAGPIE_PROVIDER_ROLE[@]}; index++ )); do
        role=${MAGPIE_PROVIDER_ROLE[index]}; preset=${MAGPIE_PROVIDER_PRESET[index]}
        enabled=${MAGPIE_PROVIDER_ENABLED[index]}
        if [ "$enabled" = no ]; then
            printf 'dotfiles: magpie: the provider %s is disabled\n' "$role"
        elif magpie_list_contains "$MAGPIE_PROVIDER_PRESENT" "$preset"; then
            printf 'dotfiles: magpie: the provider %s is present\n' "$role"
        else
            printf 'dotfiles: magpie: the provider %s is missing\n' "$role"
        fi
    done
    for (( index=0; index<${#MAGPIE_GROUP_ID[@]}; index++ )); do
        group=${MAGPIE_GROUP_ID[index]}
        printf 'dotfiles: magpie: the group %s holds %s\n' "$group" \
            "$(magpie_list_value "$MAGPIE_GROUP_MODELS" "$group")"
    done
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        agent=${MAGPIE_WIRING_AGENT[index]}
        if [ "$agent" = dsh ] && ! magpie_dsh_compact_selected; then
            printf 'dotfiles: magpie: the agent dsh is outside the selection and is left alone\n'
            continue
        fi
        if magpie_codex_profile_skipped "$agent"; then
            printf 'dotfiles: magpie: the agent codex is outside the selection and is left alone\n'
            continue
        fi
        if magpie_minimax_code_skipped "$agent"; then
            printf 'dotfiles: magpie: the agent minimax-code is outside the selection and is left alone\n'
            continue
        fi
        if magpie_opencode_skipped "$agent"; then
            printf 'dotfiles: magpie: the agent opencode is outside the selection and is left alone\n'
            continue
        fi
        printf 'dotfiles: magpie: the agent %s uses %s\n' "$agent" "${MAGPIE_WIRING_GROUP[index]}"
    done
    for (( index=0; index<${#MAGPIE_VISIBLE_AGENT[@]}; index++ )); do
        if [ "${MAGPIE_VISIBLE_AGENT[index]}" = dsh ] && ! magpie_dsh_compact_selected; then continue; fi
        if magpie_codex_profile_skipped "${MAGPIE_VISIBLE_AGENT[index]}"; then continue; fi
        if magpie_minimax_code_skipped "${MAGPIE_VISIBLE_AGENT[index]}"; then continue; fi
        printf 'dotfiles: magpie: the agent %s is shown %s\n' \
            "${MAGPIE_VISIBLE_AGENT[index]}" "${MAGPIE_VISIBLE_NAMES[index]}"
    done
    if [ -n "$MAGPIE_DSH_COMPACT_GROUP" ]; then
        printf 'dotfiles: magpie: DeepSeek Harness compaction uses %s\n' "$MAGPIE_DSH_COMPACT_GROUP"
    fi
    if [ -n "$MAGPIE_MINIMAX_ADVISOR" ]; then
        printf 'dotfiles: magpie: the MiniMax Code advisor uses %s\n' "$(magpie_minimax_client_model)"
    fi
    for (( index=0; index<${#MAGPIE_SUPERVISION_AGENT[@]}; index++ )); do
        supervised=${MAGPIE_SUPERVISION_AGENT[index]}
        [ "$(magpie_supervision_gate "$supervised")" = on ] || continue
        printf 'dotfiles: magpie: the %s supervision pair uses %s and %s (%s)\n' "$supervised" \
            "${MAGPIE_SUPERVISION_EXECUTOR[index]}" "${MAGPIE_SUPERVISION_SUPERVISOR[index]}" \
            "${MAGPIE_SUPERVISION_MECHANISM[index]}"
    done
}

# Only a status word crosses the process boundary. A store with unsafe
# permissions is reported without parsing its contents.
magpie_credential_state() {
    local source=$1 python
    case "$source" in
        codex-account)
            if magpie_account_present; then printf resolves; else printf missing; fi
            return ;;
        plugin-account) printf missing; return ;;
    esac
    python=$(magpie_python) || { printf missing; return; }
    "$python" -IS - "$source" "$HOME/$MAGPIE_ENV_FILE" <<'PYTHON'
import json
import os
import stat
import sys

def status(source, env_path):
    kind, _, key = source.partition(":")
    if kind == "json":
        path, _, key = key.rpartition(":")
        path = os.path.expanduser(path)
    else:
        path = env_path
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unsafe"
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o077):
        os.close(fd)
        return "unsafe"
    with os.fdopen(fd, encoding="utf-8") as handle:
        if kind == "env":
            value = ""
            for line in handle:
                if line.startswith(key + "="):
                    value = line.partition("=")[2].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
        else:
            value = json.load(handle)
            for part in key.split("."):
                if not isinstance(value, dict):
                    return "missing"
                value = value.get(part)
    return "resolves" if isinstance(value, str) and value.strip() else "missing"

try:
    print(status(*sys.argv[1:]))
except (OSError, ValueError):
    print("missing")
PYTHON
}

# Every model id the catalog knows, space separated.
magpie_catalog_model_ids() {
    local index candidates candidate id provider known=''
    local -a candidate_list
    for (( index=0; index<${#MAGPIE_MODEL_ROLE[@]}; index++ )); do
        candidates=${MAGPIE_MODEL_CANDIDATES[index]}
        IFS=, read -r -a candidate_list <<< "$candidates"
        for candidate in "${candidate_list[@]}"; do
            id=$candidate
            case "$candidate" in
                *'?'*) id=${candidate%?} ;;
            esac
            provider=${id%%/*}
            magpie_provider_disabled "$provider" && continue
            known="$known $id"
        done
    done
    printf '%s' "$known"
}

# The model provider catalog with the state of every credential source. A
# provider already in Magpie owns its credential there; the source is reported
# for operator provisioning. The value of a credential is never printed.
magpie_providers() {
    local index role preset source required state enabled
    magpie_catalog_validate "$(magpie_catalog_dir)" || return 1
    printf 'role|magpie provider|key source|required|credential\n'
    for (( index=0; index<${#MAGPIE_PROVIDER_ROLE[@]}; index++ )); do
        role=${MAGPIE_PROVIDER_ROLE[index]}; preset=${MAGPIE_PROVIDER_PRESET[index]}
        source=${MAGPIE_PROVIDER_SOURCE[index]}; required=${MAGPIE_PROVIDER_REQUIRED[index]}
        enabled=${MAGPIE_PROVIDER_ENABLED[index]}
        if [ "$enabled" = no ]; then
            state=disabled
        elif magpie_provider_present "$preset"; then
            state=present
        else
            state=$(magpie_credential_state "$source") || return 1
        fi
        printf '%s|%s|%s|%s|%s\n' "$role" "$preset" "$source" "$required" "$state"
    done
    return 0
}

# The current time in milliseconds. The gateway report needs a wall clock a
# shell cannot read portably on macOS.
magpie_now_ms() {
    local python
    python=$(magpie_python) || return 1
    "$python" -c 'import time; print(int(time.time() * 1000))'
}

# Resolve against published IDs without running the installer's provider setup.
# A former fallback can still be a valid model while changing who pays.
magpie_group_current() {
    local group=$1 output=$2 live=$3 index role model expected
    local MAGPIE_ROLE_MODELS='' MAGPIE_ROLE_STATUS=''
    for (( index=0; index<${#MAGPIE_MODEL_ROLE[@]}; index++ )); do
        role=${MAGPIE_MODEL_ROLE[index]}
        model=$(magpie_role_models "$role" "${MAGPIE_MODEL_CANDIDATES[index]}" "$live" \
            "${MAGPIE_PROVIDER_ENABLED_IDS-$MAGPIE_PROVIDER_PRESET_IDS}")
        if [ -n "$model" ]; then
            MAGPIE_ROLE_MODELS="$MAGPIE_ROLE_MODELS|$role=$model|"
            MAGPIE_ROLE_STATUS="$MAGPIE_ROLE_STATUS|$role=resolved|"
        else
            MAGPIE_ROLE_STATUS="$MAGPIE_ROLE_STATUS|$role=unresolved|"
        fi
    done
    expected=$(magpie_group_models_for "$group") || return 1
    [ -n "$expected" ] && [ "$expected" = "$(magpie_group_models "$output")" ] &&
        [ "$(magpie_group_field "$output" routing)" = "$(magpie_list_value "$MAGPIE_GROUP_ROUTING_ROWS" "$group")" ] &&
        [ "$(magpie_group_field "$output" stays)" = "$(magpie_list_value "$MAGPIE_GROUP_STAYS_ROWS" "$group")" ] &&
        [ "$(magpie_group_context_current "$group")" = "$(magpie_list_value "$MAGPIE_GROUP_CONTEXT_ROWS" "$group")" ]
}

magpie_ask() {
    local group task gateway published output python
    case "${1:-}" in
        work) group=workhorse; task='Answer this bounded implementation question. State what remains untested.' ;;
        plan) group=advisor; task='Review the proposed plan. Flag material risks and recommend the smallest adequate verification.' ;;
        blocked) group=advisor; task='Diagnose the repeated failure. Identify the disputed assumption and one discriminating test.' ;;
        verify) group=advisor; task='Review the change against the stated goal and evidence. Report blocking findings and missing evidence, or give a verdict.' ;;
        *) magpie_fail 'usage: dotfiles-magpie ask work|plan|blocked|verify [--send]'; return 1 ;;
    esac
    if [ "$#" -eq 1 ]; then
        printf 'group/%s  %s\nPreview only. Use --send with an approved brief on stdin.\n' "$group" "$task"
        return 0
    fi
    if [ "$#" -ne 2 ] || [ "$2" != --send ] || [ -t 0 ]; then
        magpie_fail 'use --send with a nonempty brief on stdin'
        return 1
    fi
    magpie_catalog_validate "$(magpie_catalog_dir)" || return 1
    python=$(magpie_python) || { magpie_fail 'ask requires Python 3'; return 1; }
    magpie_gateway_ready </dev/null || { magpie_fail 'gateway unavailable'; return 1; }
    gateway=$MAGPIE_GATEWAY
    [[ $gateway =~ ^http://127\.0\.0\.1:[0-9]+$ ]] || { magpie_fail 'ask requires a loopback gateway'; return 1; }
    published=$(magpie_models_fetch "$gateway") || { magpie_fail 'cannot read published routes'; return 1; }
    published=$(magpie_published_ids "$published")
    if ! magpie_list_contains "$published" "group/$group" ||
       ! output=$(magpie_run group "$group" </dev/null 2>/dev/null) ||
       ! magpie_group_current "$group" "$output" "$published"; then
        magpie_fail "routing drift on group/$group, check dotfiles-magpie status"
        return 1
    fi
    # Never pass the brief in argv, read project files or retry an uncertain spend.
    "$python" -IB -c '
import http.client
import json
import sys

port, route, task = sys.argv[1:]
raw = sys.stdin.buffer.read(32769)
if not raw.strip() or len(raw) > 32768:
    sys.exit("Provide a nonempty brief of at most 32 KiB.")
try:
    brief = raw.decode("utf-8")
except UnicodeError:
    sys.exit("Provide a UTF-8 brief.")
payload = json.dumps({
    "model": route,
    "messages": [
        {"role": "system", "content": task + " Use only the brief. No tools or delegation. Be concise."},
        {"role": "user", "content": brief},
    ],
    "max_tokens": 2048,
})
try:
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=120)
    conn.request("POST", "/v1/chat/completions", payload,
                 {"Authorization": "Bearer magpie", "Content-Type": "application/json"})
    response = conn.getresponse()
    if response.status != 200:
        sys.exit(f"Magpie request failed (HTTP {response.status}).")
    choice = json.load(response)["choices"][0]
    answer = choice["message"]["content"]
    if choice.get("finish_reason") == "length" or not isinstance(answer, str) or not answer.strip():
        sys.exit("Magpie returned an incomplete answer.")
except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, IndexError):
    sys.exit("No usable Magpie response. Check status before retrying.")
print(answer)
' "${gateway##*:}" "group/$group" "$task"
}

# One completion against the gateway, and its verdict. The model is the first
# candidate the gateway serves for the role, so OpenCode Go is tested through
# its DeepSeek model and never through its Gemini endpoint. The request is
# 16 tokens: the cost of the check is one short turn per role.
magpie_test_role() {
    local role=$1 gateway=$2 live=$3 candidates candidate id response code body
    local start end
    local -a candidate_list
    candidates=$(magpie_list_value "$MAGPIE_MODEL_CANDIDATE_ROWS" "$role") || return 1
    IFS=, read -r -a candidate_list <<< "$candidates"
    id=''
    for candidate in "${candidate_list[@]}"; do
        case "$candidate" in
            *'?'*) candidate=${candidate%?} ;;
        esac
        magpie_provider_disabled "${candidate%%/*}" && continue
        if magpie_list_contains "$live" "$candidate" || magpie_list_contains "$live" "${candidate#*/}"; then
            id=$candidate
            break
        fi
    done
    if [ -z "$id" ]; then
        if magpie_role_disabled "$role"; then
            printf '%s|-|error|provider is switched off\n' "$role"
        else
            printf '%s|-|error|no candidate the gateway serves\n' "$role"
        fi
        return 1
    fi
    start=$(magpie_now_ms || true)
    response=$(curl --noproxy '*' --silent --show-error --connect-timeout 5 --max-time 120 \
        -H 'Authorization: Bearer magpie' -H 'Content-Type: application/json' \
        -d "{\"model\":\"$id\",\"messages\":[{\"role\":\"user\",\"content\":\"ping\"}],\"max_tokens\":128}" \
        -w '\n%{http_code}' "$gateway/v1/chat/completions" 2>&1 || true)
    end=$(magpie_now_ms || true)
    code=${response##*$'\n'}
    body=${response%$'\n'*}
    case "$code" in
        [0-9][0-9][0-9]) ;;
        *) code='' ;;
    esac
    if [ "$code" = 200 ] && printf '%s' "$body" | grep -q '"choices"'; then
        if [ -n "$start" ] && [ -n "$end" ]; then
            printf '%s|%s|ok|%s\n' "$role" "$id" "$((end - start))"
        else
            printf '%s|%s|ok|0\n' "$role" "$id"
        fi
        return 0
    fi
    # An error body can repeat a provider key or a request header.
    printf '%s|%s|error|http %s\n' "$role" "$id" "${code:-none}"
    return 1
}

# Probe model roles through the gateway's OpenAI-compatible endpoint. A role
# is tested through the first candidate the gateway serves; a role with no
# live candidate fails by name. The command never runs `magpie provider test`,
# which probes a provider's own endpoints rather than the models the routers
# use.
magpie_test() {
    local gateway output live id role
    local -a roles
    local failed=0
    magpie_catalog_validate "$(magpie_catalog_dir)" || return 1
    if ! magpie_gateway_ready; then
        magpie_fail "the Magpie gateway does not answer on $MAGPIE_GATEWAY_DEFAULT"
        return 1
    fi
    gateway=$MAGPIE_GATEWAY
    if [ "$#" -gt 0 ]; then
        for role in "$@"; do
            if ! magpie_list_contains "$MAGPIE_MODEL_ROLES" "$role"; then
                magpie_fail "unknown model role: $role"
                return 1
            fi
        done
        roles=("$@")
    else
        roles=()
        for role in "${MAGPIE_MODEL_ROLE[@]}"; do
            magpie_role_disabled "$role" && continue
            roles+=("$role")
        done
    fi
    output=$(magpie_models_fetch "$gateway" || true)
    if [ -z "$output" ]; then
        magpie_fail "cannot read the model list from $gateway/v1/models"
        return 1
    fi
    live=''
    for id in $(magpie_model_ids "$output"); do
        live="$live|$id|"
    done
    printf 'role|model|state|detail\n'
    for role in "${roles[@]}"; do
        magpie_test_role "$role" "$gateway" "$live" || failed=1
    done
    return "$failed"
}

# The routing group one agent's wiring row names.
magpie_wiring_group() {
    local agent=$1 index
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        if [ "${MAGPIE_WIRING_AGENT[index]}" = "$agent" ]; then
            printf '%s' "${MAGPIE_WIRING_GROUP[index]}"
            return 0
        fi
    done
    return 1
}

# The owner of one agent's wiring row.
magpie_wiring_owner() {
    local agent=$1 index
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        if [ "${MAGPIE_WIRING_AGENT[index]}" = "$agent" ]; then
            printf '%s' "${MAGPIE_WIRING_OWNER[index]}"
            return 0
        fi
    done
    return 1
}

# Whether one agent's wiring row is enabled. A parked row is a gate: an agent
# outside the deployment's wiring is never wired and never supervised.
magpie_wiring_enabled() {
    local agent=$1 index
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        if [ "${MAGPIE_WIRING_AGENT[index]}" = "$agent" ]; then
            [ "${MAGPIE_WIRING_ENABLED[index]}" = yes ]
            return $?
        fi
    done
    return 1
}

# The route one Magpie-owned agent reports now, in the catalog's spelling.
# The CLI prints one line, "<Name>  <model>  · ..."; the model is the first
# route-shaped field, and Magpie prefixes the routes it writes with "magpie/".
# An empty answer means the agent has no Magpie model. Fails when the getter
# fails, so a caller never reads a broken getter as "not wired".
magpie_agent_live_route() {
    local agent=$1 output model
    output=$(magpie_run "$agent" 2>/dev/null) || return 1
    # The agent name may be several words ("MiniMax Code", "DeepSeek
    # Harness"), so the model is the first route-shaped field, not a fixed
    # column. A file path is not a route: it starts with ~ or /.
    model=$(printf '%s\n' "$output" |
        awk 'NR == 1 { for (i = 1; i <= NF; i++) if ($i ~ /^(magpie\/)?[A-Za-z0-9._-]+\//) { print $i; exit } }')
    case "$model" in
        ''|-) printf '' ;;
        magpie/*) printf '%s' "${model#magpie/}" ;;
        *) printf '%s' "$model" ;;
    esac
}

# The client settings file that holds one agent's repo-owned wiring. Only the
# agents whose settings the deployment writes have one.
magpie_client_settings_file() {
    case "$1" in
        claude) printf '%s/.claude/settings.json' "$HOME" ;;
        pi) printf '%s/.pi/agent/settings.json' "$HOME" ;;
        *) return 1 ;;
    esac
}

# The required client wiring of one agent, read from the live settings file.
# The client-settings templates are the writer and this is the same contract:
# Claude's gateway endpoint, its work tiers, aliases, classifier and direct-pick
# effort; Pi's default provider, model, and thinking level. Three fields are
# deliberately never read: the
# credential ANTHROPIC_AUTH_TOKEN, Claude's own model alias, which the client
# may rewrite after a run, and CLAUDE_CODE_SUBAGENT_MODEL, which the device
# owns and may override without becoming deployment drift.
# Prints "state|detail": wired, missing, or unreadable with an empty detail,
# or drift with the comma-joined key paths that differ. Only the named keys
# are read; no other setting and no credential value reaches the report.
magpie_client_wiring_state() {
    local agent=$1 file group spec python keys spec_file
    file=$(magpie_client_settings_file "$agent") || return 1
    [ -f "$file" ] || { printf 'missing|'; return 0; }
    group=$(magpie_wiring_group "$agent") || return 1
    case "$agent" in
        claude)
            spec=$(printf '%s\n' \
                "[\"env\",\"ANTHROPIC_BASE_URL\"]|$MAGPIE_GATEWAY_DEFAULT" \
                "[\"env\",\"ANTHROPIC_DEFAULT_FABLE_MODEL\"]|$group" \
                "[\"env\",\"ANTHROPIC_DEFAULT_HAIKU_MODEL\"]|$MAGPIE_CLAUDE_AUX_MODEL" \
                "[\"env\",\"ANTHROPIC_DEFAULT_OPUS_MODEL\"]|$group" \
                "[\"env\",\"ANTHROPIC_DEFAULT_SONNET_MODEL\"]|$group" \
                "[\"env\",\"ANTHROPIC_SMALL_FAST_MODEL\"]|$MAGPIE_CLAUDE_AUX_MODEL" \
                "[\"env\",\"CLAUDE_CODE_AUTO_MODE_MODEL\"]|$MAGPIE_CLAUDE_AUX_MODEL" \
                '["env","CLAUDE_CODE_EFFORT_LEVEL"]|max')
            ;;
        pi)
            spec=$(printf '%s\n' \
                '["defaultProvider"]|magpie' \
                "[\"defaultModel\"]|$group" \
                '["defaultThinkingLevel"]|max' \
                "[\"modelThinkingLevels\",\"magpie/$group\"]|max")
            ;;
        *) return 1 ;;
    esac
    python=$(magpie_python) || { printf 'unreadable|'; return 0; }
    # The expected keys travel in a file. The Python program itself arrives on
    # standard input, so a pipe could never carry them beside it.
    spec_file=$(mktemp "${TMPDIR:-/tmp}/magpie-wiring.XXXXXX") ||
        { printf 'unreadable|'; return 0; }
    printf '%s\n' "$spec" > "$spec_file"
    if ! keys=$("$python" - "$file" "$spec_file" <<'PYTHON'
import json
import sys

path, spec_path = sys.argv[1], sys.argv[2]
try:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
except Exception:
    print("!unreadable")
    raise SystemExit(0)
drift = []
with open(spec_path, encoding="utf-8") as handle:
    for line in handle:
        line = line.rstrip("\n")
        if not line:
            continue
        keypath, expected = line.split("|", 1)
        parts = json.loads(keypath)
        node = data
        for part in parts:
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                node = None
                break
        if node != expected:
            drift.append(".".join(parts))
print(",".join(drift))
PYTHON
    ); then
        rm -f "$spec_file"
        printf 'unreadable|'
        return 0
    fi
    rm -f "$spec_file"
    case "$keys" in
        '!unreadable') printf 'unreadable|' ;;
        '') printf 'wired|' ;;
        *) printf 'drift|%s' "$keys" ;;
    esac
    return 0
}

# The live DSH compaction field as status reports it. Health comes from what
# the CLI answers now, never from the "dsh-compact" line in the applied state:
# a recorded intent can outlive a device that never had the field set. Prints
# "matched|", "drifted|<live value>", "unreadable|", or "gated|" when neither
# the wiring nor the agent selection asks for the override.
magpie_dsh_compact_state() {
    local current
    magpie_dsh_compact_group >/dev/null || { printf 'gated|'; return 0; }
    if ! current=$(magpie_dsh_compact_current); then
        printf 'unreadable|'
        return 0
    fi
    [ -n "$current" ] || current=default
    if [ "$current" = "$MAGPIE_DSH_COMPACT_TARGET" ]; then
        printf 'matched|'
    else
        printf 'drifted|%s' "$current"
    fi
    return 0
}

# The state of the gateway, the proxy, the providers, the groups, the wiring,
# the live DSH compaction field, and the last Codex guard result. A missing
# required piece is a failing status.
magpie_status() {
    local index role preset source required group agent proxy output models
    local known guard='' missing='' state credential version name plugin_state current desired count own
    local desired_reasoning='' reasoning_report='' reasoning_levels='' reasoning_own=''
    local enabled report keys recovery dsh_compact_state dsh_excluded=no codex_excluded=no
    local minimax_excluded=no minimax_advisor_state claude_excluded=no
    local opencode_excluded=no
    local supervised supervised_executor supervised_supervisor supervised_mechanism
    local supervised_state
    local state_dir state_file state_readable=no
    # A failed readiness probe leaves MAGPIE_GATEWAY unset. Status still has to
    # report the missing gateway and the remaining catalog state without tripping
    # nounset while it fetches the model list.
    MAGPIE_GATEWAY=$MAGPIE_GATEWAY_DEFAULT
    state_dir=$(magpie_state_dir)
    state_file="$state_dir/state.tsv"
    if [ ! -L "$state_dir" ] && [ ! -L "$state_file" ] && [ -f "$state_file" ]; then
        state_readable=yes
        if grep -qx 'selection|dsh|excluded' "$state_file" 2>/dev/null; then dsh_excluded=yes; fi
        if grep -qx 'selection|codex|excluded' "$state_file" 2>/dev/null; then codex_excluded=yes; fi
        if grep -qx 'selection|minimax-code|excluded' "$state_file" 2>/dev/null; then minimax_excluded=yes; fi
        if grep -qx 'selection|claude|excluded' "$state_file" 2>/dev/null; then claude_excluded=yes; fi
        if grep -qx 'selection|opencode|excluded' "$state_file" 2>/dev/null; then opencode_excluded=yes; fi
    fi
    magpie_catalog_validate "$(magpie_catalog_dir)" || return 1
    if magpie_gateway_ready; then
        printf 'gateway|%s|answers\n' "$MAGPIE_GATEWAY"
    else
        printf 'gateway|%s|does not answer\n' "$MAGPIE_GATEWAY_DEFAULT"
        missing="$missing gateway"
    fi
    proxy=$(magpie_proxy_current)
    if [ -n "$proxy" ]; then
        if [ "${1:-}" = --check-proxy ]; then
            desired=$(magpie_proxy_resolve || true)
            if [ -n "$desired" ] && [ "$proxy" != "$desired" ] &&
                ! magpie_deployment_proxy_url "$desired"; then
                missing="$missing matching proxy"
            fi
        fi
        magpie_public_proxy "$proxy" || proxy='[redacted]'
        printf 'proxy|%s\n' "$proxy"
    else
        printf 'proxy|none\n'
        missing="$missing proxy"
    fi
    if version=$(magpie_cask_version); then
        printf 'cask|%s|%s\n' "$MAGPIE_CASK_NAME" "$version"
    else
        printf 'cask|%s|not installed\n' "$MAGPIE_CASK_NAME"
    fi
    for (( index=0; index<${#MAGPIE_PROVIDER_ROLE[@]}; index++ )); do
        role=${MAGPIE_PROVIDER_ROLE[index]}; preset=${MAGPIE_PROVIDER_PRESET[index]}
        source=${MAGPIE_PROVIDER_SOURCE[index]}; required=${MAGPIE_PROVIDER_REQUIRED[index]}
        enabled=${MAGPIE_PROVIDER_ENABLED[index]}
        if [ "$enabled" = no ]; then
            if magpie_provider_present "$preset"; then
                if ! state=$(magpie_provider_switch_state "$preset"); then
                    printf 'provider|%s|disabled|switch state unreadable\n' "$role"
                    missing="$missing switch state of provider $role"
                elif [ "$state" = off ]; then
                    printf 'provider|%s|disabled|switched off\n' "$role"
                else
                    printf 'provider|%s|disabled|still on\n' "$role"
                    missing="$missing disabled provider $role"
                fi
            else
                printf 'provider|%s|disabled|absent\n' "$role"
            fi
            continue
        fi
        if magpie_provider_present "$preset"; then
            if ! state=$(magpie_provider_switch_state "$preset"); then
                printf 'provider|%s|unreadable|switch state unreadable\n' "$role"
                missing="$missing switch state of provider $role"
                continue
            fi
            if [ "$state" = off ]; then
                printf 'provider|%s|off|switched off\n' "$role"
                missing="$missing provider $role"
                continue
            fi
            state=present
            credential=owned
        else
            state=missing
            credential=$(magpie_credential_state "$source") || return 1
        fi
        printf 'provider|%s|%s|credential %s\n' "$role" "$state" "$credential"
        if [ "$state" = missing ] && [ "$required" = yes ]; then
            missing="$missing provider $role"
        fi
        if [ "$state" = missing ] && [ "$credential" != resolves ] && [ "$required" = yes ]; then
            missing="$missing credential $role"
        fi
    done
    known=$(magpie_catalog_model_ids)
    published=$(magpie_models_fetch "$MAGPIE_GATEWAY" 2>/dev/null || true)
    published_ids=$(magpie_published_ids "$published")
    plugin_state=$(magpie_plugin_state || true)
    # The ChatGPT allowance, so a spent account is visible before a group
    # that drains it is read as healthy.
    allowance=$(magpie_account_allowance || true)
    if [ -n "$allowance" ]; then
        remaining=${allowance%%|*}
        resets=${allowance#*|}
        if [ "$remaining" = 0 ]; then
            printf 'allowance|chatgpt|none left|resets %s\n' "$resets"
        else
            printf 'allowance|chatgpt|%s%% left|resets %s\n' "$remaining" "$resets"
        fi
    else
        printf 'allowance|chatgpt|unknown\n'
    fi
    for (( index=0; index<${#MAGPIE_PLUGIN_NAME[@]}; index++ )); do
        name=${MAGPIE_PLUGIN_NAME[index]}
        state=$(magpie_plugin_state_of "$plugin_state" "${MAGPIE_PLUGIN_SOURCE[index]}")
        case "$state" in
            loaded) printf 'plugin|%s|loaded\n' "$name" ;;
            plugins)
                printf 'plugin|%s|off\n' "$name"
                missing="$missing plugin $name" ;;
            *)
                printf 'plugin|%s|missing\n' "$name"
                missing="$missing plugin $name" ;;
        esac
    done
    for (( index=0; index<${#MAGPIE_SPEC_MODEL[@]}; index++ )); do
        id=${MAGPIE_SPEC_MODEL[index]}; desired=${MAGPIE_SPEC_CONTEXT[index]}
        desired_reasoning=${MAGPIE_SPEC_REASONING[index]}
        magpie_provider_disabled "${id%%/*}" && continue
        if ! magpie_list_contains "$published_ids" "$id"; then
            printf 'spec|%s|not served\n' "$id"
            continue
        fi
        if ! report=$(magpie_model_context_current "$id"); then
            printf 'spec|%s|unreadable\n' "$id"
            missing="$missing spec $id"
            continue
        fi
        current=${report%|*}; own=${report#*|}
        printf 'spec|%s|%s\n' "$id" "$current"
        if ! reasoning_report=$(magpie_model_reasoning_current "$id"); then
            printf 'reasoning|%s|unreadable\n' "$id"
            missing="$missing spec $id"
            continue
        fi
        reasoning_levels=${reasoning_report%|*}; reasoning_own=${reasoning_report#*|}
        printf 'reasoning|%s|%s\n' "$id" "$reasoning_levels"
        if [ "$current" != "$desired" ] || [ "$own" != yes ] ||
           ! magpie_reasoning_matches "$desired_reasoning" "$reasoning_levels" "$reasoning_own"; then
            missing="$missing spec $id"
        fi
    done
    for (( index=0; index<${#MAGPIE_GROUP_ID[@]}; index++ )); do
        group=${MAGPIE_GROUP_ID[index]}
        if output=$(magpie_run group "$group" 2>/dev/null); then
            models=$(magpie_group_models "$output")
            printf 'group|%s|%s\n' "$group" "$models"
            if current_context=$(magpie_group_context_current "$group"); then
                printf 'group-context|%s|%s\n' "$group" "$current_context"
                if [ "$current_context" != "$(magpie_list_value "$MAGPIE_GROUP_CONTEXT_ROWS" "$group")" ]; then
                    missing="$missing context of group $group"
                fi
            else
                printf 'group-context|%s|unreadable\n' "$group"
                missing="$missing context of group $group"
            fi
            case "$group" in
                workhorse|advisor)
                    if ! magpie_group_current "$group" "$output" "$published_ids"; then
                        printf 'finding|group|%s|routing drift\n' "$group"
                        missing="$missing routing of group $group"
                    fi ;;
            esac
            # A group the gateway does not publish is a route the picker
            # offers and the gateway cannot serve.
            if ! magpie_list_contains "$published_ids" "group/$group"; then
                printf 'finding|group|%s|not published as a model id\n' "$group"
                missing="$missing published group $group"
            fi
            # A member the gateway does not serve is a route that cannot
            # answer, however healthy the group looks.
            unserved=''
            for member in ${models//,/ }; do
                case "$member" in
                    group/*) continue ;;
                    *:*) member=${member%%:*} ;;
                esac
                if ! magpie_list_contains "$published_ids" "$member"; then
                    unserved="$unserved $member"
                fi
            done
            if [ -n "$unserved" ]; then
                printf 'finding|group|%s|holds unserved members:%s\n' "$group" "$unserved"
                missing="$missing unserved members of group $group"
            fi
        else
            printf 'group|%s|missing\n' "$group"
            missing="$missing group $group"
        fi
    done
    # A gateway route the deployment offers must be published under the id the
    # deployment names, or the picker offers a route the gateway cannot serve.
    # A route whose providers are all switched off is inactive instead.
    for (( index=0; index<${#MAGPIE_FAMILY_NAME[@]}; index++ )); do
        name=${MAGPIE_FAMILY_NAME[index]}; id=${MAGPIE_FAMILY_ID[index]}
        if ! magpie_family_active "$name"; then
            printf 'route|%s|disabled\n' "$name"
        elif magpie_list_contains "$published_ids" "$id"; then
            printf 'route|%s|%s\n' "$name" "$id"
        else
            printf 'route|%s|not published as %s\n' "$name" "$id"
            missing="$missing published route $name"
        fi
    done
    for (( index=0; index<${#MAGPIE_WIRING_AGENT[@]}; index++ )); do
        agent=${MAGPIE_WIRING_AGENT[index]}
        group=${MAGPIE_WIRING_GROUP[index]}
        enabled=${MAGPIE_WIRING_ENABLED[index]}
        if [ "$agent" = dsh ] && [ "$dsh_excluded" = yes ]; then
            printf 'wiring|dsh|excluded\n'
            continue
        fi
        if [ "$agent" = codex ] && [ "$codex_excluded" = yes ]; then
            printf 'wiring|codex|excluded\n'
            continue
        fi
        if [ "$agent" = minimax-code ] && [ "$minimax_excluded" = yes ]; then
            printf 'wiring|minimax-code|excluded\n'
            continue
        fi
        if [ "$agent" = opencode ] && [ "$opencode_excluded" = yes ]; then
            printf 'wiring|opencode|excluded\n'
            continue
        fi
        desired=${MAGPIE_WIRING_EFFORT[index]}
        if [ "$desired" = - ]; then
            case "$agent" in
                dsh-tui) printf 'effort|%s|inherited\n' "$agent" ;;
                minimax-code) printf 'effort|%s|client-default\n' "$agent" ;;
            esac
        elif [ "$enabled" = yes ]; then
            if current=$(magpie_agent_effort_current "$agent"); then
                printf 'effort|%s|%s\n' "$agent" "$current"
                if [ "$current" != "$desired" ]; then
                    missing="$missing effort of agent $agent"
                fi
            else
                printf 'effort|%s|unreadable\n' "$agent"
                missing="$missing effort of agent $agent"
            fi
        fi
        # Claude's and Pi's settings are the deployment's own wiring, so the
        # status reads the live files instead of echoing the catalog intent.
        # A parked agent keeps the catalog row; its wiring is not required.
        case "$agent" in
            codex)
                if [ "$enabled" != yes ]; then
                    printf 'wiring|%s|%s\n' "$agent" "$group"
                    continue
                fi
                recovery=$(magpie_codex_profile_recovery_state)
                case "$recovery" in
                    blocked\|*|recoverable\|*)
                        printf 'wiring|codex|%s (%s)\n' "${recovery%%|*}" "${recovery#*|}"
                        missing="$missing wiring codex"
                        continue
                        ;;
                esac
                report=$(magpie_codex_profile_report "$group")
                state=${report%%|*}; keys=${report#*|}
                case "$state" in
                    wired) printf 'wiring|codex|%s\n' "$group" ;;
                    drift)
                        printf 'wiring|codex|drift (%s)\n' "$keys"
                        missing="$missing wiring codex" ;;
                    *)
                        printf 'wiring|codex|%s\n' "$state"
                        missing="$missing wiring codex" ;;
                esac
                ;;
            opencode)
                if [ "$enabled" != yes ]; then
                    printf 'wiring|%s|%s\n' "$agent" "$group"
                    continue
                fi
                if live=$(magpie_agent_live_route opencode); then
                    if [ "$live" = "$group" ]; then
                        printf 'wiring|opencode|%s\n' "$group"
                    else
                        printf 'wiring|opencode|drift (%s)\n' "${live:-absent}"
                        missing="$missing wiring opencode"
                    fi
                else
                    printf 'wiring|opencode|unreadable\n'
                    missing="$missing wiring opencode"
                fi
                ;;
            dsh|minimax-code)
                if [ "$enabled" != yes ]; then
                    printf 'wiring|%s|%s\n' "$agent" "$group"
                    continue
                fi
                if live=$(magpie_agent_live_route "$agent"); then
                    if [ "$live" = "$group" ]; then
                        printf 'wiring|%s|%s\n' "$agent" "$group"
                    else
                        printf 'wiring|%s|drift (%s)\n' "$agent" "${live:-absent}"
                        missing="$missing wiring $agent"
                    fi
                else
                    printf 'wiring|%s|unreadable\n' "$agent"
                    missing="$missing wiring $agent"
                fi
                ;;
            claude|pi)
                if [ "$enabled" != yes ]; then
                    printf 'wiring|%s|%s\n' "$agent" "$group"
                    continue
                fi
                report=$(magpie_client_wiring_state "$agent") || report='unreadable|'
                state=${report%%|*}
                keys=${report#*|}
                case "$state" in
                    wired) printf 'wiring|%s|%s\n' "$agent" "$group" ;;
                    drift)
                        printf 'wiring|%s|drift (%s)\n' "$agent" "$keys"
                        missing="$missing wiring $agent"
                        ;;
                    *)
                        printf 'wiring|%s|%s\n' "$agent" "$state"
                        missing="$missing wiring $agent"
                        ;;
                esac
                # Magpie generates Pi's model file when it wires the agent.
                # A missing one leaves the gateway provider unavailable to the
                # client even when the settings name it.
                if [ "$agent" = pi ]; then
                    if [ -f "$HOME/.pi/agent/models.json" ]; then
                        printf 'models|%s|present\n' "$agent"
                    else
                        printf 'models|%s|missing\n' "$agent"
                        missing="$missing models $agent"
                    fi
                fi
                ;;
            *) printf 'wiring|%s|%s\n' "$agent" "$group" ;;
        esac
    done
    for (( index=0; index<${#MAGPIE_VISIBLE_AGENT[@]}; index++ )); do
        agent=${MAGPIE_VISIBLE_AGENT[index]}
        if [ "$agent" = dsh ] && [ "$dsh_excluded" = yes ]; then continue; fi
        if [ "$agent" = codex ] && [ "$codex_excluded" = yes ]; then continue; fi
        if [ "$agent" = minimax-code ] && [ "$minimax_excluded" = yes ]; then continue; fi
        if names=$(magpie_visible_names "$agent"); then
            [ -n "$names" ] || names='every model'
            printf 'visible|%s|%s\n' "$agent" "$names"
        else
            printf 'visible|%s|unknown\n' "$agent"
            missing="$missing visible $agent"
        fi
    done
    for (( index=0; index<${#MAGPIE_PICKED_AGENT[@]}; index++ )); do
        agent=${MAGPIE_PICKED_AGENT[index]}
        desired=$(magpie_picked_effective "${MAGPIE_PICKED_MODELS[index]}")
        if [ "$agent" = dsh ] && [ "$dsh_excluded" = yes ]; then continue; fi
        if [ "$agent" = codex ] && [ "$codex_excluded" = yes ]; then continue; fi
        if [ "$agent" = minimax-code ] && [ "$minimax_excluded" = yes ]; then continue; fi
        if current=$(magpie_picked_current "$agent"); then
            if [ -z "$current" ]; then
                count=0
            else
                count=$(printf '%s' "$current" | awk -F, '{print NF}')
            fi
            printf 'picked|%s|%s entries\n' "$agent" "$count"
            if [ "$(magpie_names_sorted "$current")" != "$(magpie_names_sorted "$desired")" ]; then
                missing="$missing picked $agent"
            fi
        else
            printf 'picked|%s|unknown\n' "$agent"
            missing="$missing picked $agent"
        fi
    done
    magpie_dsh_official_state
    if [ "$dsh_excluded" = yes ]; then
        dsh_compact_state='gated|'
    else
        dsh_compact_state=$(magpie_dsh_compact_state)
    fi
    case "${dsh_compact_state%%|*}" in
        matched)
            printf 'dsh-compact|%s\n' "$MAGPIE_DSH_COMPACT_TARGET"
            ;;
        drifted)
            printf 'dsh-compact|drift (%s)\n' "${dsh_compact_state#*|}"
            missing="$missing dsh-compact"
            ;;
        unreadable)
            printf 'dsh-compact|unreadable\n'
            missing="$missing dsh-compact"
            ;;
    esac
    # The advisor's health is the client's own configuration, never the
    # recorded intent. A gated row prints no line at all. Only key paths are
    # printed: the file holds the official provider's key.
    if [ "$minimax_excluded" = yes ]; then
        minimax_advisor_state='gated|'
    else
        minimax_advisor_state=$(magpie_minimax_advisor_state)
    fi
    case "${minimax_advisor_state%%|*}" in
        matched)
            printf 'advisor|minimax-code|on|%s\n' "$(magpie_minimax_client_model)"
            ;;
        drifted)
            printf 'advisor|minimax-code|drift (%s)\n' "${minimax_advisor_state#*|}"
            missing="$missing minimax-advisor"
            ;;
        unreadable)
            printf 'advisor|minimax-code|unreadable\n'
            missing="$missing minimax-advisor"
            ;;
    esac
    # The supervision pairs, one line per catalog row. Health comes from the
    # live client, never from the recorded intent; a disabled row is gated and
    # a mechanism this deployment does not implement is reported as such.
    for (( index=0; index<${#MAGPIE_SUPERVISION_AGENT[@]}; index++ )); do
        supervised=${MAGPIE_SUPERVISION_AGENT[index]}
        supervised_executor=${MAGPIE_SUPERVISION_EXECUTOR[index]}
        supervised_supervisor=${MAGPIE_SUPERVISION_SUPERVISOR[index]}
        supervised_mechanism=${MAGPIE_SUPERVISION_MECHANISM[index]}
        if [ "${MAGPIE_SUPERVISION_ENABLED[index]}" != yes ]; then
            supervised_state='gated|'
        elif ! magpie_supervision_implemented "$supervised" "$supervised_mechanism"; then
            supervised_state='unimplemented|'
        else
            case "$supervised" in
                minimax)
                    if [ "$minimax_excluded" = yes ]; then supervised_state='gated|'
                    else supervised_state=$(magpie_minimax_advisor_state); fi ;;
                claude)
                    if [ "$claude_excluded" = yes ]; then supervised_state='gated|'
                    else supervised_state=$(magpie_claude_advisor_state); fi ;;
                opencode)
                    if [ "$opencode_excluded" = yes ]; then supervised_state='gated|'
                    else supervised_state=$(magpie_opencode_worker_state); fi ;;
                codex)
                    if [ "$codex_excluded" = yes ]; then supervised_state='gated|'
                    else supervised_state=$(magpie_codex_worker_state); fi ;;
                *) supervised_state='unimplemented|' ;;
            esac
        fi
        case "${supervised_state%%|*}" in
            matched)
                printf 'supervision|%s|%s|%s|%s|on\n' "$supervised" \
                    "$supervised_executor" "$supervised_supervisor" "$supervised_mechanism" ;;
            gated)
                printf 'supervision|%s|%s|%s|%s|gated\n' "$supervised" \
                    "$supervised_executor" "$supervised_supervisor" "$supervised_mechanism" ;;
            drifted)
                printf 'supervision|%s|%s|%s|%s|drift (%s)\n' "$supervised" \
                    "$supervised_executor" "$supervised_supervisor" "$supervised_mechanism" \
                    "${supervised_state#*|}"
                missing="$missing supervision $supervised" ;;
            unimplemented)
                printf 'supervision|%s|%s|%s|%s|unimplemented\n' "$supervised" \
                    "$supervised_executor" "$supervised_supervisor" "$supervised_mechanism"
                missing="$missing supervision $supervised" ;;
            *)
                printf 'supervision|%s|%s|%s|%s|unreadable\n' "$supervised" \
                    "$supervised_executor" "$supervised_supervisor" "$supervised_mechanism"
                missing="$missing supervision $supervised" ;;
        esac
    done
    if [ "$state_readable" = yes ]; then
        guard=$(grep -m 1 '^codex-guard|' "$state_file" 2>/dev/null || true)
        [ -n "$guard" ] || guard='codex-guard|unknown'
    else
        guard='codex-guard|not recorded'
    fi
    printf '%s\n' "$guard"
    if [ -n "$missing" ]; then
        printf 'dotfiles: magpie: missing:%s\n' "$missing" >&2
        return 1
    fi
    return 0
}
