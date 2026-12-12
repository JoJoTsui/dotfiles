# Verified upstream bootstrap exceptions. Never execute an unverified download.
# shellcheck disable=SC2034 # Sourced adapter contract.
CHEZMOI_VERSION=2.73.3

verify_sha256() {
    local file=$1 expected=$2 actual
    if command -v sha256sum >/dev/null 2>&1; then
        actual=$(sha256sum "$file"); actual=${actual%% *}
    elif command -v shasum >/dev/null 2>&1; then
        actual=$(shasum -a 256 "$file"); actual=${actual%% *}
    else
        fail 'a SHA-256 utility (sha256sum or shasum) is required'
    fi
    [ "$actual" = "$expected" ] || fail "SHA-256 mismatch for ${file##*/}"
}

download_verified() {
    # A partial transfer is a transient network failure that curl does not
    # retry on its own, so the whole download is attempted again a few times.
    # The digest is checked once, after the bytes are complete.
    local attempt=1 status=1 url=${4:-$1}
    local route=()
    if [ "$url" != "$1" ]; then route=(--noproxy '*'); fi
    while [ "$attempt" -le 3 ]; do
        # The manager archives are the largest downloads, and a slow link
        # needs more than the short timeout a small asset would.
        # The call is guarded: a bare failing command would be ended by the
        # errexit the bootstrap runs with, before the status is captured and
        # the attempt can be retried.
        if curl -fsSL --connect-timeout 15 --max-time 600 --retry 2 "$url" -o "$2" ${route[@]+"${route[@]}"}; then
            status=0
            break
        else
            status=$?
        fi
        attempt=$((attempt + 1))
        if [ "$url" != "$1" ]; then
            url=$1
            route=()
        elif [ "$attempt" -le 3 ]; then
            sleep 2
        fi
    done
    [ "$status" -eq 0 ] || return "$status"
    verify_sha256 "$2" "$3"
}

# The native Pixi installation. The release policy decides the candidate, the
# publisher's checksum metadata proves it, and the device record keeps the
# accepted identity. An ordinary apply reuses or repairs that identity; only
# an explicit --release-update pixi resolves a newer one.
#
# A decision and its publication belong to one run, so this entry point holds
# the destination's publication claim. A second run that would reuse, repair,
# or update waits for it instead of reading a half-published state and writing
# that state back over the published bytes.
install_pixi() {
    local observed='' status
    if [ -n "${DOTFILES_PIXI_BIN:-}" ]; then
        # A device-owned binary is this run's input only. It is never recorded
        # as the managed installation, so a later run cannot adopt it, and this
        # run writes nothing that another run could interleave with.
        [ -x "$DOTFILES_PIXI_BIN" ] || fail 'DOTFILES_PIXI_BIN is not executable'
        DEPLOY_PIXI=$DOTFILES_PIXI_BIN
        observed=$("$DEPLOY_PIXI" --version 2>/dev/null) || fail 'DOTFILES_PIXI_BIN does not run'
        case "$observed" in 'pixi '*) ;; *) fail 'DOTFILES_PIXI_BIN does not report a Pixi version' ;; esac
        return 0
    fi
    DEPLOY_PIXI="$PIXI_HOME/bin/pixi"
    # The claim lives beside the destination it guards. A cold publication
    # creates the directory the claim is written into.
    mkdir -p "$PIXI_HOME/bin" || fail 'cannot create the managed pixi directory'
    release_lock_acquire "$PIXI_HOME/bin/.pixi-publish" ||
        fail 'cannot take the managed pixi publication claim; another run is publishing it'
    install_pixi_accepted
    status=$?
    release_lock_release "$PIXI_HOME/bin/.pixi-publish"
    return "$status"
}

