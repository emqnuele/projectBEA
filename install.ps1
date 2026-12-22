# ProjectBEA bootstrap — Windows.
#
#   irm https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.ps1 | iex
#
# or, from a clone:  .\install.ps1
#
# Installs uv if missing, syncs dependencies, builds the dashboard when Node is
# available, and hands over to the interactive wizard.

$ErrorActionPreference = "Stop"

function Step($text) { Write-Host "`n==> " -ForegroundColor Cyan -NoNewline; Write-Host $text -ForegroundColor White }
function Ok($text)   { Write-Host "  " -NoNewline; Write-Host "OK " -ForegroundColor Green -NoNewline; Write-Host $text }
function Warn($text) { Write-Host "  " -NoNewline; Write-Host "!  " -ForegroundColor Yellow -NoNewline; Write-Host $text }
function Die($text)  { Write-Host "`n  " -NoNewline; Write-Host "x  $text`n" -ForegroundColor Red; exit 1 }

# the wizard draws boxes and a wordmark; a console left on code page 437 turns
# every one of them into a question mark. Best effort: an old host may refuse.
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

$RepoUrl   = "https://github.com/emqnuele/projectBEA.git"
$TargetDir = if ($env:BEA_DIR) { $env:BEA_DIR } else { "projectBEA" }

# --- 1. the repository ------------------------------------------------------
# piped from irm there is no clone yet; run from one there is. Handle both.

if ((Test-Path "pyproject.toml") -and (Select-String -Path "pyproject.toml" -Pattern 'name = "projectbea"' -Quiet)) {
    Ok "already inside the repository"
} else {
    Step "Downloading ProjectBEA"
    # not installed for you on purpose: it needs admin, and a script people pipe
    # from irm should not be asking for it. A single-quoted here-string, so
    # nothing in the message is read as an escape or a variable.
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Die @'
git is required to download ProjectBEA.
    winget install --id Git.Git -e
  Then run this again. You can also download the repository as a zip, but then
  "uv run bea --update" cannot keep your prompts across a new version.
'@
    }
    if (Test-Path $TargetDir) { Die "$TargetDir already exists. Remove it, or run .\install.ps1 from inside it." }
    git clone --depth 1 $RepoUrl $TargetDir
    Set-Location $TargetDir
    Ok "cloned into $(Get-Location)"
}

# --- 2. uv ------------------------------------------------------------------

Step "Checking uv"
if (Get-Command uv -ErrorAction SilentlyContinue) {
    Ok "uv $((uv --version) -split ' ' | Select-Object -Last 1)"
} else {
    Warn "uv not found - installing from astral.sh"
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    # the installer edits the user PATH, which this process does not inherit
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Die "uv installed but is not on PATH. Open a new terminal and run .\install.ps1 again."
    }
    Ok "uv installed"
}

# --- 3. python dependencies -------------------------------------------------

Step "Installing Python dependencies"
Write-Host "  this downloads a few hundred MB the first time" -ForegroundColor DarkGray
uv sync
Ok "dependencies ready"

# --- 4. the javascript ------------------------------------------------------
# the dashboard is not the only javascript she has: her discord voice is a node
# program of its own, and installing only the dashboard left the skill switched
# on in the UI and dead in the process

Step "Building the dashboard and the discord bot"
if (Get-Command npm -ErrorAction SilentlyContinue) {
    uv run bea --install-node
    Ok "dashboard and discord bot ready"
} else {
    Warn "Node.js not found - skipping the dashboard and the discord bot."
    Warn "Install Node 22.12+ from https://nodejs.org, then run: uv run bea --install-node"
}

# --- 5. configuration -------------------------------------------------------

Step "Configuration"
uv run bea --setup

Write-Host "`n  She is installed." -ForegroundColor White -NoNewline
Write-Host "  Next:`n"
Write-Host "    uv run bea --web" -ForegroundColor White -NoNewline
Write-Host "       the dashboard on http://127.0.0.1:8000"
Write-Host "    uv run bea" -ForegroundColor White -NoNewline
Write-Host "             the same engine, in the terminal"
Write-Host "    uv run bea --doctor" -ForegroundColor White -NoNewline
Write-Host "    checks this machine and says what to fix`n"
Write-Host "  Everything she can do, written down: https://projectbea.emqnuele.dev/docs`n" -ForegroundColor DarkGray
