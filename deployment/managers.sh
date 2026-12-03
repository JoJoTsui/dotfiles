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
    local attempt=1 status=1
    while [ "$attempt" -le 3 ]; do
        # The manager archives are the largest downloads, and a slow link
        # needs more than the short timeout a small asset would.
        # The call is guarded: a bare failing command would be ended by the
        # errexit the bootstrap runs with, before the status is captured and
        # the attempt can be retried.
        if curl -fsSL --connect-timeout 15 --max-time 600 --retry 2 "$1" -o "$2"; then
            status=0
            break
        else
            status=$?
        fi
        attempt=$((attempt + 1))
        [ "$attempt" -le 3 ] && sleep 2
    done
    [ "$status" -eq 0 ] || return "$status"
    verify_sha256 "$2" "$3"
}

# The native Pixi installation. The release policy decides the candidate, the
# publisher's checksum metadata proves it, and the device record keeps the
# accepted identity. An ordinary apply reuses or repairs that identity; only
# an explicit --release-update pixi resolves a newer one.
install_pixi() {
    local observed='' live_ok=0 live_proven=0 scratch staged adopted_artifact
    DEPLOY_PIXI="$PIXI_HOME/bin/pixi"
    if [ -n "${DOTFILES_PIXI_BIN:-}" ]; then
        # A device-owned binary is this run's input only. It is never recorded
        # as the managed installation, so a later run cannot adopt it.
        [ -x "$DOTFILES_PIXI_BIN" ] || fail 'DOTFILES_PIXI_BIN is not executable'
        DEPLOY_PIXI=$DOTFILES_PIXI_BIN
        observed=$("$DEPLOY_PIXI" --version 2>/dev/null) || fail 'DOTFILES_PIXI_BIN does not run'
        case "$observed" in 'pixi '*) ;; *) fail 'DOTFILES_PIXI_BIN does not report a Pixi version' ;; esac
        return 0
    fi
    if [ -x "$DEPLOY_PIXI" ] && [ ! -L "$DEPLOY_PIXI" ]; then
        observed=$("$DEPLOY_PIXI" --version 2>/dev/null) || observed=''
        case "$observed" in
            'pixi '*) live_ok=1; observed=${observed#pixi } ;;
            *) observed='' ;;
        esac
        if [ "$live_ok" = 1 ] &&
            release_adoption_proves pixi "$(release_target)" "$observed" "$DEPLOY_PIXI"; then
            live_proven=1
        fi
    fi
    release_plan pixi "$live_ok" "$observed" "$live_proven"
    case "$RELEASE_STATUS" in
        reuse)
            printf 'dotfiles: pixi: reusing the accepted installation %s\n' "$RELEASE_VERSION"
            [ -z "$RELEASE_NOTE" ] || printf 'dotfiles: pixi: %s\n' "$RELEASE_NOTE"
            return 0
            ;;
        adopt)
            # The proven bytes are a publisher release of the observed
            # version. The policy names its artifact, so a later repair can
            # fetch and verify the same release again.
            adopted_artifact=$(release_policy_artifact pixi "$(release_target)" "$observed") ||
                fail "the release policy names no artifact for the accepted pixi $observed; run --release-update pixi"
            release_accept pixi adopted "$(release_target)" "$observed" \
                "$adopted_artifact" \
                "$(release_evidence_label sha256 "$(release_sha256 "$DEPLOY_PIXI")" "$adopted_artifact")" \
                "$observed" ||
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
            staged=$(stage_pixi "$scratch/pixi" "$RELEASE_VERSION") || { rm -rf "$scratch"; fail "cannot stage the accepted pixi binary; it did not report $RELEASE_VERSION"; }
            rm -rf "$scratch"
            deploy_pixi_transaction "$staged" "$RELEASE_VERSION" "$RELEASE_PROVIDER" \
                "$RELEASE_ARTIFACT" "$RELEASE_EVIDENCE" "pixi $RELEASE_VERSION" ||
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
            rm -rf "$scratch"
            deploy_pixi_transaction "$staged" "$RELEASE_VERSION" "$RELEASE_PROVIDER" \
                "$RELEASE_ARTIFACT" \
                "$(release_evidence_label sha256 "$RELEASE_DIGEST" "$RELEASE_EVIDENCE_TEMPLATE")" \
                "pixi $RELEASE_VERSION" ||
                fail "cannot install pixi $RELEASE_VERSION; the previous installation is preserved"
            printf 'dotfiles: pixi: accepted %s (%s)\n' "$RELEASE_VERSION" "$RELEASE_PROVIDER"
            return 0
            ;;
        *)
            fail "pixi: ${RELEASE_REASON:-no qualifying release}"
            ;;
    esac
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

# Publish and record as one transaction. The previous binary is moved aside
# only when the new one is ready, and it is restored if the receipt cannot be
# written: a failed record never leaves an unrecorded binary or loses the
# last runnable version.
deploy_pixi_transaction() {
    local staged=$1 version=$2 provider=$3 artifact=$4 evidence=$5 probe=$6
    local destination="$PIXI_HOME/bin/pixi" previous=''
    [ -f "$staged" ] && [ ! -L "$staged" ] || return 1
    if [ -e "$destination" ] || [ -L "$destination" ]; then
        [ ! -L "$destination" ] || return 1
        previous="$PIXI_HOME/bin/.pixi-previous.$$"
        [ ! -e "$previous" ] || return 1
        mv "$destination" "$previous" || return 1
    fi
    if ! mv "$staged" "$destination"; then
        [ -z "$previous" ] || mv "$previous" "$destination"
        return 1
    fi
    if ! ( release_accept pixi "$provider" "$(release_target)" "$version" \
        "$artifact" "$evidence" "$probe" ); then
        rm -f "$destination"
        if [ -n "$previous" ] && [ -e "$previous" ]; then mv "$previous" "$destination"; fi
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
    download_verified "https://static.rust-lang.org/rustup/archive/$RUSTUP_VERSION/$target/rustup-init" "$scratch/rustup-init" "$digest"
    chmod 755 "$scratch/rustup-init"
    "$scratch/rustup-init" -y --no-modify-path --default-toolchain none --profile minimal
    rm -rf "$scratch"
    [[ "$("$rustup" --version 2>/dev/null)" = "rustup $RUSTUP_VERSION "* ]] || fail 'installed rustup version does not match its pin'
}
