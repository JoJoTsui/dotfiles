# Raw portable resources are copied after chezmoi, never interpreted as source
# filename attributes or executed as deployment hooks. Bash 3.2-compatible.
payload_safe_destination() {
    local candidate=$1
    while [ "$candidate" != "$DEPLOY_HOME" ]; do
        [ ! -L "$candidate" ] || fail "agent payload destination is a symlink: $candidate"
        candidate=${candidate%/*}
        [ -n "$candidate" ] || fail 'agent payload destination is outside the designated home'
    done
}

# A payload source holds regular resources only. A symlink in the source
# would carry a copy outside the managed tree.
payload_validate_source() {
    local source=$1 entry
    [ ! -L "$source" ] || fail "agent payload source is a symlink: $source"
    if [ -d "$source" ]; then
        for entry in "$source"/* "$source"/.[!.]* "$source"/..?*; do
            [ -e "$entry" ] || [ -L "$entry" ] || continue
            payload_validate_source "$entry"
        done
        return 0
    fi
    [ -f "$source" ] || fail "unsupported agent payload resource: $source"
    return 0
}

payload_validate_tree() {
    local source=$1 target=$2 entry
    payload_validate_source "$source"
    payload_safe_destination "$target"
    if [ -d "$source" ]; then
        [ ! -e "$target" ] || [ -d "$target" ] || fail "agent payload directory conflicts with a file: $target"
        for entry in "$source"/* "$source"/.[!.]* "$source"/..?*; do
            [ -e "$entry" ] || [ -L "$entry" ] || continue
            payload_validate_tree "$entry" "$target/${entry##*/}"
        done
    elif [ -f "$source" ]; then
        [ ! -e "$target" ] || [ -f "$target" ] || fail "agent payload file conflicts with a directory: $target"
    fi
}

payload_source_path() {
    if [ "$1" = skills ] && [ -n "${PAYLOAD_SKILLS_DIR:-}" ]; then
        printf '%s' "$PAYLOAD_SKILLS_DIR"
    else
        printf '%s' "$DEPLOY_SOURCE/deployment/agent-payload/$1"
    fi
}

# Validate the sources of the skills the deployment writes. A skill the
# selection leaves out is not written, so its destination is not the
# deployment's business; the prune reports that entry and preserves it. The
# destination of a written skill is inspected when the skill is copied: a
# device entry there is preserved and reported, never written through.
payload_validate_skills() {
    local origin=$1 name kind source ref path selection enabled disabled=$'\n'
    [ ! -L "$origin" ] || fail "agent payload source is a symlink: $origin"
    PAYLOAD_SELECTED_SKILLS=()
    if [ -f "$DEPLOY_SOURCE/deployment/disabled-skills.tsv" ]; then
        while IFS='|' read -r name source; do
            disabled+="$name"$'\n'
        done < "$DEPLOY_SOURCE/deployment/disabled-skills.tsv"
    fi
    while IFS=$'|\r' read -r name kind source ref path selection enabled; do
        case "$name" in ''|\#*) continue ;; .|*/*|*..*) fail "unsafe skill name: $name" ;; esac
        [ -n "$enabled" ] || enabled=yes
        [ "$enabled" = yes ] || continue
        case "$disabled" in *$'\n'"$name"$'\n'*) continue ;; esac
        skill_selected "$name" "$selection" || continue
        [ -e "$origin/$name" ] || [ -L "$origin/$name" ] || continue
        payload_validate_source "$origin/$name"
        PAYLOAD_SELECTED_SKILLS+=("$name")
    done < "$DEPLOY_SOURCE/deployment/skills.tsv"
}

