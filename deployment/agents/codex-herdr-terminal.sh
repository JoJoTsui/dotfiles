if [ "${HERDR_ENV:-}" = 1 ] && [ -t 0 ] && [ -t 1 ]; then
    # A raw, proxied UUID resume can sit idle before Codex fires SessionStart.
    # Use the same reporter as an automatic restore for these native forms.
    if [ "${1:-}" = resume ] && [ -n "${DOTFILES_HERDR_PROXY_MODE:-${PROXY:-}}" ] &&
        [ -x "$HOME/.local/bin/dotfiles-codex-resume" ]; then
        thread=''
        case $# in
            2) thread=$2 ;;
            3)
                case $2 in --cd=*) thread=$3 ;; esac
                case $3 in --cd=*) thread=$2 ;; esac ;;
            4)
                case $2 in -C|--cd) thread=$4 ;; esac
                case $3 in -C|--cd) thread=$2 ;; esac ;;
        esac
        if [ "${#thread}" -eq 36 ] && printf '%s\n' "$thread" | grep -Eq '^[[:xdigit:]]{8}(-[[:xdigit:]]{4}){3}-[[:xdigit:]]{12}$'; then
            shift
            exec "$HOME/.local/bin/dotfiles-codex-resume" --no-daemon "$@"
        fi
    fi
    pane_local=true
    for arg do
        case "$arg" in
            --no-daemon|--remote|--remote=*) pane_local=false; break ;;
            --) break ;;
        esac
    done
    if [ "$pane_local" = true ]; then set -- --no-daemon "$@"; fi
fi
