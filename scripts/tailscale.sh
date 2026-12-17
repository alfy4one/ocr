#!/data/data/com.termux/files/usr/bin/bash
# Jalankan tailscaled (mode userspace) lalu buka Funnel ke port server.
# Pemakaian: scripts/tailscale.sh [port]   (bawaan 8000)
PORT="${1:-8000}"
SOCK="$PREFIX/var/run/tailscale/tailscaled.sock"
STATE="$HOME/.tailscale"
mkdir -p "$(dirname "$SOCK")" "$STATE"
ts() { tailscale --socket="$SOCK" "$@"; }

if ! ts status >/dev/null 2>&1; then
  # Mode userspace tidak punya antarmuka jaringan, jadi lalu lintas keluar ke 100.x.x.x
  # lewat proxy HTTP lokal :1056 (diisi di ROUTER_PROXY pada .env).
  nohup tailscaled --tun=userspace-networking --socket="$SOCK" \
    --state="$STATE/tailscaled.state" --outbound-http-proxy-listen=localhost:1056 \
    > "$STATE/tailscaled.log" 2>&1 &
  sleep 3
fi

ts up --hostname=hp-ocr          # login pertama: buka URL yang ditampilkan di browser
ts funnel --bg "$PORT"
ts funnel status