validate_agent_payload() {
    local payload="$DEPLOY_SOURCE/deployment/agent-payload" kind source target value origin
    PAYLOAD_COPY_ROOTS=()
    [ ! -L "$payload/targets.tsv" ] || fail 'agent payload catalog is a symlink'
    while IFS=$'|\r' read -r kind source target; do
        case "$kind" in ''|\#*) continue ;; tree|file|block|retire|agent-def) ;; *) fail "unknown agent payload kind: $kind" ;; esac
        if [ "${1:-}" = guides ]; then
            case "$kind" in file|block) ;; *) continue ;; esac
        fi
        for value in "$source" "$target"; do
            case "$value" in ''|/*|..|../*|*/../*|*/..) fail "agent payload catalog path must be relative: $value" ;; esac
        done
        if [ "$kind" = retire ]; then
            payload_safe_destination "$DEPLOY_HOME/$target"
            continue
        fi
        # Skill bytes come from the fetch stage, which runs after the early
        # pre-flight; defer their existence check to deployment time.
        if [ "$source" = skills ] && [ -z "${PAYLOAD_SKILLS_DIR:-}" ]; then
            continue
        fi
        origin=$(payload_source_path "$source")
        if [ "$kind" = agent-def ]; then
            # The source directory is named for the client whose supervision
            # row decides whether its definitions are written at all.
            payload_definition_selected "${source##*/}" || continue
            [ -d "$origin" ] || fail "agent payload definitions are missing: $source"
            for value in "$origin"/*; do
                [ -e "$value" ] || [ -L "$value" ] || continue
                [ ! -d "$value" ] || fail "agent payload definition is a directory: $value"
                payload_validate_source "$value"
            done
            payload_safe_destination "$DEPLOY_HOME/$target"
            continue
        fi
        if [ "$kind" = tree ]; then
            [ -d "$origin" ] || fail "agent payload tree is missing: $source"
        else
            [ -f "$origin" ] || fail "agent payload file is missing: $source"
        fi
        if [ "$source" = skills ] && [ -n "${PAYLOAD_SKILLS_DIR:-}" ]; then
            payload_safe_destination "$DEPLOY_HOME/$target"
            if [ "${#PAYLOAD_COPY_ROOTS[@]}" -eq 0 ]; then
                payload_validate_skills "$origin"
            fi
            PAYLOAD_COPY_ROOTS+=("$target")
            continue
        fi
        payload_validate_tree "$origin" "$DEPLOY_HOME/$target"
    done < "$payload/targets.tsv"
}

payload_instruction() {
    local target=$1 source=$2 content overlay
    content=$(cat "$source"; printf '.')
    content=${content%.}
    overlay="$DEPLOY_SOURCE/deployment/agent-payload/overlays/$DEPLOY_PLATFORM.md"
    case "$DEPLOY_PLATFORM" in
        linux|wsl|macos) [ -f "$overlay" ] || fail "missing platform overlay: $overlay" ;;
    esac
    if [ -f "$overlay" ]; then
        content="$content"$'\n\n'"$(cat "$overlay"; printf '.')"
        content=${content%.}
    fi
    if [ "${DEPLOY_T9K_JOBS:-0}" = 1 ]; then
        overlay="$DEPLOY_SOURCE/deployment/agent-payload/overlays/t9k.md"
        [ -f "$overlay" ] || fail "missing T9K overlay: $overlay"
        content="$content"$'\n\n'"$(cat "$overlay"; printf '.')"
        content=${content%.}
    fi
    payload_write_instruction_block "$target" "$content" \
        '<!-- DOTFILES_AGENT_START -->' '<!-- DOTFILES_AGENT_END -->'
}

payload_write_instruction_block() {
    local target=$1 content=$2 start=$3 end=$4 existing='' prefix suffix remaining
    if [ -f "$target" ]; then
        # The sentinel retains final newlines lost by command substitution.
        existing=$(cat "$target"; printf '.')
        existing=${existing%.}
        if [ "$existing" = "$start"$'\n'"$content$end"$'\n' ]; then
            chmod 644 "$target"
            return
        fi
    fi
    case "$existing" in
        *"$start"*)
            prefix=${existing%%"$start"*}
            case "$prefix" in *"$end"*) fail "unexpected managed instruction end marker: $target" ;; esac
            remaining=${existing#*"$start"}
            case "$remaining" in *"$start"*) fail "duplicate managed instruction marker: $target" ;; esac
            case "$remaining" in *"$end"*) ;; *) fail "unfinished managed instruction block: $target" ;; esac
            suffix=${remaining#*"$end"}
            case "$suffix" in *"$end"*) fail "duplicate managed instruction marker: $target" ;; esac
            ;;
        *)
            case "$existing" in *"$end"*) fail "unfinished managed instruction block: $target" ;; esac
            prefix=$existing
            if [ -n "$prefix" ]; then prefix="$prefix"$'\n'; fi
            suffix=$'\n'
            ;;
    esac
    mkdir -p "${target%/*}"
    printf '%s%s\n%s%s%s' "$prefix" "$start" "$content" "$end" "$suffix" > "$target"
    chmod 644 "$target"
}

# Retire an owned instruction block from a target that is no longer a managed
# destination, preserving device text and removing the file when nothing else
# remains. Idempotent: a target without the markers is left alone.
payload_retire_block() {
    local target=$1 existing prefix suffix remaining result
    local start=${2:-'<!-- DOTFILES_AGENT_START -->'} end=${3:-'<!-- DOTFILES_AGENT_END -->'}
    [ -f "$target" ] || return 0
    existing=$(cat "$target"; printf '.')
    existing=${existing%.}
    case "$existing" in
        *"$start"*)
            prefix=${existing%%"$start"*}
            case "$prefix" in *"$end"*) fail "unexpected managed instruction end marker: $target" ;; esac
            remaining=${existing#*"$start"}
            case "$remaining" in *"$start"*) fail "duplicate managed instruction marker: $target" ;; esac
            case "$remaining" in *"$end"*) ;; *) fail "unfinished managed instruction block: $target" ;; esac
            suffix=${remaining#*"$end"}
            case "$suffix" in *"$end"*) fail "duplicate managed instruction marker: $target" ;; esac
            ;;
        *)
            case "$existing" in *"$end"*) fail "unfinished managed instruction block: $target" ;; esac
            return 0
            ;;
    esac
    # Only our managed block adds separators. A legacy marker block may sit
    # inside personal text; removing it must preserve surrounding whitespace.
    if [ "$#" -eq 1 ]; then
        case "$prefix" in *$'\n') prefix=${prefix%$'\n'} ;; esac
        case "$suffix" in $'\n'*) suffix=${suffix#$'\n'} ;; esac
    fi
    result="${prefix}${suffix}"
    case "$result" in
        *[![:space:]]*) printf '%s' "$result" > "$target"; chmod 644 "$target" ;;
        *) rm -f "$target" ;;
    esac
}

payload_skill_disabled() {
    local catalog="$DEPLOY_SOURCE/deployment/disabled-skills.tsv"
    [ -f "$catalog" ] || return 1
    awk -F '|' -v name="$1" '$1 == name { found=1 } END { exit !found }' "$catalog"
}

# The skill directories this deployment wrote into each managed root. The
# prune step reads the record to tell a managed skill from a device skill.
PAYLOAD_SKILL_WRITTEN=()
PAYLOAD_SELECTED_SKILLS=()

# The generated skill rows the deployment owns in the other managed roots.
PAYLOAD_GENERATED_SKILL_ROWS=()

# Whether the previous inventory recorded a managed skill in a root. The copy
# step reads that record before the prune rewrites it, so it knows which
# destinations the deployment owns.
payload_previous_managed_skill() {
    local state name=$1 root=$2
    state=$(payload_managed_skills_state)
    [ -f "$state" ] || return 1
    PAYLOAD_MANAGED_NAME=$name PAYLOAD_MANAGED_ROOT=$root awk -F '|' '
        BEGIN { name = ENVIRON["PAYLOAD_MANAGED_NAME"]; root = ENVIRON["PAYLOAD_MANAGED_ROOT"] }
        !/^#/ && NF >= 2 && $1 == name && $2 == root { found = 1 }
        END { exit !found }
    ' "$state"
}

# The entries of a skill directory, with their kinds. Two trees with the same
# entries hold the same resources.
payload_tree_entries() {
    local root=$1
    (
        cd "$root" || exit 1
        find . -mindepth 1 | LC_ALL=C sort | while IFS= read -r path; do
            if [ -L "$path" ]; then
                printf 'l %s\n' "$path"
            elif [ -d "$path" ]; then
                printf 'd %s\n' "$path"
            else
                printf 'f %s\n' "$path"
            fi
        done
    )
}

# Whether two skill directories hold the same entries and the same bytes.
payload_tree_identical() {
    local staged=$1 existing=$2 staged_entries existing_entries
    [ -d "$existing" ] || return 1
    staged_entries=$(mktemp "$TMPDIR/payload-tree-staged.XXXXXX") || return 1
    existing_entries=$(mktemp "$TMPDIR/payload-tree-existing.XXXXXX") || {
        rm -f "$staged_entries"
        return 1
    }
    payload_tree_entries "$staged" > "$staged_entries"
    payload_tree_entries "$existing" > "$existing_entries"
    if ! cmp -s "$staged_entries" "$existing_entries"; then
        rm -f "$staged_entries" "$existing_entries"
        return 1
    fi
    rm -f "$staged_entries" "$existing_entries"
    # The entries match, so the contents decide. A difference of any kind
    # leaves the device directory alone.
    diff -r "$staged" "$existing" >/dev/null 2>&1
}

# Report a device entry that carries the name of a selected skill. The
# deployment preserves it and never writes through it.
payload_report_collision() {
    local name=$1 root=$2 reason=$3
    printf 'dotfiles: preserved skill %s in %s; %s\n' "$name" "$root" "$reason" >&2
}

# Copy one selected skill into a managed root. The destination decides what
# happens: a device entry is preserved and reported, a directory the
# deployment owns is replaced, and a directory that already holds these bytes
# is adopted without a rewrite.
payload_copy_skill() {
    local staged=$1 destination=$2 name=$3 root=$4
    if [ -L "$destination" ]; then
        payload_report_collision "$name" "$root" 'a device symlink has that name'
        return 0
    fi
    if [ -e "$destination" ] && [ ! -d "$destination" ]; then
        payload_report_collision "$name" "$root" 'a device file has that name'
        return 0
    fi
    if [ -d "$destination" ]; then
        if payload_previous_managed_skill "$name" "$root"; then
            # The deployment owns the directory, so the staged copy replaces
            # it and the bytes it no longer carries are gone.
            rm -rf -- "$destination" || fail "cannot replace the managed skill $name in $root"
            [ ! -e "$destination" ] || fail "cannot replace the managed skill $name in $root"
        elif payload_tree_identical "$staged" "$destination"; then
            # The device already holds these bytes, so the deployment adopts
            # the directory and never rewrites it.
            PAYLOAD_SKILL_WRITTEN+=("$name|$root")
            return 0
        else
            payload_report_collision "$name" "$root" 'a device directory has that name and its bytes differ'
            return 0
        fi
    fi
    cp -Rp "$staged" "$destination" || fail "cannot copy the skill $name into $root"
    PAYLOAD_SKILL_WRITTEN+=("$name|$root")
}

# Read only the top-level Boolean in the catalog's SKILL.md frontmatter.
payload_manual_skill() {
    local line manual=1 flag='^disable-model-invocation:[[:space:]]+true([[:space:]]+#.*)?[[:space:]]*$'
    IFS= read -r line && [ "${line%$'\r'}" = '---' ] || return 1
    while IFS= read -r line || [ -n "$line" ]; do
        case "${line%$'\r'}" in ---|...) return "$manual" ;; esac
        if [[ $line =~ $flag ]]; then manual=0; fi
    done
    return 1
}

# Compare and publish the same bytes. A fetched library is private staging,
# while an offline library must remain untouched.
payload_stage_codex_policy() {
    local name dir policy="$DEPLOY_SOURCE/deployment/codex-manual.yaml"
    local -a sources=() missing=()
    for name in "${PAYLOAD_SELECTED_SKILLS[@]}"; do
        dir="$PAYLOAD_SKILLS_DIR/$name"
        sources+=("$dir")
        [ ! -e "$dir/agents/openai.yaml" ] && [ -f "$dir/SKILL.md" ] || continue
        if payload_manual_skill < "$dir/SKILL.md"; then missing+=("$name"); fi
    done
    [ "${#missing[@]}" -gt 0 ] || return 0
    [ -f "$policy" ] && [ ! -L "$policy" ] || fail "invalid Codex manual policy: $policy"
    if [ -z "${SKILL_STAGING_ROOT:-}" ]; then
        SKILL_STAGING_ROOT=$(mktemp -d "$TMPDIR/skills.XXXXXXXX") || fail 'cannot create skill staging directory'
        PAYLOAD_SKILLS_DIR="$SKILL_STAGING_ROOT/library"
        mkdir -p "$PAYLOAD_SKILLS_DIR"
        cp -Rp -- "${sources[@]}" "$PAYLOAD_SKILLS_DIR/" || fail 'cannot stage offline skills'
        # Read-only media can supply 0555 directories. Only the private copy
        # needs to accept metadata and allow cleanup by its owner.
        find "$PAYLOAD_SKILLS_DIR" -type d ! -perm -0200 -exec chmod u+w {} + ||
            fail 'cannot prepare offline skill directories'
    fi
    for name in "${missing[@]}"; do
        dir="$PAYLOAD_SKILLS_DIR/$name/agents"
        mkdir -p "$dir" || fail "cannot create Codex policy directory for $name"
        cp -p "$policy" "$dir/openai.yaml" || fail "cannot stage Codex policy for $name"
    done
}

# All roots and selected sources have passed validation. An unavailable
# interpreter or failed comparison simply leaves every copy to the shell.
payload_compare_skills() {
    local state interpreter pending helper="$DEPLOY_SOURCE/deployment/skill_compare.py"
    PAYLOAD_PENDING=all
    state=$(payload_managed_skills_state)
    validate_skill_state "$state"
    [ -s "$state" ] && [ -f "$helper" ] || return 0
    interpreter=$(skill_python_interpreter) || return 0
    if pending=$(printf '%s\n' "${PAYLOAD_SELECTED_SKILLS[@]}" |
        "$interpreter" -IS "$helper" "$PAYLOAD_SKILLS_DIR" "$HOME" "$state" "${PAYLOAD_COPY_ROOTS[@]}"); then
        if [ "${pending##*$'\n'}" = "complete ${#PAYLOAD_SELECTED_SKILLS[@]}" ]; then
            PAYLOAD_PENDING=$'\n'"$pending"$'\n'
        fi
    fi
}

payload_copy_skills() {
    local origin=$1 target=$2 root=$3 name
    mkdir -p "$target"
    for name in ${PAYLOAD_SELECTED_SKILLS[@]+"${PAYLOAD_SELECTED_SKILLS[@]}"}; do
        case "$PAYLOAD_PENDING" in
            all|*$'\n'"$name|$root"$'\n'*) payload_copy_skill "$origin/$name" "$target/$name" "$name" "$root" ;;
            *) PAYLOAD_SKILL_WRITTEN+=("$name|$root") ;;
        esac
    done
}

# The managed agent-definition inventory: the single-file definitions the
# deployment wrote into each client's directory.
payload_managed_definitions_state() {
    printf '%s' "${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/managed-agent-definitions.tsv"
}

# The definitions this run wrote, and the directories it managed. A row of a
# directory this run did not touch keeps its record.
PAYLOAD_DEFINITION_WRITTEN=()
PAYLOAD_DEFINITION_ROOTS=$'\n'
# The recovery batch of replaced definitions, created on first use.
PAYLOAD_DEFINITION_BATCH=''

# Whether the previous inventory recorded a managed definition in a directory.
# The copy reads that record before the inventory is rewritten, so it knows
# which destinations the deployment owns.
payload_previous_managed_definition() {
    local state name=$1 root=$2
    state=$(payload_managed_definitions_state)
    [ -f "$state" ] || return 1
    PAYLOAD_DEFINITION_NAME=$name PAYLOAD_DEFINITION_ROOT=$root awk -F '|' '
        BEGIN { name = ENVIRON["PAYLOAD_DEFINITION_NAME"]; root = ENVIRON["PAYLOAD_DEFINITION_ROOT"] }
        !/^#/ && NF >= 2 && $1 == name && $2 == root { found = 1 }
        END { exit !found }
    ' "$state"
}

# Report a device entry that carries the name of a selected definition. The
# deployment preserves it and never writes through it.
payload_report_definition_collision() {
    local name=$1 root=$2 reason=$3
    printf 'dotfiles: preserved agent definition %s in %s; %s\n' "$name" "$root" "$reason" >&2
}

# Move a definition the deployment owns out of the way before replacing it.
# The batch keeps the bytes and a restore record, so the replacement is
# reversible.
payload_definition_recover() {
    local definition=$1 root=$2 name=$3 family batch
    if [ -z "$PAYLOAD_DEFINITION_BATCH" ]; then
        family=$(payload_managed_definitions_state)
        family="${family%/*}/agent-definitions"
        batch="$family/$(date +%Y%m%d-%H%M%S)"
        [ ! -L "$family" ] || fail 'the agent definition recovery directory is a symlink'
        mkdir -p "$batch" || fail 'cannot create the agent definition recovery batch'
        printf '# name|root|recovered\n' > "$batch/restore.tsv" ||
            fail 'cannot write the agent definition restore record'
        PAYLOAD_DEFINITION_BATCH=$batch
    fi
    mkdir -p "$PAYLOAD_DEFINITION_BATCH/$root" ||
        fail "cannot create the agent definition recovery directory for $root"
    mv "$definition" "$PAYLOAD_DEFINITION_BATCH/$root/$name" ||
        fail "cannot recover the managed agent definition $name"
    printf '%s|%s|%s\n' "$name" "$root" "$PAYLOAD_DEFINITION_BATCH/$root/$name" \
        >> "$PAYLOAD_DEFINITION_BATCH/restore.tsv" ||
        fail 'cannot write the agent definition restore record'
}

# Copy one definition into a managed directory. The destination decides what
# happens, as it does for a skill: a device entry is preserved and reported, an
# entry the deployment wrote earlier is replaced as a unit with its bytes
# recovered, and a file that already holds these bytes is adopted without a
# rewrite.
payload_copy_definition() {
    local staged=$1 destination=$2 name=$3 root=$4
    if [ -L "$destination" ]; then
        payload_report_definition_collision "$name" "$root" 'a device symlink has that name'
        return 0
    fi
    if [ -e "$destination" ] && [ ! -f "$destination" ]; then
        payload_report_definition_collision "$name" "$root" 'a device entry has that name'
        return 0
    fi
    if [ -f "$destination" ]; then
        if cmp -s "$staged" "$destination"; then
            PAYLOAD_DEFINITION_WRITTEN+=("$name|$root")
            return 0
        fi
        if payload_previous_managed_definition "$name" "$root"; then
            payload_definition_recover "$destination" "$root" "$name"
        else
            payload_report_definition_collision "$name" "$root" \
                'a device file has that name and its bytes differ'
            return 0
        fi
    fi
    cp "$staged" "$destination" || fail "cannot copy the agent definition $name into $root"
    chmod 644 "$destination" || fail "cannot set the permissions of the agent definition $name"
    PAYLOAD_DEFINITION_WRITTEN+=("$name|$root")
}

# Whether the client's supervision row is enabled. A gated client gets no
# definition file: the catalog states the intent, the file follows it.
payload_definition_selected() {
    local client=$1 catalog="$DEPLOY_SOURCE/deployment/magpie/supervision.tsv"
    [ -f "$catalog" ] || return 1
    awk -F '|' -v client="$client" '
        !/^#/ && $1 == client { found = ($5 == "yes") }
        END { exit !found }
    ' "$catalog"
}

# Copy a client's definition directory. The source directory is named for the
# client, and every entry in it is one single-file definition.
payload_copy_definitions() {
    local origin=$1 target=$2 root=$3 client entry name
    client=${origin##*/}
    payload_definition_selected "$client" || return 0
    [ -d "$origin" ] || return 0
    payload_safe_destination "$target"
    mkdir -p "$target"
    PAYLOAD_DEFINITION_ROOTS="$PAYLOAD_DEFINITION_ROOTS$root"$'\n'
    for entry in "$origin"/*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        name=${entry##*/}
        payload_copy_definition "$entry" "$target/$name" "$name" "$root"
    done
    payload_retire_definitions "$origin" "$target" "$root"
}

