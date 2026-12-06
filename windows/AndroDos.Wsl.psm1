# SPDX-License-Identifier: Apache-2.0
# AndroDos WSL engine: shared functions for the adapter (androdos-wsl.ps1),
# the installer and the uninstaller. Windows PowerShell 5.1 compatible and
# ASCII-only on purpose (5.1 reads BOM-less scripts in the ANSI code page).
Set-StrictMode -Version 2.0

$script:DistroName = 'AndroDos'

function Get-AndroDosWslPaths {
    param([string]$Root = (Join-Path $env:LOCALAPPDATA 'AndroDos\wsl'))
    [pscustomobject]@{
        Root       = $Root
        Bin        = Join-Path $Root 'bin'
        Kernel     = Join-Path $Root 'kernel\bzImage'
        Distro     = Join-Path $Root 'distro'
        Icons      = Join-Path $Root 'icons'
        Logs       = Join-Path $Root 'logs'
        State      = Join-Path $Root 'state.json'
        Apps       = Join-Path $Root 'apps.json'
        Backup     = Join-Path $Root 'wslconfig.backup'
        WslConfig  = Join-Path $env:USERPROFILE '.wslconfig'
        StartMenu  = Join-Path ([Environment]::GetFolderPath('Programs')) 'AndroDos'
    }
}

# ----- .wslconfig (global to all of the user's WSL distros) -----------------

function Split-WslConfigLines([string]$Content) {
    if ([string]::IsNullOrEmpty($Content)) { return ,@() }
    return ,($Content -split "\r?\n")
}

