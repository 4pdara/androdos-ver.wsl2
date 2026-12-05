# SPDX-License-Identifier: Apache-2.0
<#
.SYNOPSIS
Removes the AndroDos WSL engine (container track C7).

.DESCRIPTION
Unregisters the AndroDos distro (this deletes every Android app and its data),
removes the Start menu shortcuts and the optional .apk association, and puts
%USERPROFILE%\.wslconfig back: the saved copy is restored when the kernel line
still points to AndroDos; a kernel line changed since then is left alone.
Finally WSL is shut down so the other distros boot the previous kernel.
#>
param([switch]$Yes, [switch]$KeepWslRunning)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'AndroDos.Wsl.psm1') -Force -DisableNameChecking
$paths = Get-AndroDosWslPaths
$state = Read-JsonFile $paths.State $null

if (-not $Yes) {
    $answer = Read-Host 'This deletes the AndroDos Android system with all its apps and data, and restarts WSL. Continue? [y/N]'
    if ($answer -notmatch '^(y|yes)$') { Write-Host 'Cancelled.'; exit 1 }
}
$report = [ordered]@{ ok = $true; distroRemoved = $false; wslconfig = 'unchanged'; shortcuts = 0; association = 'none' }

if (Test-AndroDosDistro) {
    [void](Invoke-AndroDosSession @('stop'))
    $result = Invoke-Wsl @('--unregister', $DistroName)
    if ($result.ExitCode -ne 0) { throw ('wsl --unregister failed: ' + $result.Output) }
    $report.distroRemoved = $true
}

if (Test-Path -LiteralPath $paths.StartMenu) {
    $report.shortcuts = @(Get-ChildItem -LiteralPath $paths.StartMenu -Filter '*.lnk').Count
    Remove-Item -LiteralPath $paths.StartMenu -Recurse -Force
}

$classes = 'HKCU:\Software\Classes'
$apk = (Get-ItemProperty -LiteralPath "$classes\.apk" -ErrorAction SilentlyContinue).'(default)'
if ($apk -eq 'AndroDos.WslApk') {
    $previous = $null
    if ($state -and $state.apkAssociation) { $previous = $state.apkAssociation.previous }
    if ($previous) { Set-Item -LiteralPath "$classes\.apk" -Value $previous; $report.association = 'restored' }
    else { Remove-Item -LiteralPath "$classes\.apk" -Recurse -Force; $report.association = 'removed' }
}
if (Test-Path -LiteralPath "$classes\AndroDos.WslApk") { Remove-Item -LiteralPath "$classes\AndroDos.WslApk" -Recurse -Force }

if (Test-Path -LiteralPath $paths.WslConfig) {
    $current = [IO.File]::ReadAllText($paths.WslConfig)
    if (Test-SameWindowsPath (Get-WslConfigKernel $current) $paths.Kernel) {
        if (Test-Path -LiteralPath $paths.Backup) {
            Copy-Item -LiteralPath $paths.Backup -Destination $paths.WslConfig -Force
            $report.wslconfig = 'restored from backup'
        } else {
            $rest = Remove-WslConfigKernel $current $paths.Kernel
            if ($rest.Trim() -eq '' -or $rest.Trim() -eq '[wsl2]') { Remove-Item -LiteralPath $paths.WslConfig -Force; $report.wslconfig = 'removed (AndroDos created it)' }
            else { [IO.File]::WriteAllText($paths.WslConfig, $rest, (New-Object System.Text.UTF8Encoding($false))); $report.wslconfig = 'AndroDos kernel line removed' }
        }
    } elseif (Get-WslConfigKernel $current) {
        Write-Warning '.wslconfig points to a kernel that is not AndroDos; it was left unchanged.'
    }
}

if (-not $KeepWslRunning) { [void](Invoke-Wsl @('--shutdown')) }
if (Test-Path -LiteralPath $paths.Root) {
    # This script may be running from bin\; delete the rest and leave bin for last.
    Get-ChildItem -LiteralPath $paths.Root | Where-Object { $_.FullName -ne $paths.Bin } | Remove-Item -Recurse -Force
    if (-not ($PSScriptRoot -and (Test-SameWindowsPath $PSScriptRoot $paths.Bin))) { Remove-Item -LiteralPath $paths.Root -Recurse -Force }
}
$report | ConvertTo-Json
