& {
    # Where trawl is installed from. "trawl" on PyPI is an unrelated project, so there is
    # no PyPI fallback: set this when trawl is published (a git URL or package name).
    $defaultSource = ''
    $ErrorActionPreference = 'Stop'
    $PSNativeCommandUseErrorActionPreference = $false

    function Invoke-TrawlUv {
        & $uv @args
        if ($LASTEXITCODE -ne 0) {
            throw "uv tool $($args[1]) failed (exit $LASTEXITCODE)."
        }
    }

    try {
        $uv = (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
        if (-not $uv) {
            Write-Host 'Installing uv...'
            $installDir = $env:UV_UNMANAGED_INSTALL
            if (-not $installDir) { $installDir = $env:UV_INSTALL_DIR }
            if (-not $installDir) { $installDir = Join-Path $HOME '.local/bin' }

            $originalInstallDir = $env:UV_INSTALL_DIR
            $originalNoModifyPath = $env:UV_NO_MODIFY_PATH
            try {
                $env:UV_INSTALL_DIR = $installDir
                if ($env:TRAWL_INSTALL_NO_SHELL -eq '1') { $env:UV_NO_MODIFY_PATH = '1' }
                $installer = Invoke-RestMethod -UseBasicParsing 'https://astral.sh/uv/install.ps1'
                & ([scriptblock]::Create($installer))
            } finally {
                $env:UV_INSTALL_DIR = $originalInstallDir
                $env:UV_NO_MODIFY_PATH = $originalNoModifyPath
            }
            $uv = Join-Path $installDir 'uv.exe'
            if (-not (Test-Path -LiteralPath $uv -PathType Leaf)) {
                throw 'The uv installer did not produce a uv executable.'
            }
        }

        $installed = Invoke-TrawlUv tool list 2>$null
        $source = $env:TRAWL_SOURCE
        if (-not $source) { $source = $defaultSource }
        if ($installed -cmatch '^trawl v') {
            Write-Host 'Updating trawl...'
            if ($env:TRAWL_SOURCE) {
                Invoke-TrawlUv tool install --python 3.12 --managed-python --force -- $source
            } else {
                Invoke-TrawlUv tool upgrade trawl
            }
        } else {
            if (-not $source) {
                throw 'trawl is not published yet. Set TRAWL_SOURCE to a git URL or a local copy of trawl and run this again.'
            }
            Write-Host 'Installing trawl...'
            Invoke-TrawlUv tool install --python 3.12 --managed-python -- $source
        }

        if ($env:TRAWL_INSTALL_NO_SHELL -ne '1') {
            Invoke-TrawlUv tool update-shell
        }
        Write-Host 'Open a new terminal, then run: trawl'
    } catch {
        [Console]::Error.WriteLine("trawl setup failed. $($_.Exception.Message)")
        # `irm ... | iex` runs in the user's own session: `exit` would close their window.
        if ($PSCommandPath) { exit 1 } else { return }
    }
}