function Get-WslConfigKernel {
    param([string]$Content)
    $section = ''
    foreach ($line in (Split-WslConfigLines $Content)) {
        $trimmed = $line.Trim()
        if ($trimmed -match '^\[(.+)\]$') { $section = $Matches[1].Trim().ToLowerInvariant(); continue }
        if ($section -eq 'wsl2' -and $trimmed -match '^kernel\s*=\s*(.*)$') {
            $value = $Matches[1].Trim()
            if ($value.Length -ge 2 -and $value.StartsWith('"') -and $value.EndsWith('"')) { $value = $value.Substring(1, $value.Length - 2) }
            return ($value -replace '\\\\', '\')
        }
    }
    return $null
}

function ConvertTo-WslConfigValue([string]$Path) { return ($Path -replace '\\', '\\') }

function Test-SameWindowsPath([string]$A, [string]$B) {
    if (-not $A -or -not $B) { return $false }
    $na = ($A -replace '/', '\').TrimEnd('\')
    $nb = ($B -replace '/', '\').TrimEnd('\')
    return [string]::Equals($na, $nb, [StringComparison]::OrdinalIgnoreCase)
}

function Set-WslConfigKernel {
    param([string]$Content, [Parameter(Mandatory)][string]$KernelPath)
    $value = 'kernel=' + (ConvertTo-WslConfigValue $KernelPath)
    $lines = New-Object System.Collections.Generic.List[string]
    foreach ($l in (Split-WslConfigLines $Content)) { $lines.Add($l) }
    while ($lines.Count -gt 0 -and $lines[$lines.Count - 1] -eq '') { $lines.RemoveAt($lines.Count - 1) }
    $section = ''; $wsl2 = -1; $done = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $trimmed = $lines[$i].Trim()
        if ($trimmed -match '^\[(.+)\]$') {
            $section = $Matches[1].Trim().ToLowerInvariant()
            if ($section -eq 'wsl2' -and $wsl2 -lt 0) { $wsl2 = $i }
            continue
        }
        if ($section -eq 'wsl2' -and $trimmed -match '^kernel\s*=') { $lines[$i] = $value; $done = $true; break }
    }
    if (-not $done) {
        if ($wsl2 -ge 0) { $lines.Insert($wsl2 + 1, $value) }
        else {
            if ($lines.Count -gt 0) { $lines.Add('') }
            $lines.Add('[wsl2]'); $lines.Add($value)
        }
    }
    return (($lines -join "`r`n") + "`r`n")
}

function Remove-WslConfigKernel {
    param([string]$Content, [Parameter(Mandatory)][string]$KernelPath)
    $section = ''
    $kept = New-Object System.Collections.Generic.List[string]
    foreach ($line in (Split-WslConfigLines $Content)) {
        $trimmed = $line.Trim()
        if ($trimmed -match '^\[(.+)\]$') { $section = $Matches[1].Trim().ToLowerInvariant() }
        elseif ($section -eq 'wsl2' -and $trimmed -match '^kernel\s*=\s*(.*)$') {
            $one = Get-WslConfigKernel ("[wsl2]`n" + $trimmed)
            if (Test-SameWindowsPath $one $KernelPath) { continue }
        }
        $kept.Add($line)
    }
    while ($kept.Count -gt 0 -and $kept[$kept.Count - 1] -eq '') { $kept.RemoveAt($kept.Count - 1) }
    if ($kept.Count -eq 0) { return '' }
    return (($kept -join "`r`n") + "`r`n")
}

# ----- files -----------------------------------------------------------------

function Get-Sha256Hex([Parameter(Mandatory)][string]$Path) {
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}

function Read-JsonFile([string]$Path, $Default) {
    if (-not (Test-Path -LiteralPath $Path)) { return $Default }
    return (Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Write-JsonFile([string]$Path, $Value) {
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $temporary = $Path + '.tmp'
    $json = ConvertTo-Json -InputObject $Value -Depth 6
    [IO.File]::WriteAllText($temporary, $json, (New-Object System.Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $temporary -Destination $Path -Force
}

function ConvertTo-IcoBytes {
    # An .ico file may hold a PNG image directly (Windows Vista and later).
    param([Parameter(Mandatory)][byte[]]$Png)
    if ($Png.Length -lt 24 -or $Png[0] -ne 0x89 -or $Png[1] -ne 0x50 -or $Png[2] -ne 0x4E -or $Png[3] -ne 0x47) {
        throw 'Icon is not a PNG image.'
    }
    $width = ([int]$Png[16] -shl 24) -bor ([int]$Png[17] -shl 16) -bor ([int]$Png[18] -shl 8) -bor [int]$Png[19]
    $height = ([int]$Png[20] -shl 24) -bor ([int]$Png[21] -shl 16) -bor ([int]$Png[22] -shl 8) -bor [int]$Png[23]
    $stream = New-Object System.IO.MemoryStream
    $writer = New-Object System.IO.BinaryWriter($stream)
    $writer.Write([UInt16]0); $writer.Write([UInt16]1); $writer.Write([UInt16]1)
    $writer.Write([byte]$(if ($width -ge 256) { 0 } else { $width }))
    $writer.Write([byte]$(if ($height -ge 256) { 0 } else { $height }))
    $writer.Write([byte]0); $writer.Write([byte]0)
    $writer.Write([UInt16]1); $writer.Write([UInt16]32)
    $writer.Write([UInt32]$Png.Length); $writer.Write([UInt32]22)
    $writer.Write($Png)
    $writer.Flush()
    return ,$stream.ToArray()
}

function Get-SafeFileName([string]$Name, [string]$Fallback) {
    $invalid = [IO.Path]::GetInvalidFileNameChars() + [char[]]'<>:"/\|?*'
    $clean = -join ($Name.ToCharArray() | Where-Object { $invalid -notcontains $_ -and [int]$_ -ge 32 })
    $clean = $clean.Trim().TrimEnd('.')
    if (-not $clean) { $clean = $Fallback }
    if ($clean.Length -gt 80) { $clean = $clean.Substring(0, 80) }
    return $clean
}

function Test-AndroidPackageName([string]$Name) {
    return ($Name.Length -le 240 -and $Name -cmatch '^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$')
}

# ----- WSL -------------------------------------------------------------------

function Get-WslExe {
    $path = Join-Path $env:SystemRoot 'System32\wsl.exe'
    if (-not (Test-Path -LiteralPath $path)) { throw 'WSL is not installed (wsl.exe not found).' }
    return $path
}

function Invoke-Wsl {
    # Returns @{ ExitCode; Output } with wsl.exe's own messages in UTF-8.
    param([Parameter(Mandatory)][string[]]$Arguments)
    # PowerShell 5.1 turns native stderr into terminating errors under 'Stop'.
    $ErrorActionPreference = 'Continue'
    $previous = $env:WSL_UTF8
    $env:WSL_UTF8 = '1'
    try {
        $output = & (Get-WslExe) @Arguments 2>&1 | ForEach-Object { "$_" }
        return [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = ($output -join "`n") }
    } finally { $env:WSL_UTF8 = $previous }
}

function ConvertFrom-WslListOutput([string]$Text) {
    # Distro names from `wsl --list --quiet` (one per line, maybe NUL-padded).
    return @($Text -split "`n" | ForEach-Object { $_.Trim([char]0, ' ', "`r", "`t") } | Where-Object { $_ })
}

function Get-DockerWslDistros([string[]]$Names) {
    # Docker Desktop's WSL2 backend runs in these distros; they share the kernel.
    return @($Names | Where-Object { $_ -match '^docker-desktop(-data)?$' })
}

function Get-WslDistroNames {
    $result = Invoke-Wsl @('--list', '--quiet')
    if ($result.ExitCode -ne 0) { return @() }
    return (ConvertFrom-WslListOutput $result.Output)
}

function Test-AndroDosDistro {
    return ((Get-WslDistroNames) -contains $script:DistroName)
}

function ConvertFrom-SessionOutput([string]$Text) {
    # androdos-session prints exactly one JSON object; take the last JSON line.
    $lines = @($Text -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_.StartsWith('{') })
    if ($lines.Count -eq 0) { return $null }
    return ($lines[$lines.Count - 1] | ConvertFrom-Json)
}

function Invoke-AndroDosSession {
    param([Parameter(Mandatory)][string[]]$Arguments, [switch]$Passthru)
    $wslArgs = @('-d', $script:DistroName, '-u', 'root', '--', '/usr/bin/androdos-session') + $Arguments
    $result = Invoke-Wsl $wslArgs
    $parsed = ConvertFrom-SessionOutput $result.Output
    if ($null -eq $parsed) {
        $parsed = [pscustomobject]@{ ok = $false; command = $Arguments[0]; error = ('no response from the AndroDos distro: ' + $result.Output) }
    }
    $parsed | Add-Member -NotePropertyName exitCode -NotePropertyValue $result.ExitCode -Force
    return $parsed
}

# ----- Start menu --------------------------------------------------------------

function New-AndroDosShortcut {
    param([Parameter(Mandatory)][string]$Directory, [Parameter(Mandatory)][string]$Name,
          [Parameter(Mandatory)][string]$Adapter, [Parameter(Mandatory)][string]$Package, [string]$Icon)
    if (-not (Test-AndroidPackageName $Package)) { throw "Invalid package name: $Package" }
    if (-not (Test-Path -LiteralPath $Directory)) { New-Item -ItemType Directory -Force -Path $Directory | Out-Null }
    $path = Join-Path $Directory ((Get-SafeFileName $Name $Package) + '.lnk')
    $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $powershell
    $link.Arguments = '-NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $Adapter + '" launch ' + $Package
    $link.WindowStyle = 7
    $link.Description = $Name
    $link.WorkingDirectory = Split-Path -Parent $Adapter
    if ($Icon -and (Test-Path -LiteralPath $Icon)) { $link.IconLocation = $Icon + ',0' }
    $link.Save()
    return $path
}

Export-ModuleMember -Function * -Variable DistroName