# Move a previously managed definition the source no longer ships out of a
# touched root. The inventory proves ownership, so the file goes to the same
# recovery batch as a replaced definition; an unowned or unsafe entry stays.
payload_retire_definitions() {
    local origin=$1 target=$2 root=$3 state destination name prev_root
    state=$(payload_managed_definitions_state)
    [ -f "$state" ] || return 0
    while IFS='|' read -r name prev_root; do
        [ -n "$name" ] && [ -n "$prev_root" ] || continue
        [ "$prev_root" = "$root" ] || continue
        case "$name" in */*|..|.) continue ;; esac
        [ ! -e "$origin/$name" ] && [ ! -L "$origin/$name" ] || continue
        destination="$target/$name"
        if [ -L "$destination" ]; then
            printf 'dotfiles: preserved managed agent definition %s in %s; refused to follow a symlink\n' \
                "$name" "$root" >&2
            continue
        fi
        [ -e "$destination" ] || continue
        if [ ! -f "$destination" ]; then
            printf 'dotfiles: preserved managed agent definition %s in %s; it is not a regular file\n' \
                "$name" "$root" >&2
            continue
        fi
        payload_definition_recover "$destination" "$root" "$name"
        printf 'dotfiles: retired managed agent definition %s from %s\n' "$name" "$root" >&2
    done < "$state"
}

# Record the definitions this run manages. A directory this run did not deploy
# keeps its previous rows.
payload_write_definition_inventory() {
    local state previous written kept inventory staged row name root
    state=$(payload_managed_definitions_state)
    validate_skill_state "$state"
    previous=$(mktemp "$TMPDIR/definition-inventory-previous.XXXXXX") ||
        fail 'cannot create the agent definition inventory'
    written=$(mktemp "$TMPDIR/definition-inventory-written.XXXXXX") ||
        fail 'cannot create the agent definition inventory'
    kept=$(mktemp "$TMPDIR/definition-inventory-kept.XXXXXX") ||
        fail 'cannot create the agent definition inventory'
    if [ -f "$state" ]; then
        grep -v '^#' "$state" > "$previous" || true
    else
        : > "$previous"
    fi
    for row in ${PAYLOAD_DEFINITION_WRITTEN[@]+"${PAYLOAD_DEFINITION_WRITTEN[@]}"}; do
        printf '%s\n' "$row" >> "$written"
    done
    while IFS='|' read -r name root; do
        [ -n "$name" ] && [ -n "$root" ] || continue
        case "$PAYLOAD_DEFINITION_ROOTS" in
            *$'\n'"$root"$'\n'*) continue ;;
        esac
        printf '%s|%s\n' "$name" "$root" >> "$kept"
    done < "$previous"
    inventory=$(mktemp "$TMPDIR/definition-inventory.XXXXXX") ||
        fail 'cannot write the agent definition inventory'
    {
        printf '# name|root\n'
        cat "$written" "$kept" | sort -u
    } > "$inventory"
    mkdir -p "${state%/*}" || fail 'cannot create the agent definition state directory'
    staged=$(mktemp "$state.XXXXXX") || fail 'cannot write the agent definition inventory'
    cat "$inventory" > "$staged"
    mv -f "$staged" "$state"
    rm -f "$previous" "$written" "$kept" "$inventory"
}

# A generated skill owns one file. A device directory that holds exactly
# these bytes is adopted without a rewrite; a directory that holds anything
# else keeps its own bytes and stays the device's.
payload_generated_skill_identical() {
    local source=$1 destination=$2 entry
    [ -d "$destination" ] || return 1
    [ -f "$source" ] || return 1
    [ -f "$destination/SKILL.md" ] || return 1
    cmp -s "$source" "$destination/SKILL.md" || return 1
    for entry in "$destination"/* "$destination"/.[!.]* "$destination"/..?*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        [ "${entry##*/}" = SKILL.md ] || return 1
    done
    return 0
}