# The managed installation itself. The caller holds the publication claim, so
# every read of the accepted record and every write of the live name belongs to
# one run at a time.
install_pixi_accepted() {
    local observed='' live_ok=0 live_proven=0 occupied=0 scratch staged digest record_leaf=''
    local adopted_artifact member_digest expected_member
    # The managed path is checked before a receipt is believed or a directory
    # is renamed: a record never authorizes replacing a non-regular entry.
    release_require_regular_destination "$DEPLOY_PIXI" "$HOME"
    # The accepted record is read in this shell before recovery can act on it:
    # a state path this run cannot trust stops the run here instead of being
    # swallowed by a guarded call, and recovery and the decision below read one
    # record instead of two.
    release_record_read pixi "$(release_target)"
    # A publication a killed run interrupted is completed or rolled back from
    # local, digest-checked bytes before this run decides anything.
    recover_pixi_publication ||
        fail 'cannot restore the accepted pixi installation after an interrupted publication'
    if [ -e "$DEPLOY_PIXI" ] || [ -L "$DEPLOY_PIXI" ]; then
        occupied=1
        if [ -x "$DEPLOY_PIXI" ] && [ ! -L "$DEPLOY_PIXI" ]; then
            # The installed file is hashed before it runs. A file at the managed
            # path is data until its bytes prove what they are, so an unproven
            # device file is never executed.
            digest=$(release_sha256 "$DEPLOY_PIXI" 2>/dev/null || printf '')
            if $RELEASE_RECORD_FOUND; then
                record_leaf=$RELEASE_RECORD_LEAF
                if [ -n "$record_leaf" ] && [ "$digest" = "$record_leaf" ]; then
                    live_proven=1
                fi
            else
                # A pre-record installation proves itself with the historical
                # leaf digest, which also names its version.
                release_adoption_read pixi "$(release_target)"
                if $RELEASE_ADOPTION_FOUND && [ "$digest" = "$RELEASE_ADOPTION_DIGEST" ]; then
                    live_proven=1
                fi
            fi
            if [ "$live_proven" = 1 ]; then
                observed=$("$DEPLOY_PIXI" --version 2>/dev/null) || observed=''
                case "$observed" in
                    'pixi '*) live_ok=1; observed=${observed#pixi } ;;
                    *) observed='' ;;
                esac
            fi
        fi
    fi
    release_plan pixi "$live_ok" "$observed" "$live_proven" "$occupied"
    case "$RELEASE_STATUS" in
        reuse)
            printf 'dotfiles: pixi: reusing the accepted installation %s\n' "$RELEASE_VERSION"
            [ -z "$RELEASE_REASON" ] || printf 'dotfiles: pixi: %s\n' "$RELEASE_REASON"
            return 0
            ;;
        adopt)
            # The proven bytes are a publisher release of the observed
            # version. The policy names its artifact, so a later repair can
            # fetch and verify the same release again. The historical table
            # proves two different things: the digest of the release archive
            # and the digest of the member that was installed. The receipt
            # records both, separately, so a repair verifies the archive
            # against the archive digest and the extracted member against the
            # installed-member digest.
            adopted_artifact=$(release_policy_artifact pixi "$(release_target)" "$observed") ||
                fail "the release policy names no artifact for the accepted pixi $observed; run --release-update pixi"
            release_adoption_read pixi "$(release_target)"
            $RELEASE_ADOPTION_FOUND && [ "$RELEASE_ADOPTION_VERSION" = "$observed" ] ||
                fail "the historical adoption table does not prove the managed pixi $observed"
            [ -n "$RELEASE_ADOPTION_ARCHIVE" ] ||
                fail 'the historical adoption table names no release archive'
            member_digest=$(release_sha256 "$DEPLOY_PIXI" 2>/dev/null) ||
                fail 'cannot read the provenance of the managed pixi'
            [ "$member_digest" = "$RELEASE_ADOPTION_DIGEST" ] ||
                fail 'the managed pixi bytes do not match their historical installation'
            release_accept pixi adopted "$(release_target)" "$observed" \
                "$adopted_artifact" \
                "$(release_evidence_label sha256 "$RELEASE_ADOPTION_ARCHIVE" "$adopted_artifact")" \
                "pixi $observed" "$member_digest" ||
                fail 'cannot record the adopted pixi installation'
            printf 'dotfiles: pixi: adopted the proven managed installation %s\n' "$observed"
            return 0
            ;;
        repair)
            release_require_pixi_floor "$RELEASE_VERSION"
            scratch=$(mktemp -d "$TMPDIR/pixi.XXXXXX")
            release_download "$RELEASE_ARTIFACT" "$scratch/pixi.tar.gz" ||
                { rm -rf "$scratch"; fail "the accepted pixi bytes are unavailable; run --release-update pixi"; }
            release_verify_recorded "$RELEASE_EVIDENCE" "$scratch/pixi.tar.gz" ||
                { rm -rf "$scratch"; fail "the accepted pixi bytes no longer verify; run --release-update pixi"; }
            tar -xzf "$scratch/pixi.tar.gz" -C "$scratch" pixi ||
                { rm -rf "$scratch"; fail 'cannot extract the accepted pixi archive'; }
            member_digest=$(release_sha256 "$scratch/pixi" 2>/dev/null) ||
                { rm -rf "$scratch"; fail 'cannot read the extracted pixi member'; }
            expected_member=$(release_expected_member pixi "$RELEASE_VERSION")
            if [ -n "$expected_member" ] && [ "$member_digest" != "$expected_member" ]; then
                rm -rf "$scratch"
                fail 'the extracted pixi member is not the accepted installation'
            fi
            staged=$(stage_pixi "$scratch/pixi" "$RELEASE_VERSION") || { rm -rf "$scratch"; fail "cannot stage the accepted pixi binary; it did not report $RELEASE_VERSION"; }
            rm -rf "$scratch"
            deploy_pixi_transaction "$staged" "$RELEASE_VERSION" "$RELEASE_PROVIDER" \
                "$RELEASE_ARTIFACT" "$RELEASE_EVIDENCE" "pixi $RELEASE_VERSION" \
                "$member_digest" ||
                fail "cannot repair pixi $RELEASE_VERSION; the previous installation is preserved"
            printf 'dotfiles: pixi: repaired the accepted installation %s\n' "$RELEASE_VERSION"
            return 0
            ;;
        cold|update)
            release_require_pixi_floor "$RELEASE_VERSION"
            scratch=$(mktemp -d "$TMPDIR/pixi.XXXXXX")
            release_verify_download "$RELEASE_EVIDENCE_TEMPLATE" "$RELEASE_VERSION" \
                "$(release_asset_version "$RELEASE_VERSION")" "$RELEASE_TOKEN" \
                "$RELEASE_ARTIFACT" "$scratch/pixi.tar.gz" >/dev/null ||
                { rm -rf "$scratch"; fail "cannot resolve or verify a pixi $RELEASE_VERSION release"; }
            tar -xzf "$scratch/pixi.tar.gz" -C "$scratch" pixi ||
                { rm -rf "$scratch"; fail 'cannot extract the pixi archive'; }
            staged=$(stage_pixi "$scratch/pixi" "$RELEASE_VERSION") || { rm -rf "$scratch"; fail "cannot stage the verified pixi binary; it did not report $RELEASE_VERSION"; }
            member_digest=$(release_sha256 "$scratch/pixi") || { rm -rf "$scratch"; fail 'cannot read the extracted pixi member'; }
            rm -rf "$scratch"
            deploy_pixi_transaction "$staged" "$RELEASE_VERSION" "$RELEASE_PROVIDER" \
                "$RELEASE_ARTIFACT" \
                "$(release_evidence_label sha256 "$RELEASE_DIGEST" "$RELEASE_ARTIFACT")" \
                "pixi $RELEASE_VERSION" "$member_digest" ||
                fail "cannot install pixi $RELEASE_VERSION; the previous installation is preserved"
            printf 'dotfiles: pixi: accepted %s (%s)\n' "$RELEASE_VERSION" "$RELEASE_PROVIDER"
            return 0
            ;;
        *)
            fail "pixi: ${RELEASE_REASON:-no qualifying release}"
            ;;
    esac
}

