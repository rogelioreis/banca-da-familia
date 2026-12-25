$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot
.\.venv\Scripts\Activate.ps1

# 1. Fecha processos que travam DLLs dentro de dist\BancaDaFamilia\_internal
Get-Process -Name "BancaDaFamilia","streamlit" -ErrorAction SilentlyContinue | Stop-Process -Force

$distData = Join-Path $PSScriptRoot "dist\BancaDaFamilia\data"
$distExp  = Join-Path $PSScriptRoot "dist\BancaDaFamilia\exports"

$guardRoot = Join-Path $PSScriptRoot "_build_guard"
$guardData = Join-Path $guardRoot "data"
$guardExp  = Join-Path $guardRoot "exports"

New-Item -ItemType Directory -Force -Path $guardData, $guardExp | Out-Null

# 2. Guarda o banco vivo e os HTMLs fora de dist\ (sem criar subpastas com carimbo)
if (Test-Path (Join-Path $distData "banca_da_familia.db")) {
    Copy-Item (Join-Path $distData "*") $guardData -Recurse -Force
} elseif (Test-Path (Join-Path $PSScriptRoot "data\banca_da_familia.db")) {
    Copy-Item (Join-Path $PSScriptRoot "data\banca_da_familia.db") (Join-Path $guardData "banca_da_familia.db") -Force
}

if (Test-Path $distExp) {
    Copy-Item (Join-Path $distExp "*") $guardExp -Recurse -Force
}

# 3. Garante assets\logo_banca.ico antes de compilar
$pngLogo = Join-Path $PSScriptRoot "assets\logo_banca.png"
$icoLogo = Join-Path $PSScriptRoot "assets\logo_banca.ico"
if ((-not (Test-Path $icoLogo)) -and (Test-Path $pngLogo)) {
    python -c "from PIL import Image; img = Image.open('assets/logo_banca.png').convert('RGBA'); img.save('assets/logo_banca.ico', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"
}

# 4. Build com logo, ícone e pacotes
pyinstaller --noconfirm --clean --onedir --name "BancaDaFamilia" `
  --icon "assets\logo_banca.ico" `
  --add-data "app.py;." `
  --add-data "db;db" `
  --add-data "ui;ui" `
  --add-data "core;core" `
  --add-data "assets;assets" `
  --collect-all streamlit `
  --collect-all plotly `
  launcher.py

# 5. Restaura dados e exports dentro de dist\BancaDaFamilia
New-Item -ItemType Directory -Force -Path $distData, $distExp | Out-Null
if (Test-Path (Join-Path $guardData "*")) {
    Copy-Item (Join-Path $guardData "*") $distData -Recurse -Force
}
if (Test-Path (Join-Path $guardExp "*")) {
    Copy-Item (Join-Path $guardExp "*") $distExp -Recurse -Force
}

# 6. Conferência rápida
Write-Host "Logo no _internal:" (Test-Path "dist\BancaDaFamilia\_internal\assets\logo_banca.png")
Write-Host "Banco restaurado:   " (Test-Path "dist\BancaDaFamilia\data\banca_da_familia.db")
Write-Host "Exports restaurados:" (Get-ChildItem "dist\BancaDaFamilia\exports" -ErrorAction SilentlyContinue | Measure-Object).Count