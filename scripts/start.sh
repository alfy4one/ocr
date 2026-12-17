#!/data/data/com.termux/files/usr/bin/bash
# Jalankan server dengan wakelock agar Termux tidak dimatikan saat layar mati.
cd "$(dirname "$0")/.."
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock
fi
if [ -f .venv/bin/activate ]; then
  . .venv/bin/activate
fi
exec python -m app
