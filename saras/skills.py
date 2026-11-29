"""
Extra skills: weather, timers and speaker volume.

Weather comes from Open-Meteo (free, no API key needed).
"""
import json
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request

from . import config

# ----------------------------------------------------------------- weather
# Open-Meteo weather codes -> words (English, Hindi)
WEATHER_WORDS = {
    0: ("clear sky", "आसमान साफ़"), 1: ("mostly clear", "ज़्यादातर साफ़"), 2: ("partly cloudy", "थोड़े बादल"),
    3: ("cloudy", "बादल छाए"), 45: ("foggy", "कोहरा"), 48: ("foggy", "कोहरा"),
    51: ("light drizzle", "हल्की बूंदाबांदी"), 53: ("drizzle", "बूंदाबांदी"), 55: ("heavy drizzle", "तेज़ बूंदाबांदी"),
    61: ("light rain", "हल्की बारिश"), 63: ("rain", "बारिश"), 65: ("heavy rain", "तेज़ बारिश"),
    71: ("light snow", "हल्की बर्फ़"), 73: ("snow", "बर्फ़बारी"), 75: ("heavy snow", "भारी बर्फ़बारी"),
    80: ("rain showers", "बौछारें"), 81: ("rain showers", "बौछारें"), 82: ("heavy showers", "तेज़ बौछारें"),
    95: ("thunderstorm", "आंधी-तूफ़ान"), 96: ("thunderstorm with hail", "ओलों के साथ तूफ़ान"),
    99: ("thunderstorm with hail", "ओलों के साथ तूफ़ान"),
}


