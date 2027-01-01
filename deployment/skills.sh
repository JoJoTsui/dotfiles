# Skill library provisioning: the repository owns the catalog, not skill bytes.
# Every catalog row names an upstream source; the reviewed lock selects bytes
# fetched into staging before the agent payload copies them to discovery paths.
# Bash 3.2-compatible.

# Only this invocation's mktemp directory belongs to the EXIT trap.
SKILL_STAGING_ROOT=''

skill_refresh_check() {
    local marker age max_age
    case "${DOTFILES_SKILLS_REFRESH:-auto}" in
        0) SKILL_REFRESH=0; return 0 ;;
        1) SKILL_REFRESH=1; return 0 ;;
    esac
    marker=$(skills_cache_root)/.refreshed
    max_age=${DOTFILES_SKILLS_MAX_AGE:-21600}
    if [ ! -s "$marker" ]; then
        SKILL_REFRESH=1
        return 0
    fi
    age=$(( $(date +%s) - $(cat "$marker" 2>/dev/null || printf 0) ))
    if [ "$age" -ge "$max_age" ]; then SKILL_REFRESH=1; else SKILL_REFRESH=0; fi
}

skills_cache_root() {
    if [ -n "${DOTFILES_SKILLS_CACHE:-}" ]; then
        printf '%s' "$DOTFILES_SKILLS_CACHE"
    else
        printf '%s' "$XDG_CACHE_HOME/dotfiles/skills"
    fi
}

# Git and curl can write below source-specific cache directories. Inspect the
# existing tree before either runs, including dotfiles and dangling symlinks.
validate_skill_cache_tree() {
    local target=$1 links
    [ ! -L "$target" ] || fail "skill cache path is a symlink: $target"
    [ -d "$target" ] || return 0
    # One physical walk also covers hidden Git metadata and dangling links.
    case "$target" in /*) ;; *) target="./$target" ;; esac
    links=$(find "$target" -type l -print) || fail "cannot inspect skill cache: $target"
    [ -z "$links" ] || fail "skill cache path is a symlink: $links"
}

validate_skill_state() {
    payload_safe_destination "$1"
    [ ! -e "$1" ] || [ -f "$1" ] || fail "skill state must be a regular file: $1"
}

skill_sha256() {
    local digest
    if command -v sha256sum >/dev/null 2>&1; then
        digest=$(sha256sum < "$1") || return 1
    else
        digest=$(shasum -a 256 < "$1") || return 1
    fi
    printf '%s' "${digest%% *}"
}

# Join selected rows to pins once. Plain sibling directories share an
# archive only when stripping their common prefix produces the exact targets.
# The first row extracts the group; publication still follows catalog order.
skill_fetch_plan() {
    local lock=$1 layouts="$DEPLOY_SOURCE/deployment/skill-layouts.tsv"
    local smoke="$DEPLOY_SOURCE/deployment/skill-smoke.tsv"
    [ -f "$layouts" ] || layouts=/dev/null
    [ -f "$smoke" ] || smoke=/dev/null
    awk -F '|' '
        function reject(message) {
            print message ": " $1 > "/dev/stderr"
            failed = 1
            exit 1
        }
        { sub(/\r$/, "") }
        /^#/ || !NF { next }
        FILENAME == ARGV[1] { count[$1]++; kind[$1]=$2; source[$1]=$3; pin[$1]=$4; next }
        FILENAME == ARGV[2] { mapped[$1]=1; next }
        FILENAME == ARGV[3] { smoke[$1]=1; next }
        {
            if (!count[$1]) reject("invalid or missing skill pin")
            if (count[$1] != 1) reject("duplicate skill lock entry")
            if (kind[$1] != $2 || source[$1] != $3) reject("skill lock source mismatch")
            if (pin[$1] !~ /^[0-9a-f]+$/ || length(pin[$1]) != ($2 == "git" ? 40 : 64))
                reject("invalid skill pin")
            row[++n]=$0 "|" pin[$1] "|" (smoke[$1] ? 1 : 0)
            if ($2 != "git" || mapped[$1] || $5 !~ /^[a-zA-Z0-9_.-]+(\/[a-zA-Z0-9_.-]+)*$/) next
            parent=$5
            sub(/[^\/]+$/, "", parent)
            if ($5 != parent $1 || $1 == "." || $5 ~ /(^|\/)\.(\/|$)/) next
            key=$3 SUBSEP pin[$1] SUBSEP parent
            if (!(key in first)) first[key]=n
            leader[n]=first[key]
            paths[first[key]]=paths[first[key]] " " $5
        }
        END {
            if (failed) exit 1
            for (i=1; i<=n; i++)
                print row[i] "|" (leader[i] && leader[i]!=i ? "staged" : paths[i])
        }
    ' "$lock" "$layouts" "$smoke" -
}

skill_pin_for() {
    local row
    row=$(printf '%s|%s|%s||\n' "$1" "$2" "$3" | skill_fetch_plan "$4") || fail "invalid skill lock: $1"
    IFS='|' read -r _ _ _ _ _ SKILL_PIN _ _ <<< "$row"
}

skill_slug() {
    local slug=$1 scheme='^[A-Za-z][A-Za-z0-9+.-]*://'
    if [[ "$slug" =~ $scheme ]]; then slug=${slug#*://}; fi
    while [[ "$slug" = */ ]]; do slug=${slug%/}; done
    printf '%s' "${slug//[^A-Za-z0-9._-]/_}"
}

