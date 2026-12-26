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
  "$dir = \"$env:LOCALAPPDATA\BancaDaFamilia\";" ^
  "New-Item -ItemType Directory -Force -Path $dir, \"$dir\data\" | Out-Null;" ^
  "Write-Host '1/4 Baixando atualizador...' -ForegroundColor Cyan;" ^
  "Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/rogelioreis/banca-da-familia/main/atualizar.ps1' -OutFile \"$dir\atualizar.ps1\";" ^
  "Unblock-File -Path \"$dir\atualizar.ps1\" -ErrorAction SilentlyContinue;" ^
  "Write-Host '2/4 Criando atalho de atualizacao...' -ForegroundColor Cyan;" ^
  "$bat = \"$env:USERPROFILE\Desktop\Atualizar Banca da Familia.bat\";" ^
  "\"@echo off`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `\"%LocalAppData%\BancaDaFamilia\atualizar.ps1`\"`r`npause\" | Set-Content -Path $bat -Encoding ASCII;" ^
  "Write-Host '3/4 Baixando o programa e abrindo...' -ForegroundColor Cyan;" ^
  "& \"$dir\atualizar.ps1\";" ^
  "Write-Host '4/4 Criando atalho na Area de Trabalho...' -ForegroundColor Cyan;" ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$lnk = $ws.CreateShortcut(\"$env:USERPROFILE\Desktop\Banca da Familia.lnk\");" ^
  "$lnk.TargetPath = \"$dir\BancaDaFamilia.exe\";" ^
  "$lnk.WorkingDirectory = $dir;" ^
  "$lnk.Save();"

echo.
echo ==========================================
echo   Pronto! Atalho criado na Area de Trabalho.
echo ==========================================
pause