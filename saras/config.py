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
GROQ_STT_MODEL = _get("GROQ_STT_MODEL", "whisper-large-v3-turbo")
GEMINI_MODEL = _get("GEMINI_MODEL", "gemini-3.5-flash-lite")

# How many past messages SARAS remembers inside one conversation
HISTORY_TURNS = int(_get("HISTORY_TURNS", "6"))

# ---------- Wake word ----------
# "vosk"  = say "Hey SARAS" (works offline)
# "enter" = press Enter key to talk (easy for testing on a laptop)
WAKE_MODE = _get("WAKE_MODE", "vosk")
VOSK_MODEL_DIR = ROOT / "models" / _get("VOSK_MODEL", "vosk-model-small-en-in-0.4")
VOSK_MODEL_HI_DIR = ROOT / "models" / _get("VOSK_MODEL_HI", "vosk-model-small-hi-0.22")
# The Hindi model does most of the work. Turn the English helper off if the
# Pi's CPU can't keep up (you'll see "CPU busy" messages with DEBUG=true).
WAKE_ENGLISH = _bool("WAKE_ENGLISH", "true")
# After SARAS replies, it keeps listening this many seconds for a follow-up
# question, so you don't need to say "Hey SARAS" again.
FOLLOW_UP_SECONDS = float(_get("FOLLOW_UP_SECONDS", "5"))

# ---------- Audio ----------
# ALSA device names. Leave empty to use the system default.
# Run `arecord -l` / `aplay -l` to see devices, e.g. MIC_DEVICE=plughw:1,0
MIC_DEVICE = _get("MIC_DEVICE")
SPEAKER_DEVICE = _get("SPEAKER_DEVICE")
SAMPLE_RATE = 16000  # microphone sample rate (speech models like 16 kHz)
# Seconds of silence that mean "the user stopped talking"
SILENCE_SECONDS = float(_get("SILENCE_SECONDS", "0.9"))
MAX_RECORD_SECONDS = float(_get("MAX_RECORD_SECONDS", "12"))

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

DEBUG = _bool("DEBUG", "false")