# Whether the catalog's quick switch leaves this skill enabled. A missing
# column defaults to yes so older catalogs remain readable. The row itself is
# never removed by disabling it.
skill_catalog_enabled() {
    local catalog="$DEPLOY_SOURCE/deployment/skills.tsv" name=$1 value=''
    [ -f "$catalog" ] || return 0
    value=$(SKILL_CATALOG_NAME=$name awk -F '|' '
        BEGIN { name = ENVIRON["SKILL_CATALOG_NAME"] }
        !/^#/ && NF >= 7 && $1 == name {
            value = $7
            sub(/\r$/, "", value)
            print value
            exit
        }
    ' "$catalog")
    [ -n "$value" ] || return 0
    [ "$value" = yes ] || return 1
    local providers="$DEPLOY_SOURCE/deployment/agents/providers.tsv" provider=''
    local common="$DEPLOY_SOURCE/deployment/common-tools.tsv" common_switch=''
    if [ -f "$providers" ]; then
        provider=$(SKILL_CATALOG_NAME=$name awk -F '|' '
            BEGIN { name = ENVIRON["SKILL_CATALOG_NAME"] }
            !/^#/ && $1 == name {
                value = (NF >= 16 ? $16 : "yes")
                sub(/\r$/, "", value)
                print value
                exit
            }
        ' "$providers")
    fi
    [ "$provider" != no ] || return 1
    if [ -f "$common" ]; then
        common_switch=$(SKILL_CATALOG_NAME=$name awk -F '|' '
            BEGIN { name = ENVIRON["SKILL_CATALOG_NAME"] }
            !/^#/ && $1 == name {
                value = (NF >= 7 ? $7 : "yes")
                sub(/\r$/, "", value)
                print value
                exit
            }
        ' "$common")
    fi
    [ "$common_switch" != no ]
}

skill_selected() {
    local name=$1 selection=$2 requested marker
    if [ "${DEPLOY_AREA:-}" = ego-lite ]; then
        [ "$name" = ego-lite ] && [ "$selection" = desktop ] && skill_catalog_enabled "$name"
        return
    fi
    skill_catalog_enabled "$name" || return 1
    [ "$selection" = auto ] && return 0
    if [ "$selection" = desktop ]; then
        if [ -n "${DEPLOY_TARGET_AGENTS:-}" ]; then
            [ "${3:-}" = keep-existing ]
            return
        fi
        if [ "${3:-}" = keep-existing ] && [ "$name" = ego-lite ] && [ "${DEPLOY_PROFILE:-}" = macos-workstation ]; then
            marker="$DEPLOY_HOME/.local/state/dotfiles/ego-lite.enabled"
            validate_skill_state "$marker"
            if [ -f "$marker" ]; then return 0; fi
        fi
        case "${DEPLOY_PROFILE:-}" in
            macos-workstation|windows-workstation) bundle_selected desktop ;;
            *) return 1 ;;
        esac
        return
    fi
    [ -n "${DOTFILES_SKILLS:-}" ] || return 1
    requested=",${DOTFILES_SKILLS},"
    case "$requested" in
        *",$selection,"*) return 0 ;;
        *",$name,"*) return 0 ;;
    esac
    return 1
}

