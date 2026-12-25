$ErrorActionPreference = "Stop"

$Repo = "rogelioreis/banca-da-familia"
$InstallDir = "$env:LOCALAPPDATA\BancaDaFamilia"
$DataDir = "$InstallDir\data"
$BackupDir = "$DataDir\backups"

New-Item -ItemType Directory -Force -Path $InstallDir, $DataDir, $BackupDir | Out-Null

# Fecha o app se estiver rodando para liberar o .exe
Get-Process -Name "BancaDaFamilia" -ErrorAction SilentlyContinue | Stop-Process -Force

# Backup automático de qualquer .db existente antes de trocar o executável
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
Get-ChildItem -Path $DataDir -Filter "*.db*" -ErrorAction SilentlyContinue | ForEach-Object {
    Copy-Item $_.FullName -Destination "$BackupDir\$($_.BaseName)_$stamp$($_.Extension)" -Force
}

# Busca a última release no GitHub e baixa o BancaDaFamilia.exe
$release = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest"
$asset = $release.assets | Where-Object { $_.name -eq "BancaDaFamilia.exe" } | Select-Object -First 1
if (-not $asset) {
    throw "Asset BancaDaFamilia.exe não encontrado na última release."
}

$tmpExe = "$env:TEMP\BancaDaFamilia_new.exe"
Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $tmpExe
Unblock-File -Path $tmpExe -ErrorAction SilentlyContinue
Move-Item -Path $tmpExe -Destination "$InstallDir\BancaDaFamilia.exe" -Force
Unblock-File -Path "$InstallDir\BancaDaFamilia.exe" -ErrorAction SilentlyContinue

Write-Host "Atualizado para $($release.tag_name) em $InstallDir" -ForegroundColor Green
Start-Process "$InstallDir\BancaDaFamilia.exe"