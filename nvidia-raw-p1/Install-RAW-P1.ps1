[CmdletBinding()]
param([switch]$Install, [string]$BackupRoot = "$env:ProgramData\NVIDIA-RAW-P1-Backups")
$ErrorActionPreference = 'Stop'
$driver = Join-Path $PSScriptRoot 'Display.Driver'
$manifestPath = Join-Path $PSScriptRoot 'Audit\core-manifest.json'
$summaryPath = Join-Path $PSScriptRoot 'Audit\summary.json'
if (!(Test-Path -LiteralPath $driver -PathType Container) -or !(Test-Path -LiteralPath $manifestPath)) {
    throw 'Candidate or manifest missing.'
}
$summary = Get-Content -LiteralPath $summaryPath -Raw | ConvertFrom-Json
if (!$summary.candidate_install_allowed) { throw 'Audit blocked installation.' }
$manifest = @(Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json)
$root = [IO.Path]::GetFullPath($driver).TrimEnd('\') + '\'
$expected = @{}
foreach ($entry in $manifest) {
    $path = [IO.Path]::GetFullPath((Join-Path $driver $entry.path))
    if (!$path.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) { throw 'Invalid manifest path.' }
    if ($expected.ContainsKey($path)) { throw 'Duplicate manifest path.' }
    $expected[$path] = $true
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing file: $($entry.path)" }
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $entry.sha256) {
        throw "Hash mismatch: $($entry.path)"
    }
}
$actual = @(Get-ChildItem -LiteralPath $driver -Recurse -File -Force)
if ($actual.Count -ne $expected.Count) { throw 'Unexpected files in driver directory.' }
foreach ($file in $actual) {
    if (!$expected.ContainsKey($file.FullName)) { throw "Unexpected file: $($file.Name)" }
}
Write-Host "P1 file hashes verified. Files: $($actual.Count)"
if (!$Install) { Write-Host 'No system changes. Run with -Install to request installation.'; return }
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator rights required.' }
$catalogs = @(Get-ChildItem -LiteralPath $driver -Filter '*.cat' -Recurse -File)
if (!$catalogs.Count) { throw 'No driver catalogs found.' }
foreach ($cat in $catalogs) {
    $signature = Get-AuthenticodeSignature -LiteralPath $cat.FullName
    if ($signature.Status -ne 'Valid') { throw "Catalog signature not valid: $($cat.Name) ($($signature.Status))" }
}
$gpus = @(Get-CimInstance Win32_PnPSignedDriver | Where-Object {
    $_.DeviceClass -eq 'DISPLAY' -and $_.DeviceID -match '^PCI\\VEN_10DE&DEV_[0-9A-F]{4}'
})
if (!$gpus.Count) { throw 'No installed NVIDIA display driver found. Backup cannot be made.' }
$infFiles = @(Get-ChildItem -LiteralPath $driver -Filter '*.inf' -Recurse -File)
foreach ($gpu in $gpus) {
    $id = [regex]::Match($gpu.DeviceID, 'VEN_10DE&DEV_[0-9A-F]{4}', 'IgnoreCase').Value
    $match = $false
    foreach ($inf in $infFiles) {
        if (Select-String -LiteralPath $inf.FullName -Pattern $id -SimpleMatch -Quiet) { $match = $true; break }
    }
    if (!$match) { throw "No INF mentions the installed GPU ID $id." }
    if ($gpu.InfName -notmatch '^oem[0-9]+\.inf$') { throw 'Installed driver is not a recognized OEM INF.' }
}
$backup = Join-Path $BackupRoot (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
New-Item -ItemType Directory -Path $backup -Force | Out-Null
$gpus | Select-Object DeviceID,DeviceName,DriverVersion,InfName | ConvertTo-Json -Depth 4 |
    Set-Content -LiteralPath (Join-Path $backup 'previous-display.json') -Encoding UTF8
$log = Join-Path $backup 'pnputil.log'
foreach ($infName in @($gpus.InfName | Sort-Object -Unique)) {
    & pnputil.exe /export-driver $infName $backup 2>&1 | Tee-Object -FilePath $log -Append
    if ($LASTEXITCODE -ne 0) { throw "Backup failed for $infName. Installation stopped." }
}
Write-Host "Previous display driver exported to $backup"
& pnputil.exe /add-driver (Join-Path $driver '*.inf') /subdirs /install 2>&1 | Tee-Object -FilePath $log -Append
$code = $LASTEXITCODE
if ($code -notin @(0,3010)) { throw "PnPUtil failed with exit code $code. See $log" }
if ($code -eq 3010) { Write-Host 'Restart required.' }
Write-Host 'PnPUtil completed. Windows chooses the best-ranked matching driver. Verify the installed version after restart.'
