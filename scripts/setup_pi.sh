#!/usr/bin/env bash
# One-time setup on the Raspberry Pi (Raspberry Pi OS 64-bit, Bookworm or newer).
# Run from the project folder:   ./scripts/setup_pi.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# SARAS needs 64-bit Raspberry Pi OS (the voice engine has no 32-bit version)
if [ "$(uname -m)" != "aarch64" ]; then
  echo "ERROR: This is $(uname -m). Please install Raspberry Pi OS (64-bit) with Raspberry Pi Imager."
  exit 1
fi
FREE_MB=$(df -m . | awk 'NR==2{print $4}')
if [ "$FREE_MB" -lt 2000 ]; then
  echo "ERROR: Need at least 2 GB free space on the SD card (have ${FREE_MB} MB)."
  exit 1
fi

echo ">> Installing system packages..."
sudo apt update
sudo apt install -y python3-venv python3-dev alsa-utils mpv curl unzip \
                    fonts-noto-core libsdl2-2.0-0 libsdl2-ttf-2.0-0 \
                    python3-gpiozero python3-lgpio

echo ">> Creating Python virtual environment..."
# --system-site-packages lets SARAS use the Pi's own GPIO libraries (motors)
python3 -m venv --system-site-packages .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

echo ">> Downloading offline models..."
./scripts/download_models.sh

if [ ! -f /etc/raspotify/conf ]; then
  echo ">> Installing raspotify (makes the Pi a Spotify speaker called SARAS)..."
  curl -sL https://dtcooper.github.io/raspotify/install.sh | sh
fi
if [ -f /etc/raspotify/conf ]; then
  # Name the Pi "SARAS" in the Spotify app's device list
  sudo sed -i 's/^#\?LIBRESPOT_NAME=.*/LIBRESPOT_NAME="SARAS"/' /etc/raspotify/conf
  sudo systemctl enable raspotify
  sudo systemctl restart raspotify
  systemctl is-active --quiet raspotify && echo ">> Spotify speaker 'SARAS' is running" \
    || echo "!! raspotify did not start - check: journalctl -u raspotify -n 30"
else
  echo "!! raspotify install failed - Spotify won't work (local MP3s still will)"
fi

[ -f .env ] || { cp .env.example .env; echo ">> Created .env - put your API keys in it!"; }

echo
echo "Done! Next steps:"
echo "  1. nano .env                       (add GROQ_API_KEY, GEMINI_API_KEY, Spotify keys)"
echo "  2. Copy data/.spotify_cache from your laptop (after running spotify_login there)"
echo "  3. .venv/bin/python -m saras.main  (test it)"
echo "  4. ./scripts/pi_check.sh           (check temperature + health)"
echo "  5. ./scripts/install_service.sh    (start SARAS automatically on boot)"
