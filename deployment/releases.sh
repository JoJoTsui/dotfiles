# Verified release resolution and the device installation record.
#
# One provider declaration per component and target lives in
# deployment/releases.tsv. The deployment resolves a candidate from the
# provider's stable channel, verifies the bytes against publisher-published
# metadata, probes the result, and only then records it as accepted on this
# device. An ordinary apply reuses that accepted identity or repairs it; only
# an explicit scoped update resolves a newer candidate.
#
# Bash 3.2-compatible. The fetch functions are the only network boundary, so
# a test can replace them with local fixtures.
# shellcheck shell=bash
# shellcheck disable=SC2034 # The accepted record and the plan belong to the caller.
# shellcheck disable=SC2004 # The field index is an arithmetic variable, like the stage reader.

RELEASE_CATALOG="${DEPLOY_SOURCE:-}/deployment/releases.tsv"
RELEASE_TARGETS='linux-x86_64 linux-aarch64 macos-x86_64 macos-aarch64 windows-x86_64'
RELEASE_PROVIDERS='github-tag github-listing rustup-stable gitforwindows-tag magpie-signed pixi none'
RELEASE_EVIDENCE_KINDS='sha256-sidecar sha256-catalog sha256-file github-listing ed25519-magpie authenticode pixi none'
RELEASE_UPDATE=''

# Whether a value is one exact member of a list. The value must be one word:
# an adjacent pair such as "github-tag github-listing" is two identifiers,
# never one, and a catalog that names it is malformed.
release_in_list() {
    case "$1" in
        ''|*[[:space:]]*) return 1 ;;
    esac
    case " $2 " in
        *" $1 "*) return 0 ;;
        *) return 1 ;;
    esac
}

# The canonical target of this run. The provider's own name for the target is
# the row's token, so one vocabulary works for every component.
release_target() {
    local platform arch
    case "${DEPLOY_PLATFORM:-}" in
        linux|wsl) platform=linux ;;
        macos) platform=macos ;;
        windows) platform=windows ;;
        *) return 1 ;;
    esac
    arch=${DEPLOY_ARCH:-$(uname -m)}
    case "$arch" in
        x86_64|amd64) arch=x86_64 ;;
        aarch64|arm64) arch=aarch64 ;;
    esac
    printf '%s-%s' "$platform" "$arch"
}

release_split() {
    local rest=$1 field count=0
    RELEASE_FIELDS=()
    while :; do
        field=${rest%%|*}
        RELEASE_FIELDS[$count]=$field
        count=$((count + 1))
        [ "$field" != "$rest" ] || break
        rest=${rest#*|}
    done
    RELEASE_FIELD_COUNT=$count
}

release_version_valid() {
    case "$1" in
        ''|*[!0-9A-Za-z.+_~-]*|[!0-9A-Za-z]*) return 1 ;;
    esac
    return 0
}

# The release policy is finite data, read before anything is written. Every
# row names a known component spelling, provider, target, channel, version
# policy, evidence kind, and probe. A component uses one provider, channel,
# version policy, and probe across its targets.
validate_release_catalog() {
    local catalog=${1:-$RELEASE_CATALOG} line component provider target token channel
    local version channel_url asset evidence probe evidence_kind seen='' components=''
    [ -f "$catalog" ] || fail 'the release policy is missing'
    [ ! -L "$catalog" ] || fail 'the release policy is a symlink'
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        release_split "$line"
        [ "$RELEASE_FIELD_COUNT" -eq 10 ] ||
            fail "invalid release policy record (expected 10 columns): $line"
        component=${RELEASE_FIELDS[0]}
        case "$component" in
            ''|[!a-z]*|*[!a-z0-9-]*) fail "invalid release component: $component" ;;
        esac
        provider=${RELEASE_FIELDS[1]}
        release_in_list "$provider" "$RELEASE_PROVIDERS" ||
            fail "invalid release provider for $component: $provider"
        target=${RELEASE_FIELDS[2]}
        release_in_list "$target" "$RELEASE_TARGETS" ||
            fail "invalid release target for $component: $target"
        token=${RELEASE_FIELDS[3]}
        [ -n "$token" ] || fail "missing release target token for $component/$target"
        channel=${RELEASE_FIELDS[4]}
        [ "$channel" = stable ] || fail "invalid release channel for $component: $channel"
        version=${RELEASE_FIELDS[5]}
        case "$version" in
            latest) ;;
            floor:*) release_version_valid "${version#floor:}" ||
                fail "invalid release floor for $component: $version" ;;
            *) fail "invalid release version policy for $component: $version" ;;
        esac
        channel_url=${RELEASE_FIELDS[6]}
        case "$channel_url" in
            -) ;;
            https://*) ;;
            *) fail "release channel URL must use HTTPS for $component: $channel_url" ;;
        esac
        asset=${RELEASE_FIELDS[7]}
        case "$asset" in
            -) ;;
            https://*) case "$asset" in *'{version}'*) ;; *)
                fail "release asset must name the resolved version for $component: $asset" ;;
            esac ;;
            *) fail "release asset must use HTTPS for $component: $asset" ;;
        esac
        evidence=${RELEASE_FIELDS[8]}
        evidence_kind=${evidence%%;*}
        release_in_list "$evidence_kind" "$RELEASE_EVIDENCE_KINDS" ||
            fail "invalid release evidence for $component: $evidence"
        if [ "$provider" = none ] && [ "$evidence_kind" != none ]; then
            fail "a component without a provider cannot claim verified evidence: $component"
        fi
        if [ "$provider" != none ] && [ "$evidence_kind" = none ] &&
            [ "$provider" != pixi ]; then
            fail "a native release provider needs verification evidence: $component"
        fi
        probe=${RELEASE_FIELDS[9]}
        [ -n "$probe" ] || fail "missing release probe for $component"
        case ",$seen," in
            *",$component/$target,"*) fail "duplicate release policy target: $component/$target" ;;
        esac
        seen="$seen$component/$target,"
        case " $components " in
            *" $component "*) ;;
            *) components="$components $component" ;;
        esac
    done < "$catalog"
    [ -n "$components" ] || fail 'the release policy declares no component'
    RELEASE_KNOWN_COMPONENTS=$components
    # One provider per component and platform. Unix may take a manager-owned
    # component (Atuin from Pixi) where native Windows takes a native release,
    # but neither may install the same command from two sources on one
    # platform, and every row must probe the same diagnostic.
    local rows rows_checked probes probes_checked
    for component in $components; do
        rows=$(awk -F'|' -v name="$component" '
            $1 == name { split($3, target, "-"); print $2 "|" $5 "|" $6 "|" target[1] }' "$catalog")
        rows_checked=$(printf '%s\n' "$rows" | sort -u | wc -l | tr -d ' ')
        probes=$(printf '%s\n' "$rows" | cut -d'|' -f4 | sort -u | wc -l | tr -d ' ')
        [ "$rows_checked" -eq "$probes" ] ||
            fail "release policy rows disagree on the provider, channel, or version of $component"
        probes_checked=$(awk -F'|' -v name="$component" '$1 == name { print $10 }' "$catalog" | sort -u | wc -l | tr -d ' ')
        [ "$probes_checked" -eq 1 ] ||
            fail "release policy rows disagree on the probe of $component"
    done
    return 0
}

release_known_component() {
    release_in_list "$1" "${RELEASE_KNOWN_COMPONENTS:-}"
}