def _get_json(url, timeout=6):
    req = urllib.request.Request(url, headers={"User-Agent": "SARAS-school-robot"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def weather(city, hindi=False):
    """Returns a sentence about today's weather in `city`."""
    city = (city or config.HOME_CITY).strip()
    try:
        geo = _get_json("https://geocoding-api.open-meteo.com/v1/search?count=1&name="
                        + urllib.parse.quote(city))
        if not geo.get("results"):
            return f"मुझे {city} नाम की जगह नहीं मिली।" if hindi else f"Sorry, I couldn't find a place called {city}."
        place = geo["results"][0]
        data = _get_json(
            "https://api.open-meteo.com/v1/forecast?timezone=auto&forecast_days=1"
            f"&latitude={place['latitude']}&longitude={place['longitude']}"
            "&current=temperature_2m,weather_code,relative_humidity_2m"
            "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max")
    except Exception as e:
        print(f"[weather] {e}")
        return "माफ़ करना, अभी मौसम की जानकारी नहीं मिल पाई।" if hindi else "Sorry, I couldn't get the weather right now."

    now, day = data["current"], data["daily"]
    temp = round(now["temperature_2m"])
    hi, lo = round(day["temperature_2m_max"][0]), round(day["temperature_2m_min"][0])
    rain = day.get("precipitation_probability_max", [None])[0]
    en_word, hi_word = WEATHER_WORDS.get(now["weather_code"], ("mixed weather", "मिला-जुला मौसम"))
    name = place["name"]
    if hindi:
        text = f"{name} में अभी {temp} डिग्री है और {hi_word} है। आज ज़्यादा से ज़्यादा {hi} और कम से कम {lo} डिग्री रहेगा।"
        if rain is not None and rain >= 40:
            text += f" बारिश की {rain} प्रतिशत संभावना है, छाता ले जाना!"
    else:
        text = f"In {name} it's {temp} degrees with {en_word}. Today's high is {hi} and the low is {lo}."
        if rain is not None and rain >= 40:
            text += f" There's a {rain} percent chance of rain, so take an umbrella!"
    return text


# ------------------------------------------------------------------ timers
class Timers:
    """Countdown timers. When one finishes, it waits in `due` until the main
    loop is free to announce it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = {}   # id -> (end_time, label, threading.Timer)
        self.due = []      # labels of finished timers waiting to be announced
        self._next_id = 1

    def add(self, seconds, label=""):
        seconds = max(1, min(int(seconds), 24 * 3600))
        with self.lock:
            tid = self._next_id
            self._next_id += 1
            t = threading.Timer(seconds, self._finish, args=(tid,))
            t.daemon = True
            self.active[tid] = (time.time() + seconds, label, t)
            t.start()
        print(f"[timer] Set for {seconds}s: {label or '(no label)'}")
        return seconds

    def _finish(self, tid):
        with self.lock:
            item = self.active.pop(tid, None)
            if item:
                self.due.append(item[1])

    def pop_due(self):
        with self.lock:
            due, self.due = self.due, []
        return due

    def cancel_all(self):
        with self.lock:
            for _, _, t in self.active.values():
                t.cancel()
            n = len(self.active)
            self.active.clear()
        return n


NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "half an": 0.5, "half a": 0.5,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "दस": 10, "पंद्रह": 15, "बीस": 20, "तीस": 30,
}


def parse_duration(text):
    """'5 minutes', 'five minutes', '1 hour 30 min', '300' -> seconds (or None)."""
    text = text.lower()
    # turn number words into digits ("five minutes" -> "5 minutes"), longest first
    for word in sorted(NUMBER_WORDS, key=len, reverse=True):
        text = re.sub(rf"(?<![\w\u0900-\u097F]){word}(?![\w\u0900-\u097F])", str(NUMBER_WORDS[word]), text)
    if re.fullmatch(r"\s*\d+\s*", text):
        return int(text)
    units = {"h": 3600, "hour": 3600, "घंट": 3600, "m": 60, "min": 60, "मिनट": 60, "s": 1, "sec": 1, "सेकंड": 1}
    total = 0
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h\b|minutes?|mins?|m\b|seconds?|secs?|s\b|घंटे|घंटा|मिनट|सेकंड)", text):
        for key, mult in units.items():
            if unit.startswith(key):
                total += float(num) * mult
                break
    return int(total) or None


def say_duration(seconds, hindi=False):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    parts = []
    if hindi:
        parts += [f"{h} घंटे"] if h else []
        parts += [f"{m} मिनट"] if m else []
        parts += [f"{s} सेकंड"] if s else []
        return " ".join(parts)
    parts += [f"{h} hour{'s' if h > 1 else ''}"] if h else []
    parts += [f"{m} minute{'s' if m > 1 else ''}"] if m else []
    parts += [f"{s} second{'s' if s > 1 else ''}"] if s else []
    return " and ".join(parts)


# ----------------------------------------------------------- speaker volume
def change_speaker_volume(step):
    """Make SARAS's own voice louder (+) or softer (-). step in percent."""
    sign = "+" if step > 0 else "-"
    amount = f"{abs(step)}%"
    commands = []
    if shutil.which("wpctl"):  # PipeWire (Raspberry Pi OS Bookworm desktop)
        commands.append(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", amount + sign])
    if shutil.which("pactl"):  # PulseAudio
        commands.append(["pactl", "set-sink-volume", "@DEFAULT_SINK@", sign + amount])
    if shutil.which("amixer"):  # plain ALSA
        for control in ("Master", "PCM", "Speaker", "Headphone"):
            commands.append(["amixer", "-q", "sset", control, amount + sign])
    for cmd in commands:
        try:
            if subprocess.run(cmd, capture_output=True, timeout=3).returncode == 0:
                return True
        except Exception:
            pass
    print("[volume] Could not change speaker volume")
    return False
# -----------------------------------------------------------


# ==========================================================


# ==========================================================
# SARAS MOTOR CONTROL
# Physical pin 22 = BCM GPIO25 (PWM)
# Physical pin 16 = BCM GPIO23 (DIR)
# ==========================================================

import atexit


import atexit
import threading

_motor_pwm_a = None
_motor_pwm_b = None
_motor_in1 = None
_motor_in2 = None
_motor_in3 = None
_motor_in4 = None
_motor_timer = None
_motor_lock = threading.RLock()


def _init_motors():
    global _motor_pwm_a, _motor_pwm_b
    global _motor_in1, _motor_in2, _motor_in3, _motor_in4

    from gpiozero import PWMOutputDevice, DigitalOutputDevice

    if _motor_pwm_a is not None:
        return

    _motor_pwm_a = PWMOutputDevice(25, frequency=1000, initial_value=0)
    _motor_in1 = DigitalOutputDevice(23, initial_value=False)
    _motor_in2 = DigitalOutputDevice(24, initial_value=False)

    _motor_pwm_b = PWMOutputDevice(12, frequency=1000, initial_value=0)
    _motor_in3 = DigitalOutputDevice(16, initial_value=False)
    _motor_in4 = DigitalOutputDevice(5, initial_value=False)


def motor_stop():
    global _motor_timer

    with _motor_lock:
        if _motor_timer is not None:
            _motor_timer.cancel()
            _motor_timer = None

        for pwm in (_motor_pwm_a, _motor_pwm_b):
            if pwm is not None:
                pwm.value = 0

        for pin in (_motor_in1, _motor_in2, _motor_in3, _motor_in4):
            if pin is not None:
                pin.off()

    print("[SARAS MOTOR] BOTH MOTORS STOPPED")
    return True


def motor_command(command, duration=2):
    global _motor_timer

    try:
        with _motor_lock:
            _init_motors()

            if _motor_timer is not None:
                _motor_timer.cancel()
                _motor_timer = None

            if command == "stop":
                motor_stop()
                return True

            if command == "forward":
                _motor_in1.on()
                _motor_in2.off()
                _motor_in3.on()
                _motor_in4.off()

            elif command == "backward":
                _motor_in1.off()
                _motor_in2.on()
                _motor_in3.off()
                _motor_in4.on()

            else:
                print("[SARAS MOTOR] Unknown command:", command)
                return False

            # Conservative initial speed: 30%
            _motor_pwm_a.value = 0.30
            _motor_pwm_b.value = 0.30

            print("[SARAS MOTOR]", command.upper(), "- BOTH MOTORS")

            def auto_stop():
                global _motor_timer
                with _motor_lock:
                    for pwm in (_motor_pwm_a, _motor_pwm_b):
                        if pwm is not None:
                            pwm.value = 0
                    _motor_timer = None
                    print("[SARAS MOTOR] AUTOMATIC STOP")

            _motor_timer = threading.Timer(duration, auto_stop)
            _motor_timer.daemon = True
            _motor_timer.start()

        return True

    except Exception as error:
        print("[SARAS MOTOR ERROR]", error)
        try:
            motor_stop()
        except Exception:
            pass
        return False


def motor_cleanup():
    global _motor_pwm_a, _motor_pwm_b
    global _motor_in1, _motor_in2, _motor_in3, _motor_in4

    try:
        motor_stop()

        for device in (
            _motor_pwm_a, _motor_pwm_b,
            _motor_in1, _motor_in2, _motor_in3, _motor_in4
        ):
            if device is not None:
                device.close()

        _motor_pwm_a = None
        _motor_pwm_b = None
        _motor_in1 = None
        _motor_in2 = None
        _motor_in3 = None
        _motor_in4 = None

    except Exception as error:
        print("[SARAS MOTOR CLEANUP]", error)


atexit.register(motor_cleanup)

