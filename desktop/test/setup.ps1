# Bea-Setup.exe, the way somebody uses it: it is opened, asks nothing, leaves her
# installed and on the screen, and its uninstaller takes her away. It goes over the
# one people have, the latest released. Screenshots go to shots/.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$shots = Join-Path $PSScriptRoot '..\shots'
New-Item -ItemType Directory -Force $shots | Out-Null

function Shot($name) {
    $screen = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $picture = New-Object System.Drawing.Bitmap $screen.Width, $screen.Height
    $pen = [System.Drawing.Graphics]::FromImage($picture)
    $pen.CopyFromScreen(0, 0, 0, 0, $picture.Size)
    $picture.Save((Join-Path $shots "$name.png"))
    $pen.Dispose(); $picture.Dispose()
}

function Until($what, $seconds, $check) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) {
        if (& $check) { return }
        Start-Sleep -Milliseconds 500
    }
    Shot 'setup-failed'
    throw "waited ${seconds}s for: $what"
}

$before = Join-Path $env:TEMP 'Bea-Setup-before.exe'
Invoke-WebRequest https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-Setup.exe -OutFile $before
Start-Process $before -ArgumentList '/S' -Wait
function Installed {
    @(Get-ChildItem HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall |
        Get-ItemProperty | Where-Object { $_.DisplayName -like 'Bea *' })
}
Until 'the released one to be installed' 60 { (Installed).Count -eq 1 }
Write-Host "there was $((Installed)[0].DisplayName)"

(New-Object -ComObject Shell.Application).MinimizeAll()
$setup = Start-Process (Join-Path $PSScriptRoot '..\dist\Bea-Setup.exe') -PassThru
foreach ($i in 1..4) {
    Start-Sleep 2
    if (-not $setup.HasExited) { Shot "0-setup-$i" }
}
Until 'the setup to end by itself' 180 { $setup.HasExited }
if ($setup.ExitCode -ne 0) { throw "the setup ended with $($setup.ExitCode)" }

$key = Installed
if ($key.Count -ne 1) { throw "she is $($key.Count) times among the installed apps of this person" }
$folder = (Split-Path $key[0].UninstallString.Split('"')[1])
Write-Host "now there is $($key[0].DisplayName), in $folder"
Until 'her app to be open' 60 { Get-Process Bea -ErrorAction SilentlyContinue | Where-Object MainWindowHandle }
Start-Sleep 4
Shot '0-setup-opened'
Get-Process Bea | Stop-Process -Force
Start-Sleep 2

$uninstaller = (Get-ChildItem $folder -Filter 'Uninstall*.exe').FullName
Start-Process $uninstaller
Start-Sleep 5
Shot '0-uninstall'
# it runs from a copy of its own, in the temporary folder
Get-Process | Where-Object { $_.Path -like "$env:TEMP*" -and $_.MainWindowTitle -like '*Bea*' } | Stop-Process -Force
Start-Process $uninstaller -ArgumentList '/S' -Wait
Until 'her to be uninstalled' 60 { -not (Test-Path (Join-Path $folder 'Bea.exe')) }
Write-Host 'and uninstalled'
