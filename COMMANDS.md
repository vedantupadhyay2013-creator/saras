# SARAS: commands, step by step

Replace `pi` with your Pi username and `192.168.1.50` with your Pi's IP address
(run `hostname -I` on the Pi to see it).

## Part A: on the laptop (one time)

```bash
cd ~/Utkarsh-learning/Vedant
nano .env                                   # fill GROQ_API_KEY, GEMINI_API_KEY, SPOTIFY_CLIENT_ID/SECRET, HOME_CITY
.venv/bin/python -m saras.main --text       # quick test: type "what is the time", then "quit"
.venv/bin/python -m saras.spotify_login     # browser opens -> log in with Spotify Premium
```
To save in nano: `Ctrl+O`, Enter, then `Ctrl+X`.

## Part B: copy to the Pi

Install **Raspberry Pi OS (64-bit) with Desktop** with Raspberry Pi Imager (turn on SSH and Wi-Fi in its settings).
Plug in the USB mic, speaker, USB webcam and screen, then power on.

```bash
rsync -av --exclude .venv --exclude models ~/Utkarsh-learning/Vedant/ pi@192.168.1.50:~/saras/
ssh pi@192.168.1.50
```

## Part C: on the Pi (one time)

```bash
cd ~/saras
./scripts/setup_pi.sh                       # installs everything (~10-15 min)
```

Find and test the mic and speaker:
```bash
arecord -l                                  # USB mic e.g. "card 1 ... device 0" -> plughw:1,0
arecord -D plughw:1,0 -f S16_LE -r 16000 -d 3 test.wav
aplay test.wav                              # you should hear yourself
aplay -l                                    # only if no sound: find the speaker's card
```

Check the webcam:
```bash
ls /dev/video*                              # webcam is usually /dev/video0
```

Put the devices in the settings:
```bash
nano .env                                   # MIC_DEVICE=plughw:1,0  (SPEAKER_DEVICE=... only if needed, CAMERA_INDEX=0)
```

Test SARAS:
```bash
.venv/bin/python -m saras.main --text       # 1. typing only
.venv/bin/python -m saras.main --enter      # 2. press Enter, then speak
.venv/bin/python -m saras.main              # 3. full robot: say "Hey SARAS" / "सरस"   (Ctrl+C to stop)
```

Check temperature and health, then turn on auto-start:
```bash
./scripts/pi_check.sh
./scripts/install_service.sh                # SARAS starts every time the Pi turns on
```

## Motors (wheels)

The motors use the same wiring as `motor_test_v2.py` (left: GPIO12/23/24, right: GPIO13/5/6).
Test the wiring first: `python3 motor_test_v2.py`.
SARAS needs the Pi's GPIO libraries inside its `.venv`. If you set up SARAS before this change, run once:
```bash
sudo apt install -y python3-gpiozero python3-lgpio
sed -i 's/include-system-site-packages = false/include-system-site-packages = true/' .venv/pyvenv.cfg
```
Say (after "Hey SARAS"): "move forward", "go back", "turn left", "turn right", "stop moving",
"आगे चलो", "पीछे जाओ", "बाएँ मुड़ो", "दाएँ मुड़ो", "रुक जाओ". Each move stops by itself after 2 seconds.
Speed and timing: `MOTOR_SPEED`, `MOTOR_SECONDS` in `.env`.

## Every day

| What | Command |
|---|---|
| Live log (what SARAS hears/says) | `journalctl --user -u saras -f` |
| Stop / start / restart SARAS | `systemctl --user stop saras` / `start` / `restart` |
| Restart after changing `.env` | `systemctl --user restart saras` |
| Turn off auto-start | `systemctl --user disable saras` |
| Temperature + health | `./scripts/pi_check.sh` |
| Watch temperature live | `watch -n 5 ./scripts/pi_check.sh` |
| Forget all faces | `rm data/faces.json && systemctl --user restart saras` |
| Forget all memories | `rm data/memory.json && systemctl --user restart saras` |
| Shut down the Pi safely | `sudo shutdown now` |

## If something goes wrong

| Problem | Fix |
|---|---|
| Doesn't hear "Hey SARAS" | Speak closer. Check `MIC_DEVICE`. Set `DEBUG=true` in `.env` to see what it hears. |
| Wakes up by itself | `WAKE_ENGLISH=false` in `.env` |
| "My brain needs a short break" | Free Groq limit reached: wait a few seconds. Add a `GEMINI_API_KEY`. |
| "My camera isn't working" | `ls /dev/video*`, then try `CAMERA_INDEX=1` in `.env` |
| Doesn't recognise a face | Good light, look straight at the camera, say "remember my face, I'm ..." again |
| SARAS stops talking by itself | `BARGE_IN_SENSITIVITY=3.5` in `.env` (or `BARGE_IN=false`) |
| Hard to interrupt SARAS | Move the speaker away from the mic; `BARGE_IN_SENSITIVITY=2`. Or try echo cancellation (experimental): `./scripts/enable_echo_cancel.sh`, then `ECHO_CANCEL=true` in `.env` (undo: `./scripts/enable_echo_cancel.sh off`) |
| "Model not found" | Pick a model at console.groq.com/docs/models, set `GROQ_CHAT_MODEL` in `.env` |
| Spotify not playing | "SARAS" must appear as a device in the Spotify app; the account must be Premium |
| Pi hot / `pi_check` warnings | Heatsink + fan case, and the official 5V 3A power supply |

**Demo day:** bring a phone hotspot (school Wi-Fi often blocks these services), and teach SARAS the
presenters' faces before starting.