# The policy row of one component and target.
release_row() {
    local line
    RELEASE_ROW_FOUND=false
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        release_split "$line"
        [ "${RELEASE_FIELDS[0]}" = "$1" ] || continue
        [ "${RELEASE_FIELDS[2]}" = "$2" ] || continue
        RELEASE_ROW_FOUND=true
        RELEASE_ROW_COMPONENT=${RELEASE_FIELDS[0]}
        RELEASE_ROW_PROVIDER=${RELEASE_FIELDS[1]}
        RELEASE_ROW_TARGET=${RELEASE_FIELDS[2]}
        RELEASE_ROW_TOKEN=${RELEASE_FIELDS[3]}
        RELEASE_ROW_CHANNEL=${RELEASE_FIELDS[4]}
        RELEASE_ROW_VERSION=${RELEASE_FIELDS[5]}
        RELEASE_ROW_CHANNEL_URL=${RELEASE_FIELDS[6]}
        RELEASE_ROW_ASSET=${RELEASE_FIELDS[7]}
        RELEASE_ROW_EVIDENCE=${RELEASE_FIELDS[8]}
        RELEASE_ROW_PROBE=${RELEASE_FIELDS[9]}
        RELEASE_ROW_LINE=$line
        return 0
    done < "$RELEASE_CATALOG"
    return 1
}

release_expand() {
    # {version}, {version_asset}, {token}, and {asset} substitution. The
    # asset is empty while an asset template is being expanded, so its own
    # {asset} placeholder cannot recurse.
    local value=$1
    value=${value//\{version_asset\}/$2}
    value=${value//\{version\}/$3}
    value=${value//\{token\}/$4}
    value=${value//\{asset\}/$5}
    printf '%s' "$value"
}

# Git for Windows names its asset with the Windows revision appended to the
# numeric version: v2.56.1.windows.2 publishes PortableGit-2.56.1.2-64-bit.
release_asset_version() {
    case "$1" in
        *'.windows.'*)
            printf '%s.%s' "${1%%.windows.*}" "${1##*.windows.}"
            ;;
        *) printf '%s' "$1" ;;
    esac
}

# ---------------------------------------------------------------------------
# The network boundary. A test replaces these three functions with fixtures.
# ---------------------------------------------------------------------------

release_https_only() {
    case "$1" in
        https://*) return 0 ;;
    esac
    return 1
}

# Every fetch is HTTPS-only, and a redirect may not leave HTTPS: a provider
# that answers a plaintext or file:// location cannot supply a trusted
# artifact. The tests replace these functions with local fixtures, so the
# policy checks in release_prepare_candidate and the record validation are
# what a fixture run exercises.
release_fetch_redirect() {
    local url=$1 final
    release_https_only "$url" || return 1
    final=$(curl -fsSL --proto '=https' --proto-redir '=https' --max-redirs 5 \
        --connect-timeout 15 --max-time 60 --retry 2 \
        -o /dev/null --write-out '%{url_effective}' "$url") || return 1
    release_https_only "$final" || return 1
    printf '%s' "$final"
}

release_fetch_text() {
    release_https_only "$1" || return 1
    curl -fsSL --proto '=https' --proto-redir '=https' --max-redirs 5 \
        --connect-timeout 15 --max-time 120 --retry 2 "$1"
}

release_download() {
    local attempt=1 status=1
    release_https_only "$1" || return 1
    while [ "$attempt" -le 3 ]; do
        if curl -fsSL --proto '=https' --proto-redir '=https' --max-redirs 5 \
            --connect-timeout 15 --max-time 600 --retry 2 "$1" -o "$2"; then
            status=0
            break
        else
            status=$?
        fi
        attempt=$((attempt + 1))
        [ "$attempt" -le 3 ] && sleep 2
    done
    return "$status"
}

# ---------------------------------------------------------------------------
# Provider metadata
# ---------------------------------------------------------------------------

# Whether openssl can verify a raw Ed25519 signature. LibreSSL and older
# OpenSSL cannot, so the provider reports unavailable instead of trusting a
# signature it did not check.
release_ed25519_available() {
    command -v openssl >/dev/null 2>&1 || return 1
    openssl pkeyutl -help 2>&1 | grep -q -- '-rawin'
}

# The stable version of the GitHub release redirect. The tag is the only
# stable identity the redirect exposes, so the version is the tag without its
# common `v` prefix.
release_resolve_github_tag() {
    local url=$1 final tag
    final=$(release_fetch_redirect "$url") || return 1
    case "$final" in
        https://github.com/*/releases/tag/*) ;;
        *) return 1 ;;
    esac
    tag=${final##*/}
    case "$tag" in
        ''|tag) return 1 ;;
    esac
    RELEASE_RESOLVED_TAG=$tag
    case "$tag" in v*) tag=${tag#v} ;; esac
    release_version_valid "$tag" || return 1
    printf '%s' "$tag"
}

release_resolve_rustup_stable() {
    local url=$1 text schema version
    text=$(release_fetch_text "$url") || return 1
    schema=$(printf '%s\n' "$text" | sed -n "s/^schema-version[[:space:]]*=[[:space:]]*'\([^']*\)'.*/\1/p" | head -n 1)
    [ "$schema" = 1 ] || return 1
    version=$(printf '%s\n' "$text" | sed -n "s/^version[[:space:]]*=[[:space:]]*'\([^']*\)'.*/\1/p" | head -n 1)
    release_version_valid "$version" || return 1
    printf '%s' "$version"
}

release_resolve_gitforwindows_tag() {
    local url=$1 text
    text=$(release_fetch_text "$url") || return 1
    text=$(printf '%s' "$text" | tr -d '[:space:]')
    case "$text" in v*) text=${text#v} ;; esac
    release_version_valid "$text" || return 1
    printf '%s' "$text"
}

release_resolve_magpie_signed() {
    local url=$1 text version
    text=$(release_fetch_text "$url") || return 1
    version=$(printf '%s' "$text" | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)
    release_version_valid "$version" || return 1
    printf '%s' "$version"
}

release_resolve_version() {
    case "$1" in
        latest) return 1 ;;
        floor:*) printf '%s' "${1#floor:}" ;;
        *) printf '%s' "$1" ;;
    esac
}

