"""
All SARAS settings live here.
Values come from the `.env` file (copy `.env.example` to `.env` and fill it in).
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Project root = the folder that contains this "saras" package
ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _get(name, default=""):
    return os.getenv(name, default).strip()


def _bool(name, default="false"):
    return _get(name, default).lower() in ("1", "true", "yes", "on")


# ---------- Robot identity ----------
ROBOT_NAME = _get("ROBOT_NAME", "SARAS")
OWNER_NAME = _get("OWNER_NAME", "Vedant")

# ---------- AI brain ----------
GROQ_API_KEY = _get("GROQ_API_KEY")
GEMINI_API_KEY = _get("GEMINI_API_KEY")

GROQ_CHAT_MODEL = _get("GROQ_CHAT_MODEL", "qwen/qwen3.8-27b")
# If the main model is busy (free plan limit), try these next. Each Groq model
# has its own limit, so this roughly triples how much SARAS can talk.
GROQ_BACKUP_MODELS = [m.strip() for m in _get("GROQ_BACKUP_MODELS", "openai/gpt-oss-20b,openai/gpt-oss-120b").split(",") if m.strip()]
# Model that can look at camera pictures (empty = use Gemini only)
GROQ_VISION_MODEL = _get("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")
# whisper-large-v3 is more accurate for Hindi than the "turbo" one, and still fast on Groq
GROQ_STT_MODEL = _get("GROQ_STT_MODEL", "whisper-large-v3")
GEMINI_MODEL = _get("GEMINI_MODEL", "gemini-3.5-flash-lite")

# How many past messages SARAS remembers inside one conversation
HISTORY_TURNS = int(_get("HISTORY_TURNS", "10"))

# ---------- Wake word ----------
# "vosk"  = say "Hey SARAS" (works offline)
# "enter" = press Enter key to talk (easy for testing on a laptop)
WAKE_MODE = _get("WAKE_MODE", "vosk")
VOSK_MODEL_DIR = ROOT / "models" / _get("VOSK_MODEL", "vosk-model-small-en-in-0.4")
VOSK_MODEL_HI_DIR = ROOT / "models" / _get("VOSK_MODEL_HI", "vosk-model-small-hi-0.22")
# The Hindi model does most of the work. Turn the English helper off if the
# Pi's CPU can't keep up (you'll see "CPU busy" messages with DEBUG=true).
WAKE_ENGLISH = _bool("WAKE_ENGLISH", "true")
# The Hindi listener picks from a small word list (much better at hearing
# "सरस", fewer false wake-ups, ~6x less CPU). Set false to go back to free listening.
WAKE_HINDI_GRAMMAR = _bool("WAKE_HINDI_GRAMMAR", "true")
# Wake word: "hey" = just saying "Hey" wakes SARAS (and "Saras" still works too).
# "saras" = only "Saras" / "Hey Saras" wakes it (fewer accidental wake-ups).
WAKE_WORD = _get("WAKE_WORD", "hey").lower()
# After SARAS replies, it keeps listening this many seconds for a follow-up
# question, so you don't need to say "Hey SARAS" again.
FOLLOW_UP_SECONDS = float(_get("FOLLOW_UP_SECONDS", "120"))

# ---------- Audio ----------
# ALSA device names. Leave empty to use the system default.
# Run `arecord -l` / `aplay -l` to see devices, e.g. MIC_DEVICE=plughw:1,0
MIC_DEVICE = _get("MIC_DEVICE")
SPEAKER_DEVICE = _get("SPEAKER_DEVICE")
SAMPLE_RATE = 16000  # microphone sample rate (speech models like 16 kHz)
# Seconds of silence that mean "the user stopped talking"
SILENCE_SECONDS = float(_get("SILENCE_SECONDS", "1.2"))
MAX_RECORD_SECONDS = float(_get("MAX_RECORD_SECONDS", "45"))
# Interrupt SARAS: start talking while SARAS speaks and it stops to listen.
BARGE_IN = _bool("BARGE_IN", "true")
# How much louder than SARAS's own echo your voice must be. Higher = harder to
# interrupt (use 3-4 if SARAS stops by itself; 2 if it's hard to interrupt).
BARGE_IN_SENSITIVITY = float(_get("BARGE_IN_SENSITIVITY", "2.5"))
# Echo cancellation (removes SARAS's own voice from the mic). Experimental:
# run ./scripts/enable_echo_cancel.sh, then set ECHO_CANCEL=true to try it.
ECHO_CANCEL = _get("ECHO_CANCEL", "false").lower()

# ---------- Voice (Piper text-to-speech) ----------
PIPER_VOICE_EN = ROOT / "models" / (_get("PIPER_VOICE_EN", "en_US-ryan-medium") + ".onnx")
PIPER_VOICE_HI = ROOT / "models" / (_get("PIPER_VOICE_HI", "hi_IN-pratham-medium") + ".onnx")
SPEECH_SPEED = float(_get("SPEECH_SPEED", "1.0"))  # >1 slower, <1 faster
TTS_THREADS = int(_get("TTS_THREADS", "2"))  # CPU cores the voice may use (Pi has 4)

# ---------- Music ----------
SPOTIFY_CLIENT_ID = _get("SPOTIFY_CLIENT_ID")
SPOTIFY_CLIENT_SECRET = _get("SPOTIFY_CLIENT_SECRET")
SPOTIFY_REDIRECT_URI = _get("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8888/callback")
# Name of the Spotify Connect device to play on (the Pi shows up as this
# name when raspotify is installed). Empty = use whatever is active.
SPOTIFY_DEVICE_NAME = _get("SPOTIFY_DEVICE_NAME", "SARAS")
SPOTIFY_CACHE = ROOT / "data" / ".spotify_cache"
LOCAL_MUSIC_DIR = ROOT / "music"  # MP3 fallback when Spotify isn't available

# ---------- Camera (USB webcam) ----------
CAMERA_ENABLED = _bool("CAMERA_ENABLED", "true")
CAMERA_INDEX = int(_get("CAMERA_INDEX", "0"))  # 0 = first webcam (/dev/video0)
FACE_DETECT_MODEL = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
FACE_RECOGNIZE_MODEL = ROOT / "models" / "face_recognition_sface_2021dec.onnx"
FACES_FILE = ROOT / "data" / "faces.json"  # known faces (stays on the Pi only)

# ---------- Motors (4 wheels on one L298N, 2 per side) ----------
# Same wiring as motor_test_v2.py. Pins are BCM numbers: enable(PWM),in_a,in_b
def _pins(name, default):
    return tuple(int(p) for p in _get(name, default).split(","))


MOTOR_ENABLED = _bool("MOTOR_ENABLED", "true")
MOTOR_LEFT_PINS = _pins("MOTOR_LEFT_PINS", "12,23,24")    # ENA, IN1, IN2
MOTOR_RIGHT_PINS = _pins("MOTOR_RIGHT_PINS", "13,5,6")    # ENB, IN3, IN4
MOTOR_SPEED = float(_get("MOTOR_SPEED", "0.7"))           # 0-1, forward/backward
MOTOR_TURN_SPEED = float(_get("MOTOR_TURN_SPEED", "0.7"))  # 0-1, left/right spins
MOTOR_SECONDS = float(_get("MOTOR_SECONDS", "2"))         # each move stops by itself after this
MOTOR_TURN_SECONDS = float(_get("MOTOR_TURN_SECONDS", "0.8"))
MOTOR_MIN_DUTY = float(_get("MOTOR_MIN_DUTY", "0"))       # speed where the motors start turning
MOTOR_PWM_FREQ = int(_get("MOTOR_PWM_FREQ", "1000"))
MOTOR_INVERT_LEFT = _bool("MOTOR_INVERT_LEFT", "false")   # set true if that side runs backwards
MOTOR_INVERT_RIGHT = _bool("MOTOR_INVERT_RIGHT", "false")

# ---------- Skills ----------
HOME_CITY = _get("HOME_CITY", "New Delhi")  # used when you ask "what's the weather?"

# ---------- Face ----------
FACE_ENABLED = _bool("FACE_ENABLED", "true")
FACE_FULLSCREEN = _bool("FACE_FULLSCREEN", "false")

# ---------- Memory ----------
MEMORY_FILE = ROOT / "data" / "memory.json"

# ---------- Temperature safety (Raspberry Pi) ----------
# Above TEMP_WARM SARAS saves power (slower face animation, Hindi-only wake word).
# Above TEMP_HOT the face freezes and SARAS rests between conversations.
TEMP_WARM = float(_get("TEMP_WARM", "62"))
TEMP_HOT = float(_get("TEMP_HOT", "68"))

# After nobody talks, SARAS warns "going to sleep" and counts down this many seconds.
SLEEP_COUNTDOWN_SECONDS = float(_get("SLEEP_COUNTDOWN_SECONDS", "30"))

DEBUG = _bool("DEBUG", "false")
# Let SARAS shut down / reboot the Pi when asked by voice (uses "sudo -n").
ALLOW_POWER_COMMANDS = _bool("ALLOW_POWER_COMMANDS", "true")
# How long SARAS waits for you to START talking right after "Hey SARAS".
FIRST_LISTEN_SECONDS = float(_get("FIRST_LISTEN_SECONDS", "30"))
