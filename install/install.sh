#!/bin/sh

# Install a tagged release from this repository, or use SN00P_SOURCE if supplied.
DEFAULT_SOURCE='git+https://github.com/GreenKeewi/sn00p'

fail() {
    printf 'sn00p setup failed. %s\n' "$1" >&2
    exit 1
}

if command -v uv >/dev/null 2>&1; then
    uv_bin=uv
else
    printf '%s\n' 'Installing uv...'
    uv_dir=${UV_UNMANAGED_INSTALL:-${UV_INSTALL_DIR:-${XDG_BIN_HOME:-$HOME/.local/bin}}}
    installer=$(curl -LsSf https://astral.sh/uv/install.sh) || fail 'Could not download uv.'
    printf '%s\n' "$installer" | (
        export UV_INSTALL_DIR="$uv_dir"
        if [ "${SN00P_INSTALL_NO_SHELL:-}" = 1 ]; then
            export UV_NO_MODIFY_PATH=1
        fi
        sh
    ) || fail 'Could not install uv.'
    uv_bin=$uv_dir/uv
    [ -x "$uv_bin" ] || fail 'The uv installer did not produce a uv executable.'
fi

installed=$("$uv_bin" tool list 2>/dev/null) || fail 'Could not list installed uv tools.'
source=${SN00P_SOURCE:-}
if [ -z "$source" ]; then
    tag=
    if release=$(curl -LsSf --max-time 5 -H 'Accept: application/vnd.github+json' \
        'https://api.github.com/repos/GreenKeewi/sn00p/releases/latest' 2>/dev/null); then
        tag=$(printf '%s' "$release" | tr -d '\r\n' |
            sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\(v[0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\)".*/\1/p')
    fi
    if [ -n "$tag" ]; then
        source="$DEFAULT_SOURCE@$tag"
    else
        printf '%s\n' 'No release tag available. Installing from main.'
        source=$DEFAULT_SOURCE
    fi
fi
if printf '%s\n' "$installed" | grep -q '^sn00p v'; then
    printf '%s\n' 'Updating sn00p...'
    "$uv_bin" tool install --python 3.12 --managed-python --force -- "$source" || fail 'Could not reinstall sn00p.'
else
    printf '%s\n' 'Installing sn00p...'
    "$uv_bin" tool install --python 3.12 --managed-python -- "$source" || fail 'Could not install sn00p.'
fi

if [ "${SN00P_INSTALL_NO_SHELL:-}" != 1 ]; then
    "$uv_bin" tool update-shell || fail 'Could not add the uv tool directory to your shell PATH.'
fi
printf '%s\n' 'Open a new terminal, then run: sn00p'