# The digest the publisher's own metadata gives for the selected artifact.
release_evidence_digest() {
    local evidence=$1 version=$2 version_asset=$3 token=$4 asset=$5 kind rest sums sig key name text digest scratch
    kind=${evidence%%;*}
    rest=${evidence#*;}
    case "$kind" in
        sha256-sidecar)
            text=$(release_fetch_text "$(release_expand "$rest" "$version_asset" "$version" "$token" "$asset")") || return 1
            digest=$(printf '%s\n' "$text" | awk 'NF { print $1; exit }')
            ;;
        sha256-file)
            text=$(release_fetch_text "$(release_expand "$rest" "$version_asset" "$version" "$token" "$asset")") || return 1
            digest=$(printf '%s\n' "$text" | awk 'NF { print $1; exit }')
            ;;
        sha256-catalog)
            sums=${rest%%;*}; rest=${rest#*;}
            name=${rest%%;*}
            text=$(release_fetch_text "$(release_expand "$sums" "$version_asset" "$version" "$token" "$asset")") || return 1
            name=$(release_expand "$name" "$version_asset" "$version" "$token" "$asset")
            digest=$(printf '%s\n' "$text" | awk -v name="$name" '
                NF >= 2 { entry = $2; sub(/^\*/, "", entry); if (entry == name) { print $1; exit } }')
            ;;
        github-listing)
            [ -n "${RELEASE_RESOLVED_TAG:-}" ] || return 1
            text=$(release_listing_html "$RELEASE_RESOLVED_TAG") || return 1
            digest=$(release_listing_digest "$text" "$asset") || return 1
            ;;
        ed25519-magpie)
            release_ed25519_available || return 1
            sums=${rest%%;*}; rest=${rest#*;}
            sig=${rest%%;*}; rest=${rest#*;}
            key=${rest%%;*}; name=${rest#*;}
            [ -f "${DEPLOY_SOURCE:-}/$key" ] || return 1
            sums=$(release_expand "$sums" "$version_asset" "$version" "$token" "$asset")
            sig=$(release_expand "$sig" "$version_asset" "$version" "$token" "$asset")
            name=$(release_expand "$name" "$version_asset" "$version" "$token" "$asset")
            local scratch
            scratch=$(mktemp -d "${TMPDIR:-/tmp}/release-signature.XXXXXX") || return 1
            if ! release_fetch_text "$sums" > "$scratch/SHA256SUMS" ||
                ! release_fetch_text "$sig" > "$scratch/SHA256SUMS.sig"; then
                rm -rf "$scratch"
                return 1
            fi
            {
                printf 'magpie release %s\n' "$version"
                cat "$scratch/SHA256SUMS"
            } > "$scratch/message"
            if ! openssl base64 -d -A -in "$scratch/SHA256SUMS.sig" -out "$scratch/signature" 2>/dev/null; then
                base64 --decode < "$scratch/SHA256SUMS.sig" > "$scratch/signature" 2>/dev/null ||
                    base64 -D < "$scratch/SHA256SUMS.sig" > "$scratch/signature" 2>/dev/null
            fi
            if ! openssl pkeyutl -verify -pubin -inkey "${DEPLOY_SOURCE:-}/$key" \
                -rawin -in "$scratch/message" -sigfile "$scratch/signature" >/dev/null 2>&1; then
                rm -rf "$scratch"
                return 1
            fi
            digest=$(awk -v name="$name" '
                NF >= 2 { entry = $2; sub(/^\*/, "", entry); if (entry == name) { print $1; exit } }' \
                "$scratch/SHA256SUMS")
            rm -rf "$scratch"
            ;;
        authenticode|pixi|none)
            return 1
            ;;
        *)
            return 1
            ;;
    esac
    [ "${#digest}" -eq 64 ] || return 1
    case "$digest" in *[!0-9a-f]*) return 1 ;; esac
    printf '%s' "$digest"
}

# The publisher's expanded asset listing of one release tag. The page is the
# publisher's own listing, not a search result: the tag comes from the stable
# release redirect, so the listing is the one for that tag.
release_listing_html() {
    local tag=$1 base
    case "${RELEASE_ROW_CHANNEL_URL:-}" in
        https://github.com/*/releases/latest) ;;
        *) return 1 ;;
    esac
    base=${RELEASE_ROW_CHANNEL_URL%/latest}
    release_fetch_text "$base/expanded_assets/$tag"
}

# The one digest the listing binds to exactly this asset. The row must carry
# the canonical download href of this repository, tag, and file, and exactly
# one clipboard digest bound to that same file. Missing, repeated, or
# contradictory metadata fails closed.
release_listing_digest() {
    local html=$1 asset=$2 path name row count tag tokens digest
    case "$asset" in
        https://github.com/*/releases/download/*/*) ;;
        *) return 1 ;;
    esac
    path=${asset#https://github.com/}
    case "$path" in
        *[\"\<\>\&\?\ \']*|*/../*) return 1 ;;
    esac
    name=${path##*/}
    # Split the listing into one line per release row. POSIX awk expands the
    # newline in a gsub replacement on every supported awk, unlike sed's
    # replacement escape on BSD sed.
    row=$(printf '%s' "$html" | tr -d '\r\n' |
        awk '{ gsub(/<\/li>/, "\n"); printf "%s", $0 }' |
        grep -F "href=\"/$path\"" |
        grep -F "aria-label=\"Copy to clipboard digest for $name\"") || return 1
    # Exactly one row carries the canonical href and the bound aria-label;
    # two identical rows are two claims, not one.
    count=$(printf '%s\n' "$row" | grep -c .)
    [ "$count" -eq 1 ] || return 1
    # Split the row into start tags and read the digest from the one
    # clipboard-copy tag whose own aria-label names this exact asset. A
    # digest from another tag in the same row cannot satisfy the match.
    tag=$(printf '%s' "$row" | tr '<' '\n' |
        grep -F "aria-label=\"Copy to clipboard digest for $name\"") || return 1
    count=$(printf '%s\n' "$tag" | grep -c .)
    [ "$count" -eq 1 ] || return 1
    tokens=$(printf '%s' "$tag" | grep -o 'value="sha256:[0-9a-f]*"' | grep -c .)
    [ "$tokens" -eq 1 ] || return 1
    digest=$(printf '%s' "$tag" | sed -n 's/.*value="sha256:\([0-9a-f]*\)".*/\1/p')
    [ "${#digest}" -eq 64 ] || return 1
    case "$digest" in *[!0-9a-f]*) return 1 ;; esac
    printf '%s' "$digest"
}

# Download an artifact and prove its bytes. The download never runs a binary
# and the destination is only touched after the digest matches.
release_verify_download() {
    local evidence=$1 version=$2 version_asset=$3 token=$4 asset=$5 destination=$6
    local digest
    digest=$(release_evidence_digest "$evidence" "$version" "$version_asset" "$token" "$asset") ||
        return 1
    release_download "$asset" "$destination" || return 1
    verify_sha256 "$destination" "$digest" || return 1
    RELEASE_DIGEST=$digest
    printf '%s' "$digest"
}


RELEASE_ADOPTION_CATALOG="${DEPLOY_SOURCE:-}/deployment/release-adoption.tsv"

validate_release_adoption_catalog() {
    local catalog=${1:-$RELEASE_ADOPTION_CATALOG} line component target version archive member reason seen=''
    [ -f "$catalog" ] || fail 'the release adoption table is missing'
    [ ! -L "$catalog" ] || fail 'the release adoption table is a symlink'
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        release_split "$line"
        [ "$RELEASE_FIELD_COUNT" -eq 6 ] ||
            fail "invalid release adoption record (expected 6 columns): $line"
        component=${RELEASE_FIELDS[0]}
        release_known_component "$component" ||
            fail "the release adoption table names an unknown component: $component"
        target=${RELEASE_FIELDS[1]}
        release_in_list "$target" "$RELEASE_TARGETS" ||
            fail "invalid release adoption target: $target"
        version=${RELEASE_FIELDS[2]}
        release_version_valid "$version" ||
            fail "invalid release adoption version: $version"
        archive=${RELEASE_FIELDS[3]}
        member=${RELEASE_FIELDS[4]}
        [ "${#archive}" -eq 64 ] || fail "invalid release adoption archive digest: $component/$target"
        case "$archive" in *[!0-9a-f]*) fail "invalid release adoption archive digest: $component/$target" ;; esac
        [ "${#member}" -eq 64 ] || fail "invalid release adoption member digest: $component/$target"
        case "$member" in *[!0-9a-f]*) fail "invalid release adoption member digest: $component/$target" ;; esac
        [ -n "${RELEASE_FIELDS[5]}" ] || fail "missing release adoption reason: $component/$target"
        case ",$seen," in
            *",$component/$target,"*) fail "duplicate release adoption row: $component/$target" ;;
        esac
        seen="$seen$component/$target,"
    done < "$catalog"
    return 0
}