keep_ego_lite_pin() {
    local managed
    [ "${DEPLOY_PROFILE:-}" = macos-workstation ] && [ "$(skill_catalog_selection ego-lite)" = desktop ] || return 1
    if skill_selected ego-lite desktop || ! skill_selected ego-lite desktop keep-existing || payload_skill_disabled ego-lite; then
        return 1
    fi
    managed=$(payload_managed_skills_state)
    validate_skill_state "$managed"
    [ -f "$managed" ] && grep -q '^ego-lite|' "$managed"
}

# The selection a catalog row declares. An empty result means the catalog
# does not own the name, so the name is device content rather than a member
# of the profile.
skill_catalog_selection() {
    local catalog="$DEPLOY_SOURCE/deployment/skills.tsv" name=$1
    [ -f "$catalog" ] || return 0
    SKILL_CATALOG_NAME=$name awk -F '|' '
        BEGIN { name = ENVIRON["SKILL_CATALOG_NAME"] }
        !/^#/ && NF >= 6 && $1 == name {
            value = $6
            # A catalog written with CRLF line endings keeps the carriage
            # return on the last field.
            sub(/\r$/, "", value)
            print value
            exit
        }
    ' "$catalog"
}

# Some upstreams publish a portable skill under another filename. Map only
# declared resources, keeping upstream bytes and relative references unchanged.
# A repo row overlays a small discovery document or helper owned by this repo;
# its source is relative to deployment/skill-overlays/<name>/.
skill_layout_rows() {
    local file="$DEPLOY_SOURCE/deployment/skill-layouts.tsv"
    if [ -f "$file" ]; then
        awk -F '|' -v name="$1" '
            $1 == name {
                origin = (NF >= 4 && $4 != "" ? $4 : "upstream")
                print $2 "|" $3 "|" origin
            }' "$file"
    fi
}

skill_layout_path_safe() {
    case "$1" in ''|/*|..|../*|*/../*|*/..) return 1 ;; esac
}

skill_validate_overlay_source() {
    local source=$1 entry
    [ ! -L "$source" ] || fail "skill overlay source is a symlink: $source"
    if [ -d "$source" ]; then
        for entry in "$source"/* "$source"/.[!.]* "$source"/..?*; do
            [ -e "$entry" ] || [ -L "$entry" ] || continue
            skill_validate_overlay_source "$entry"
        done
        return 0
    fi
    [ -f "$source" ] || fail "unsupported skill overlay resource: $source"
}

skill_copy_overlay_entry() {
    local source=$1 target=$2 entry
    skill_validate_overlay_source "$source"
    if [ -d "$source" ]; then
        mkdir -p "$target"
        for entry in "$source"/* "$source"/.[!.]* "$source"/..?*; do
            [ -e "$entry" ] || [ -L "$entry" ] || continue
            skill_copy_overlay_entry "$entry" "$target/${entry##*/}"
        done
    else
        mkdir -p "${target%/*}"
        cp -p "$source" "$target" || fail "cannot copy skill overlay into $target"
    fi
}

skill_smoke_row() {
    local file="$DEPLOY_SOURCE/deployment/skill-smoke.tsv" name=$1
    [ -f "$file" ] || return 1
    awk -F '|' -v name="$name" '$1 == name { print $2 "|" $3; found = 1 } END { exit !found }' "$file"
}

