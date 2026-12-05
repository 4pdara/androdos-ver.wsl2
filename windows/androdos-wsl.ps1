# SPDX-License-Identifier: Apache-2.0
# AndroDos WSL engine adapter (container track C6).
#
# The AndroDos manager runs it like the Gesher adapter:
#   powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File androdos-wsl.ps1 install <apk>
#   powershell.exe ... -File androdos-wsl.ps1 <apk> --window      (install if needed, open, wait until closed)
# Other commands:
#   launch <package>          open an installed app and wait until it closes (Start menu shortcuts)
#   open <apk>                double-click handler: install if needed, then launch
#   uninstall <package|apk>   remove the app and its Start menu shortcut
#   list | status | doctor | stop | net-check | post-boot
#   display direct|nested [width height]   window mode (nested is the WSLg fallback)
#   share <folder> | share --clear         Windows folder shown in Android as Internal storage/Windows
# Output: one JSON object on stdout. Exit codes: 0 ok, 2 usage, 3 engine not installed, 4 failure.
# No param() block on purpose: arguments such as --window must reach $args untouched.

$ErrorActionPreference = 'Stop'
# The manager reads stdout as UTF-8 (labels may be Hebrew).
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
Import-Module (Join-Path $PSScriptRoot 'AndroDos.Wsl.psm1') -Force -DisableNameChecking
$paths = Get-AndroDosWslPaths

function Write-Result($Object, [int]$Code) {
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $Object -Depth 6 -Compress))
    exit $Code
}

function Fail([string]$Message, [int]$Code = 4) { Write-Result ([ordered]@{ ok = $false; error = $Message }) $Code }

function Get-Apps {
    $apps = Read-JsonFile $paths.Apps @()
    return @($apps | Where-Object { $_ })
}

function Save-Apps($Apps) { Write-JsonFile $paths.Apps @($Apps) }

function Get-SessionResult([string[]]$Arguments) {
    $response = Invoke-AndroDosSession $Arguments
    if (-not $response.ok) {
        $code = 4
        if ($response.exitCode -in 2, 3) { $code = $response.exitCode }
        Fail ([string]$response.error) $code
    }
    return $response.result
}

function Install-Apk([string]$Apk) {
    if (-not (Test-Path -LiteralPath $Apk -PathType Leaf)) { Fail "APK not found: $Apk" 2 }
    $full = (Resolve-Path -LiteralPath $Apk).ProviderPath
    $digest = Get-Sha256Hex $full
    $result = Get-SessionResult @('install', '--windows-path', $full)
    $package = [string]$result.package
    if (-not (Test-AndroidPackageName $package)) { Fail "Invalid package from the engine: $package" }
    $label = [string]$result.label
    if (-not $label) { $label = $package }
    $icon = $null
    if ($result.icon_png_base64) {
        if (-not (Test-Path -LiteralPath $paths.Icons)) { New-Item -ItemType Directory -Force -Path $paths.Icons | Out-Null }
        $icon = Join-Path $paths.Icons ($package + '.ico')
        # The app is already installed in Android; a bad icon only costs the shortcut its picture.
        try { [IO.File]::WriteAllBytes($icon, (ConvertTo-IcoBytes ([Convert]::FromBase64String($result.icon_png_base64)))) }
        catch { $icon = $null }
    }
    $apps = @(Get-Apps | Where-Object { $_.package -ne $package })
    $old = @(Get-Apps | Where-Object { $_.package -eq $package })
    foreach ($entry in $old) {
        if ($entry.shortcut -and (Test-Path -LiteralPath $entry.shortcut)) { Remove-Item -LiteralPath $entry.shortcut -Force }
    }
    $shortcut = New-AndroDosShortcut -Directory $paths.StartMenu -Name $label -Adapter $PSCommandPath -Package $package -Icon $icon
    $entry = [ordered]@{ package = $package; label = $label; apkSha256 = $digest; shortcut = $shortcut; icon = $icon
                         installedUtc = [DateTime]::UtcNow.ToString('o') }
    Save-Apps (@($apps) + @([pscustomobject]$entry))
    return $entry
}

function Find-AppByApk([string]$Apk) {
    if (-not (Test-Path -LiteralPath $Apk -PathType Leaf)) { return $null }
    $digest = Get-Sha256Hex (Resolve-Path -LiteralPath $Apk).ProviderPath
    return (Get-Apps | Where-Object { $_.apkSha256 -eq $digest } | Select-Object -First 1)
}

