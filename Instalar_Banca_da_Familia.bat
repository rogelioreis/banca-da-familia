@echo off
chcp 65001 >nul
title Instalador - Banca da Familia
echo ==========================================
echo   Instalando Banca da Familia...
echo   Aguarde alguns segundos.
echo ==========================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$dir = Join-Path $env:LOCALAPPDATA 'BancaDaFamilia';" ^
  "$dataDir = Join-Path $dir 'data';" ^
  "New-Item -ItemType Directory -Force -Path $dir, $dataDir | Out-Null;" ^
  "$desktop = [Environment]::GetFolderPath('Desktop');" ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "if ([string]::IsNullOrWhiteSpace($desktop) -or -not (Test-Path -LiteralPath $desktop)) { $desktop = $ws.SpecialFolders.Item('Desktop') };" ^
  "New-Item -ItemType Directory -Force -Path $desktop | Out-Null;" ^
  "Write-Host '1/4 Baixando atualizador...' -ForegroundColor Cyan;" ^
  "$updater = Join-Path $dir 'atualizar.ps1';" ^
  "Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/rogelioreis/banca-da-familia/main/atualizar.ps1' -OutFile $updater;" ^
  "Unblock-File -Path $updater -ErrorAction SilentlyContinue;" ^
  "Write-Host '2/4 Criando atalho de atualizacao...' -ForegroundColor Cyan;" ^
  "$batPath = Join-Path $desktop 'Atualizar Banca da Familia.bat';" ^
  "$batContent = '@echo off' + \"`r`n\" + 'powershell -NoProfile -ExecutionPolicy Bypass -File \"%LocalAppData%\\BancaDaFamilia\\atualizar.ps1\"' + \"`r`n\" + 'pause';" ^
  "[System.IO.File]::WriteAllText($batPath, $batContent, [System.Text.Encoding]::ASCII);" ^
  "Write-Host '3/4 Baixando o programa e abrindo...' -ForegroundColor Cyan;" ^
  "& $updater;" ^
  "Write-Host '4/4 Criando atalho na Area de Trabalho...' -ForegroundColor Cyan;" ^
  "$lnk = $ws.CreateShortcut((Join-Path $desktop 'Banca da Familia.lnk'));" ^
  "$lnk.TargetPath = Join-Path $dir 'BancaDaFamilia.exe';" ^
  "$lnk.WorkingDirectory = $dir;" ^
  "$lnk.Save();"

if errorlevel 1 (
    echo.
    echo ==========================================
    echo   ERRO durante a instalacao. Veja acima.
    echo ==========================================
    pause
    exit /b 1
)

echo.
echo ==========================================
echo   Pronto! Atalhos criados na Area de Trabalho.
echo ==========================================
pause