# The digest of the member a record or the historical table says was
# installed for this exact version. The archive digest proves the downloaded
# archive; this digest proves the executable extracted from it.
release_expected_member() {
    local component=$1 version=$2
    release_record_read "$component" "$(release_target)"
    if $RELEASE_RECORD_FOUND && [ "$RELEASE_RECORD_VERSION" = "$version" ] &&
        [ -n "$RELEASE_RECORD_LEAF" ]; then
        printf '%s' "$RELEASE_RECORD_LEAF"
        return 0
    fi
    release_adoption_read "$component" "$(release_target)"
    if $RELEASE_ADOPTION_FOUND && [ "$RELEASE_ADOPTION_VERSION" = "$version" ]; then
        printf '%s' "$RELEASE_ADOPTION_DIGEST"
    fi
    return 0
}

# The deployment's own capability floor. A release below it cannot run this
# deployment's Pixi operations, so it is never accepted.
release_require_pixi_floor() {
    installer_version_at_least "$1" "$PIXI_VERSION" ||
        fail "pixi $1 is below the deployment capability floor $PIXI_VERSION; keep the accepted installation"
}

# Stage verified bytes beside the destination and prove they run there. The
# destination is untouched until the transaction publishes.
stage_pixi() {
    local source=$1 version=$2 staged probe
    mkdir -p "$PIXI_HOME/bin" || return 1
    staged=$(mktemp "$PIXI_HOME/bin/.pixi-new.XXXXXX") || return 1
    if ! cp "$source" "$staged" || ! chmod 755 "$staged"; then
        rm -f "$staged"
        return 1
    fi
    probe=$("$staged" --version 2>/dev/null) || { rm -f "$staged"; return 1; }
    release_probe_matches "$version" "$probe" "$RELEASE_PROBE" || { rm -f "$staged"; return 1; }
    printf '%s' "$staged"
}

