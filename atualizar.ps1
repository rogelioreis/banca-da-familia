$ErrorActionPreference = "Stop"

$Repo       = "rogelioreis/banca-da-familia"
$InstallDir = "$env:LOCALAPPDATA\BancaDaFamilia"
$DataDir    = "$InstallDir\data"
$ExpDir     = "$InstallDir\exports"
$BackupDir  = "$DataDir\backups"

New-Item -ItemType Directory -Force -Path $InstallDir, $DataDir, $ExpDir, $BackupDir | Out-Null

# Fecha processos que travam DLLs
Get-Process -Name "BancaDaFamilia","streamlit" -ErrorAction SilentlyContinue | Stop-Process -Force

# Backup automático do SQLite antes de atualizar
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
Get-ChildItem -Path $DataDir -Filter "*.db*" -ErrorAction SilentlyContinue | ForEach-Object {
    Copy-Item $_.FullName -Destination "$BackupDir\$($_.BaseName)_$stamp$($_.Extension)" -Force
}

# Busca o ZIP na última Release
$release = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest"
$asset   = $release.assets | Where-Object { $_.name -eq "BancaDaFamilia-win64.zip" } | Select-Object -First 1
if (-not $asset) {
    throw "Asset BancaDaFamilia-win64.zip não encontrado na última release."
}

$tmpZip = Join-Path $env:TEMP "BancaDaFamilia_update.zip"
$tmpExt = Join-Path $env:TEMP "BancaDaFamilia_extracted"
if (Test-Path $tmpExt) { Remove-Item $tmpExt -Recurse -Force }

Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $tmpZip
Expand-Archive -Path $tmpZip -DestinationPath $tmpExt -Force

# Copia binários e _internal preservando data\ e exports\
Get-ChildItem -Path $tmpExt -Force | Where-Object { $_.Name -notin @("data", "exports") } | ForEach-Object {
    Copy-Item $_.FullName -Destination $InstallDir -Recurse -Force
}

# Se o ZIP trouxer um banco inicial e ainda não existir banca_da_familia.db local, copia uma vez
$zipDb = Join-Path $tmpExt "data\banca_da_familia.db"
$localDb = Join-Path $DataDir "banca_da_familia.db"
if ((-not (Test-Path $localDb)) -and (Test-Path $zipDb)) {
    Copy-Item $zipDb -Destination $localDb -Force
}

Get-ChildItem -Path $InstallDir -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue

Remove-Item $tmpZip -Force -ErrorAction SilentlyContinue
Remove-Item $tmpExt -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "Atualizado para $($release.tag_name) em $InstallDir" -ForegroundColor Green
Start-Process -FilePath "$InstallDir\BancaDaFamilia.exe" -WorkingDirectory $InstallDir