# Copy a generated skill into every managed skill root but the one that holds
# the generated bytes. The deployment owns the generated skill in each root,
# so the copy refreshes it when the tool changed; a device entry at the
# destination is preserved and reported, and the copy never writes through it.
# A directory the deployment does not own keeps its bytes: it is adopted when
# it already holds these bytes and reported when it does not, so a later
# apply never claims the device's entry.
payload_copy_generated_skill() {
    local name=$1 source=$2 origin_root=$3 generator=$4 root destination
    PAYLOAD_GENERATED_SKILL_ROWS=()
    while IFS= read -r root; do
        [ -n "$root" ] || continue
        [ "$root" = "$origin_root" ] && continue
        payload_safe_destination "$HOME/$root"
        destination="$HOME/$root/$name"
        if [ -L "$destination" ]; then
            payload_report_collision "$name" "$root" 'a device symlink has that name'
            continue
        fi
        if [ -e "$destination" ] && [ ! -d "$destination" ]; then
            payload_report_collision "$name" "$root" 'a device file has that name'
            continue
        fi
        if [ -L "$destination/SKILL.md" ]; then
            payload_report_collision "$name" "$root" 'a device symlink has that name'
            continue
        fi
        if [ -d "$destination" ] && ! payload_generated_skill "$name" "$root"; then
            if payload_generated_skill_identical "$source" "$destination"; then
                PAYLOAD_GENERATED_SKILL_ROWS+=("$name|$root|$generator")
            else
                payload_report_collision "$name" "$root" 'a device directory has that name and its bytes differ'
            fi
            continue
        fi
        mkdir -p "$destination" || fail "cannot create the generated skill directory: $destination"
        if [ ! -f "$destination/SKILL.md" ] || ! cmp -s "$source" "$destination/SKILL.md"; then
            cp "$source" "$destination/SKILL.md" ||
                fail "cannot write the generated skill: $destination/SKILL.md"
            chmod 644 "$destination/SKILL.md" ||
                fail "cannot set the permissions of the generated skill: $destination/SKILL.md"
        fi
        PAYLOAD_GENERATED_SKILL_ROWS+=("$name|$root|$generator")
    done <<EOF
$(payload_skill_roots)
EOF
    return 0
}