skill_run_smoke() {
    local name=$1 destination=$2 row script argument output runner
    row=$(skill_smoke_row "$name") || return 0
    IFS='|' read -r script argument <<EOF
$row
EOF
    skill_layout_path_safe "$script" || fail "unsafe smoke script for skill $name"
    case "$argument" in ''|*[[:space:]]*) fail "unsafe smoke argument for skill $name" ;; esac
    runner=$(command -v bun 2>/dev/null) || runner=$(command -v node 2>/dev/null) ||
        fail "skill smoke check needs Bun or Node: $name"
    if ! output=$(ARCHIFY_UPDATE_CHECK_DISABLED=1 "$runner" "$destination/$script" "$argument" 2>&1); then
        printf 'dotfiles: skill smoke check failed for %s: %s\n' "$name" "$output" >&2
        return 1
    fi
}

validate_skill_catalog() {
    local catalog="$DEPLOY_SOURCE/deployment/skills.tsv" name kind source ref path selection enabled seen=' '
    [ -f "$catalog" ] || fail 'skill catalog is missing'
    [ ! -L "$catalog" ] || fail 'skill catalog is a symlink'
    while IFS=$'|\r' read -r name kind source ref path selection enabled; do
        case "$name" in ''|\#*) continue ;; esac
        case " $seen " in *" $name "*) fail "duplicate skill catalog entry: $name" ;; esac
        seen="$seen$name "
        case "$name" in */*|*..*) fail "skill name must be a plain directory: $name" ;; esac

        case "$selection" in
            auto|[a-z][a-z0-9-]*) ;;
            *) fail "invalid skill selection: $name" ;;
        esac
        [ -n "$enabled" ] || enabled=yes
        case "$enabled" in
            yes|no) ;;
            *) fail "invalid skill enabled switch '$enabled': $name" ;;
        esac
        [ -n "$source" ] || fail "skill source is missing: $name"
        case "$kind" in
            git)
                [ -n "$ref" ] || fail "skill ref is missing: $name"
                case "$path" in ''|/*|..|../*|*/../*|*/..) fail "skill path must be relative: $name" ;; esac
                ;;
            tarball) ;;
            *) fail "unknown skill kind: $kind" ;;
        esac
    done < "$catalog"
}