# Publish and record as one transaction. The accepted executable keeps a hard
# link of its own until the receipt is durable, and the replacement is an
# atomic rename, so the live name is never absent: a process that dies here
# leaves a runnable command, the accepted bytes, and the receipt of the
# accepted version. A failed receipt restores the accepted bytes under the
# live name; a cold publication that cannot be recorded is removed, because an
# unrecorded binary is not an installation.
#
# The link carries this run's own name, so a name a killed run leaves behind
# never occupies the slot a later transaction needs, and this run reclaims
# only the link it created itself. Only the accepted digest is evidence about
# the bytes: a name proves nothing about who wrote the file under it.

# Link the accepted bytes beside the destination under this run's name. The
# first free name wins, so a leftover from a killed run is passed over instead
# of blocking the publication.
pixi_link_previous() {
    local destination=$1 attempt=0 candidate
    while [ "$attempt" -lt 16 ]; do
        attempt=$((attempt + 1))
        candidate="$PIXI_HOME/bin/.pixi-previous.$$.$attempt"
        if [ ! -e "$candidate" ] && [ ! -L "$candidate" ] &&
            ln "$destination" "$candidate" 2>/dev/null; then
            printf '%s' "$candidate"
            return 0
        fi
    done
    return 1
}

# Finish a publication a killed run interrupted, before this run decides
# anything. The caller has read the accepted record in this shell, so a state
# path this run cannot trust has already stopped it. Only an accepted receipt
# names bytes this deployment published: without one, the live name may be a
# device file and recovery never touches it. A receipt that predates the leaf
# column takes the digest from the historical table, and only for the version
# that receipt names; a hidden copy matching any other historical digest proves
# nothing about the live name.
#
# The accepted digest is authority to restore those bytes and never authority
# to remove the file that carries them, because a backup name may hold a device
# copy. Recovery therefore copies proven bytes beside the destination, verifies
# the copy, and renames the copy into place, so every entry it found stays
# where it is. Bytes that do not match are device data, including a stale copy
# of an older release, and are neither restored nor removed.
recover_pixi_publication() {
    local trusted='' label='' digest candidate staged
    if $RELEASE_RECORD_FOUND; then
        label=$RELEASE_RECORD_VERSION
        trusted=$RELEASE_RECORD_LEAF
        if [ -z "$trusted" ]; then
            release_adoption_read pixi "$(release_target)"
            if $RELEASE_ADOPTION_FOUND && [ "$RELEASE_ADOPTION_VERSION" = "$label" ]; then
                trusted=$RELEASE_ADOPTION_DIGEST
            fi
        fi
    fi
    [ -n "$trusted" ] || return 0
    digest=''
    if [ -f "$DEPLOY_PIXI" ] && [ ! -L "$DEPLOY_PIXI" ]; then
        digest=$(release_sha256 "$DEPLOY_PIXI" 2>/dev/null || printf '')
    fi
    if [ "$digest" = "$trusted" ]; then
        return 0
    fi
    # The live command is absent or does not carry the accepted bytes. Only
    # this run's own regular destination is ever replaced.
    if [ -e "$DEPLOY_PIXI" ] || [ -L "$DEPLOY_PIXI" ]; then
        [ -f "$DEPLOY_PIXI" ] && [ ! -L "$DEPLOY_PIXI" ] || return 0
    fi
    for candidate in "$PIXI_HOME/bin/.pixi-accepted" "$PIXI_HOME/bin"/.pixi-previous.*; do
        [ -f "$candidate" ] && [ ! -L "$candidate" ] || continue
        [ "$(release_sha256 "$candidate" 2>/dev/null || printf '')" = "$trusted" ] || continue
        staged=$(mktemp "$PIXI_HOME/bin/.pixi-restore.XXXXXX") || return 1
        if ! cp "$candidate" "$staged" || ! chmod 755 "$staged"; then
            rm -f "$staged"
            continue
        fi
        if [ "$(release_sha256 "$staged" 2>/dev/null || printf '')" != "$trusted" ]; then
            rm -f "$staged"
            continue
        fi
        mv -f "$staged" "$DEPLOY_PIXI" || { rm -f "$staged"; return 1; }
        printf 'dotfiles: pixi: restored the accepted installation %s after an interrupted publication\n' "$label"
        return 0
    done
    return 0
}

