$ErrorActionPreference = "Stop"

# Pindah ke folder root proyek (induk dari folder scripts)
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

# 1. Buat virtual environment Python jika belum ada
if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
& $VenvPython -m pip install --upgrade pip

if (Test-Path "requirements.txt") {
    & $VenvPython -m pip install -r requirements.txt
}

# 2. Buat .env dari .env.example dan generate API_TOKEN otomatis jika .env belum ada
if (-not (Test-Path ".env")) {
    if (Test-Path ".env.example") {
        Copy-Item ".env.example" ".env"
    } else {
        "API_TOKEN=" | Set-Content ".env" -Encoding UTF8
    }

    $Token = & $VenvPython -c "import secrets; print(secrets.token_urlsafe(32))"
    $EnvContent = Get-Content ".env" -Raw
    if ($EnvContent -match "(?m)^API_TOKEN=.*") {
        $EnvContent = $EnvContent -replace "(?m)^API_TOKEN=.*", "API_TOKEN=$Token"
    } else {
        $EnvContent = $EnvContent.TrimEnd() + "`nAPI_TOKEN=$Token`n"
    }
    Set-Content ".env" -Value $EnvContent -NoNewline -Encoding UTF8
    Write-Host "API_TOKEN dibuat otomatis (catat untuk klien): $Token" -ForegroundColor Green
}

# 3. Buat folder kerja
if (-not (Test-Path "work")) {
    New-Item -ItemType Directory -Path "work" | Out-Null
}

Write-Host "Selesai. Lanjut: jalankan start.ps1 dan funnel.ps1" -ForegroundColor Cyan