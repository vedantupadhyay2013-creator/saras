# 🤖 SARAS: a talking robot on Raspberry Pi

SARAS listens when you say **"Hey SARAS"** (or **"सरस"**), understands **Hindi and English**,
answers out loud, plays songs on **Spotify**, remembers people, and shows an **animated face**.
With a **USB webcam** it recognises faces, greets people by name and answers "what do you see?".
It also tells the weather, sets timers, plays quiz games and tells stories.

## How SARAS works

```
 "Hey SARAS" ──► Wake word (Vosk, offline, on the Pi)
                     │
                 🎤 Record until you stop talking
                     │
                 Speech → text   Groq Whisper  ─(fails?)─► Gemini ─(no internet?)─► Vosk
                     │           (meanwhile: 📷 one photo → who is talking?)
                     │
           Skill? (timer, "what do you see", louder) ──yes──► do it right away
                     │ no
           Music command? ──yes──► Spotify / MP3 folder
                     │ no
                 AI brain        Groq Qwen ─(busy?)─► Groq gpt-oss 20b ─► 120b ─► Gemini
                     │  (answer streams in, sentence by sentence)
                 Text → voice    Piper (offline, English + Hindi voices)
                     │
                 🔊 Speaker  +  😊 face on screen
```

**Why it's fast:** SARAS starts speaking the first sentence while the AI is still writing the rest.
The wake word and the voice both run on the Pi itself, so they need no internet.

| File | What it does |
|---|---|
| `saras/main.py` | The main loop that ties everything together |
| `saras/wakeword.py` | Listens for "Hey SARAS" |
| `saras/audio.py` | Microphone recording, speaker, beep |
| `saras/stt.py` | Speech → text |
| `saras/brain.py` | Talks to the AI and gives SARAS its personality |
| `saras/tts.py` | Text → voice (picks a Hindi or English voice for each sentence) |
| `saras/music.py` | Spotify + MP3 player |
| `saras/intents.py` | Instant commands (stop music, volume, time) + offline answers |
| `saras/memory.py` | Remembers facts forever (`data/memory.json`) |
| `saras/face.py` | Animated eyes and mouth |
| `saras/camera.py` | Webcam photos + face recognition (YuNet + SFace) |
| `saras/skills.py` | Weather (Open-Meteo), timers, speaker volume |
| `saras/health.py` | Temperature guard that keeps the Pi cool |

## What you need

- Raspberry Pi 4 (4 GB) with **Raspberry Pi OS 64-bit (Desktop)**
- USB microphone + a speaker (3.5 mm jack, USB, or HDMI screen audio)
- USB webcam (for faces and "what do you see?")
- Optional: a screen for the face (HDMI or the official Pi touchscreen)
- API keys (free):
  - **Groq**: https://console.groq.com/keys
  - **Gemini** (backup): https://aistudio.google.com/apikey. **Strongly recommended:** the free Groq
    plan allows about 1,000 questions a day per model, and Gemini takes over when Groq is busy.
- **Spotify Premium** account (Spotify only lets apps control music on Premium)

## 1. Try it on a laptop first (Linux)

```bash
cd Vedant
uv venv .venv && uv pip install -p .venv/bin/python -r requirements.txt   # or: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./scripts/download_models.sh
cp .env.example .env      # then open .env and paste your keys
```

Test it step by step:

```bash
.venv/bin/python -m saras.main --text           # type to SARAS (no microphone needed)
.venv/bin/python -m saras.main --enter          # press Enter, then speak
.venv/bin/python -m saras.main                  # full robot: say "Hey SARAS"
```

Add `DEBUG=true` to `.env` to see what the wake word hears and how long each step takes.

## 2. Set up Spotify (one time)

1. Go to https://developer.spotify.com/dashboard and **Create app**.
2. Add this Redirect URI: `http://127.0.0.1:8888/callback`. Tick "Web API".
3. Copy the **Client ID** and **Client Secret** into `.env`.
4. On the laptop (it needs a web browser), run:
   ```bash
   .venv/bin/python -m saras.spotify_login
   ```
   This saves `data/.spotify_cache`. Copy that file to the Pi later.
5. On the laptop, open the Spotify app so it shows up as a device, and set
   `SPOTIFY_DEVICE_NAME=` (empty) in `.env` while testing.

On the Pi, the setup script installs **raspotify**, which makes the Pi itself a Spotify speaker named
**SARAS**. Keep `SPOTIFY_DEVICE_NAME=SARAS` there.

No Spotify or no internet? Put MP3 files in the `music/` folder and SARAS plays those instead.

## 3. Move to the Raspberry Pi

```bash
# from the laptop (skip .venv and models; the Pi downloads its own)
rsync -av --exclude .venv --exclude models ./ pi@<pi-ip>:~/saras/
# on the Pi
cd ~/saras
./scripts/setup_pi.sh              # installs everything (takes ~10 min)
nano .env                          # check keys; set MIC_DEVICE if needed (see below)
.venv/bin/python -m saras.main     # test
./scripts/install_service.sh       # start automatically every time the Pi boots
```

**Find the USB mic:** run `arecord -l`. If it says `card 1: ... device 0`, put `MIC_DEVICE=plughw:1,0` in `.env`.
Test it with `arecord -D plughw:1,0 -d 3 test.wav && aplay test.wav`.

## Keeping the Pi cool and stable (below 70°C)

