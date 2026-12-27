$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$destination = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools"
$parent = Split-Path $destination -Parent
$zipPath = Join-Path $env:TEMP "platform-tools-latest-windows.zip"
$downloadUrl = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"

Write-Host "Downloading Android Platform Tools from Google..."
New-Item -ItemType Directory -Force -Path $parent | Out-Null
Invoke-WebRequest -Uri $downloadUrl -OutFile $zipPath

Write-Host "Validating archive..."
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
try {
    if (-not ($archive.Entries | Where-Object { $_.FullName -match '^platform-tools/adb\.exe$' })) {
        throw "The downloaded archive does not contain adb.exe."
    }
}
finally {
    $archive.Dispose()
}

Write-Host "Installing to $destination ..."
if (Test-Path $destination) {
    $backup = "$destination.backup-$(Get-Date -Format yyyyMMddHHmmss)"
    Move-Item -Path $destination -Destination $backup
    Write-Host "Previous installation backed up to $backup"
}
Expand-Archive -Path $zipPath -DestinationPath $parent -Force
Remove-Item $zipPath -Force

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
$pathEntries = @()
if ($userPath) { $pathEntries = $userPath -split ";" }
if ($pathEntries -notcontains $destination) {
    $newPath = (($pathEntries + $destination) | Where-Object { $_ } | Select-Object -Unique) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
}
Write-Host ""
Write-Host "Platform Tools installed. Restart WhatsApp Transfer Companion and click Refresh."
Write-Host "ADB path: $(Join-Path $destination 'adb.exe')"
