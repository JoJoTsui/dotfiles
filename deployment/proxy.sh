# Proxy provisioning for headless hosts. Mihomo comes from the verified
# release policy and the device installation record, the profile comes from
# the host's subscription secret, and the managed scripts under
# ~/.local/share/dotfiles/proxy own routing and supervision.
#
# The temporary deployment instance installs this binary before managed Python
# or Pixi exists, so the path below uses only the cold release primitives and
# Bash 3.2. It is not a second release engine.
# Bash 3.2-compatible.
# shellcheck disable=SC2034 # The release decision globals belong to the caller.

proxy_root() {
    printf '%s' "$HOME/.local/share/mihomo"
}

proxy_script_root() {
    printf '%s' "$HOME/.local/share/dotfiles/proxy"
}

# A managed write is confined to the selected home and to a path whose every
# component below it is not an alias. A scoped update does not run the
# ordinary proxy preflight, so the writer checks its own destination
# immediately before it stages, creates, or renames anything. Reading an
# already-running external proxy stays read-only and never reaches this check.
proxy_assert_managed_path() {
    local path=$1 home=${HOME:-} cursor
    [ -n "$home" ] || fail 'the managed proxy path needs a selected home'
    [ ! -L "$home" ] || fail "the managed proxy home is a symlink: $home"
    case "$path" in
        "$home"/*) ;;
        *) fail "the managed proxy path is outside the selected home: $path" ;;
    esac
    cursor=$path
    while [ "$cursor" != "$home" ]; do
        [ ! -L "$cursor" ] || fail "the managed proxy path is a symlink: $cursor"
        cursor=${cursor%/*}
        [ -n "$cursor" ] || fail "the managed proxy path left the selected home: $path"
    done
}

# The non-failing form of the same check, for cleanup. Teardown must not turn
# a foreign path into an error after the work is done; it simply declines to
# remove anything that is not the private stage this process created.
proxy_managed_path_ok() {
    local path=$1 home=${HOME:-} cursor
    [ -n "$home" ] || return 1
    [ ! -L "$home" ] || return 1
    case "$path" in
        "$home"/*) ;;
        *) return 1 ;;
    esac
    cursor=$path
    while [ "$cursor" != "$home" ]; do
        [ ! -L "$cursor" ] || return 1
        cursor=${cursor%/*}
        [ -n "$cursor" ] || return 1
    done
    return 0
}

# Remove only the private stage this process created. The confinement check
# is repeated at teardown, so a path replaced by a symlink is preserved.
proxy_discard_stage() {
    if [ -n "${DEPLOY_PROXY_STAGE:-}" ]; then
        if proxy_managed_path_ok "$DEPLOY_PROXY_STAGE" &&
            [ -d "$DEPLOY_PROXY_STAGE" ] && [ ! -L "$DEPLOY_PROXY_STAGE" ]; then
            rm -rf "$DEPLOY_PROXY_STAGE"
        fi
        DEPLOY_PROXY_STAGE=""
    fi
}

# A managed path that already exists is data until its type is proven. A
# directory or a link at a managed file path is preserved and reported, never
# written through.
proxy_require_regular_file() {
    local path=$1
    if [ -e "$path" ] || [ -L "$path" ]; then
        [ -f "$path" ] && [ ! -L "$path" ] ||
            fail "the managed proxy path is not a regular file: $path"
    fi
}

# Proxy helpers and Mihomo also write runtime files whose names come from the
# profile. Reject symlinks throughout their owned trees, including leaves and
# dangling links, before an early subscription write or any installer runs.
# DEPLOY_HOME is deliberate: bootstrap has not rebound HOME at preflight.
proxy_validate_destination_tree() {
    local target=$1 entry
    payload_safe_destination "$target"
    # Legacy proxy installers keep versioned release/virtualenv trees under
    # mihomo/releases. The deployment never writes into them, and their Python
    # entry points are normally symlinks. Refuse a linked releases directory
    # itself, but leave its device-owned contents alone.
    if [ "$target" = "$DEPLOY_HOME/.local/share/mihomo/releases" ]; then
        return 0
    fi
    [ -d "$target" ] || return 0
    for entry in "$target"/* "$target"/.[!.]* "$target"/..?*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        proxy_validate_destination_tree "$entry"
    done
}

validate_proxy_destinations() {
    local relative
    for relative in .local/share/mihomo .local/share/dotfiles/proxy .cache/dotfiles/mihomo .cache/dotfiles/proxy-scripts; do
        proxy_validate_destination_tree "$DEPLOY_HOME/$relative"
    done
}

# The canonical release target of this run. The release policy keys the
# component, and the operating system names the platform, so the same target
# selects the policy row, the receipt, and the historical evidence.
proxy_target() {
    release_target
}

proxy_sha256() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    else
        shasum -a 256 "$1" | awk '{print $1}'
    fi
}

# One row of the shared historical evidence table. The table is read here
# rather than through release_adoption_read because a Mihomo reason also
# carries the exact publisher archive URL that a legacy repair may fetch; the
# common reader exposes only the two digests.
proxy_adoption_row() {
    local catalog="${DEPLOY_SOURCE:-}/deployment/release-adoption.tsv" line
    PROXY_ADOPTION_FOUND=false
    PROXY_ADOPTION_VERSION=''
    PROXY_ADOPTION_ARCHIVE=''
    PROXY_ADOPTION_MEMBER=''
    PROXY_ADOPTION_REASON=''
    [ -f "$catalog" ] || return 0
    [ ! -L "$catalog" ] || fail "the historical evidence table is a symlink: $catalog"
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|\#*) continue ;; esac
        release_split "$line"
        [ "$RELEASE_FIELD_COUNT" -eq 6 ] || continue
        [ "${RELEASE_FIELDS[0]}" = "$1" ] || continue
        [ "${RELEASE_FIELDS[1]}" = "$2" ] || continue
        PROXY_ADOPTION_FOUND=true
        PROXY_ADOPTION_VERSION=${RELEASE_FIELDS[2]}
        PROXY_ADOPTION_ARCHIVE=${RELEASE_FIELDS[3]}
        PROXY_ADOPTION_MEMBER=${RELEASE_FIELDS[4]}
        PROXY_ADOPTION_REASON=${RELEASE_FIELDS[5]}
        return 0
    done < "$catalog"
}

# The exact historical publisher URL of one adopted identity. The URL is
# rebuilt from the target and version and must equal the last token of the
# row's reason; a device receipt can never supply its own download location.
# The Linux x86-64 file is the `compatible` build. The newer `-v1` asset is a
# different archive with a different digest, so it never proves or repairs the
# historical installation.
proxy_adoption_url() {
    local target=$1 version=$2 reason=$3 url expected
    url=${reason##* }
    case "$target" in
        linux-x86_64) expected="mihomo-linux-amd64-compatible-v$version.gz" ;;
        linux-aarch64) expected="mihomo-linux-arm64-v$version.gz" ;;
        macos-x86_64) expected="mihomo-darwin-amd64-v$version.gz" ;;
        macos-aarch64) expected="mihomo-darwin-arm64-v$version.gz" ;;
        *) return 1 ;;
    esac
    [ "$url" = "https://github.com/MetaCubeX/mihomo/releases/download/v$version/$expected" ] || return 1
    printf '%s' "$url"
}

# A publication writes a small journal before it links the accepted bytes and
# renames the candidate into place. The journal names the previous bytes, the
# candidate bytes, and the one backup path this transaction created. Recovery
# consumes a backup only when that journal, the receipt (or the historical
# adoption row), and the backup's own digest all agree: a matching digest
# alone never proves that a backup-like device file belongs to the deployment.
proxy_publication_leaf_valid() {
    case "$1" in
        ''|*[!0-9a-f]*) return 1 ;;
    esac
    [ "${#1}" -eq 64 ]
}

proxy_resolve_publication() {
    local binary=$1 journal=$2 dir=${1%/*} key value previous='' candidate='' backup=''
    local suffix expected_backup live_digest=''
    while IFS='=' read -r key value; do
        case "$key" in
            previous)
                [ -z "$previous" ] || fail "invalid Mihomo publication journal: $journal"
                previous=$value ;;
            candidate)
                [ -z "$candidate" ] || fail "invalid Mihomo publication journal: $journal"
                candidate=$value ;;
            backup)
                [ -z "$backup" ] || fail "invalid Mihomo publication journal: $journal"
                backup=$value ;;
            '') continue ;;
            *) fail "invalid Mihomo publication journal: $journal" ;;
        esac
    done < "$journal"
    proxy_publication_leaf_valid "$previous" ||
        fail "invalid Mihomo publication journal: $journal"
    proxy_publication_leaf_valid "$candidate" ||
        fail "invalid Mihomo publication journal: $journal"
    suffix=${journal##*.mihomo-publish.}
    [ "$suffix" != "$journal" ] && [ -n "$suffix" ] ||
        fail "invalid Mihomo publication journal name: $journal"
    expected_backup="$dir/.mihomo-previous.$suffix"
    [ "$backup" = "$expected_backup" ] ||
        fail "the Mihomo publication journal names an unexpected backup: $journal"
    proxy_managed_path_ok "$backup" ||
        fail "the Mihomo publication backup is outside the selected home: $backup"
    release_record_read mihomo "$(release_target)" || return 1
    if $RELEASE_RECORD_FOUND && [ "$RELEASE_RECORD_LEAF" = "$candidate" ]; then
        # The candidate was accepted before the interruption. The live path is
        # the accepted generation; only the private leftovers remain.
        rm -f "$backup" "$journal"
        return 0
    fi
    if $RELEASE_RECORD_FOUND; then
        [ "$RELEASE_RECORD_LEAF" = "$previous" ] ||
            fail "an interrupted Mihomo publication does not match the accepted record: $journal"
    else
        proxy_adoption_row mihomo "$(release_target)"
        $PROXY_ADOPTION_FOUND && [ "$PROXY_ADOPTION_MEMBER" = "$previous" ] ||
            fail "an interrupted Mihomo publication has no proven previous generation: $journal"
    fi
    if [ -e "$backup" ] || [ -L "$backup" ]; then
        [ -f "$backup" ] && [ ! -L "$backup" ] ||
            fail "the Mihomo publication backup is not a regular file: $backup"
        [ "$(release_sha256 "$backup" 2>/dev/null)" = "$previous" ] ||
            fail "the Mihomo publication backup does not match its journal: $backup"
        if [ -e "$binary" ] || [ -L "$binary" ]; then
            [ -f "$binary" ] && [ ! -L "$binary" ] ||
                fail "the managed Mihomo path is not a regular file: $binary"
        fi
        mv "$backup" "$binary" ||
            fail "cannot restore the accepted Mihomo binary from $backup"
        rm -f "$journal"
        return 0
    fi
    # The transaction may have stopped before the hardlink. If an unaccepted
    # candidate occupies the managed path, there is nothing to restore from;
    # preserve it and report instead of guessing.
    if [ -e "$binary" ] || [ -L "$binary" ]; then
        [ -f "$binary" ] && [ ! -L "$binary" ] &&
            [ "$(release_sha256 "$binary" 2>/dev/null)" = "$previous" ] ||
            fail "an interrupted Mihomo publication has no verified backup: $journal"
    fi
    rm -f "$journal"
    return 0
}

# Recover every interrupted publication before the live bytes are believed.
# This runs even when the managed path exists: that entry may be an unaccepted
# candidate, and the journal's verified previous bytes are the fallback.
proxy_recover_publication() {
    local binary=$1 dir=${1%/*} journal
    for journal in "$dir"/.mihomo-publish.*; do
        [ -f "$journal" ] && [ ! -L "$journal" ] || continue
        proxy_resolve_publication "$binary" "$journal" || return 1
    done
    return 0
}

# The version a proven executable reports. It is called only after the file's
# digest proved what it is, never on an unknown device file.
proxy_probe_version() {
    local binary=$1 output version
    output=$("$binary" -v 2>/dev/null) || return 1
    version=$(printf '%s\n' "$output" | awk '
        { for (i = 1; i <= NF; i++) if ($i ~ /^v[0-9]+(\.[0-9]+)*$/) { sub(/^v/, "", $i); print $i; exit } }')
    [ -n "$version" ] || return 1
    case "$version" in *[!0-9.]*) return 1 ;; esac
    printf '%s' "$version"
}

proxy_cache_path() {
    local target=$1 version=$2
    printf '%s/dotfiles/mihomo/mihomo-%s-%s.gz' "${XDG_CACHE_HOME:-$HOME/.cache}" "$version" "$target"
}

# The local archive that carries exactly the expected publisher digest. A
# cached archive is reused without a request, so an accepted repair is offline
# when the bytes are still present; otherwise the exact artifact is fetched
# and proven before it is retained.
proxy_archive() {
    local target=$1 version=$2 artifact=$3 digest=$4 cache part
    [ "${#digest}" -eq 64 ] || return 1
    case "$digest" in *[!0-9a-f]*) return 1 ;; esac
    cache=$(proxy_cache_path "$target" "$version")
    # The cache path is confined and proven to be a regular file before its
    # bytes are read or hashed, not only before a write.
    proxy_assert_managed_path "$cache"
    [ ! -L "$cache" ] || fail "the managed proxy cache is a symlink: $cache"
    [ ! -d "$cache" ] || fail "the managed proxy cache is a directory: $cache"
    if [ -s "$cache" ] &&
        [ "$(release_sha256 "$cache" 2>/dev/null)" = "$digest" ]; then
        printf '%s' "$cache"
        return 0
    fi
    mkdir -p "${cache%/*}" || return 1
    proxy_assert_managed_path "$cache"
    part=$(mktemp "${cache%/*}/.mihomo-archive.XXXXXX") || return 1
    release_download "$artifact" "$part" || { rm -f "$part"; return 1; }
    if [ "$(release_sha256 "$part" 2>/dev/null)" != "$digest" ]; then
        rm -f "$part"
        fail "mihomo digest mismatch: $target"
    fi
    mv "$part" "$cache" || { rm -f "$part"; return 1; }
    printf '%s' "$cache"
}

proxy_extract_binary() {
    local archive=$1 destination=$2
    gzip -dc "$archive" > "$destination" || return 1
    chmod 750 "$destination" || return 1
}

# Stage and probe beside the destination. The destination is not touched until
# the staged bytes answer the release policy's probe. The same-directory staging
# is what lets the publication below be one rename on one filesystem.
proxy_stage_binary() {
    local source=$1 version=$2 dir staged probe
    [ -f "$source" ] && [ ! -L "$source" ] || return 1
    dir=$(proxy_root)/bin
    proxy_assert_managed_path "$dir/mihomo"
    mkdir -p "$dir" || return 1
    proxy_assert_managed_path "$dir"
    staged=$(mktemp "$dir/.mihomo-new.XXXXXX") || return 1
    if ! cp "$source" "$staged" || ! chmod 750 "$staged"; then
        rm -f "$staged"
        return 1
    fi
    probe=$("$staged" -v 2>/dev/null) || { rm -f "$staged"; return 1; }
    if ! release_probe_matches "$version" "$probe" 'v{version}'; then
        rm -f "$staged"
        return 1
    fi
    printf '%s' "$staged"
}

# The publication seam. Unix publishes one regular executable with a staged
# copy in the destination directory and a rename; the previous executable is
# kept until the receipt is written and is restored when publication or the
# record fails. A native adapter publishes its own executable bytes with the
# same backup/receipt shape and its own atomic move.
proxy_publish_binary() {
    local staged=$1 binary=$2 version=$3 provider=$4 artifact=$5 evidence=$6 probe=$7 leaf=$8
    local dir=${2%/*} previous_leaf='' journal='' backup=''
    [ -f "$staged" ] && [ ! -L "$staged" ] || return 1
    proxy_assert_managed_path "$binary"
    release_require_regular_destination "$binary" "$HOME"
    if [ -e "$binary" ] || [ -L "$binary" ]; then
        [ -f "$binary" ] && [ ! -L "$binary" ] || return 1
        previous_leaf=$(release_sha256 "$binary" 2>/dev/null) || return 1
        # The accepted bytes are hardlinked, not moved: the live path keeps
        # serving until the candidate is renamed over it, and the backup is a
        # second name for the same inode. A rename then publishes atomically.
        journal=$(mktemp "$dir/.mihomo-publish.XXXXXX") || return 1
        backup="$dir/.mihomo-previous.${journal##*.mihomo-publish.}"
        {
            printf 'previous=%s\n' "$previous_leaf"
            printf 'candidate=%s\n' "$leaf"
            printf 'backup=%s\n' "$backup"
        } > "$journal" || { rm -f "$staged" "$journal"; return 1; }
        chmod 600 "$journal" 2>/dev/null || true
        if ! ln "$binary" "$backup"; then
            rm -f "$staged" "$journal"
            return 1
        fi
    fi
    if ! mv "$staged" "$binary"; then
        rm -f "$staged"
        [ -z "$backup" ] || rm -f "$backup"
        [ -z "$journal" ] || rm -f "$journal"
        return 1
    fi
    if ! ( release_accept mihomo "$provider" "$(release_target)" "$version" \
        "$artifact" "$evidence" "$probe" "$leaf" ); then
        if [ -n "$backup" ]; then
            # Restore the accepted bytes. A failure here leaves the journal and
            # backup for the next run's recovery instead of discarding them.
            mv "$backup" "$binary" || return 1
        else
            rm -f "$binary"
        fi
        [ -z "$journal" ] || rm -f "$journal"
        return 1
    fi
    [ -z "$backup" ] || rm -f "$backup"
    [ -z "$journal" ] || rm -f "$journal"
    return 0
}
# A pre-record installation keeps its historical artifact. The common repair
# refuses an artifact the current policy no longer names, so this finite
# trusted exception restores the exact URL the historical row records, and
# only when the target, version, archive digest, member digest, and receipt
# all agree. A device receipt never names an arbitrary URL.
proxy_plan_legacy_repair() {
    local target=$1 url
    [ "$RELEASE_STATUS" = unavailable ] || return 0
    [ "${RELEASE_RECORD_FOUND:-false}" = true ] || return 0
    [ "${RELEASE_RECORD_PROVIDER:-}" = adopted ] || return 0
    proxy_adoption_row mihomo "$target"
    $PROXY_ADOPTION_FOUND || return 0
    [ "$PROXY_ADOPTION_VERSION" = "$RELEASE_RECORD_VERSION" ] || return 0
    [ -n "$RELEASE_RECORD_LEAF" ] || return 0
    [ "$RELEASE_RECORD_LEAF" = "$PROXY_ADOPTION_MEMBER" ] || return 0
    url=$(proxy_adoption_url "$target" "$PROXY_ADOPTION_VERSION" "$PROXY_ADOPTION_REASON") || return 0
    case "$RELEASE_RECORD_EVIDENCE" in
        "sha256:$PROXY_ADOPTION_ARCHIVE@$url") ;;
        *) return 0 ;;
    esac
    RELEASE_STATUS=repair
    RELEASE_VERSION=$RELEASE_RECORD_VERSION
    RELEASE_ARTIFACT=$url
    RELEASE_EVIDENCE="sha256:$PROXY_ADOPTION_ARCHIVE@$url"
    RELEASE_PROBE="v$RELEASE_RECORD_VERSION"
    RELEASE_REASON='the accepted installation keeps its historical artifact'
    return 0
}

proxy_accepted_member() {
    local target=$1 version=$2
    release_record_read mihomo "$target"
    if $RELEASE_RECORD_FOUND && [ "$RELEASE_RECORD_VERSION" = "$version" ] &&
        [ -n "$RELEASE_RECORD_LEAF" ]; then
        printf '%s' "$RELEASE_RECORD_LEAF"
        return 0
    fi
    proxy_adoption_row mihomo "$target"
    if $PROXY_ADOPTION_FOUND && [ "$PROXY_ADOPTION_VERSION" = "$version" ]; then
        printf '%s' "$PROXY_ADOPTION_MEMBER"
    fi
    return 0
}

# Resolve or repair the one managed Mihomo binary. `ordinary` is the route
# and profile consumer: it reuses, repairs, or cold-installs the accepted
# policy and never advances an accepted release. `selected` is the named
# install stage, and only that stage may honor an explicit release update.
# The temporary deployment route always calls the ordinary form, so a selected
# Mihomo transaction never preinstalls itself through its own proxy stage.
install_proxy_binary() {
    local mode=${1:-ordinary}
    local saved_update=${RELEASE_UPDATE:-}
    local root target binary occupied=0 live_ok=0 live_proven=0 observed='' digest=''
    local scratch archive member staged version_asset
    PROXY_INSTALL_ERROR=''
    case "$mode" in
        ordinary|selected) ;;
        *) PROXY_INSTALL_ERROR="unknown Mihomo installation mode: $mode"; return 1 ;;
    esac
    root=$(proxy_root)
    target=$(proxy_target) || {
        PROXY_INSTALL_ERROR="no release target for ${DEPLOY_PLATFORM:-this platform}"
        return 1
    }
    binary="$root/bin/mihomo"
    proxy_assert_managed_path "$binary"
    release_require_regular_destination "$binary" "$HOME"
    if ! proxy_recover_publication "$binary"; then
        PROXY_INSTALL_ERROR="cannot resolve an interrupted mihomo publication at $binary"
        return 1
    fi
    # The file is hashed before it runs. A device file at the managed path is
    # data until its bytes prove the recorded or historical installation.
    if [ -e "$binary" ] || [ -L "$binary" ]; then
        occupied=1
        if [ -x "$binary" ] && [ ! -L "$binary" ]; then
            digest=$(release_sha256 "$binary" 2>/dev/null) || digest=''
            release_record_read mihomo "$target"
            if $RELEASE_RECORD_FOUND; then
                if [ -n "$RELEASE_RECORD_LEAF" ] && [ "$digest" = "$RELEASE_RECORD_LEAF" ]; then
                    live_proven=1
                fi
            else
                release_adoption_read mihomo "$target"
                if $RELEASE_ADOPTION_FOUND && [ "$digest" = "$RELEASE_ADOPTION_DIGEST" ]; then
                    live_proven=1
                fi
            fi
            if [ "$live_proven" = 1 ]; then
                observed=$(proxy_probe_version "$binary" 2>/dev/null) || observed=''
                [ -z "$observed" ] || live_ok=1
            fi
        fi
    fi
    if [ "$mode" = selected ]; then
        release_plan mihomo "$live_ok" "$observed" "$live_proven" "$occupied"
    else
        # The route consumer sees the accepted identity only. Restore the
        # caller's flag immediately: no profile or route state reads it.
        RELEASE_UPDATE=''
        release_plan mihomo "$live_ok" "$observed" "$live_proven" "$occupied"
        RELEASE_UPDATE=$saved_update
    fi
    proxy_plan_legacy_repair "$target"
    case "$RELEASE_STATUS" in
        reuse)
            printf 'dotfiles: mihomo: reusing the accepted installation %s\n' "$RELEASE_VERSION"
            [ -z "$RELEASE_REASON" ] || printf 'dotfiles: mihomo: %s\n' "$RELEASE_REASON"
            return 0
            ;;
        adopt)
            proxy_adoption_row mihomo "$target"
            $PROXY_ADOPTION_FOUND ||
                fail "the historical evidence table does not prove the managed mihomo $RELEASE_VERSION"
            [ "$PROXY_ADOPTION_VERSION" = "$RELEASE_VERSION" ] ||
                fail "the historical evidence does not prove the managed mihomo $RELEASE_VERSION"
            [ "$(release_sha256 "$binary" 2>/dev/null)" = "$PROXY_ADOPTION_MEMBER" ] ||
                fail 'the managed mihomo bytes do not match their historical installation'
            archive=$(proxy_adoption_url "$target" "$RELEASE_VERSION" "$PROXY_ADOPTION_REASON") ||
                fail 'the historical evidence names no constrained Mihomo archive URL'
            release_accept mihomo adopted "$target" "$RELEASE_VERSION" "$archive" \
                "$(release_evidence_label sha256 "$PROXY_ADOPTION_ARCHIVE" "$archive")" \
                "v$RELEASE_VERSION" "$PROXY_ADOPTION_MEMBER" ||
                fail 'cannot record the adopted mihomo installation'
            printf 'dotfiles: mihomo: adopted the proven managed installation %s\n' "$RELEASE_VERSION"
            return 0
            ;;
        repair)
            digest=$(release_record_digest "$RELEASE_EVIDENCE") ||
                fail 'the accepted Mihomo evidence is not a SHA-256 digest'
            member=$(proxy_accepted_member "$target" "$RELEASE_VERSION")
            scratch=$(mktemp -d "${TMPDIR:-/tmp}/mihomo.XXXXXX") || {
                PROXY_INSTALL_ERROR='cannot create a Mihomo scratch directory'
                return 1
            }
            archive=$(proxy_archive "$target" "$RELEASE_VERSION" "$RELEASE_ARTIFACT" "$digest") || {
                rm -rf "$scratch"
                PROXY_INSTALL_ERROR="the accepted mihomo $RELEASE_VERSION bytes are unavailable; run --release-update mihomo"
                return 1
            }
            proxy_extract_binary "$archive" "$scratch/mihomo" || {
                rm -rf "$scratch"
                PROXY_INSTALL_ERROR="cannot decompress mihomo $RELEASE_VERSION"
                return 1
            }
            if [ -n "$member" ] && [ "$(release_sha256 "$scratch/mihomo")" != "$member" ]; then
                rm -rf "$scratch"
                fail "the mihomo $RELEASE_VERSION member does not match the accepted installation"
            fi
            staged=$(proxy_stage_binary "$scratch/mihomo" "$RELEASE_VERSION") || {
                rm -rf "$scratch"
                PROXY_INSTALL_ERROR="cannot stage the accepted mihomo $RELEASE_VERSION binary"
                return 1
            }
            member=$(release_sha256 "$scratch/mihomo")
            rm -rf "$scratch"
            proxy_publish_binary "$staged" "$binary" "$RELEASE_VERSION" "$RELEASE_RECORD_PROVIDER" \
                "$RELEASE_ARTIFACT" "$RELEASE_EVIDENCE" "v$RELEASE_VERSION" "$member" ||
                fail "cannot repair mihomo $RELEASE_VERSION; the previous installation is preserved"
            printf 'dotfiles: mihomo: repaired the accepted installation %s\n' "$RELEASE_VERSION"
            return 0
            ;;
        cold|update)
            scratch=$(mktemp -d "${TMPDIR:-/tmp}/mihomo.XXXXXX") || {
                PROXY_INSTALL_ERROR='cannot create a Mihomo scratch directory'
                return 1
            }
            # The release decision resolves the provider inside a command
            # substitution, so the tag that binds the publisher listing does
            # not survive into this shell. Resolve it once more here, in the
            # parent, and require the channel to still name the selected
            # version before any listing digest is trusted. A common resolver
            # that keeps its tag would remove this second lookup.
            if [ "$RELEASE_PROVIDER" = github-listing ]; then
                if ! release_resolve_github_tag "$RELEASE_ROW_CHANNEL_URL" > "$scratch/tag"; then
                    rm -rf "$scratch"
                    PROXY_INSTALL_ERROR="cannot bind mihomo $RELEASE_VERSION to its publisher listing"
                    return 1
                fi
                tag_version=$(cat "$scratch/tag")
                if [ "$tag_version" != "$RELEASE_VERSION" ]; then
                    rm -rf "$scratch"
                    PROXY_INSTALL_ERROR="the mihomo channel moved from $RELEASE_VERSION to $tag_version; the accepted installation is preserved"
                    return 1
                fi
            fi
            version_asset=$(release_asset_version "$RELEASE_VERSION")
            digest=$(release_evidence_digest "$RELEASE_EVIDENCE_TEMPLATE" "$version_asset" \
                "$RELEASE_VERSION" "$RELEASE_TOKEN" "$RELEASE_ARTIFACT") || {
                rm -rf "$scratch"
                PROXY_INSTALL_ERROR="cannot verify a mihomo $RELEASE_VERSION release"
                return 1
            }
            archive=$(proxy_archive "$target" "$RELEASE_VERSION" "$RELEASE_ARTIFACT" "$digest") || {
                rm -rf "$scratch"
                PROXY_INSTALL_ERROR="cannot fetch a verified mihomo $RELEASE_VERSION archive"
                return 1
            }
            proxy_extract_binary "$archive" "$scratch/mihomo" || {
                rm -rf "$scratch"
                PROXY_INSTALL_ERROR="cannot decompress mihomo $RELEASE_VERSION"
                return 1
            }
            staged=$(proxy_stage_binary "$scratch/mihomo" "$RELEASE_VERSION") || {
                rm -rf "$scratch"
                PROXY_INSTALL_ERROR="cannot stage the verified mihomo $RELEASE_VERSION binary; it did not report that version"
                return 1
            }
            member=$(release_sha256 "$scratch/mihomo") || {
                rm -rf "$scratch"
                PROXY_INSTALL_ERROR='cannot read the extracted Mihomo member'
                return 1
            }
            rm -rf "$scratch"
            proxy_publish_binary "$staged" "$binary" "$RELEASE_VERSION" "$RELEASE_PROVIDER" \
                "$RELEASE_ARTIFACT" \
                "$(release_evidence_label sha256 "$digest" "$RELEASE_ARTIFACT")" \
                "v$RELEASE_VERSION" "$member" ||
                fail "cannot install mihomo $RELEASE_VERSION; the previous installation is preserved"
            printf 'dotfiles: mihomo: accepted %s (%s)\n' "$RELEASE_VERSION" "$RELEASE_PROVIDER"
            return 0
            ;;
        *)
            PROXY_INSTALL_ERROR=${RELEASE_REASON:-no qualifying Mihomo release}
            return 1
            ;;
    esac
}

refresh_proxy_profile() {
    local root catalog legacy source script script_dir profile validator name use_catalog=false
    root=$(proxy_root)
    catalog="$root/subscriptions.tsv"
    legacy="$root/subscription-url"
    script="$(proxy_script_root)/scripts/refresh-profile.sh"
    script_dir=${script%/*}
    profile="$root/profiles/config.yaml"
    validator="$root/bin/mihomo"
    # Prefer a runtime catalog. A source catalog is read only as source data;
    # the refresh materializes its private runtime copy before downloading.
    if [ ! -e "$catalog" ] && [ ! -L "$catalog" ] && source=$(deploy_proxy_catalog_source); then
        catalog=$source
        use_catalog=true
    elif [ -e "$catalog" ] || [ -L "$catalog" ]; then
        use_catalog=true
    fi
    if $use_catalog; then
        if [ "$catalog" = "$root/subscriptions.tsv" ]; then
            proxy_assert_managed_path "$catalog"
        fi
        proxy_require_regular_file "$catalog"
        [ -r "$catalog" ] || fail "proxy subscription catalog is missing: $catalog"
        case "$(head -c 32 "$catalog" 2>/dev/null)" in
            REPLACE_ME*) fail "proxy subscription catalog is still REPLACE_ME: $catalog" ;;
        esac
    else
        proxy_assert_managed_path "$legacy"
        proxy_require_regular_file "$legacy"
        [ -r "$legacy" ] || fail "proxy subscription URL is missing: $legacy (set MIHOMO_SUBSCRIPTION_URL at init)"
        case "$(head -c 32 "$legacy" 2>/dev/null)" in
            REPLACE_ME*) fail "proxy subscription URL is still REPLACE_ME: $legacy" ;;
        esac
    fi
    proxy_assert_managed_path "$profile"
    proxy_require_regular_file "$profile"
    # The merge transform is required whenever a catalog is selected. Legacy
    # single-URL refresh keeps its original two-transform contract.
    for name in refresh-profile.sh restrict-proxy-groups.py apply-us-routing-policy.py; do
        proxy_assert_managed_path "$script_dir/$name"
        [ -f "$script_dir/$name" ] && [ ! -L "$script_dir/$name" ] &&
            [ -x "$script_dir/$name" ] ||
            fail "the managed proxy script is not a regular executable: $script_dir/$name"
    done
    if $use_catalog; then
        proxy_assert_managed_path "$script_dir/merge-subscriptions.py"
        [ -f "$script_dir/merge-subscriptions.py" ] && [ ! -L "$script_dir/merge-subscriptions.py" ] &&
            [ -x "$script_dir/merge-subscriptions.py" ] ||
            fail "the managed proxy script is not a regular executable: $script_dir/merge-subscriptions.py"
    fi
    proxy_assert_managed_path "$validator"
    [ -f "$validator" ] && [ ! -L "$validator" ] && [ -x "$validator" ] ||
        fail "the managed Mihomo validator is not a regular executable: $validator"
    if $use_catalog; then
        INSTALL_ROOT="$root" PROFILE_PATH="$profile" \
            SUBSCRIPTION_CATALOG_FILE="$catalog" \
            MIHOMO_VALIDATOR="$validator" "$script"
    else
        INSTALL_ROOT="$root" PROFILE_PATH="$profile" \
            SUBSCRIPTION_URL_FILE="$legacy" \
            MIHOMO_VALIDATOR="$validator" "$script"
    fi
}

# The deployment proxy is a process, not a service. It serves the downloads
# this run needs and stops when the run ends; the long-standing Mihomo
# service and any proxy client the user already runs are left alone.
DEPLOY_PROXY_URL=""
DEPLOY_PROXY_PID=""
DEPLOY_PROXY_STAGE=""
DEPLOY_PROXY_SCRIPTS=""
DEPLOY_PROXY_SCRIPTS_RESOLVED=false
DEPLOY_PROXY_PORT=""
DEPLOY_PROXY_PORTS="${DEPLOY_PROXY_PORTS:-7890 7891 7892 7893 7894}"
DEPLOY_PROXY_CONTROLLER_PORTS="${DEPLOY_PROXY_CONTROLLER_PORTS:-9091 9092 9093 9094 9095}"

# A filtered WSL loopback port can wait minutes for TCP retries. Give a
# local listener one second where coreutils is available, including WSL.
deploy_proxy_port_free() {
    if command -v timeout >/dev/null 2>&1; then
        ! BASH_ENV='' timeout 1 "$BASH" --noprofile --norc -c "exec 3<>/dev/tcp/127.0.0.1/\$1" _ "$1" >/dev/null 2>&1
    else
        ! (exec 3<>"/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1
    fi
}

# A listener is reusable only when it can carry an HTTPS request as a proxy.
# Disable inherited bypass rules so a direct request cannot validate the port.
deploy_proxy_answers() {
    local status
    status=$(curl --fail --silent --show-error --proxy "http://127.0.0.1:$1" \
        --noproxy '' --connect-timeout 2 --max-time 5 --output /dev/null \
        --write-out '%{http_code}' https://www.gstatic.com/generate_204 2>/dev/null) || return 1
    [ "$status" = 204 ]
}

# A proxy client the user already runs (Clash Verge, a Mihomo core) owns the
# usual port. The deployment takes another one instead of fighting for it.
deploy_proxy_client_running() {
    pgrep -f 'Clash Verge' >/dev/null 2>&1 && return 0
    pgrep -x 'verge-mihomo' >/dev/null 2>&1 && return 0
    pgrep -x 'mihomo' >/dev/null 2>&1 && return 0
    return 1
}

# The first free port of a list.
deploy_proxy_first_free() {
    local port
    for port in "$@"; do
        if deploy_proxy_port_free "$port"; then
            printf '%s' "$port"
            return 0
        fi
    done
    return 1
}

# The deployment instance takes a port of its own. A proxy client that is
# running may claim the usual port at any moment, so the deployment leaves
# that one alone and takes the next free port.
deploy_proxy_choose_port() {
    local port first=true
    for port in $DEPLOY_PROXY_PORTS; do
        if $first && deploy_proxy_client_running; then
            first=false
            continue
        fi
        first=false
        if deploy_proxy_port_free "$port"; then
            printf '%s' "$port"
            return 0
        fi
    done
    return 1
}

# The instance configures itself through its own controller port, so it never
# talks to a proxy client or the long-standing service.
deploy_proxy_choose_controller() {
    # shellcheck disable=SC2086 # The port list is split into words on purpose.
    deploy_proxy_first_free $DEPLOY_PROXY_CONTROLLER_PORTS
}

# The decision is reported once: the proxy is consulted by several steps.
deploy_proxy_report() {
    [ -z "${DEPLOY_PROXY_REPORTED:-}" ] || return 0
    DEPLOY_PROXY_REPORTED=1
    printf 'dotfiles: %s\n' "$*"
}

# The optional ordered catalog is device data, never rendered source state.
# Tests and portable checkouts can point this at another regular file; a
# nonexistent explicit path disables source-catalog discovery.
deploy_proxy_catalog_source() {
    local source=${DEPLOY_PROXY_CATALOG_SOURCE:-}
    if [ -z "$source" ]; then
        # The checkout catalog is device data for the real account home. A
        # simulated home, rehearsal projection, or test fixture must not read
        # the host's subscription secrets implicitly; it can still name its own
        # catalog through DEPLOY_PROXY_CATALOG_SOURCE or the runtime file.
        command -v installer_real_account_home >/dev/null 2>&1 || return 1
        installer_real_account_home || return 1
        source="$DEPLOY_SOURCE/dot_local/share/dotfiles/proxy/secrets/subscriptions.tsv"
    fi
    [ -f "$source" ] && [ ! -L "$source" ] && [ -s "$source" ] || return 1
    case "$(head -c 32 "$source" 2>/dev/null)" in
        REPLACE_ME*) return 1 ;;
    esac
    printf '%s' "$source"
}

# Copy a secret through an exclusive mode-0600 file beside its destination.
# No predictable .part path is overwritten and no URL is printed.
deploy_proxy_copy_secret() {
    local source=$1 secret=$2 staged
    proxy_assert_managed_path "$secret"
    proxy_require_regular_file "$secret"
    staged=$(mktemp "${secret%/*}/.${secret##*/}.XXXXXX") ||
        fail "cannot stage the proxy subscription secret: $secret"
    proxy_assert_managed_path "$staged"
    [ -f "$staged" ] && [ ! -L "$staged" ] || {
        fail "the staged proxy subscription secret is not a regular file: $staged"
    }
    chmod 600 "$staged" || {
        rm -f "$staged"
        fail "cannot protect the proxy subscription secret: $secret"
    }
    cp "$source" "$staged" || {
        rm -f "$staged"
        fail "cannot copy the proxy subscription secret: $secret"
    }
    chmod 600 "$staged"
    mv "$staged" "$secret" || {
        rm -f "$staged"
        fail "cannot publish the proxy subscription secret: $secret"
    }
}

