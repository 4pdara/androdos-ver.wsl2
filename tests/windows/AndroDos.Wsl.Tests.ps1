# SPDX-License-Identifier: Apache-2.0
# Tests for the Windows-side pure functions and a parse check of every script.
# Runs on pwsh (CI: Linux runner); no WSL or Windows APIs are called.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Import-Module (Join-Path $repo 'windows/AndroDos.Wsl.psm1') -Force -DisableNameChecking
$script:failures = 0
$script:count = 0

function Check([string]$Name, [scriptblock]$Test) {
    $script:count++
    try {
        $value = & $Test
        if ($value -ne $true) { throw "returned $value" }
        Write-Host "ok   $Name"
    } catch {
        $script:failures++
        Write-Host "FAIL $Name : $_"
    }
}

# Every script must parse, and stay ASCII for Windows PowerShell 5.1.
foreach ($file in Get-ChildItem (Join-Path $repo 'windows') -Include '*.ps1', '*.psm1' -Recurse) {
    Check "parse $($file.Name)" {
        $tokens = $null; $errors = $null
        [void][System.Management.Automation.Language.Parser]::ParseFile($file.FullName, [ref]$tokens, [ref]$errors)
        if ($errors.Count) { throw ($errors | ForEach-Object { $_.Message }) -join '; ' }
        $bytes = [IO.File]::ReadAllBytes($file.FullName)
        -not ($bytes | Where-Object { $_ -gt 127 })
    }
}

$kernel = 'C:\Users\Dana Levi\AppData\Local\AndroDos\wsl\kernel\bzImage'

Check 'kernel added to an empty .wslconfig' {
    $out = Set-WslConfigKernel '' $kernel
    $out -eq "[wsl2]`r`nkernel=C:\\Users\\Dana Levi\\AppData\\Local\\AndroDos\\wsl\\kernel\\bzImage`r`n"
}
Check 'kernel read back with escaped backslashes' {
    (Get-WslConfigKernel (Set-WslConfigKernel '' $kernel)) -eq $kernel
}
Check 'existing [wsl2] keeps other keys' {
    $out = Set-WslConfigKernel "[wsl2]`nmemory=8GB`nswap=0`n" $kernel
    $first = (($out -split "`r`n")[0..2]) -join '|'
    $first -eq ('[wsl2]|kernel=' + ($kernel -replace '\\', '\\') + '|memory=8GB')
}
Check 'existing kernel line replaced, [experimental] untouched' {
    $source = "[wsl2]`nkernel=C:\\old\\vmlinux`n[experimental]`nkernel=ignored`n"
    $out = Set-WslConfigKernel $source $kernel
    ($out -split "`r`n" | Where-Object { $_ -like 'kernel=*' }).Count -eq 2 -and
        (Get-WslConfigKernel $out) -eq $kernel -and $out -match 'kernel=ignored'
}
Check 'kernel only read from [wsl2]' {
    $null -eq (Get-WslConfigKernel "[experimental]`nkernel=C:\\x`n")
}
Check 'quoted and forward-slash kernel paths' {
    (Get-WslConfigKernel "[WSL2]`n kernel = `"C:\\k\\bz`" `n") -eq 'C:\k\bz' -and
        (Test-SameWindowsPath 'c:/k/bz' 'C:\K\BZ')
}
Check 'kernel removed, other content kept' {
    $out = Remove-WslConfigKernel (Set-WslConfigKernel "[wsl2]`nmemory=8GB`n" $kernel) $kernel
    $out -eq "[wsl2]`r`nmemory=8GB`r`n"
}
Check 'foreign kernel line is not removed' {
    $source = "[wsl2]`r`nkernel=C:\\other\\bzImage`r`n"
    (Remove-WslConfigKernel $source $kernel) -eq $source
}
Check 'ico wraps the png' {
    $png = [byte[]](0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52, 0, 0, 0, 48, 0, 0, 1, 0, 8, 6, 0, 0, 0)
    $ico = ConvertTo-IcoBytes $png
    $ico.Length -eq 22 + $png.Length -and $ico[2] -eq 1 -and $ico[4] -eq 1 -and $ico[6] -eq 48 -and $ico[7] -eq 0 -and
        [BitConverter]::ToUInt32($ico, 14) -eq $png.Length -and [BitConverter]::ToUInt32($ico, 18) -eq 22 -and $ico[22] -eq 0x89
}
Check 'ico rejects non-png' {
    try { [void](ConvertTo-IcoBytes ([byte[]](1..30))); $false } catch { $true }
}
Check 'safe shortcut names keep Hebrew' {
    (Get-SafeFileName 'מרקור: notes/<x>?' 'p') -eq 'מרקור notesx' -and (Get-SafeFileName '...' 'net.x') -eq 'net.x'
}
Check 'package names' {
    (Test-AndroidPackageName 'net.gsantner.markor') -and -not (Test-AndroidPackageName 'bad name') -and
        -not (Test-AndroidPackageName 'nodot') -and -not (Test-AndroidPackageName 'a.b; rm -rf')
}
Check 'session output: last JSON line wins over noise' {
    $parsed = ConvertFrom-SessionOutput "warning: x`n{`"ok`": false}`n{`"ok`": true, `"result`": {`"label`": `"\u05de`"}}`n"
    $parsed.ok -eq $true -and $parsed.result.label -eq [string][char]0x05de
}
Check 'session output: none' { $null -eq (ConvertFrom-SessionOutput 'wsl: error') }

Check 'wsl --list --quiet parsed, NUL padding and blank lines dropped' {
    $names = ConvertFrom-WslListOutput "docker-desktop`r`n`0`nUbuntu-24.04 `r`n`r`n"
    $names.Count -eq 2 -and $names[0] -eq 'docker-desktop' -and $names[1] -eq 'Ubuntu-24.04'
}
Check 'Docker Desktop distros detected' {
    $found = Get-DockerWslDistros @('Ubuntu', 'docker-desktop', 'docker-desktop-data', 'AndroDos', 'my-docker-desktop')
    $found.Count -eq 2 -and $found -contains 'docker-desktop' -and $found -contains 'docker-desktop-data'
}
Check 'no Docker distros' { (Get-DockerWslDistros @('Ubuntu', 'AndroDos')).Count -eq 0 }
Check 'installer warns about Docker Desktop before changing .wslconfig' {
    $text = [IO.File]::ReadAllText((Join-Path $repo 'windows/Install-AndroDos.ps1'))
    $warn = $text.IndexOf('Get-DockerWslDistros'); $write = $text.IndexOf('[IO.File]::WriteAllText($paths.WslConfig')
    $warn -gt 0 -and $write -gt $warn -and $text.IndexOf('Docker Desktop uses WSL2 here') -gt 0
}

Write-Host "$($script:count - $script:failures)/$script:count passed"
if ($script:failures) { exit 1 }