SARAS is built to be light on the Pi:

| Protection | What it does |
|---|---|
| Sound gate | The wake word only runs when there's a sound louder than the room. In a quiet room the CPU rests. |
| Gentle voice engine | Piper uses 2 cores and doesn't keep them spinning when idle. |
| Light face | Draws a small 800×480 image and lets the graphics chip scale it. 10 fps idle, 20 fps while talking. |
| Thermal guard | At **62°C**: slower face, Hindi-only wake word. At **68°C**: face freezes and SARAS rests before the next chat. |
| Service limits | The autostart service can use at most **2 of 4 cores** and 1.5 GB RAM. |
| Auto-recovery | If something goes wrong, SARAS says "Oops" and keeps going. If the mic unplugs, it reconnects. If the program crashes, systemd restarts it. |

Estimated Pi 4 load (measured on a laptop and scaled ×6 for the Pi's slower cores):

| Situation | Pi CPU used (all 4 cores = 100%) |
|---|---|
| Waiting in a quiet room | ~7% |
| Waiting in a noisy classroom | ~30% |
| Talking (short bursts) | ~45% |
| RAM | ~600 MB of 4 GB |

**Hardware you really need for a cool Pi:**
- 🧊 **A heatsink + small fan case** (₹300–600). A bare Pi 4 in a warm classroom (30–35°C) can reach 70°C
  from moderate load alone. With a fan it stays around 45–55°C.
- 🔌 **The official 5V 3A USB-C power supply.** Weak chargers cause random crashes ("under-voltage").
- 💾 A good-quality microSD card (Class 10 / A1).

Check health any time: `./scripts/pi_check.sh` (temperature, throttling, power problems, RAM, CPU).
Test the thermal guard without heating the Pi: `SARAS_FAKE_TEMP=72 .venv/bin/python -m saras.main`.

## Things to say

| Say | SARAS does |
|---|---|
| "Hey SARAS, what's your name?" | Introduces itself |
| "सरस, एक कहानी सुनाओ" | Tells a story in Hindi |
| "Play Kesariya" / "अरिजीत सिंह का गाना चलाओ" | Plays it on Spotify |
| "Stop the music" / "गाना बंद करो" / "अगला गाना" / "volume up" | Music control |
| "My name is Rahul" | Remembers it, even after a restart |
| "Remember my face, I'm Rahul" | Learns Rahul's face. Next time: "Hi Rahul!" |
| "Forget my face" | Deletes that face |
| "What do you see?" / "What am I holding?" / "ये क्या है?" | Looks through the webcam and describes it |
| "What's the weather?" / "Will it rain in Mumbai?" | Today's weather |
| "Set a timer for 5 minutes" / "10 मिनट का टाइमर लगाओ" | Beeps and says "Time's up!" |
| "Cancel the timer" | Cancels timers |
| "Speak louder" / "धीरे बोलो" | Changes SARAS's own voice volume |
| "Let's play a quiz!" | Quiz game with score |
| "Tell me a joke" / "Why is the sky blue?" / "What is 15 × 12?" | Jokes, science, maths |
| "You're stupid" | Looks sad 😢 |
| "Tell me a joke" / "What time is it?" (no internet) | Still works offline |

After SARAS answers, keep talking for 5 seconds without saying "Hey SARAS" again.

**Interrupting SARAS:** while SARAS is talking, just start talking (clearly, close to the mic). It stops
within about half a second, keeps your words and answers the new question. Say "stop", "bas" or "चुप"
to make it go quiet. During its first answer in a new room SARAS learns how loud its own echo is,
so interrupting works from the second answer onwards.
- Works best when the **speaker is a bit away from the mic and facing away from it**.
- If SARAS stops by itself, set `BARGE_IN_SENSITIVITY=3.5` in `.env`. If it's hard to interrupt, use `2`.
  To turn interrupting off: `BARGE_IN=false`.
- **Experimental echo cancellation:** `./scripts/enable_echo_cancel.sh`, then `ECHO_CANCEL=true` in `.env`.
  It removes most of SARAS's own voice from the mic, but in a laptop test it also quietened a voice talking
  at the same time. Try it on the Pi with a real person. Undo with `./scripts/enable_echo_cancel.sh off`
  and `ECHO_CANCEL=false`.

**Privacy:** SARAS never stores photos. For faces it saves only a list of numbers (a "face fingerprint")
in `data/faces.json` on the Pi. Delete that file to forget everyone. Photos are sent to the AI only when
you ask "what do you see?".

## Demo-day tips

- **School Wi-Fi often blocks things.** Bring a phone hotspot and connect the Pi to it before the demo.
- Rooms are noisy. Speak close to the mic. If SARAS wakes up by itself, set `WAKE_ENGLISH=false`.
- If the AI says a model is not found, check the model list at https://console.groq.com/docs/models and change
  `GROQ_CHAT_MODEL` in `.env`.
- If SARAS says "my brain needs a short break", the free Groq plan's per-minute limit was reached.
  Wait a few seconds. Adding a Gemini key avoids this.
- Teach SARAS the faces of the people presenting before the demo starts. Good light on faces helps a lot.
- Logs on the Pi: `journalctl --user -u saras -f`

## Ideas for next time

- 🦾 Servo motors: nod the head or wave the arm while talking
- 📱 A phone web page showing what SARAS heard and said
- 🎮 More games: riddles, "guess the animal sound", maths races
