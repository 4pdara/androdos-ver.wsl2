# SPDX-License-Identifier: Apache-2.0
<#
.SYNOPSIS
Installs the AndroDos WSL engine (container track C7).

.DESCRIPTION
Uses a bundle made by scripts/wsl-bundle.py (bundle.json, bzImage, rootfs tar,
Android image tar, windows scripts). Every file is checked against bundle.json.
Steps: check WSL (installs it when missing, then asks for a restart), copy the
kernel, back up and edit %USERPROFILE%\.wslconfig, restart WSL, import the
AndroDos distro, unpack the Android images, first Android boot.

The kernel line in .wslconfig is global: every WSL distro of this user,
Docker Desktop's included, boots the AndroDos kernel. The installer refuses to
replace another custom kernel unless -Force is given, and the uninstaller
restores the previous file.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File Install-AndroDos.ps1 -Bundle C:\Downloads\androdos-wsl-bundle
#>
param(
    [Parameter(Mandatory)][string]$Bundle,
    [ValidateSet('direct', 'nested')][string]$Display = 'direct',
    [string]$Keyboard = '',
    [switch]$AssociateApk,
    [switch]$Force,
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
trap {
    Write-Host ('Installation failed: ' + $_) -ForegroundColor Red
    Write-Host 'Uninstall-AndroDos.ps1 removes what was installed and restores .wslconfig.'
    exit 1
}
$here = $PSScriptRoot
Import-Module (Join-Path $here 'AndroDos.Wsl.psm1') -Force -DisableNameChecking
$paths = Get-AndroDosWslPaths

function Step([string]$Text) { Write-Host ('==> ' + $Text) }
function Confirm-Step([string]$Question) {
    if ($Yes) { return }
    $answer = Read-Host ($Question + ' [y/N]')
    if ($answer -notmatch '^(y|yes)$') { throw 'Cancelled by the user.' }
}

# 1. WSL itself (Virtual Machine Platform + the Store WSL with WSLg).
Step 'Checking WSL'
$wslExe = Join-Path $env:SystemRoot 'System32\wsl.exe'
$version = $null
if (Test-Path -LiteralPath $wslExe) { $version = Invoke-Wsl @('--version') }
if ($null -eq $version -or $version.ExitCode -ne 0) {
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $admin) {
        throw 'WSL is missing or too old. Run this installer once as Administrator to install WSL, restart Windows, then run it again as yourself.'
    }
    Step 'Installing WSL (no Linux distribution). Windows must restart afterwards.'
    & $wslExe --install --no-distribution
    Write-Host 'Restart Windows, then run Install-AndroDos.ps1 again (not as Administrator).'
    exit 3010
}
if ($version.Output -notmatch 'WSLg') { Write-Warning 'wsl --version does not list WSLg; Android windows need WSLg.' }
if (Test-AndroDosDistro) { throw 'The AndroDos distro already exists. Run Uninstall-AndroDos.ps1 first.' }