# One historical identity of a component on this target.
release_adoption_read() {
    local line file=${RELEASE_ADOPTION_CATALOG}
    RELEASE_ADOPTION_FOUND=false
    RELEASE_ADOPTION_VERSION=''
    RELEASE_ADOPTION_ARCHIVE=''
    RELEASE_ADOPTION_DIGEST=''
    [ -f "$file" ] || return 0
    [ ! -L "$file" ] || fail "the release adoption table is a symlink: $file"
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        release_split "$line"
        [ "${RELEASE_FIELDS[0]}" = "$1" ] || continue
        [ "${RELEASE_FIELDS[1]}" = "$2" ] || continue
        RELEASE_ADOPTION_FOUND=true
        RELEASE_ADOPTION_VERSION=${RELEASE_FIELDS[2]}
        RELEASE_ADOPTION_ARCHIVE=${RELEASE_FIELDS[3]}
        RELEASE_ADOPTION_DIGEST=${RELEASE_FIELDS[4]}
        return 0
    done < "$file"
    return 0
}

# Whether the bytes at a managed path prove a historical managed installation:
# the observed version is the historical one and the file digest is the
# digest the deployment installed. A working probe alone is not proof, so a
# device file of the same name is never adopted.
release_adoption_proves() {
    local component=$1 target=$2 observed=$3 path=$4
    [ -n "$observed" ] || return 1
    [ -f "$path" ] && [ ! -L "$path" ] || return 1
    release_adoption_read "$component" "$target"
    $RELEASE_ADOPTION_FOUND || return 1
    [ "$RELEASE_ADOPTION_VERSION" = "$observed" ] || return 1
    [ "$(release_sha256 "$path" 2>/dev/null)" = "$RELEASE_ADOPTION_DIGEST" ]
}

release_sha256() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    else
        shasum -a 256 "$1" | awk '{print $1}'
    fi
}

# ---------------------------------------------------------------------------
# The device installation record
# ---------------------------------------------------------------------------

release_state_dir() {
    # The plan reads the accepted record of its own target home, so the
    # caller's XDG roots never leak into an isolated plan. Every component
    # below the home is checked for an alias: a symlinked state parent is a
    # path into another tree, never the selected home's own record.
    local home=${DEPLOY_HOME:-$HOME} path
    [ -n "$home" ] || fail 'the installation record needs a target home'
    # The same guard the apply path uses: a symlinked target home is another
    # device's account, never this run's state. It is checked before the plan
    # reads anything, not only before the first write.
    [ ! -L "$home" ] || fail "the installation record home is a symlink: $home"
    for path in "$home/.local" "$home/.local/state" "$home/.local/state/dotfiles"; do
        [ ! -L "$path" ] || fail "the installation state path is a symlink: $path"
    done
    printf '%s' "$home/.local/state/dotfiles"
}

release_record_path() {
    local state
    # A failing state path must not be flattened into a successful
    # `printf` of `/installations.tsv`: the message is already on stderr and
    # the caller has to see the refusal.
    state=$(release_state_dir) || return 1
    printf '%s/installations.tsv' "$state"
}

