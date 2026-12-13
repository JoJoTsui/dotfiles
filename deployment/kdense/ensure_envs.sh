#!/usr/bin/env bash
# The existing entry point also works outside an activated Python environment.
set -euo pipefail
here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
mirror=${DOTFILES_MIRROR:-}
marker="$HOME/.config/dotfiles/mirror"
if [[ -z $mirror && -f $marker && ! -L $marker ]]; then
    IFS= read -r mirror <"$marker" || :
fi
case "${UV_DEFAULT_INDEX:-${UV_INDEX_URL:-}}" in
    https://mirrors.tuna.tsinghua.edu.cn/* | https://pypi.tuna.tsinghua.edu.cn/*) mirror=tuna ;;
esac
if [[ $mirror == tuna ]]; then
    exec bash "$here/../../dot_local/bin/executable_direct" python3 -IB "$here/ensure_envs.py" "$@"
fi
exec python3 -IB "$here/ensure_envs.py" "$@"
