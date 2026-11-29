#!/usr/bin/env bash
# Makes SARAS start automatically when the Pi turns on (after desktop login,
# so the face can appear on the screen). Run once:  ./scripts/install_service.sh
#   Stop:      systemctl --user stop saras
#   Logs:      journalctl --user -u saras -f
#   Disable:   systemctl --user disable saras
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p ~/.config/systemd/user

cat > ~/.config/systemd/user/saras.service <<EOF
[Unit]
Description=SARAS talking robot
After=graphical-session.target sound.target

[Service]
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python -m saras.main
Environment=PYTHONUNBUFFERED=1
Environment=DISPLAY=:0
Restart=on-failure
RestartSec=5
# Safety limits: SARAS may use at most 2 of the Pi's 4 CPU cores and 1.5 GB RAM,
# so the Pi never runs flat-out (= less heat) and stays responsive.
CPUQuota=200%
MemoryMax=1500M
Nice=5

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now saras
sudo loginctl enable-linger "$USER"   # keep running even without a terminal open
echo "SARAS will now start on boot. Logs: journalctl --user -u saras -f"