deploy_pixi_transaction() {
    local staged=$1 version=$2 provider=$3 artifact=$4 evidence=$5 probe=$6 leaf=${7:-}
    local destination="$PIXI_HOME/bin/pixi" previous=''
    [ -f "$staged" ] && [ ! -L "$staged" ] || return 1
    if [ -e "$destination" ] || [ -L "$destination" ]; then
        [ -f "$destination" ] && [ ! -L "$destination" ] || return 1
        previous=$(pixi_link_previous "$destination") || return 1
    fi
    if ! mv -f "$staged" "$destination"; then
        [ -z "$previous" ] || rm -f "$previous"
        return 1
    fi
    if ! ( release_accept pixi "$provider" "$(release_target)" "$version" \
        "$artifact" "$evidence" "$probe" "$leaf" ); then
        # The receipt still names the bytes this run linked, so they return
        # under the live name; a cold publication has nothing to keep.
        if [ -n "$previous" ]; then
            mv -f "$previous" "$destination" || return 1
        else
            rm -f "$destination"
        fi
        return 1
    fi
    [ -z "$previous" ] || rm -f "$previous"
    DEPLOY_PIXI=$destination
    return 0
}

install_chezmoi() {
    if [ -n "${DOTFILES_CHEZMOI_BIN:-}" ]; then
        [ -x "$DOTFILES_CHEZMOI_BIN" ] || fail 'DOTFILES_CHEZMOI_BIN is not executable'
        DEPLOY_CHEZMOI=$DOTFILES_CHEZMOI_BIN
        return
    fi
    DEPLOY_CHEZMOI="$HOME/.local/bin/chezmoi"
    if [ -x "$DEPLOY_CHEZMOI" ] && [[ "$("$DEPLOY_CHEZMOI" --version)" = *"v$CHEZMOI_VERSION,"* ]]; then return; fi
    local target digest scratch
    case "$DEPLOY_PLATFORM-$DEPLOY_ARCH" in
        # Upstream links the musl amd64 build statically, avoiding a host glibc floor.
        linux-x86_64|wsl-x86_64) target=linux-musl_amd64; digest=f2fbda5a865e2725adc42090ea6deabf3e1a4d40bfd59a8942c3ad20284b39cb ;;
        linux-aarch64|wsl-aarch64) target=linux_arm64; digest=c9e6a6e71eb5291018e161a8426d7c313cd2e8553c2ca4029511fec2a33bc28c ;;
        macos-x86_64) target=darwin_amd64; digest=d865487d6669243c948ee5542087bd95f4ad4ecb5a1311b85cf19f557694fe03 ;;
        macos-aarch64) target=darwin_arm64; digest=ec2d0005f369c912ee9891a26c30d65dc0eda51708f06948e5f7a43db69e1aa7 ;;
        *) fail 'native Windows provisioning requires the PowerShell adapter' ;;
    esac
    scratch=$(mktemp -d "$TMPDIR/chezmoi.XXXXXX")
    download_verified "https://github.com/twpayne/chezmoi/releases/download/v$CHEZMOI_VERSION/chezmoi_${CHEZMOI_VERSION}_$target.tar.gz" "$scratch/chezmoi.tar.gz" "$digest"
    tar -xzf "$scratch/chezmoi.tar.gz" -C "$scratch" chezmoi
    cp "$scratch/chezmoi" "$DEPLOY_CHEZMOI"
    chmod 755 "$DEPLOY_CHEZMOI"
    rm -rf "$scratch"
}

