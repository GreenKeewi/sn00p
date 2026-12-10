#!/bin/sh

# Where trawl is installed from. "trawl" on PyPI is an unrelated project, so there is
# no PyPI fallback: set this when trawl is published (a git URL or package name).
DEFAULT_SOURCE=''

fail() {
    printf 'trawl setup failed. %s\n' "$1" >&2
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
        if [ "${TRAWL_INSTALL_NO_SHELL:-}" = 1 ]; then
            export UV_NO_MODIFY_PATH=1
        fi
        sh
    ) || fail 'Could not install uv.'
    uv_bin=$uv_dir/uv
    [ -x "$uv_bin" ] || fail 'The uv installer did not produce a uv executable.'
fi

installed=$("$uv_bin" tool list 2>/dev/null) || fail 'Could not list installed uv tools.'
source=${TRAWL_SOURCE:-$DEFAULT_SOURCE}
if printf '%s\n' "$installed" | grep -q '^trawl v'; then
    printf '%s\n' 'Updating trawl...'
    if [ -n "${TRAWL_SOURCE:-}" ]; then
        "$uv_bin" tool install --python 3.12 --managed-python --force -- "$source" || fail 'Could not reinstall trawl.'
    else
        "$uv_bin" tool upgrade trawl || fail 'Could not upgrade trawl.'
    fi
else
    [ -n "$source" ] || fail 'trawl is not published yet. Set TRAWL_SOURCE to a git URL or a local copy of trawl and run this again.'
    printf '%s\n' 'Installing trawl...'
    "$uv_bin" tool install --python 3.12 --managed-python -- "$source" || fail 'Could not install trawl.'
fi

if [ "${TRAWL_INSTALL_NO_SHELL:-}" != 1 ]; then
    "$uv_bin" tool update-shell || fail 'Could not add the uv tool directory to your shell PATH.'
fi
printf '%s\n' 'Open a new terminal, then run: trawl'
