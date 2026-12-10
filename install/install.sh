#!/bin/sh

# Where sn00p is installed from: this repository, never a package index. Set SN00P_SOURCE
# to a git URL or a local folder to install from somewhere else.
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
source=${SN00P_SOURCE:-$DEFAULT_SOURCE}
if printf '%s\n' "$installed" | grep -q '^sn00p v'; then
    printf '%s\n' 'Updating sn00p...'
    if [ -n "${SN00P_SOURCE:-}" ]; then
        "$uv_bin" tool install --python 3.12 --managed-python --force -- "$source" || fail 'Could not reinstall sn00p.'
    else
        "$uv_bin" tool upgrade sn00p || fail 'Could not upgrade sn00p.'
    fi
else
    printf '%s\n' 'Installing sn00p...'
    "$uv_bin" tool install --python 3.12 --managed-python -- "$source" || fail 'Could not install sn00p.'
fi

if [ "${SN00P_INSTALL_NO_SHELL:-}" != 1 ]; then
    "$uv_bin" tool update-shell || fail 'Could not add the uv tool directory to your shell PATH.'
fi
printf '%s\n' 'Open a new terminal, then run: sn00p'