# The managed skill roots: the tree rows that copy the skill library. A root
# the deployment does not own is never recorded and never pruned.
payload_skill_roots() {
    local payload="$DEPLOY_SOURCE/deployment/agent-payload" kind source target
    [ -f "$payload/targets.tsv" ] || return 0
    while IFS=$'|\r' read -r kind source target; do
        [ "$kind" = tree ] || continue
        [ "$source" = skills ] || continue
        case "$target" in ''|\#*) continue ;; esac
        printf '%s\n' "$target"
    done < "$payload/targets.tsv"
}

# Whether the deployment owns a skill root.
payload_owned_skill_root() {
    local root=$1 owned
    while IFS= read -r owned; do
        [ -n "$owned" ] || continue
        [ "$owned" = "$root" ] && return 0
    done <<EOF
$(payload_skill_roots)
EOF
    return 1
}

# The managed skill inventory: the device-state record of the skill
# directories the deployment wrote into each managed root.
payload_managed_skills_state() {
    printf '%s' "${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/managed-skills.tsv"
}

# A generated skill comes from a tool installed on the device, so the prune
# leaves it alone even when the catalog knows the same name.
payload_generated_skill() {
    local state="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/generated-skills.tsv" name=$1 root=$2
    [ -f "$state" ] || return 1
    PAYLOAD_GENERATED_NAME=$name PAYLOAD_GENERATED_ROOT=$root awk -F '|' '
        BEGIN { name = ENVIRON["PAYLOAD_GENERATED_NAME"]; root = ENVIRON["PAYLOAD_GENERATED_ROOT"] }
        !/^#/ && NF >= 2 && $1 == name && $2 == root { found = 1 }
        END { exit !found }
    ' "$state"
}

