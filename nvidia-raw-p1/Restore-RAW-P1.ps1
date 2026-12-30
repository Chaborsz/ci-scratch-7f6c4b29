[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$BackupPath, [switch]$Restore)
$ErrorActionPreference = 'Stop'
$backup = (Resolve-Path -LiteralPath $BackupPath).Path
if (!(Test-Path -LiteralPath (Join-Path $backup 'previous-display.json'))) { throw 'Backup marker missing.' }
$infs = @(Get-ChildItem -LiteralPath $backup -Recurse -Filter '*.inf' -File)
if (!$infs.Count) { throw 'No exported INF found.' }
Write-Host "Found $($infs.Count) exported INF files."
if (!$Restore) { Write-Host 'No system changes. Use -Restore to stage and install matching packages.'; return }
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator rights required.' }
& pnputil.exe /add-driver (Join-Path $backup '*.inf') /subdirs /install
if ($LASTEXITCODE -notin @(0,3010)) { throw "PnPUtil failed with exit code $LASTEXITCODE." }
Write-Host 'Exported drivers staged. Windows may keep a higher-ranked driver; use Device Manager Roll Back Driver if needed.'
