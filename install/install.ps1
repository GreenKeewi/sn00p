& {
    # Install a tagged release from this repository, or use SN00P_SOURCE if supplied.
    $defaultSource = 'git+https://github.com/GreenKeewi/sn00p'
    $ErrorActionPreference = 'Stop'
    $PSNativeCommandUseErrorActionPreference = $false

    function Invoke-Sn00pUv {
        # uv prints progress and notes on stderr. Windows PowerShell 5.1 turns native stderr
        # into terminating errors under 'Stop', so judge success by the exit code instead.
        $ErrorActionPreference = 'Continue'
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
                if ($env:SN00P_INSTALL_NO_SHELL -eq '1') { $env:UV_NO_MODIFY_PATH = '1' }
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

        $installed = Invoke-Sn00pUv tool list 2>$null
        $source = $env:SN00P_SOURCE
        if (-not $source) {
            $tag = $null
            try {
                $release = Invoke-RestMethod -UseBasicParsing -TimeoutSec 5 `
                    -Headers @{ Accept = 'application/vnd.github+json' } `
                    'https://api.github.com/repos/GreenKeewi/sn00p/releases/latest'
                $tag = $release.tag_name
            } catch {
                # The installer still works before the first release or if the API is down.
            }
            if ($tag -is [string] -and $tag -cmatch '^v[0-9]+\.[0-9]+\.[0-9]+\z') {
                $source = "$defaultSource@$tag"
            } else {
                Write-Host 'No release tag available. Installing from main.'
                $source = $defaultSource
            }
        }
        if ($installed -cmatch '^sn00p v') {
            Write-Host 'Updating sn00p...'
            Invoke-Sn00pUv tool install --python 3.12 --managed-python --force -- $source
        } else {
            Write-Host 'Installing sn00p...'
            Invoke-Sn00pUv tool install --python 3.12 --managed-python -- $source
        }

        if ($env:SN00P_INSTALL_NO_SHELL -ne '1') {
            Invoke-Sn00pUv tool update-shell
        }
        Write-Host 'Open a new terminal, then run: sn00p'
    } catch {
        [Console]::Error.WriteLine("sn00p setup failed. $($_.Exception.Message)")
        # `irm ... | iex` runs in the user's own session: `exit` would close their window.
        if ($PSCommandPath) { exit 1 } else { return }
    }
}