# Report the entries a managed root holds that the deployment does not own.
# They are device content: they are named and never removed.
report_device_skills() {
    local inventory=$1 root entry name selection recorded
    recorded=$'\n'"$(cat "$inventory")"$'\n'
    while IFS= read -r root; do
        [ -n "$root" ] || continue
        [ -d "$HOME/$root" ] || continue
        for entry in "$HOME/$root"/* "$HOME/$root"/.[!.]* "$HOME/$root"/..?*; do
            [ -e "$entry" ] || [ -L "$entry" ] || continue
            name=${entry##*/}
            case "$recorded" in *$'\n'"$name|$root"$'\n'*) continue ;; esac
            if payload_generated_skill "$name" "$root"; then continue; fi
            selection=$(skill_catalog_selection "$name")
            # A selected skill belongs to the profile even when the library
            # did not carry it, so it is not a leftover.
            if [ -n "$selection" ] && skill_selected "$name" "$selection"; then continue; fi
            if [ -n "$selection" ]; then
                printf 'dotfiles: preserved skill %s in %s; the selection does not include it\n' \
                    "$name" "$root" >&2
            else
                printf 'dotfiles: preserved device skill %s in %s\n' "$name" "$root" >&2
            fi
        done
    done <<EOF
$(payload_skill_roots)
EOF
    return 0
}

# Prune the managed skills that left the profile. The inventory names the
# directories the deployment wrote into each managed root; a directory that is
# no longer selected is removed from its root. A device skill, a generated
# skill, and a symlinked entry are preserved and reported instead.
prune_managed_skills() {
    local state previous written kept inventory staged name root path selection
    state=$(payload_managed_skills_state)
    validate_skill_state "$state"
    previous=$(mktemp "$TMPDIR/skill-inventory-previous.XXXXXX") || fail 'cannot create the skill inventory'
    written=$(mktemp "$TMPDIR/skill-inventory-written.XXXXXX") || fail 'cannot create the skill inventory'
    kept=$(mktemp "$TMPDIR/skill-inventory-kept.XXXXXX") || fail 'cannot create the skill inventory'
    if [ -f "$state" ]; then
        grep -v '^#' "$state" > "$previous" || true
    else
        : > "$previous"
    fi
    if [ "${#PAYLOAD_SKILL_WRITTEN[@]}" -gt 0 ]; then
        printf '%s\n' "${PAYLOAD_SKILL_WRITTEN[@]}" > "$written"
        awk 'NR == FNR { current[$0] = 1; next } !($0 in current)' "$written" "$previous" > "$kept"
        mv "$kept" "$previous"
        : > "$kept"
    fi
    while IFS='|' read -r name root; do
        [ -n "$name" ] && [ -n "$root" ] || continue
        # A root the deployment does not own is never recorded and never
        # pruned: the entries there belong to somebody else.
        if ! payload_owned_skill_root "$root"; then
            printf 'dotfiles: preserved skill %s in %s; the deployment does not own that root\n' \
                "$name" "$root" >&2
            continue
        fi
        selection=$(skill_catalog_selection "$name")
        if [ -n "$selection" ] && skill_selected "$name" "$selection" keep-existing; then
            # The skill is still part of the profile, so the deployment keeps
            # managing it.
            printf '%s|%s\n' "$name" "$root" >> "$kept"
            continue
        fi
        path="$HOME/$root/$name"
        if [ ! -e "$path" ] && [ ! -L "$path" ]; then
            # The entry is already gone, so the inventory stops claiming it.
            continue
        fi
        if payload_generated_skill "$name" "$root"; then
            printf 'dotfiles: preserved generated skill %s in %s\n' "$name" "$root" >&2
            printf '%s|%s\n' "$name" "$root" >> "$kept"
            continue
        fi
        if [ -L "$path" ]; then
            # A symlinked entry is never followed and never deleted through.
            printf 'dotfiles: preserved managed skill %s in %s; refused to follow a symlink\n' \
                "$name" "$root" >&2
            printf '%s|%s\n' "$name" "$root" >> "$kept"
            continue
        fi
        if [ ! -d "$path" ]; then
            printf 'dotfiles: preserved managed skill %s in %s; it is not a managed directory\n' \
                "$name" "$root" >&2
            printf '%s|%s\n' "$name" "$root" >> "$kept"
            continue
        fi
        rm -rf -- "$path" || fail "cannot prune the managed skill $name from $root"
        printf 'dotfiles: pruned managed skill %s from %s\n' "$name" "$root" >&2
    done < "$previous"
    mkdir -p "$(dirname "$state")"
    inventory=$(mktemp "$TMPDIR/skill-inventory.XXXXXX") || fail 'cannot write the managed skill inventory'
    {
        printf '# name|root\n'
        cat "$written" "$kept" | sort -u
    } > "$inventory"
    staged=$(mktemp "$state.XXXXXX") || fail 'cannot write the managed skill inventory'
    cat "$inventory" > "$staged"
    mv -f "$staged" "$state"
    report_device_skills "$inventory"
    rm -f "$previous" "$written" "$kept" "$inventory"
    return 0
}

