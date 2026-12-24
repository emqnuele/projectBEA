# ProjectBEA installer for Windows.
#
#   irm https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.ps1 | iex
#
# or, from a clone:  .\install.ps1
#
# Installs uv if it is missing and hands over to tools/bootstrap.py, which
# downloads her, makes her icon and opens her in the browser. No git, no Node.js
# and no administrator rights. The switches it takes are written there.

$ErrorActionPreference = "Stop"

# the wordmark is drawn in blocks; a console left on code page 437 turns every
# one of them into a question mark. Best effort: an old host may refuse.
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new() } catch {}

function Banner {
    # `#` unless the console has just promised it can carry the block character
    $ink = if ([Console]::OutputEncoding.CodePage -eq 65001) { [char]0x2588 } else { "#" }
    $art = @"
  ####  ####   ###    ### #####  #### #####       ####  #####  ###
  #   # #   # #   #    #  #     #       #         #   # #     #   #
  ####  ####  #   #    #  ####  #       #         ####  ####  #####
  #     #  #  #   # #  #  #     #       #         #   # #     #   #
  #     #   #  ###   ##   #####  ####   #         ####  ##### #   #
"@
    $wide = $true
    try { $wide = $Host.UI.RawUI.WindowSize.Width -ge 70 } catch {}
    if ($wide) {
        Write-Host ($art -replace "#", $ink) -ForegroundColor White
    } else {
        Write-Host "  projectBEA" -ForegroundColor White
    }
    Write-Host "  an AI persona engine" -ForegroundColor DarkGray
    Write-Host "  by emqnuele  ·  projectbea.emqnuele.dev  ·  emanuelefaraci.com" -ForegroundColor DarkGray
}

Banner

# inside a function, so a failure can `return`: `exit` in a script piped to iex
# closes the window with the reason still in it
function Install-Bea {
    # uv and its installer talk on stderr, which "Stop" takes for a failure
    $ErrorActionPreference = "Continue"
    $script:BeaExit = 1
    $branch = if ($env:BEA_BRANCH) { $env:BEA_BRANCH } else { "main" }
    $raw = if ($env:BEA_RAW) { $env:BEA_RAW } else { "https://raw.githubusercontent.com/emqnuele/projectBEA/$branch" }

    # an old windows speaks nothing newer than tls 1.0 until it is told to
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072 } catch {}

    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    }
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "`n  ...  Installing uv, which looks after the rest"
        # a process of its own: its script may `exit`, and that would close this window
        $said = powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex" 2>&1 | Out-String
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Write-Host "`n  x    uv could not be installed:`n$said" -ForegroundColor Red
            return
        }
    }

    $python = @("run", "--quiet", "--no-project", "--python", ">=3.11,<3.14", "--with", "dulwich>=0.24", "python")
    if ((Test-Path "pyproject.toml") -and (Select-String -Path "pyproject.toml" -Pattern 'name = "projectbea"' -Quiet)) {
        & uv @python "tools/bootstrap.py" "."
        $script:BeaExit = $LASTEXITCODE
        return
    }
    $folder = Join-Path ([IO.Path]::GetTempPath()) ("bea-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $folder | Out-Null
    $bootstrap = Join-Path $folder "bootstrap.py"
    try {
        try {
            Invoke-WebRequest -UseBasicParsing "$raw/tools/bootstrap.py" -OutFile $bootstrap -ErrorAction Stop
        } catch {
            Write-Host "`n  x    The installer could not be downloaded: $_" -ForegroundColor Red
            Write-Host "       Check the internet connection and run this again."
            return
        }
        # not piped anywhere: she draws on this console
        & uv @python $bootstrap
        $script:BeaExit = $LASTEXITCODE
    } finally {
        Remove-Item -Recurse -Force $folder -ErrorAction SilentlyContinue
    }
}

Install-Bea
# a script file reports how it went; piped to iex there is a window to keep open
if ($PSCommandPath) { exit $script:BeaExit }
# everything she can do, written down: https://projectbea.emqnuele.dev/docs