# Prefer the ordered catalog, retain the legacy single URL as a compatibility
# fallback, and materialize either only inside the selected home.
deploy_proxy_subscription() {
    local root catalog legacy source staged
    root=$(proxy_root)
    catalog="$root/subscriptions.tsv"
    legacy="$root/subscription-url"
    if [ -e "$catalog" ] || [ -L "$catalog" ]; then
        proxy_assert_managed_path "$catalog"
        proxy_require_regular_file "$catalog"
    elif source=$(deploy_proxy_catalog_source); then
        proxy_assert_managed_path "$root/proxy-root"
        mkdir -p "$root" || fail "cannot create the managed proxy root: $root"
        [ -d "$root" ] && [ ! -L "$root" ] || fail "the managed proxy root is not a directory: $root"
        deploy_proxy_copy_secret "$source" "$catalog"
    fi
    if [ -s "$catalog" ]; then
        printf '%s' "$catalog"
        return 0
    fi

    if [ -e "$legacy" ] || [ -L "$legacy" ]; then
        proxy_assert_managed_path "$legacy"
        proxy_require_regular_file "$legacy"
    elif [ -n "${MIHOMO_SUBSCRIPTION_URL:-}" ]; then
        proxy_assert_managed_path "$root/proxy-root"
        mkdir -p "$root" || fail "cannot create the managed proxy root: $root"
        [ -d "$root" ] && [ ! -L "$root" ] || fail "the managed proxy root is not a directory: $root"
        proxy_assert_managed_path "$legacy"
        staged=$(mktemp "$root/.subscription-url.XXXXXX") ||
            fail "cannot stage the proxy subscription URL: $legacy"
        proxy_assert_managed_path "$staged"
        [ -f "$staged" ] && [ ! -L "$staged" ] || {
            fail "the staged proxy subscription URL is not a regular file: $staged"
        }
        chmod 600 "$staged" || {
            rm -f "$staged"
            fail "cannot protect the proxy subscription URL: $legacy"
        }
        printf '%s\n' "$MIHOMO_SUBSCRIPTION_URL" > "$staged" || {
            rm -f "$staged"
            fail "cannot write the proxy subscription URL: $legacy"
        }
        chmod 600 "$staged"
        mv "$staged" "$legacy" || {
            rm -f "$staged"
            fail "cannot publish the proxy subscription URL: $legacy"
        }
    fi
    [ -s "$legacy" ] || return 1
    case "$(head -c 32 "$legacy" 2>/dev/null)" in
        REPLACE_ME*) return 1 ;;
    esac
    printf '%s' "$legacy"
}