install_rustup() {
    local rustup="$CARGO_HOME/bin/rustup" target digest scratch
    if [ -x "$rustup" ] && [[ "$("$rustup" --version 2>/dev/null)" = "rustup $RUSTUP_VERSION "* ]]; then return; fi
    case "$DEPLOY_PLATFORM-$DEPLOY_ARCH" in
        linux-x86_64|wsl-x86_64) target=x86_64-unknown-linux-gnu; digest=5be191e8c70a5007074254cb74d78dbfdd25cd5a61c27de7b8e5410122ec24f4 ;;
        linux-aarch64|wsl-aarch64) target=aarch64-unknown-linux-gnu; digest=a9c168dbea81a84671c6b7a5c1795cb0eb699020110d107ddfca427bd797e697 ;;
        macos-x86_64) target=x86_64-apple-darwin; digest=b9610730ddeef52765723847866fd1e3540b2bf7d5ab0c324aa143a5edf25ba0 ;;
        macos-aarch64) target=aarch64-apple-darwin; digest=f7c7e11eb2e07f006e532a8aaac77b32f4527d305ac386c0c633ca6133d35ca9 ;;
        *) fail 'native Windows rustup provisioning requires the PowerShell adapter' ;;
    esac
    scratch=$(mktemp -d "$TMPDIR/rustup.XXXXXX")
    local asset="archive/$RUSTUP_VERSION/$target/rustup-init"
    download_verified "https://static.rust-lang.org/rustup/$asset" "$scratch/rustup-init" "$digest" \
        "${DEPLOY_RUSTUP_MIRROR:+$DEPLOY_RUSTUP_MIRROR/$asset}"
    chmod 755 "$scratch/rustup-init"
    "$scratch/rustup-init" -y --no-modify-path --default-toolchain none --profile minimal
    rm -rf "$scratch"
    [[ "$("$rustup" --version 2>/dev/null)" = "rustup $RUSTUP_VERSION "* ]] || fail 'installed rustup version does not match its pin'
}