function Start-App([string]$Package) {
    if (-not (Test-AndroidPackageName $Package)) { Fail "Invalid package name: $Package" 2 }
    # Blocks while the app window is open; Android stops after the last app closes.
    $result = Get-SessionResult @('launch', $Package, '--wait')
    Write-Result ([ordered]@{ ok = $true; command = 'launch'; result = $result }) 0
}

$arguments = @($args | ForEach-Object { [string]$_ })
if ($arguments.Count -eq 0) { Fail 'usage: androdos-wsl.ps1 install <apk> | <apk> --window | launch <package> | uninstall <package> | status' 2 }
if (-not (Test-AndroDosDistro)) { Fail 'The AndroDos WSL engine is not installed. Run Install-AndroDos.ps1.' 3 }

$command = $arguments[0]
if ($command -ne 'install' -and $command.ToLowerInvariant().EndsWith('.apk') -and ($arguments -contains '--window')) {
    $app = Find-AppByApk $command
    if (-not $app) { $app = Install-Apk $command }
    Start-App $app.package
}

switch ($command) {
    'install' {
        if ($arguments.Count -ne 2) { Fail 'usage: install <apk>' 2 }
        Write-Result ([ordered]@{ ok = $true; command = 'install'; result = (Install-Apk $arguments[1]) }) 0
    }
    'open' {
        if ($arguments.Count -ne 2) { Fail 'usage: open <apk>' 2 }
        $app = Find-AppByApk $arguments[1]
        if (-not $app) { $app = Install-Apk $arguments[1] }
        Start-App $app.package
    }
    'launch' {
        if ($arguments.Count -ne 2) { Fail 'usage: launch <package>' 2 }
        Start-App $arguments[1]
    }
    'uninstall' {
        if ($arguments.Count -ne 2) { Fail 'usage: uninstall <package|apk>' 2 }
        $package = $arguments[1]
        if ($package.ToLowerInvariant().EndsWith('.apk')) {
            $app = Find-AppByApk $package
            if (-not $app) { Fail 'This APK is not installed in the AndroDos WSL engine.' 2 }
            $package = $app.package
        }
        $result = Get-SessionResult @('remove', $package)
        foreach ($entry in @(Get-Apps | Where-Object { $_.package -eq $package })) {
            if ($entry.shortcut -and (Test-Path -LiteralPath $entry.shortcut)) { Remove-Item -LiteralPath $entry.shortcut -Force }
            if ($entry.icon -and (Test-Path -LiteralPath $entry.icon)) { Remove-Item -LiteralPath $entry.icon -Force }
        }
        Save-Apps @(Get-Apps | Where-Object { $_.package -ne $package })
        Write-Result ([ordered]@{ ok = $true; command = 'uninstall'; result = $result }) 0
    }
    'display' {
        if ($arguments.Count -notin 2, 4 -or $arguments[1] -notin 'direct', 'nested') { Fail 'usage: display direct|nested [width height]' 2 }
        $session = @('configure', '--display', $arguments[1])
        if ($arguments.Count -eq 4) { $session += @('--width', [string][int]$arguments[2], '--height', [string][int]$arguments[3]) }
        [void](Get-SessionResult @('stop'))
        Write-Result ([ordered]@{ ok = $true; command = 'display'; result = (Get-SessionResult $session) }) 0
    }
    'share' {
        if ($arguments.Count -ne 2) { Fail 'usage: share <folder> | share --clear' 2 }
        if ($arguments[1] -eq '--clear') { $result = Get-SessionResult @('share', '--clear') }
        else {
            if (-not (Test-Path -LiteralPath $arguments[1] -PathType Container)) { Fail "Folder not found: $($arguments[1])" 2 }
            $result = Get-SessionResult @('share', '--windows-path', (Resolve-Path -LiteralPath $arguments[1]).ProviderPath)
        }
        Write-Result ([ordered]@{ ok = $true; command = 'share'; result = $result }) 0
    }
    { $_ -in 'list', 'status', 'doctor', 'stop', 'net-check', 'post-boot' } {
        Write-Result ([ordered]@{ ok = $true; command = $command; result = (Get-SessionResult @($command)) }) 0
    }
    default { Fail "Unknown command: $command" 2 }
}