# The scripts that own the profile: the managed copy when the source is
# applied, the repository copy before that.
deploy_proxy_scripts() {
    local managed="$HOME/.local/share/dotfiles/proxy/scripts"
    local repo="$DEPLOY_SOURCE/dot_local/share/dotfiles/proxy" cache stage source name
    # Resolve the chosen directory once per process. The caller that starts
    # the instance and the profile builder then share one private stage, so
    # teardown cannot orphan the first one.
    if [ "$DEPLOY_PROXY_SCRIPTS_RESOLVED" = true ]; then
        return 0
    fi
    if [ -x "$managed/refresh-profile.sh" ]; then
        # An executable is selected only after it is proven to be a regular
        # file of this home. A managed path replaced by an alias outside the
        # home is refused before this process executes anything from it.
        for name in refresh-profile.sh restrict-proxy-groups.py \
            apply-us-routing-policy.py configure-mihomo.py; do
            proxy_assert_managed_path "$managed/$name"
            [ -f "$managed/$name" ] && [ ! -L "$managed/$name" ] && [ -x "$managed/$name" ] ||
                fail "the managed proxy script is not a regular executable: $managed/$name"
        done
        DEPLOY_PROXY_SCRIPTS=$managed
        DEPLOY_PROXY_SCRIPTS_RESOLVED=true
        return 0
    fi
    [ -f "$repo/scripts/executable_refresh-profile.sh" ] || return 1
    cache="${XDG_CACHE_HOME:-$HOME/.cache}"
    # A previous attempt in this process may have left a partial stage. It is
    # discarded before a new exclusive one is made, so only one can exist.
    proxy_discard_stage
    proxy_assert_managed_path "$cache/dotfiles/proxy-scripts.stage"
    mkdir -p "$cache/dotfiles" || return 1
    stage=$(mktemp -d "$cache/dotfiles/proxy-scripts.XXXXXX") || return 1
    if ! proxy_managed_path_ok "$stage"; then
        DEPLOY_PROXY_STAGE=""
        return 1
    fi
    DEPLOY_PROXY_STAGE=$stage
    proxy_validate_destination_tree "$stage"
    mkdir -p "$stage/scripts" "$stage/config"
    for source in "$repo/scripts"/executable_*; do
        [ -f "$source" ] && [ ! -L "$source" ] || return 1
        name=${source##*/}
        name=${name#executable_}
        cp "$source" "$stage/scripts/$name" || return 1
        chmod 755 "$stage/scripts/$name" || return 1
    done
    [ -f "$repo/config/startup.env" ] && [ ! -L "$repo/config/startup.env" ] || return 1
    cp "$repo/config/startup.env" "$stage/config/startup.env" || return 1
    for name in refresh-profile.sh restrict-proxy-groups.py \
        apply-us-routing-policy.py configure-mihomo.py; do
        [ -f "$stage/scripts/$name" ] && [ ! -L "$stage/scripts/$name" ] &&
            [ -x "$stage/scripts/$name" ] || return 1
    done
    DEPLOY_PROXY_SCRIPTS="$stage/scripts"
    DEPLOY_PROXY_SCRIPTS_RESOLVED=true
}

# The temporary deployment instance only routes deployment traffic through the
# selected region node. Strip rulesets, GeoIP/GeoSite rules, and the geodata DNS
# fallback so a fresh home starts without downloading provider/geodata files;
# MATCH,GLOBAL keeps every request on that node.
proxy_trim_deployment_profile() {
    local profile=$1
    python3 - "$profile" <<'PY' || return 1
import re
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as handle:
    text = handle.read()
for section in ("rule-providers", "rules", "dns"):
    text = re.sub(rf"(?m)^{section}:\n(?:(?:[ \t][^\n]*|)\n)*", "", text)
text = text.rstrip("\n") + "\n"
text += (
    "dns:\n"
    "  enable: true\n"
    "  ipv6: false\n"
    "  enhanced-mode: fake-ip\n"
    "  nameserver: [223.5.5.5, 119.29.29.29]\n"
    "  default-nameserver: [223.5.5.5, 119.29.29.29]\n"
    "  proxy-server-nameserver: [223.5.5.5, 119.29.29.29]\n"
    "rules:\n"
    "  - MATCH,GLOBAL\n"
)
with open(path, "w", encoding="utf-8") as handle:
    handle.write(text)
PY
}

# The profile the deployment instance runs with. It is its own profile: the
# long-standing service keeps its own. Groups are narrowed to the selected
# US-only/JP-only region and the routing policy is applied; the instance uses
# the ports this run owns.
deploy_proxy_profile() {
    local root scripts source target generated subscription name use_catalog=false
    root=$(proxy_root)
    target="$root/profiles/deployment-config.yaml"
    generated="$root/deployment/profiles/config.yaml"
    subscription="$root/subscriptions.tsv"
    if [ ! -e "$subscription" ] && [ ! -L "$subscription" ] && source=$(deploy_proxy_catalog_source); then
        subscription=$source
        use_catalog=true
    elif [ -e "$subscription" ] || [ -L "$subscription" ]; then
        use_catalog=true
    else
        subscription="$root/subscription-url"
    fi
    # Every managed path this handler reads or writes is checked before the
    # first write. A source catalog is checked as a regular source file; the
    # refresh creates its private runtime copy inside the selected home.
    if [ "$subscription" = "$root/subscriptions.tsv" ] ||
       [ "$subscription" = "$root/subscription-url" ]; then
        proxy_assert_managed_path "$subscription"
    fi
    proxy_require_regular_file "$subscription"
    [ -s "$subscription" ] || return 1
    # The caller may already have resolved the scripts; the memoized choice
    # is reused, so this handler never creates a second private stage.
    deploy_proxy_scripts || return 1
    scripts=$DEPLOY_PROXY_SCRIPTS
    proxy_assert_managed_path "$scripts/refresh-profile.sh"
    [ -f "$scripts/refresh-profile.sh" ] && [ ! -L "$scripts/refresh-profile.sh" ] &&
        [ -x "$scripts/refresh-profile.sh" ] || return 1
    command -v python3 >/dev/null 2>&1 || return 1
    for name in restrict-proxy-groups.py apply-us-routing-policy.py; do
        proxy_assert_managed_path "$scripts/$name"
        [ -f "$scripts/$name" ] && [ ! -L "$scripts/$name" ] && [ -x "$scripts/$name" ] ||
            return 1
    done
    if $use_catalog; then
        name=merge-subscriptions.py
        proxy_assert_managed_path "$scripts/$name"
        [ -f "$scripts/$name" ] && [ ! -L "$scripts/$name" ] && [ -x "$scripts/$name" ] ||
            return 1
    fi
    proxy_assert_managed_path "$generated"
    proxy_require_regular_file "$generated"
    proxy_assert_managed_path "$target"
    proxy_require_regular_file "$target"
    # Build the deployment profile in its own root, so the service profile is
    # left exactly as it is.
    mkdir -p "$root/profiles" "$root/deployment/profiles"
    proxy_assert_managed_path "$generated"
    proxy_assert_managed_path "$target"
    if $use_catalog; then
        INSTALL_ROOT="$root/deployment" PROFILE_PATH="$generated" \
            SUBSCRIPTION_CATALOG_FILE="$subscription" \
            MIHOMO_VALIDATOR="$root/bin/mihomo" \
            "$scripts/refresh-profile.sh" >/dev/null 2>&1 || return 1
    else
        INSTALL_ROOT="$root/deployment" PROFILE_PATH="$generated" \
            SUBSCRIPTION_URL_FILE="$subscription" \
            MIHOMO_VALIDATOR="$root/bin/mihomo" \
            "$scripts/refresh-profile.sh" >/dev/null 2>&1 || return 1
    fi
    source="$generated"
    [ -f "$source" ] && [ ! -L "$source" ] && [ -s "$source" ] || return 1
    {
        printf 'external-controller: 127.0.0.1:%s\n' "$DEPLOY_PROXY_CONTROLLER_PORT"
        printf 'secret: ""\n'
        sed -e '/^external-controller:/d' -e '/^secret:/d' \
            -e "s/^mixed-port:.*/mixed-port: $DEPLOY_PROXY_PORT/" \
            -e "s/^port:.*/port: 0/" \
            -e "s/^socks-port:.*/socks-port: 0/" \
            "$source"
    } > "$target" || return 1
    proxy_trim_deployment_profile "$target" || return 1
    chmod 600 "$target" 2>/dev/null || true
    printf '%s' "$target"
}

# Pin GLOBAL through the same region and primary/fallback policy as the
# long-standing supervisor. configure-mihomo.py loads startup.env only when
# the caller has not supplied an environment override.
deploy_proxy_select_region_node() {
    local scripts=$1
    [ -f "$scripts/configure-mihomo.py" ] && [ ! -L "$scripts/configure-mihomo.py" ] &&
        [ -x "$scripts/configure-mihomo.py" ] || return 1
    MIHOMO_CONTROLLER="http://127.0.0.1:$DEPLOY_PROXY_CONTROLLER_PORT" \
    PROXY_HTTP="http://127.0.0.1:$DEPLOY_PROXY_PORT" \
    MIHOMO_MODE=rule MIHOMO_PREFER_SELECTOR=GLOBAL MIHOMO_DEPLOYMENT_FAST=1 \
        python3 "$scripts/configure-mihomo.py" >/dev/null 2>&1
}

# Compatibility for callers of the former US-specific helper.
deploy_proxy_select_us_node() {
    deploy_proxy_select_region_node "$@"
}

# Start the deployment instance, or reuse the one that is already running.
deploy_proxy_ensure() {
    local root binary profile port attempt secret region
    [ -n "$DEPLOY_PROXY_URL" ] && return 0
    if [ "${DEPLOY_STEP:-}" = install-managers ] && [ "${DEPLOY_APPLY_ONLY:-}" = true ] &&
        [ -n "${DOTFILES_CHEZMOI_BIN:-}" ]; then return 0; fi
    root=$(proxy_root)
    # A detected user client keeps its own routing and profile. Only reuse a
    # generic proxy when no such client is running; the subscription-missing
    # fallback below is the one exception, and it is read-only.
    if ! deploy_proxy_client_running; then
        for port in $DEPLOY_PROXY_PORTS; do
            if ! deploy_proxy_port_free "$port" && deploy_proxy_answers "$port"; then
                DEPLOY_PROXY_PORT="$port"
                DEPLOY_PROXY_URL="http://127.0.0.1:$port"
                deploy_proxy_report "a proxy is already running on 127.0.0.1:$port; the deployment uses it"
                return 0
            fi
        done
    fi
    # A starter or area refresh can reuse a running route but must not
    # install Mihomo, read a subscription or launch a service.
    if [ -n "${DEPLOY_STARTER:-}${DEPLOY_AREA:-}" ]; then return 0; fi
    # A selected Mihomo update is owned by its named install stage. The
    # temporary route reuses a healthy external endpoint above or downloads
    # directly; it never installs the binary that the update is about to
    # publish.
    if release_update_scoped mihomo; then
        deploy_proxy_report 'the selected Mihomo update owns this step; the deployment downloads directly'
        return 0
    fi
    secret=$(deploy_proxy_subscription) || {
        # Without a subscription there is no deployment profile to build.
        # A proxy that already answers on a usual port is the route this
        # device already chose (the same endpoint `with-proxy` resolves);
        # reuse it read-only rather than stripping every proxy variable and
        # sending the run direct, where a blocked or flaky direct route
        # fails downloads a working proxy would have carried. Nothing is
        # killed, configured, or pinned: DEPLOY_PROXY_PID stays empty, so
        # teardown never touches the client's process.
        for port in $DEPLOY_PROXY_PORTS; do
            if ! deploy_proxy_port_free "$port" && deploy_proxy_answers "$port"; then
                DEPLOY_PROXY_PORT="$port"
                DEPLOY_PROXY_URL="http://127.0.0.1:$port"
                deploy_proxy_report "no proxy subscription; a proxy is already running on 127.0.0.1:$port; the deployment uses it"
                return 0
            fi
        done
        deploy_proxy_report 'no proxy subscription; the deployment downloads directly'
        return 0
    }
    DEPLOY_PROXY_PORT=$(deploy_proxy_choose_port) || {
        deploy_proxy_report 'no free proxy port; the deployment downloads directly'
        return 0
    }
    DEPLOY_PROXY_CONTROLLER_PORT=$(deploy_proxy_choose_controller) || {
        deploy_proxy_report 'no free controller port; the deployment downloads directly'
        return 0
    }
    if deploy_proxy_client_running; then
        deploy_proxy_report "a proxy client is running; the deployment proxy uses 127.0.0.1:$DEPLOY_PROXY_PORT"
    fi
    # The temporary instance and the persistent service resolve the same
    # binary and the same receipt. A candidate that cannot be verified leaves
    # the accepted installation untouched and this run downloads directly.
    if ! install_proxy_binary ordinary; then
        deploy_proxy_report "the managed Mihomo binary is unavailable (${PROXY_INSTALL_ERROR:-no verified release}); the deployment downloads directly"
        return 0
    fi
    binary="$root/bin/mihomo"
    deploy_proxy_scripts || {
        deploy_proxy_report 'the proxy scripts are missing; the deployment downloads directly'
        return 0
    }
    scripts=$DEPLOY_PROXY_SCRIPTS
    profile=$(deploy_proxy_profile) || {
        deploy_proxy_report 'cannot build a deployment profile; the deployment downloads directly'
        return 0
    }
    # The instance writes its own runtime files under this root. The tree is
    # checked again immediately before it starts, so a scoped run that skipped
    # the ordinary preflight cannot hand it an aliased directory.
    proxy_validate_destination_tree "$root"
    proxy_assert_managed_path "$root/run/deployment.log"
    proxy_require_regular_file "$root/run/deployment.log"
    mkdir -p "$root/run"
    proxy_assert_managed_path "$root/run/deployment.log"
    "$binary" -d "$root" -f "$profile" > "$root/run/deployment.log" 2>&1 &
    DEPLOY_PROXY_PID=$!
    attempt=0
    while [ "$attempt" -lt 30 ]; do
        if ! deploy_proxy_port_free "$DEPLOY_PROXY_PORT"; then
            DEPLOY_PROXY_URL="http://127.0.0.1:$DEPLOY_PROXY_PORT"
            deploy_proxy_report "the deployment proxy is running on 127.0.0.1:$DEPLOY_PROXY_PORT"
            # The instance uses the selected region, the same policy the
            # long-standing service uses.
            region=${MIHOMO_PREFER_REGION:-us}
            if deploy_proxy_select_region_node "$scripts"; then
                deploy_proxy_report "the deployment proxy is pinned to a $region node"
            else
                deploy_proxy_report "the deployment proxy could not pin a $region node"
            fi
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 1
    done
    stop_deployment_proxy
    deploy_proxy_report 'the deployment proxy did not start; the deployment downloads directly'
}

# The deployment proxy is a process: it stops with the deployment.
stop_deployment_proxy() {
    if [ -n "$DEPLOY_PROXY_PID" ]; then
        kill "$DEPLOY_PROXY_PID" 2>/dev/null || true
        wait "$DEPLOY_PROXY_PID" 2>/dev/null || true
        DEPLOY_PROXY_PID=""
        DEPLOY_PROXY_URL=""
    fi
    # Remove only the private stage this process created. An external proxy
    # reuse has no stage, and a path that is no longer confined is preserved.
    proxy_discard_stage
}

# The proxy environment for a section that needs one. Loopback never goes
# through it, so the local agent daemons stay reachable.
deploy_proxy_env_on() {
    [ -n "$DEPLOY_PROXY_URL" ] || return 0
    export http_proxy="$DEPLOY_PROXY_URL" https_proxy="$DEPLOY_PROXY_URL"
    export HTTP_PROXY="$DEPLOY_PROXY_URL" HTTPS_PROXY="$DEPLOY_PROXY_URL"
    local bypass
    bypass=$(bash "$DEPLOY_SOURCE/dot_local/bin/executable_with-proxy" --print-no-proxy) ||
        fail 'invalid proxy bypass settings'
    export no_proxy="$bypass" NO_PROXY="$bypass"
}

deploy_proxy_env_off() {
    unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy no_proxy NO_PROXY
    unset FTP_PROXY ftp_proxy PROXY
}

install_proxy() {
    case "$DEPLOY_PLATFORM" in
        linux|wsl) ;;
        *)
            fail 'the managed Mihomo service is Linux and WSL only; this platform keeps its own proxy client' ;;
    esac
    install_proxy_binary selected || fail "mihomo: ${PROXY_INSTALL_ERROR:-no verified release}"
    refresh_proxy_profile
    printf 'dotfiles: proxy installed; start it with %s\n' \
        "$(proxy_script_root)/scripts/run-mihomo-supervised.sh"
    if command -v systemctl >/dev/null 2>&1 && systemctl --user is-system-running >/dev/null 2>&1; then
        printf 'dotfiles: user systemd is available; enable %s\n' 'systemctl --user enable --now mihomo.service'
    fi
}

# The scoped Mihomo release update, as the release update table dispatches
# it. Only the named install stage advances the accepted release, and a
# scoped update runs this handler and nothing else: it never refreshes the
# profile, starts the service, or reaches an unrelated step.
proxy_release_update() {
    install_proxy_binary selected ||
        fail "mihomo: ${PROXY_INSTALL_ERROR:-no verified release}"
}
