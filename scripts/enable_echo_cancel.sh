#!/usr/bin/env bash
# Turns on echo cancellation on the Raspberry Pi (PipeWire + WebRTC).
#
# What it does: SARAS's own voice from the speaker is removed from the mic
# signal, so you can interrupt SARAS even with the speaker loud.
# It creates a virtual mic "saras_ec_source" and speaker "saras_ec_sink".
# EXPERIMENTAL: after running this, set ECHO_CANCEL=true in .env to make SARAS
# use them. Tested on a laptop: it removes ~75% of SARAS's echo, but it can
# also quieten a person talking at the same time - try it with a real person
# and keep it only if interrupting works better.
#
#   Turn on:   ./scripts/enable_echo_cancel.sh
#   Turn off:  ./scripts/enable_echo_cancel.sh off
set -euo pipefail
CONF_DIR="$HOME/.config/pipewire/pipewire.conf.d"
CONF="$CONF_DIR/saras-echo-cancel.conf"

restart_audio () {
  systemctl --user restart pipewire pipewire-pulse wireplumber 2>/dev/null \
    || systemctl --user restart pipewire wireplumber
  sleep 3
}

if [ "${1:-}" = "off" ]; then
  rm -f "$CONF"
  restart_audio
  echo "Echo cancellation is OFF. Set ECHO_CANCEL=false in .env, then: systemctl --user restart saras"
  exit 0
fi

if ! command -v pw-cli >/dev/null 2>&1 || ! systemctl --user is-active --quiet pipewire; then
  echo "ERROR: PipeWire is not running. Use Raspberry Pi OS (64-bit) *with Desktop* (Bookworm or newer)."
  exit 1
fi

echo ">> Your sound devices right now (* = default):"
wpctl status | sed -n '/Audio/,/Video/p' | grep -E "Sinks:|Sources:|[0-9]+\." | grep -v -i "saras" || true
echo
echo "Echo cancellation uses the DEFAULT mic and speaker (marked with *)."
echo "If your USB mic or speaker is not the default, set it with:  wpctl set-default <number>"
echo "(or pick them in the speaker / mic icons on the Pi desktop taskbar), then run this script again."
echo

mkdir -p "$CONF_DIR"
cat > "$CONF" <<'EOF'
# SARAS echo cancellation (made by scripts/enable_echo_cancel.sh)
context.modules = [
  { name = libpipewire-module-echo-cancel
    args = {
      library.name = aec/libspa-aec-webrtc
      aec.args = {
        webrtc.gain_control = false
        webrtc.noise_suppression = true
        webrtc.extended_filter = true
      }
      capture.props  = { node.name = "saras_ec_capture"  node.passive = true }
      source.props   = { node.name = "saras_ec_source"   node.description = "SARAS mic (echo-cancelled)" }
      sink.props     = { node.name = "saras_ec_sink"     node.description = "SARAS speaker (echo-cancelled)" }
      playback.props = { node.name = "saras_ec_playback" node.passive = true }
    }
  }
]
EOF
echo ">> Wrote $CONF, restarting the sound system..."
restart_audio

if pw-cli ls Node 2>/dev/null | grep -q 'saras_ec_source'; then
  echo ">> Echo cancellation is ON."
  echo "   Test: speak while this plays, you should hear yourself but little of the music:"
  echo "   PIPEWIRE_NODE=saras_ec_source arecord -D pipewire -d 5 -f S16_LE -r 16000 -c 1 ec_test.wav && aplay ec_test.wav"
  echo "   Then set ECHO_CANCEL=true in .env and restart SARAS: systemctl --user restart saras"
else
  echo "!! The echo-cancel devices did not appear. The WebRTC plugin may be missing:"
  echo "   sudo apt install libspa-0.2-modules   then run this script again."
  echo "   To undo: ./scripts/enable_echo_cancel.sh off"
  exit 1
fi