# Additive payload copies cannot retire an installed skill. Move disabled
# entries out of every discovery root; retain an exact, reversible copy.
payload_quarantine_disabled() {
    local catalog="$DEPLOY_SOURCE/deployment/disabled-skills.tsv"
    local roots="$DEPLOY_SOURCE/deployment/agent-payload/discovery-roots.tsv"
    local root name source target batch='' state="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/disabled-integrations"
    [ -f "$catalog" ] && [ -f "$roots" ] || return 0
    while IFS= read -r root; do
        case "$root" in ''|\#*) continue ;; /*|..|../*|*/../*|*/..) fail 'unsafe skill discovery root' ;; esac
        [ -e "$HOME/$root" ] || [ -L "$HOME/$root" ] || continue
        # A client-owned discovery root may be a legacy alias. The deployment
        # neither owns it nor writes through it; managed copy roots are checked
        # separately by the payload catalog.
        [ -L "$HOME/$root" ] && continue
        payload_safe_destination "$HOME/$root"
    done < "$roots"
    payload_safe_destination "$state"
    while IFS='|' read -r name source; do
        case "$name" in ''|\#*) continue ;; */*|*..*) fail 'unsafe disabled skill name' ;; esac
    done < "$catalog"
    [ "${1:-}" != --validate ] || return 0
    while IFS= read -r root; do
        case "$root" in ''|\#*) continue ;; esac
        [ -e "$HOME/$root" ] || [ -L "$HOME/$root" ] || continue
        if [ -L "$HOME/$root" ]; then
            printf 'dotfiles: preserved symlinked skill discovery root %s\n' "$root" >&2
            continue
        fi
        while IFS='|' read -r name source; do
            case "$name" in ''|\#*) continue ;; */*|*..*) fail 'unsafe disabled skill name' ;; esac
            target="$HOME/$root/$name"
            [ -e "$target" ] || [ -L "$target" ] || continue
            if [ -z "$batch" ]; then
                mkdir -p "$state"
                batch=$(mktemp -d "$state/skills.XXXXXX") || fail 'cannot create disabled skill backup'
            fi
            mkdir -p "$batch/$root"
            mv "$target" "$batch/$root/$name" || fail "cannot quarantine disabled skill: $name"
            printf '%s|%s\n' "$root/$name" "$batch/$root/$name" >> "$batch/restore.tsv"
        done < "$catalog"
    done < "$roots"
}

payload_prepare_copies() {
    validate_agent_payload
    payload_quarantine_disabled
    if [ "${#PAYLOAD_COPY_ROOTS[@]}" -gt 0 ] && [ "${#PAYLOAD_SELECTED_SKILLS[@]}" -gt 0 ]; then
        payload_stage_codex_policy
        payload_compare_skills
    fi
}

validate_ego_lite_skills() {
    local XDG_STATE_HOME="$DEPLOY_HOME/.local/state" root path
    local targets="$DEPLOY_SOURCE/deployment/agent-payload/targets.tsv"
    validate_skill_catalog
    if ! skill_selected ego-lite "$(skill_catalog_selection ego-lite)" || payload_skill_disabled ego-lite; then
        fail '--area ego-lite requires the enabled desktop skill'
    fi
    if [ -n "${DOTFILES_SKILLS_DIR:-}" ]; then
        [ -f "$DOTFILES_SKILLS_DIR/ego-lite/SKILL.md" ] || fail 'missing offline ego-lite/SKILL.md'
    fi
    for path in managed-skills.tsv generated-skills.tsv skills.lock.tsv ego-lite.enabled; do
        validate_skill_state "$XDG_STATE_HOME/dotfiles/$path"
    done
    [ -f "$targets" ] && [ ! -L "$targets" ] || fail 'invalid agent payload catalog'
    PAYLOAD_COPY_ROOTS=()
    while IFS= read -r root; do
        skill_layout_path_safe "$root" || fail 'invalid Ego Lite skill root'
        path="$DEPLOY_HOME/$root/ego-lite"
        payload_safe_destination "$path"
        [ ! -e "$DEPLOY_HOME/$root" ] || [ -d "$DEPLOY_HOME/$root" ] || fail "invalid skill root: $root"
        if payload_generated_skill ego-lite "$root"; then fail "preserved generated skill: $path"; fi
        if [ -e "$path" ]; then
            [ -d "$path" ] || fail "preserved device file: $path"
            payload_validate_source "$path"
        fi
        PAYLOAD_COPY_ROOTS+=("$root")
    done <<< "$(payload_skill_roots)"
}

merge_area_skill_rows() {
    local state="$XDG_STATE_HOME/dotfiles/$1" staged
    staged=$(mktemp "$state.XXXXXX") || fail "cannot stage $state"
    if [ -f "$state" ]; then
        awk -F '|' -v name="$DEPLOY_AREA" '$1 != name' "$state" > "$staged"
    else
        printf '# %s\n' "$2" > "$staged"
    fi
    cat >> "$staged"
    mv -f "$staged" "$state"
}