# A managed executable is a regular file of this home, reached without an
# alias. The destination itself and every component below the home are
# checked before anything is staged or moved, so a directory, a symlink, or a
# symlinked parent is reported and preserved instead of being renamed aside
# and replaced.
release_require_regular_destination() {
    local path=$1 home=$2 parent
    case "$home" in
        ''|/) fail 'a managed destination needs a target home' ;;
    esac
    if [ -e "$path" ] || [ -L "$path" ]; then
        [ -f "$path" ] && [ ! -L "$path" ] ||
            fail "the managed destination is not a regular file: $path; preserve it separately and retry"
    fi
    parent=${path%/*}
    while [ "$parent" != "$home" ] && [ "$parent" != / ] && [ "$parent" != . ]; do
        [ ! -L "$parent" ] || fail "the managed destination parent is a symlink: $parent"
        parent=${parent%/*}
    done
}

# ---------------------------------------------------------------------------
# Publication exclusion
# ---------------------------------------------------------------------------

# One run at a time decides and publishes one managed destination. A run that
# reads a decision before another run publishes and writes it back afterwards
# replaces the bytes that run recorded, so the two have to serialize. The
# claim belongs to the destination, not to the deployment, so unrelated
# destinations still progress.
#
# The exclusion is an advisory lock the kernel holds for the publishing run and
# releases when that run dies, so a killed run never blocks the next
# publication and no contender ever decides that a claim is stale: there is no
# stale claim to retire and no process identifier to trust. The design this
# replaces read the record of a dead run and retired it by renaming it, and two
# contenders that had both read the same dead record could retire it twice: the
# second rename removed the live claim the first contender had acquired in
# between, so both runs published.
#
# The lock file beside the destination is never removed, because a contender
# that opened a recreated path would lock a different inode and exclude
# nothing. Linux and WSL take the lock with util-linux flock on a descriptor
# this shell holds, so the lock belongs to this run rather than to a child. A
# host without flock uses zsh's zsystem flock, held by a helper that exits when
# this run asks it to or when this run is gone. A host with neither refuses to
# publish rather than publishing without exclusion.
#
# The descriptor is one fixed number for Bash 3.2, so one shell holds one claim
# at a time. A child that inherits the descriptor keeps the claim held for as
# long as it lives, which refuses the next run rather than admitting it; the
# publication transaction starts no daemon, and the claim is released as soon
# as the receipt is written.
#
# The record beside the lock names the publishing process. It is written after
# the lock is held and removed before the lock is released, and it is only read
# to name the holder in a refusal: it never authorizes a takeover.

RELEASE_LOCK_STATE=''
RELEASE_LOCK_HELPER=''

# The holder the record names, or an empty answer when this run cannot name one.
release_lock_holder() {
    local lock=$1 pid
    pid=$(cat "$lock" 2>/dev/null || printf '')
    case "$pid" in
        ''|*[!0-9]*) printf '' ;;
        *) printf '%s' "$pid" ;;
    esac
}

# Refuse with the claim and, when the record names one, its holder.
release_lock_refuse() {
    local lock=$1 pid
    pid=$(release_lock_holder "$lock")
    printf 'dotfiles: %s is still claimed by %s\n' "$lock" \
        "${pid:-a run this process cannot name}" >&2
}

# Name this run as the holder. A rename replaces the record, so a contender
# reading it never sees a partial name.
release_lock_record() {
    local lock=$1
    if printf '%s\n' "$$" > "$lock.owner.$$" 2>/dev/null; then
        mv -f "$lock.owner.$$" "$lock" 2>/dev/null || rm -f "$lock.owner.$$"
    fi
}

# Remove what a killed run left beside its claim. Only a run that holds the lock
# reaches this, so no live holder's marker can be removed here.
release_lock_sweep() {
    local lock=$1
    rm -f "$lock".owner.* "$lock".ready.* "$lock".release.* 2>/dev/null || true
}

release_lock_acquire() {
    local lock=$1 seconds=${2:-5}
    if command -v flock >/dev/null 2>&1; then
        release_lock_acquire_flock "$lock" "$seconds"
        return $?
    fi
    if command -v zsh >/dev/null 2>&1; then
        release_lock_acquire_zsh "$lock" "$seconds"
        return $?
    fi
    printf 'dotfiles: this host has neither flock nor zsh, so %s cannot be serialized\n' \
        "$lock" >&2
    return 1
}

release_lock_acquire_flock() {
    local lock=$1 seconds=$2
    # The descriptor is opened only once the lock file can be created, so a
    # missing or read-only parent refuses instead of leaving a half-open claim.
    ( : >> "$lock.flock" ) 2>/dev/null || return 1
    exec 9>>"$lock.flock" || return 1
    if ! flock -n 9 2>/dev/null; then
        printf 'dotfiles: waiting for another run to finish publishing\n' >&2
        if ! flock -w "$seconds" 9 2>/dev/null; then
            exec 9>&-
            release_lock_refuse "$lock"
            return 1
        fi
    fi
    release_lock_sweep "$lock"
    release_lock_record "$lock"
    RELEASE_LOCK_STATE=flock
    return 0
}

# zsh holds the same advisory lock for this run. The helper waits for the lock
# itself, reports once it holds it, and then exits when this run writes its
# release marker or when this run is gone, so the kernel releases the lock
# exactly when the publishing run ends, including when that run is killed.
release_lock_helper_run() {
    local lock=$1 seconds=$2
    local ready=$lock.ready.$$ release=$lock.release.$$
    rm -f "$ready" "$release"
    # A caller capturing bootstrap output waits for EOF before reaping Bash.
    # Inheriting that pipe leaves the helper polling a zombie publisher forever.
    zsh -c '
        zmodload zsh/system || exit 1
        zsystem flock -t "$2" "$1" || exit 1
        : > "$3" || exit 1
        while [ ! -e "$4" ]; do
            kill -0 "$5" 2>/dev/null || break
            sleep 0.1
        done
    ' zsh "$lock.flock" "$seconds" "$ready" "$release" "$$" >/dev/null 2>&1 &
    RELEASE_LOCK_HELPER=$!
    local waited=0
    local limit=$((seconds * 10 + 30))
    while [ ! -e "$ready" ]; do
        if ! kill -0 "$RELEASE_LOCK_HELPER" 2>/dev/null; then
            wait "$RELEASE_LOCK_HELPER" 2>/dev/null || true
            RELEASE_LOCK_HELPER=''
            rm -f "$ready" "$release"
            return 1
        fi
        if [ "$waited" -ge "$limit" ]; then
            release_lock_helper_stop "$lock"
            return 1
        fi
        sleep 0.1
        waited=$((waited + 1))
    done
    rm -f "$ready"
    return 0
}

release_lock_helper_stop() {
    local lock=$1 waited=0
    [ -n "$RELEASE_LOCK_HELPER" ] || return 0
    : > "$lock.release.$$" 2>/dev/null || true
    while kill -0 "$RELEASE_LOCK_HELPER" 2>/dev/null; do
        if [ "$waited" -ge 50 ]; then
            kill "$RELEASE_LOCK_HELPER" 2>/dev/null || true
            break
        fi
        sleep 0.1
        waited=$((waited + 1))
    done
    wait "$RELEASE_LOCK_HELPER" 2>/dev/null || true
    rm -f "$lock.ready.$$" "$lock.release.$$" 2>/dev/null || true
    RELEASE_LOCK_HELPER=''
}

release_lock_acquire_zsh() {
    local lock=$1 seconds=$2
    ( : >> "$lock.flock" ) 2>/dev/null || return 1
    if ! zsh -c 'zmodload zsh/system' 2>/dev/null; then
        printf 'dotfiles: this host has no flock and no zsh/system module, so %s cannot be serialized\n' \
            "$lock" >&2
        return 1
    fi
    if ! release_lock_helper_run "$lock" 0; then
        printf 'dotfiles: waiting for another run to finish publishing\n' >&2
        if ! release_lock_helper_run "$lock" "$seconds"; then
            release_lock_refuse "$lock"
            return 1
        fi
    fi
    release_lock_sweep "$lock"
    release_lock_record "$lock"
    RELEASE_LOCK_STATE=zsh
    return 0
}

# Release the claim this run holds. Only the lock this run took is released,
# and only a record that still names this run is removed, so a successor that
# acquired the claim in between keeps its own record.
release_lock_release() {
    local lock=$1 pid
    case "$RELEASE_LOCK_STATE" in
        flock)
            flock -u 9 2>/dev/null || true
            exec 9>&-
            ;;
        zsh)
            release_lock_helper_stop "$lock"
            ;;
        *)
            return 0
            ;;
    esac
    RELEASE_LOCK_STATE=''
    pid=$(release_lock_holder "$lock")
    [ "$pid" != "$$" ] || rm -f "$lock"
}

# component|provider|target|version|artifact|evidence|probe|accepted|leaf
# evidence is `<kind>:<digest>@<metadata URL>` for a digest, or
# `authenticode:<subject>@<artifact>` for a signer. The artifact URL is what a
# repair re-fetches; the evidence is what proves it. The leaf is the digest
# of the installed executable: it is compared before the file is ever run,
# so a device file at a managed path is data until its bytes prove it.
# One receipt row is device state that a decision trusts. The column count is
# checked first; the selected row then has to carry a stable version, a known
# provider, the requested target, an HTTPS artifact, a SHA-256 evidence label,
# a probe, a UTC acceptance stamp, and a leaf that is empty (the earlier
# eight-column record) or a SHA-256 digest. Anything else stops the read
# instead of being reported as an accepted installation.
release_record_row_valid() {
    local component=$1 target=$2 provider version artifact evidence probe accepted leaf digest origin
    provider=${RELEASE_FIELDS[1]}
    version=${RELEASE_FIELDS[3]}
    artifact=${RELEASE_FIELDS[4]}
    evidence=${RELEASE_FIELDS[5]}
    probe=${RELEASE_FIELDS[6]}
    accepted=${RELEASE_FIELDS[7]}
    leaf=${RELEASE_FIELDS[8]:-}
    release_in_list "$provider" "$RELEASE_PROVIDERS adopted" ||
        fail "invalid installation record provider for $component: $provider"
    [ "${RELEASE_FIELDS[2]}" = "$target" ] ||
        fail "invalid installation record target for $component: ${RELEASE_FIELDS[2]}"
    release_version_valid "$version" ||
        fail "invalid installation record version for $component: $version"
    case "$artifact" in
        https://*) ;;
        *) fail "invalid installation record artifact for $component: $artifact" ;;
    esac
    case "$artifact" in
        *[[:space:]]*) fail "invalid installation record artifact for $component" ;;
    esac
    case "$evidence" in
        sha256:*)
            digest=${evidence#sha256:}
            origin=${digest#*@}
            digest=${digest%%@*}
            [ "${#digest}" -eq 64 ] ||
                fail "invalid installation record digest for $component"
            case "$digest" in
                *[!0-9a-f]*) fail "invalid installation record digest for $component" ;;
            esac
            [ "$origin" != "$digest" ] ||
                fail "the installation record evidence for $component names no origin"
            ;;
        adopted:*)
            # The engine's adoption label: the proved version, then the
            # managed path it was proved at.
            case "${evidence#adopted:}" in
                *'@'*) ;;
                *) fail "invalid installation record evidence for $component: $evidence" ;;
            esac
            ;;
        *)
            fail "invalid installation record evidence for $component: $evidence"
            ;;
    esac
    [ -n "$probe" ] || fail "missing installation record probe for $component"
    case "$accepted" in
        [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z) ;;
        *) fail "invalid installation record acceptance time for $component: $accepted" ;;
    esac
    if [ -n "$leaf" ]; then
        [ "${#leaf}" -eq 64 ] || fail "invalid installation record leaf for $component"
        case "$leaf" in
            *[!0-9a-f]*) fail "invalid installation record leaf for $component" ;;
        esac
    fi
    return 0
}

release_record_read() {
    local component=$1 target=$2 line
    RELEASE_RECORD_FOUND=false
    RELEASE_RECORD_COMPONENT=''
    RELEASE_RECORD_PROVIDER=''
    RELEASE_RECORD_TARGET=''
    RELEASE_RECORD_VERSION=''
    RELEASE_RECORD_ARTIFACT=''
    RELEASE_RECORD_EVIDENCE=''
    RELEASE_RECORD_PROBE=''
    RELEASE_RECORD_ACCEPTED=''
    RELEASE_RECORD_LEAF=''
    local file
    file=$(release_record_path) || return 1
    if [ -e "$file" ] || [ -L "$file" ]; then
        [ -f "$file" ] && [ ! -L "$file" ] ||
            fail "the installation record is not a regular file: $file"
    else
        return 0
    fi
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        release_split "$line"
        # An earlier record carried no leaf; it reads as an empty leaf so a
        # device is never unable to read the record it already has.
        case "$RELEASE_FIELD_COUNT" in
            8|9) ;;
            *) fail "invalid installation record (expected 8 or 9 columns): $line" ;;
        esac
        [ "${RELEASE_FIELDS[0]}" = "$component" ] || continue
        [ "${RELEASE_FIELDS[2]}" = "$target" ] || continue
        release_record_row_valid "$component" "$target" || return 1
        RELEASE_RECORD_FOUND=true
        RELEASE_RECORD_COMPONENT=${RELEASE_FIELDS[0]}
        RELEASE_RECORD_PROVIDER=${RELEASE_FIELDS[1]}
        RELEASE_RECORD_TARGET=${RELEASE_FIELDS[2]}
        RELEASE_RECORD_VERSION=${RELEASE_FIELDS[3]}
        RELEASE_RECORD_ARTIFACT=${RELEASE_FIELDS[4]}
        RELEASE_RECORD_EVIDENCE=${RELEASE_FIELDS[5]}
        RELEASE_RECORD_PROBE=${RELEASE_FIELDS[6]}
        RELEASE_RECORD_ACCEPTED=${RELEASE_FIELDS[7]}
        RELEASE_RECORD_LEAF=${RELEASE_FIELDS[8]:-}
        return 0
    done < "$file"
    return 0
}

# Publish one accepted row atomically. The record is a device fact, so it is
# written only after the artifact passed its probe.
release_accept() {
    local component=$1 provider=$2 target=$3 version=$4 artifact=$5 evidence=$6 probe=$7 leaf=${8:-}
    local state file temporary line accepted
    state=$(release_state_dir) || return 1
    [ ! -L "$state" ] || fail 'the installation state directory is a symlink'
    mkdir -p "$state" || fail 'cannot create the installation state directory'
    file=$(release_record_path) || return 1
    if [ -e "$file" ] || [ -L "$file" ]; then
        [ -f "$file" ] && [ ! -L "$file" ] ||
            fail "the installation record is not a regular file: $file"
    fi
    accepted=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    temporary=$(mktemp "$state/.installations.XXXXXX") || fail 'cannot stage the installation record'
    {
        printf '# component|provider|target|version|artifact|evidence|probe|accepted|leaf\n'
        if [ -f "$file" ]; then
            while IFS= read -r line || [ -n "$line" ]; do
                line=${line%$'\r'}
                case "$line" in ''|\#*) continue ;; esac
                release_split "$line"
                case "$RELEASE_FIELD_COUNT" in
                    8|9) ;;
                    *) fail "invalid installation record (expected 8 or 9 columns): $line" ;;
                esac
                if [ "${RELEASE_FIELDS[0]}" = "$component" ] &&
                    [ "${RELEASE_FIELDS[2]}" = "$target" ]; then
                    continue
                fi
                printf '%s\n' "$line"
            done < "$file"
        fi
        printf '%s|%s|%s|%s|%s|%s|%s|%s|%s\n' \
            "$component" "$provider" "$target" "$version" "$artifact" "$evidence" "$probe" \
            "$accepted" "$leaf"
    } > "$temporary" || { rm -f "$temporary"; fail 'cannot write the installation record'; }
    # A directory at the record path is not a record. Moving the staged file
    # into it would succeed and report an accepted installation that was
    # never published.
    if [ -e "$file" ] || [ -L "$file" ]; then
        [ -f "$file" ] && [ ! -L "$file" ] || {
            rm -f "$temporary"
            fail "cannot publish the installation record: $file is not a regular file"
        }
    fi
    mv -f "$temporary" "$file" || { rm -f "$temporary"; fail 'cannot publish the installation record'; }
}

# The accepted version of one component, or `latest` when the device has no
# record yet. Read-only: the plan reports intent and the accepted identity.
release_accepted_version() {
    local target
    target=$(release_target 2>/dev/null) || { printf 'latest'; return 0; }
    release_record_read "$1" "$target" || return 1
    if $RELEASE_RECORD_FOUND; then printf '%s' "$RELEASE_RECORD_VERSION"; else printf 'latest'; fi
}


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------

# Whether this run asked to update the component. An update advances only the
# named components; everything else stays on its accepted identity. This is the
# run's request, not a second policy: deployment/release-updates.tsv is the one
# owner of which components this adapter can advance, of the stage whose routing
# an update borrows, and of the handler that runs, so a component the table does
# not scope never reaches this function through the public adapter.
release_update_scoped() {
    case ",${RELEASE_UPDATE:-}," in
        *",all,"*|*",$1,"*) return 0 ;;
    esac
    return 1
}

# The diagnostic a handler expects from the component. `{version}` is the
# version being accepted.
release_probe_matches() {
    local version=$1 diagnostic=$2 template=$3 expected normalized
    case "$template" in
        *'{version}'*) ;;
        *) return 1 ;;
    esac
    expected=${template//\{version\}/$version}
    normalized=$(printf '%s' "$diagnostic" | tr '\t\n,' '   ' | tr -s ' ')
    case " $normalized " in
        *" $expected "*) return 0 ;;
    esac
    return 1
}

# Whether an installed artifact reports the accepted version. The handler that
# owns the path computes the observed version and passes it in.
release_version_matches() {
    local expected=$1 observed=$2 policy=$3
    [ -n "$observed" ] || return 1
    case "$policy" in
        floor:*)
            installer_version_at_least "$observed" "${policy#floor:}"
            ;;
        *)
            [ "$observed" = "$expected" ]
            ;;
    esac
}

# Strict release ordering. Both sides are dotted numeric versions, compared
# component by component with an implicit trailing zero, so two spellings of
# the same numeric release (9.9.9 and 9.9.9.0) are equal and neither one
# advances the other. Exits 0 when equal, 1 when the left side is newer, 3
# when it is older, and 2 when a side is not a dotted numeric version: an
# unorderable pair never counts as an advance.
release_version_compare() {
    awk -v left="$1" -v right="$2" 'BEGIN {
        if (left !~ /^[0-9]+(\.[0-9]+)*$/ || right !~ /^[0-9]+(\.[0-9]+)*$/) exit 2
        n = split(left, l, "."); m = split(right, r, ".")
        count = (n > m ? n : m)
        for (i = 1; i <= count; i++) {
            have = (i <= n ? l[i] + 0 : 0)
            want = (i <= m ? r[i] + 0 : 0)
            if (have > want) exit 1
            if (have < want) exit 3
        }
        exit 0
    }'
}

# Whether a candidate release advances the accepted one: it must be strictly
# newer. An equal numeric release spelled differently, and a version this
# deployment cannot order, is not an advance.
release_version_advances() {
    local candidate=$1 accepted=$2 status=0
    [ -n "$candidate" ] && [ -n "$accepted" ] || return 1
    release_version_compare "$candidate" "$accepted" || status=$?
    [ "$status" -eq 1 ]
}

# Decide what this run does with one component.
#
#   release_plan <component> <live-ok:0|1> <live-version> <live-proven:0|1> [occupied:0|1]
#
# `occupied` says a filesystem entry of any kind occupies the managed path.
# It is separate from `live-ok`, which says the deployment already proved the
# entry's bytes and the entry answered its diagnostic: an entry at the path is
# not a reason to run it, and it is never replaced before it is proven.
#
# Sets RELEASE_STATUS (reuse, adopt, repair, cold, update, unavailable),
# RELEASE_VERSION, RELEASE_ARTIFACT, RELEASE_EVIDENCE, RELEASE_PROBE,
# RELEASE_REASON, and RELEASE_POLICY (the row's version policy).
#
# An explicit scoped update wins over reuse. A healthy accepted installation
# is reused; a broken accepted one is repaired from the bytes its receipt
# names, and only after that receipt agrees with the current release policy.
# A live installation with no receipt is adopted only when the historical
# adoption table proves its version and bytes; an unproven device file is
# preserved and reported instead of being taken over.
#
# The provider is resolved once per decision. A candidate that is older or
# cannot be ordered against the accepted release preserves the accepted one,
# so a channel that answers late or unexpectedly never downgrades a device.
release_plan() {
    local component=$1 live_ok=$2 live_version=$3 live_proven=${4:-0} occupied=${5:-$2}
    local target resolved
    RELEASE_STATUS=''
    RELEASE_VERSION=''
    RELEASE_ARTIFACT=''
    RELEASE_EVIDENCE=''
    RELEASE_PROBE=''
    RELEASE_REASON=''
    RELEASE_POLICY=''
    RELEASE_PROVIDER=''
    RELEASE_EVIDENCE_TEMPLATE=''
    RELEASE_TOKEN=''
    RELEASE_RESOLVED_TAG=''
    target=$(release_target) || { RELEASE_STATUS=unavailable
        RELEASE_REASON="no release target for ${DEPLOY_PLATFORM:-this platform}"; return 0; }
    if ! release_row "$component" "$target"; then
        RELEASE_STATUS=unavailable
        RELEASE_REASON="the release policy has no $target row"
        return 0
    fi
    RELEASE_PROVIDER=$RELEASE_ROW_PROVIDER
    RELEASE_POLICY=$RELEASE_ROW_VERSION
    RELEASE_PROBE=$RELEASE_ROW_PROBE
    # A manager-provided component cannot be downloaded; its row is policy.
    if [ "$RELEASE_ROW_PROVIDER" = pixi ]; then
        case "$RELEASE_POLICY" in
            floor:*) resolved=$(release_resolve_version "$RELEASE_POLICY") ;;
            *) RELEASE_STATUS=unavailable
                RELEASE_REASON='a manager-provided component needs a declared floor'
                return 0 ;;
        esac
        RELEASE_VERSION=$resolved
        if [ "$live_ok" = 1 ] && release_version_matches "$resolved" "$live_version" "$RELEASE_POLICY"; then
            RELEASE_STATUS=reuse
        else
            RELEASE_STATUS=unavailable
            RELEASE_REASON='the Pixi environment owns this command; re-run install-common'
        fi
        return 0
    fi
    release_record_read "$component" "$target"
    if release_update_scoped "$component"; then
        if $RELEASE_RECORD_FOUND; then
            # `latest` is resolved through the provider once; a floor or a
            # fixed policy is its own answer. A policy that cannot be resolved
            # never falls through to a second lookup.
            if [ "$RELEASE_POLICY" = latest ]; then
                resolved=$(release_resolve_provider) || {
                    RELEASE_STATUS=unavailable
                    RELEASE_REASON="cannot resolve $component from its $RELEASE_ROW_PROVIDER provider"
                    return 0
                }
            else
                resolved=$(release_resolve_version "$RELEASE_POLICY")
            fi
            if release_version_matches "$resolved" "$RELEASE_RECORD_VERSION" "$RELEASE_POLICY"; then
                release_reuse_or_repair "$live_ok" "$live_version" || return 0
                return 0
            fi
            if ! release_version_advances "$resolved" "$RELEASE_RECORD_VERSION"; then
                # An explicit update advances a release. A channel that points
                # backward, or whose release this deployment cannot order, is
                # not an advance, so the accepted installation stays; a
                # deliberate rollback is a separate operation.
                RELEASE_REASON="the provider points at $resolved; the accepted installation $RELEASE_RECORD_VERSION is preserved"
                release_reuse_or_repair "$live_ok" "$live_version" || return 0
                return 0
            fi
            # A newer candidate is a fresh install, so the old receipt is not
            # used to fetch anything: the policy names the new artifact.
            release_prepare_candidate "$resolved" || return 0
            RELEASE_STATUS=update
            return 0
        fi
        if [ "$occupied" = 1 ] && [ "$live_proven" != 1 ]; then
            RELEASE_STATUS=unavailable
            RELEASE_REASON='an installation the deployment cannot prove occupies the managed path; remove it or select another component'
            return 0
        fi
        if [ "$RELEASE_ROW_VERSION" = latest ]; then
            resolved=$(release_resolve_provider) || {
                RELEASE_STATUS=unavailable
                RELEASE_REASON="cannot resolve $component from its $RELEASE_ROW_PROVIDER provider"
                return 0
            }
        else
            resolved=$(release_resolve_version "$RELEASE_ROW_VERSION")
        fi
        if [ "$live_proven" = 1 ] && ! release_version_advances "$resolved" "$live_version"; then
            # The proven installation is newer than, equal to, or unorderable
            # against the channel. Preserve it; only an accepted record can be
            # recorded again here.
            RELEASE_STATUS=reuse
            RELEASE_VERSION=$live_version
            RELEASE_REASON="the provider points at $resolved; the accepted installation $live_version is preserved"
            return 0
        fi
        release_prepare_candidate "$resolved" || return 0
        if [ "$live_ok" = 1 ]; then RELEASE_STATUS=update; else RELEASE_STATUS=cold; fi
        return 0
    fi
    if $RELEASE_RECORD_FOUND; then
        release_reuse_or_repair "$live_ok" "$live_version" || return 0
        return 0
    fi
    if [ "$occupied" = 1 ]; then
        if [ "$live_proven" != 1 ]; then
            RELEASE_STATUS=unavailable
            RELEASE_REASON='an installation the deployment cannot prove occupies the managed path; remove it or run an explicit update'
            return 0
        fi
        if [ "$live_ok" != 1 ]; then
            RELEASE_STATUS=unavailable
            RELEASE_REASON='the managed installation no longer runs; run an explicit update'
            return 0
        fi
        RELEASE_STATUS=adopt
        RELEASE_VERSION=$live_version
        RELEASE_PROBE=$live_version
        return 0
    fi
    if [ "$RELEASE_ROW_VERSION" = latest ]; then
        resolved=$(release_resolve_provider) || {
            RELEASE_STATUS=unavailable
            RELEASE_REASON="cannot resolve $component from its $RELEASE_ROW_PROVIDER provider"
            return 0
        }
    else
        resolved=$(release_resolve_version "$RELEASE_ROW_VERSION")
    fi
    release_prepare_candidate "$resolved" || return 0
    RELEASE_STATUS=cold
    return 0
}

# A receipt names an artifact and a digest. Both are device state, so the
# policy decides again: the artifact must be exactly the asset the current
# row names for the recorded version, and the digest must be a lowercase
# SHA-256. A receipt that disagrees stops repair; the deployment never fetches
# an arbitrary URL or trusts an unchecked digest.
release_repair_target() {
    local version_asset expected digest
    version_asset=$(release_asset_version "$RELEASE_RECORD_VERSION")
    expected=$(release_expand "$RELEASE_ROW_ASSET" "$version_asset" "$RELEASE_RECORD_VERSION" "$RELEASE_ROW_TOKEN" "")
    case "$expected" in
        https://*) ;;
        *) RELEASE_STATUS=unavailable
            RELEASE_REASON='the release policy names no HTTPS artifact for the accepted version'
            return 1 ;;
    esac
    digest=$(release_record_digest "$RELEASE_RECORD_EVIDENCE") || {
        RELEASE_STATUS=unavailable
        RELEASE_REASON='the accepted installation has no verifiable digest; run an explicit update'
        return 1
    }
    if [ "$expected" != "$RELEASE_RECORD_ARTIFACT" ]; then
        RELEASE_STATUS=unavailable
        RELEASE_REASON='the accepted artifact no longer matches the release policy; run an explicit update'
        return 1
    fi
    RELEASE_REPAIR_ARTIFACT=$expected
    RELEASE_REPAIR_EVIDENCE="sha256:$digest@$expected"
    RELEASE_REPAIR_DIGEST=$digest
    return 0
}

# Reuse a healthy accepted installation, or repair the bytes its receipt
# proves. A receipt by itself never makes an unhealthy command healthy: the
# repair re-downloads the accepted artifact and re-verifies its digest.
release_reuse_or_repair() {
    local live_ok=$1 live_version=$2
    RELEASE_VERSION=$RELEASE_RECORD_VERSION
    if [ "$live_ok" = 1 ] &&
        release_version_matches "$RELEASE_RECORD_VERSION" "$live_version" "$RELEASE_POLICY"; then
        RELEASE_STATUS=reuse
        return 0
    fi
    release_repair_target || return 0
    RELEASE_STATUS=repair
    RELEASE_ARTIFACT=$RELEASE_REPAIR_ARTIFACT
    RELEASE_EVIDENCE=$RELEASE_REPAIR_EVIDENCE
    return 0
}

# Resolve the version of the row's own provider.
release_resolve_provider() {
    if [ "$RELEASE_ROW_PROVIDER" = none ] || [ "$RELEASE_ROW_CHANNEL_URL" = - ]; then
        return 1
    fi
    case "$RELEASE_ROW_PROVIDER" in
        github-tag|github-listing) release_resolve_github_tag "$RELEASE_ROW_CHANNEL_URL" ;;
        rustup-stable) release_resolve_rustup_stable "$RELEASE_ROW_CHANNEL_URL" ;;
        gitforwindows-tag) release_resolve_gitforwindows_tag "$RELEASE_ROW_CHANNEL_URL" ;;
        magpie-signed) release_resolve_magpie_signed "$RELEASE_ROW_CHANNEL_URL" ;;
        *) return 1 ;;
    esac
}

# The candidate asset and evidence of one resolved version, before download.
release_prepare_candidate() {
    local version=$1 version_asset asset evidence
    if [ "$RELEASE_ROW_PROVIDER" = none ]; then
        RELEASE_STATUS=unavailable
        RELEASE_REASON="no trusted verification source is published for $RELEASE_ROW_COMPONENT"
        return 1
    fi
    case "$RELEASE_ROW_EVIDENCE" in
        ed25519-magpie*)
            if ! release_ed25519_available; then
                RELEASE_STATUS=unavailable
                RELEASE_REASON='the Ed25519 verifier is unavailable on this host'
                return 1
            fi
            ;;
    esac
    version_asset=$(release_asset_version "$version")
    asset=$(release_expand "$RELEASE_ROW_ASSET" "$version_asset" "$version" "$RELEASE_ROW_TOKEN" "")
    evidence=$(release_expand "$RELEASE_ROW_EVIDENCE" "$version_asset" "$version" "$RELEASE_ROW_TOKEN" "$asset")
    case "$asset" in
        https://*) ;;
        *) RELEASE_STATUS=unavailable
            RELEASE_REASON="the $RELEASE_ROW_PROVIDER provider published no asset for this target"
            return 1 ;;
    esac
    RELEASE_VERSION=$version
    RELEASE_ARTIFACT=$asset
    RELEASE_EVIDENCE=$evidence
    RELEASE_EVIDENCE_TEMPLATE=$RELEASE_ROW_EVIDENCE
    RELEASE_TOKEN=$RELEASE_ROW_TOKEN
    RELEASE_PROBE=$RELEASE_ROW_PROBE
    return 0
}

# The policy asset of one version, for adoption and repair. It must be a
# complete HTTPS URL: a version the policy cannot name has no repair source,
# and the adoption then records no digest it could not fetch again.
release_policy_artifact() {
    local component=$1 target=$2 version=$3 asset
    release_row "$component" "$target" || return 1
    asset=$(release_expand "$RELEASE_ROW_ASSET" "$(release_asset_version "$version")" \
        "$version" "$RELEASE_ROW_TOKEN" "")
    case "$asset" in
        https://*) ;;
        *) return 1 ;;
    esac
    case "$asset" in *'{'*) return 1 ;; esac
    printf '%s' "$asset"
}

# The evidence label recorded with an accepted artifact.
release_evidence_label() {
    local kind=$1 digest=$2 origin=${3:-}
    printf '%s:%s' "$kind" "$digest"
    [ -z "$origin" ] || printf '@%s' "$origin"
}

# The digest half of a recorded evidence label. A receipt is device state, so
# the digest is validated before it is used to verify anything: only a
# lowercase 64-hex digest of a digest kind is accepted, never a URL or a
# command.
release_record_digest() {
    local evidence=$1 digest
    case "$evidence" in
        sha256:*) ;;
        *) return 1 ;;
    esac
    digest=${evidence#sha256:}
    digest=${digest%%@*}
    [ "${#digest}" -eq 64 ] || return 1
    case "$digest" in *[!0-9a-f]*) return 1 ;; esac
    printf '%s' "$digest"
}

# Verify a downloaded artifact against a recorded evidence label. Used by
# repair, which re-fetches the accepted artifact rather than resolving a new
# candidate.
release_verify_recorded() {
    local evidence=$1 artifact=$2
    local digest
    digest=$(release_record_digest "$evidence") || return 1
    verify_sha256 "$artifact" "$digest"
}
