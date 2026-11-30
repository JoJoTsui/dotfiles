# POSIX helpers for the managed pvc remote. The remote itself comes from the
# shared rclone environment; this file never holds credentials or starts T9K
# forwarding.
pvc_pull() {
    if [ "$#" -lt 1 ]; then
        printf '%s\n' 'usage: pvc-pull <remote-path> [local-path] [rclone flags...]' >&2
        return 2
    fi
    _pvc_remote=$1
    shift
    _pvc_destination=.
    if [ "$#" -gt 0 ]; then
        case $1 in
            -*) ;;
            *) _pvc_destination=$1; shift ;;
        esac
    fi
    case $_pvc_remote in
        pvc:*) ;;
        *) _pvc_remote=pvc:$_pvc_remote ;;
    esac
    command rclone copy "$@" "$_pvc_remote" "$_pvc_destination"
}

pvc_push() {
    if [ "$#" -lt 2 ]; then
        printf '%s\n' 'usage: pvc-push <local-path> <remote-path> [rclone flags...]' >&2
        return 2
    fi
    _pvc_source=$1
    _pvc_remote=$2
    shift 2
    case $_pvc_remote in
        pvc:*) ;;
        *) _pvc_remote=pvc:$_pvc_remote ;;
    esac
    command rclone copy "$@" "$_pvc_source" "$_pvc_remote"
}

pvc_list() {
    _pvc_remote=/
    if [ "$#" -gt 0 ]; then
        case $1 in
            -*) ;;
            *) _pvc_remote=$1; shift ;;
        esac
    fi
    case $_pvc_remote in
        pvc:*) ;;
        *) _pvc_remote=pvc:$_pvc_remote ;;
    esac
    command rclone lsd "$@" "$_pvc_remote"
}
