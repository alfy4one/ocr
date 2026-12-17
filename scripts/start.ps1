$ErrorActionPreference = "Stop"

# Pindah ke folder root proyek (induk dari folder scripts)
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

# 1. Muat variabel dari .env ke environment proses saat ini (jika ada)
$EnvFile = Join-Path $ProjectRoot ".env"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $parts = $line.Split("=", 2)
            $key = $parts[0].Trim()
            $val = $parts[1].Trim().Trim('"').Trim("'")
            [System.Environment]::SetEnvironmentVariable($key, $val, "Process")
        }
    }
}

# 2. Aktifkan .venv dan jalankan entry point modul `app`
$VenvActivate = Join-Path $ProjectRoot ".venv\Scripts\Activate.ps1"
$VenvPython   = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host ".venv tidak ditemukan di $ProjectRoot. Jalankan setup.ps1 dulu." -ForegroundColor Red
    exit 1
}

if (Test-Path $VenvActivate) {
    . $VenvActivate
}

& $VenvPython -m app