deploy_ego_lite_skill() {
    local root path staged="$PAYLOAD_SKILLS_DIR/ego-lite"
    payload_validate_skills "$PAYLOAD_SKILLS_DIR"
    [ "${#PAYLOAD_SELECTED_SKILLS[@]}" -eq 1 ] && [ -f "$staged/SKILL.md" ] || fail 'missing ego-lite/SKILL.md'
    PAYLOAD_PENDING=$'\n'
    for root in "${PAYLOAD_COPY_ROOTS[@]}"; do
        path="$HOME/$root/ego-lite"
        if payload_tree_identical "$staged" "$path"; then continue; fi
        if [ -d "$path" ] && ! payload_previous_managed_skill ego-lite "$root"; then
            fail "preserved different device skill: $path"
        fi
        PAYLOAD_PENDING+="ego-lite|$root"$'\n'
    done
    for root in "${PAYLOAD_COPY_ROOTS[@]}"; do
        payload_copy_skills "$PAYLOAD_SKILLS_DIR" "$HOME/$root" "$root"
    done
    [ "${#PAYLOAD_SKILL_WRITTEN[@]}" -eq "${#PAYLOAD_COPY_ROOTS[@]}" ] || fail 'incomplete Ego Lite skill deployment'
    mkdir -p "$XDG_STATE_HOME/dotfiles"
    printf '%s\n' "${PAYLOAD_SKILL_WRITTEN[@]}" | merge_area_skill_rows managed-skills.tsv 'name|root'
    if [ -z "${DOTFILES_SKILLS_DIR:-}" ]; then
        merge_area_skill_rows skills.lock.tsv 'name|kind|source|resolved' < "$PAYLOAD_SKILLS_DIR.index"
    fi
}

# A targeted agent update refreshes only the skill trees. Shared instructions
# and unrelated agent payload files stay for a full source apply.
deploy_agent_skills() {
    local payload="$DEPLOY_SOURCE/deployment/agent-payload" kind source target origin
    if [ "${DEPLOY_AREA:-}" = ego-lite ]; then deploy_ego_lite_skill; return; fi
    payload_prepare_copies
    while IFS=$'|\r' read -r kind source target; do
        [ "$kind" = tree ] && [ "$source" = skills ] || continue
        mkdir -p "$HOME/$target"
        origin=$(payload_source_path "$source")
        payload_copy_skills "$origin" "$HOME/$target" "$target"
    done < "$payload/targets.tsv"
    prune_managed_skills
    report_skill_collisions
}

deploy_agent_payload() {
    local payload="$DEPLOY_SOURCE/deployment/agent-payload" kind source target origin
    payload_prepare_copies
    PAYLOAD_DEFINITION_WRITTEN=()
    PAYLOAD_DEFINITION_ROOTS=$'\n'
    PAYLOAD_DEFINITION_BATCH=''
    while IFS=$'|\r' read -r kind source target; do
        case "$kind" in
            ''|\#*) continue ;;
            tree)
                mkdir -p "$HOME/$target"
                origin=$(payload_source_path "$source")
                if [ "$source" = skills ]; then
                    payload_copy_skills "$origin" "$HOME/$target" "$target"
                else
                    cp -Rp "$origin/." "$HOME/$target/"
                fi
                ;;
            file)
                mkdir -p "$HOME/${target%/*}"
                origin=$(payload_source_path "$source")
                cp -p "$origin" "$HOME/$target"
                ;;
            block) payload_instruction "$HOME/$target" "$payload/$source" ;;
            retire) payload_retire_block "$HOME/$target" ;;
            agent-def)
                origin=$(payload_source_path "$source")
                payload_copy_definitions "$origin" "$HOME/$target" "$target"
                ;;
        esac
    done < "$payload/targets.tsv"
    if [ "$PAYLOAD_DEFINITION_ROOTS" != $'\n' ]; then
        payload_write_definition_inventory
    fi
    report_skill_collisions
}

# The skill names a client discovers in one root. A skill directory holds a
# SKILL.md; the declared name wins and the directory name is the fallback.
payload_skill_names() {
    local root=$1 file name
    [ -d "$root" ] || return 0
    find "$root" -maxdepth 3 -name SKILL.md -type f 2>/dev/null | while IFS= read -r file; do
        name=$(sed -n '1,10s/^name:[[:space:]]*//p' "$file" | head -1 | tr -d "\"'"[:space:])
        [ -n "$name" ] || name=$(basename "$(dirname "$file")")
        printf '%s\n' "$name"
    done | sort -u
}

# Report a skill name that the shared tree and a client root both provide. The
# client keeps the first copy it finds, so the shared tree is the portable
# home and the client root holds only names the shared tree does not provide.
# The deployment reports the duplicate instead of removing a file the client
# owns.
report_skill_collisions() {
    local shared="$HOME/.agents/skills"
    local catalog="$DEPLOY_SOURCE/deployment/agent-payload/skill-roots.tsv"
    local client root shared_names client_names duplicate name
    [ -f "$catalog" ] || return 0
    [ -d "$shared" ] || return 0
    while IFS='|' read -r client root; do
        case "$client" in ''|\#*) continue ;; esac
        [ -d "$HOME/$root" ] || continue
        shared_names=$(mktemp "$TMPDIR/skill-shared.XXXXXX") || return 0
        client_names=$(mktemp "$TMPDIR/skill-client.XXXXXX") || { rm -f "$shared_names"; return 0; }
        payload_skill_names "$shared" > "$shared_names"
        payload_skill_names "$HOME/$root" > "$client_names"
        duplicate=$(comm -12 "$shared_names" "$client_names")
        rm -f "$shared_names" "$client_names"
        for name in $duplicate; do
            printf 'dotfiles: skill %s is in both %s and %s; %s keeps the first copy and neither entry is removed\n' \
                "$name" "$shared" "$HOME/$root" "$client" >&2
        done
    done < "$catalog"
    return 0
}