# 2. Bundle integrity.
Step 'Verifying the bundle'
$manifestPath = Join-Path $Bundle 'bundle.json'
if (-not (Test-Path -LiteralPath $manifestPath)) { throw "bundle.json not found in $Bundle" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($manifest.kind -ne 'AndroDos WSL engine bundle') { throw 'Not an AndroDos WSL bundle.' }
foreach ($file in $manifest.files) {
    $path = Join-Path $Bundle $file.path
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing bundle file: $($file.path)" }
    if ((Get-Item -LiteralPath $path).Length -ne [long]$file.bytes -or (Get-Sha256Hex $path) -ne $file.sha256) {
        throw "Bundle file does not match bundle.json: $($file.path)"
    }
}
function Get-BundleFile([string]$Role) {
    $file = @($manifest.files | Where-Object { $_.role -eq $Role })
    if ($file.Count -ne 1) { throw "bundle.json must list exactly one $Role file" }
    return (Join-Path $Bundle $file[0].path)
}
$kernelSource = Get-BundleFile 'kernel'
$rootfs = Get-BundleFile 'rootfs'
$images = Get-BundleFile 'images'

# 3. .wslconfig (global): back up, then point it at our kernel.
$current = ''
if (Test-Path -LiteralPath $paths.WslConfig) { $current = [IO.File]::ReadAllText($paths.WslConfig) }
$existingKernel = Get-WslConfigKernel $current
if ($existingKernel -and -not (Test-SameWindowsPath $existingKernel $paths.Kernel) -and -not $Force) {
    throw ".wslconfig already uses another kernel ($existingKernel). Use -Force to replace it; Uninstall-AndroDos.ps1 restores it."
}
$docker = Get-DockerWslDistros (Get-WslDistroNames)
if ($docker.Count -gt 0) {
    Write-Warning ('Docker Desktop uses WSL2 here (' + ($docker -join ', ') + '). After this step Docker Desktop boots ' +
        'the AndroDos kernel too, and WSL restarts, which stops Docker and its running containers. The AndroDos kernel ' +
        'builds in the options Docker needs, but check Docker afterwards (for example: docker run --rm hello-world). ' +
        'Uninstall-AndroDos.ps1 restores the previous .wslconfig and kernel.')
}
Confirm-Step ('AndroDos sets kernel= in ' + $paths.WslConfig + ' (all WSL distros, Docker included, will use it) and restarts WSL, stopping running distros. Continue?')
Step 'Installing the kernel'
foreach ($dir in @($paths.Root, (Split-Path $paths.Kernel), $paths.Bin, $paths.Logs)) {
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
}
Copy-Item -LiteralPath $kernelSource -Destination $paths.Kernel -Force
$state = [ordered]@{
    version = $manifest.version; installedUtc = [DateTime]::UtcNow.ToString('o'); kernel = $paths.Kernel
    wslconfigExisted = (Test-Path -LiteralPath $paths.WslConfig); previousKernel = $existingKernel
    apkAssociation = $null; bundle = $manifest.files
}
if ($state.wslconfigExisted -and -not (Test-Path -LiteralPath $paths.Backup)) {
    Copy-Item -LiteralPath $paths.WslConfig -Destination $paths.Backup
}
Write-JsonFile $paths.State $state
[IO.File]::WriteAllText($paths.WslConfig, (Set-WslConfigKernel $current $paths.Kernel), (New-Object System.Text.UTF8Encoding($false)))

Step 'Restarting WSL with the AndroDos kernel'
[void](Invoke-Wsl @('--shutdown'))

# 4. Distro and Android images.
Step 'Importing the AndroDos distro'
$result = Invoke-Wsl @('--import', $DistroName, $paths.Distro, $rootfs, '--version', '2')
if ($result.ExitCode -ne 0) { throw ('wsl --import failed: ' + $result.Output) }
$release = Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--', 'uname', '-r')
if ($release.Output -notmatch 'microsoft-standard-WSL2\+') {
    throw ('The AndroDos kernel is not running (uname -r: ' + $release.Output + '). Check ' + $paths.WslConfig)
}
Step 'Unpacking the Android images'
$response = Invoke-AndroDosSession @('import-images', '--windows-path', $images)
if (-not $response.ok) { throw ('import-images failed: ' + $response.error) }

# 5. Adapter scripts.
foreach ($name in @('androdos-wsl.ps1', 'AndroDos.Wsl.psm1', 'Uninstall-AndroDos.ps1')) {
    Copy-Item -LiteralPath (Join-Path $here $name) -Destination (Join-Path $paths.Bin $name) -Force
}

# 6. First boot (waydroid init, display mode, network fix, keyboard layouts).
if (-not $Keyboard) {
    $Keyboard = 'english_us'
    try {
        if (@(Get-WinUserLanguageList | Where-Object { $_.LanguageTag -like 'he*' }).Count -gt 0) { $Keyboard = 'english_us,hebrew' }
    } catch { }
}
Step "First Android boot (display $Display, keyboard $Keyboard). This can take several minutes."
$response = Invoke-AndroDosSession @('setup', '--display', $Display, '--keyboard', $Keyboard)
$response | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $paths.Logs 'setup.json') -Encoding UTF8
if (-not $response.ok) { throw ('First boot failed: ' + $response.error + ' (see ' + $paths.Logs + ')') }

# 7. Optional: double-click on an APK installs and opens it.
if ($AssociateApk) {
    $classes = 'HKCU:\Software\Classes'
    $previous = (Get-ItemProperty -LiteralPath "$classes\.apk" -ErrorAction SilentlyContinue).'(default)'
    $command = '"' + (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') +
        '" -NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $paths.Bin 'androdos-wsl.ps1') + '" open "%1"'
    New-Item -Path "$classes\AndroDos.WslApk\shell\open\command" -Force | Out-Null
    Set-Item -LiteralPath "$classes\AndroDos.WslApk" -Value 'Android app (AndroDos)'
    Set-Item -LiteralPath "$classes\AndroDos.WslApk\shell\open\command" -Value $command
    New-Item -Path "$classes\.apk" -Force | Out-Null
    Set-Item -LiteralPath "$classes\.apk" -Value 'AndroDos.WslApk'
    $state.apkAssociation = [ordered]@{ previous = $previous }
    Write-JsonFile $paths.State $state
}

Step 'Done'
[ordered]@{ ok = $true; distro = $DistroName; kernel = $paths.Kernel; display = $Display; keyboard = $Keyboard
            adapter = (Join-Path $paths.Bin 'androdos-wsl.ps1'); setup = $response.result } | ConvertTo-Json -Depth 6
