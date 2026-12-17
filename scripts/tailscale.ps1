param(
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

# Cari tailscale.exe (dari PATH atau folder instalasi bawaan Windows)
$TsExe = "tailscale"
if (-not (Get-Command $TsExe -ErrorAction SilentlyContinue)) {
    $DefaultPath = "C:\Program Files\Tailscale\tailscale.exe"
    if (Test-Path $DefaultPath) {
        $TsExe = $DefaultPath
    } else {
        Write-Host "tailscale.exe tidak ditemukan. Pastikan Tailscale sudah terpasang di Windows." -ForegroundColor Red
        exit 1
    }
}

# Cek status daemon Tailscale di Windows
& $TsExe status | Out-Null

# Aktifkan Tailscale Funnel di background ke port lokal
& $TsExe funnel --bg $Port
& $TsExe funnel status