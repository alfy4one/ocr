#!/data/data/com.termux/files/usr/bin/bash
# Instalasi sekali jalan di Termux.
set -e
cd "$(dirname "$0")/.."

pkg update -y
pkg install -y python python-pillow poppler tailscale tmux

python -m venv --system-site-packages .venv   # system-site agar Pillow dari pkg terpakai
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
  sed -i "s|^API_TOKEN=.*|API_TOKEN=$TOKEN|" .env
  echo "API_TOKEN dibuat otomatis (catat untuk klien): $TOKEN"
fi
mkdir -p work
chmod +x scripts/*.sh
echo "Selesai. Lanjut: scripts/tailscale.sh lalu scripts/start.sh"