skill_archive_is_safe() {
    local archive=$1 listing entry
    listing=$(tar -tzf "$archive") || return 1
    while IFS= read -r entry; do
        case "$entry" in /*|..|../*|*/../*) return 1 ;; esac
    done <<EOF
$listing
EOF
    # Reject links: the payload promises regular resources only.
    listing=$(tar -tzvf "$archive") || return 1
    case "$listing" in l*|*$'\n'l*) return 1 ;; esac
}

skill_extract_archive() {
    local archive=$1 destination=$2
    mkdir -p "$destination"
    tar -xzf "$archive" -C "$destination" || return 1
    [ -f "$destination/SKILL.md" ] || return 1
}

# The bunx skills CLI keeps a second lockfile beside the shared skill tree.
# The catalog owns that tree, so the CLI lockfile is device state: the
# deployment reads it, names the entries the catalog does not own, and prints
# the removal commands that tidy the device. It never writes that file.
skill_python_interpreter() {
    local candidate
    for candidate in python3 "${DOTFILES_COMMON_BIN:-}/python3" "${PIXI_HOME:-}/python3"; do
        case "$candidate" in /python3) continue ;; esac
        command -v "$candidate" >/dev/null 2>&1 && { printf '%s' "$candidate"; return 0; }
    done
    return 1
}

report_skill_cli_drift() {
    local interpreter
    [ -f "$DEPLOY_SOURCE/deployment/skill_drift.py" ] || return 0
    if ! interpreter=$(skill_python_interpreter); then
        printf 'dotfiles: the skills CLI drift report needs Python; skipped\n' >&2
        return 0
    fi
    # The report never fails a deployment: the drift is the device's state to
    # review, not a defect in the deployment.
    "$interpreter" "$DEPLOY_SOURCE/deployment/skill_drift.py" --home "$HOME" --report || true
    return 0
}

# The skill review measures the library that is about to ship and reports the
# per-client inventory, the budget findings, and the ratchet result. The
# report never fails a deployment: the review gate is the explicit check.
report_skill_review() {
    local library="$1" interpreter
    [ -f "$DEPLOY_SOURCE/deployment/update_skills.py" ] || return 0
    if ! interpreter=$(skill_python_interpreter); then
        printf 'dotfiles: the skill review needs Python; skipped\n' >&2
        return 0
    fi
    "$interpreter" "$DEPLOY_SOURCE/deployment/update_skills.py" review \
        --catalog "$DEPLOY_SOURCE/deployment/skills.tsv" \
        --library "$library" \
        --generated-skills "${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/generated-skills.tsv" \
        --report || true
    return 0
}

# One artifact fetch can fail on a transient network error, and the catalog
# holds many artifacts. Retry a bounded number of times before giving up.
skill_retry() {
    local attempts=3 attempt=1 status=1
    while [ "$attempt" -le "$attempts" ]; do
        # The call is guarded: a bare failing command would be ended by the
        # errexit the bootstrap runs with, before the status is captured and
        # the attempt can be retried.
        if "$@"; then
            status=0
        else
            status=$?
        fi
        [ "$status" -eq 0 ] && return 0
        attempt=$((attempt + 1))
        [ "$attempt" -le "$attempts" ] && sleep 2
    done
    return "$status"
}

skill_fetch_git() {
    local name=$1 source=$2 ref=$3 path=$4 cache=$5 destination=$6 index=$7
    local slug repo resolved depth mappings from to origin object archive prefix
    local overlay group=${8:-} paths=() slashes
    if [ "$group" = staged ]; then
        [ -f "$destination/$name/SKILL.md" ] || return 1
        printf '%s|git|%s|%s\n' "$name" "$source" "$SKILL_PIN" >> "$index"
        return
    fi
    slug=$(skill_slug "$source")
    repo="$cache/git/$slug"
    if [ -n "$SKILL_PIN" ]; then
        if [ ! -d "$repo/.git" ]; then
            git init --quiet "$repo" || return 1
            git -C "$repo" remote add origin "$source" || return 1
        fi
        if ! git -C "$repo" cat-file -e "$SKILL_PIN^{commit}" 2>/dev/null; then
            skill_retry git -C "$repo" fetch --quiet --depth 1 origin "$SKILL_PIN" || return 1
        fi
        resolved=$SKILL_PIN
    elif [ ! -d "$repo/.git" ]; then
        git clone --quiet --no-checkout --depth 1 --branch "$ref" "$source" "$repo" >/dev/null 2>&1 || return 1
    elif [ "$SKILL_REFRESH" = 1 ]; then
        skill_retry git -C "$repo" fetch --quiet --depth 1 origin "$ref" >/dev/null 2>&1 || SKILL_REFRESH_OK=0
    fi
    if [ -z "$SKILL_PIN" ]; then
        resolved=$(git -C "$repo" rev-parse FETCH_HEAD 2>/dev/null) || resolved=$(git -C "$repo" rev-parse HEAD 2>/dev/null) || return 1
    fi
    slashes=${path//[^\/]/}
    depth=$((${#slashes} + 1))
    if [ -n "$group" ]; then
        read -r -a paths <<< "$group"
        (set -o pipefail
         git -C "$repo" --literal-pathspecs archive "$resolved" -- "${paths[@]}" |
             tar -x -C "$destination" --strip-components="$((depth - 1))") || return 1
        [ -f "$destination/$name/SKILL.md" ] || return 1
        printf '%s|git|%s|%s\n' "$name" "$source" "$resolved" >> "$index"
        return
    fi
    mkdir -p "$destination/$name"
    mappings=$(skill_layout_rows "$name")
    if [ -n "$mappings" ]; then
        while IFS='|' read -r from to origin; do
            skill_layout_path_safe "$from" && skill_layout_path_safe "$to" || return 1
            case "$origin" in
                upstream) ;;
                repo)
                    overlay="$DEPLOY_SOURCE/deployment/skill-overlays/$name/$from"
                    skill_copy_overlay_entry "$overlay" "$destination/$name/$to" || return 1
                    continue
                    ;;
                *) return 1 ;;
            esac
            object=$(git -C "$repo" cat-file -t "$resolved:$path/$from") || return 1
            case "$object" in
                blob)
                    case "$to" in */*) mkdir -p "$destination/$name/${to%/*}" || return 1 ;; esac
                    git -C "$repo" show "$resolved:$path/$from" > "$destination/$name/$to" || return 1
                    ;;
                tree)
                    archive=$(mktemp "$TMPDIR/skill-layout.XXXXXX") || return 1
                    git -C "$repo" archive --format=tar.gz "$resolved" "$path/$from" > "$archive" || return 1
                    skill_archive_is_safe "$archive" || return 1
                    # The archive keeps the catalog path as its prefix, except at
                    # the repository root, where the mapped resource is the
                    # only prefix. The depth is that prefix length.
                    prefix=${path#./}
                    prefix=${prefix%/}
                    case "$prefix" in ''|.) prefix='' ;; esac
                    prefix=${prefix:+$prefix/}$from
                    slashes=${prefix//[^\/]/}
                    depth=$((${#slashes} + 1))
                    mkdir -p "$destination/$name/$to"
                    tar -xzf "$archive" -C "$destination/$name/$to" --strip-components="$depth" || return 1
                    rm -f "$archive"
                    ;;
                *) return 1 ;;
            esac
        done <<EOF
$mappings
EOF
    else
        git -C "$repo" archive "$resolved" "$path" 2>/dev/null | tar -x -C "$destination/$name" --strip-components="$depth" 2>/dev/null || return 1
    fi
    [ -f "$destination/$name/SKILL.md" ] || return 1
    printf '%s|git|%s|%s\n' "$name" "$source" "$resolved" >> "$index"
}

skill_fetch_tarball() {
    local name=$1 source=$2 cache=$3 destination=$4 index=$5
    local slug archive temporary candidate digest
    slug=$(skill_slug "$source")
    archive="$cache/tarballs/$slug.tgz"
    candidate=$archive
    temporary="$archive.part.$$"
    if [ "$SKILL_REFRESH" = 1 ] || [ ! -s "$archive" ]; then
        # Conditional download keeps repeat applies cheap and offline-safe.
        if ! skill_retry curl -fsSL --connect-timeout 5 --max-time 90 --retry 2 --retry-delay 1 \
            -z "$archive" -o "$temporary" "$source" >/dev/null 2>&1; then
            SKILL_REFRESH_OK=0
            rm -f "$temporary"
            [ -s "$archive" ] || return 1
        fi
        if [ -s "$temporary" ]; then
            candidate=$temporary
        fi
    fi
    [ -s "$candidate" ] || return 1
    digest=$(skill_sha256 "$candidate") || return 1
    if [ -n "$SKILL_PIN" ] && [ "$digest" != "$SKILL_PIN" ]; then
        [ "$candidate" != "$temporary" ] || rm -f "$temporary"
        fail "skill archive checksum mismatch: $name; review an explicit skill update"
    fi
    [ "$candidate" = "$archive" ] || mv "$temporary" "$archive" || return 1
    skill_archive_is_safe "$archive" || return 1
    skill_extract_archive "$archive" "$destination/$name" || return 1
    printf '%s|tarball|%s|%s\n' "$name" "$source" "$digest" >> "$index"
}

# Fetch (or reuse) the catalog into PAYLOAD_SKILLS_DIR. A caller-supplied
# DOTFILES_SKILLS_DIR wins, which keeps tests and air-gapped hosts hermetic.
prepare_skill_library() {
    local catalog="$DEPLOY_SOURCE/deployment/skills.tsv"
    local lock=${DOTFILES_SKILLS_LOCK:-$DEPLOY_SOURCE/deployment/skills.lock.tsv}
    local cache name kind source ref path index state staged_state selection plan smoke group
    local root
    validate_skill_catalog
    if [ "${DEPLOY_AREA:-}" != ego-lite ]; then report_skill_cli_drift; fi
    if [ -n "${DOTFILES_SKILLS_DIR:-}" ]; then
        [ -d "$DOTFILES_SKILLS_DIR" ] || fail "DOTFILES_SKILLS_DIR is not a directory: $DOTFILES_SKILLS_DIR"
        PAYLOAD_SKILLS_DIR=$DOTFILES_SKILLS_DIR
        export PAYLOAD_SKILLS_DIR
        if [ "${DEPLOY_AREA:-}" != ego-lite ]; then report_skill_review "$PAYLOAD_SKILLS_DIR"; fi
        return 0
    fi
    [ ! -L "$lock" ] || fail 'skill lock is a symlink'
    [ -f "$lock" ] || fail "skill lock is missing or not a regular file: $lock"
    state="$XDG_STATE_HOME/dotfiles/skills.lock.tsv"
    validate_skill_state "$state"
    cache=$(skills_cache_root)
    # An explicit cache may live outside the selected home. Its own tree must
    # still be regular; system aliases above it (such as macOS /tmp) are valid.
    if [ -z "${DOTFILES_SKILLS_CACHE:-}" ]; then
        payload_safe_destination "$cache"
    fi
    validate_skill_cache_tree "$cache"
    SKILL_STAGING_ROOT=$(mktemp -d "$TMPDIR/skills.XXXXXXXX") || fail 'cannot create skill staging directory'
    root="$SKILL_STAGING_ROOT/library"
    index="$root.index"
    mkdir -p "$root" "$cache/git" "$cache/tarballs"
    if [ "${DEPLOY_AREA:-}" = ego-lite ]; then SKILL_REFRESH=0; else skill_refresh_check; fi
    SKILL_REFRESH_OK=1
    : > "$index"
    plan=$(while IFS=$'|\r' read -r name kind source ref path selection enabled; do
        [[ -n "$name" && "$name" != \#* ]] || continue
        [ -n "$enabled" ] || enabled=yes
        [ "$enabled" = yes ] || continue
        skill_selected "$name" "$selection" || continue
        printf '%s|%s|%s|%s|%s\n' "$name" "$kind" "$source" "$ref" "$path"
    done < "$catalog" | skill_fetch_plan "$lock") || fail 'invalid skill lock'
    while IFS='|' read -r name kind source ref path SKILL_PIN smoke group; do
        [ -n "$name" ] || continue
        case "$kind" in
            git)
                skill_fetch_git "$name" "$source" "$ref" "$path" "$cache" "$root" "$index" "$group" ||
                    fail "cannot fetch skill $name from $source ($ref)"
                ;;
            tarball)
                # A cached archive is usable even when the refresh fails.
                skill_fetch_tarball "$name" "$source" "$cache" "$root" "$index" ||
                    fail "cannot fetch skill $name from $source"
                ;;
        esac
        if [ "$smoke" = 1 ]; then
            skill_run_smoke "$name" "$root/$name" || fail "skill smoke check failed: $name"
        fi
    done <<< "$plan"
    PAYLOAD_SKILLS_DIR=$root
    export PAYLOAD_SKILLS_DIR
    if [ "${DEPLOY_AREA:-}" = ego-lite ]; then return 0; fi
    mkdir -p "$XDG_STATE_HOME/dotfiles"
    validate_skill_state "$state"
    staged_state=$(mktemp "$XDG_STATE_HOME/dotfiles/.skills.lock.XXXXXX")
    {
        printf '# name|kind|source|resolved\n'
        cat "$index"
        if [ -f "$state" ] && keep_ego_lite_pin; then
            awk -F '|' '$1 == "ego-lite" { print; exit }' "$state"
        fi
    } > "$staged_state"
    mv -f "$staged_state" "$state"
    rm -f "$index"
    if [ "$SKILL_REFRESH" = 1 ] && [ "$SKILL_REFRESH_OK" = 1 ]; then
        date +%s > "$cache/.refreshed"
    fi
    report_skill_review "$PAYLOAD_SKILLS_DIR"
}

cleanup_skill_library() {
    if [ -n "$SKILL_STAGING_ROOT" ]; then
        rm -rf -- "$SKILL_STAGING_ROOT"
        SKILL_STAGING_ROOT=''
    fi
    unset PAYLOAD_SKILLS_DIR
}
