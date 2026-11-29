"""
Wake word: SARAS waits until somebody says "Hey SARAS" (or just "SARAS").

Uses Vosk, a small speech recognizer that runs on the Pi without internet.
We run TWO tiny recognizers on every bit of sound:
  - Hindi model:   "सरस" is a real Hindi word, so it recognises it very well
  - English model: backup, catches how English speech "hears" Saras

We tested this with recorded voices: the Hindi model was the most accurate
and almost never woke up by mistake.
"""
import json
import queue
import re
import threading

from . import config, health

# What each model "hears" when someone says Saras (found by testing).
# Plain "sarah"/"sara" are left out on purpose: "Sarah is my sister" would
# wake SARAS up by mistake.
HINDI_WORDS = ["सरस", "सारस"]
ENGLISH_WORDS = [
    "saras", "sarus", "sorus", "sarras", "cyrus", "sirus", "serus",
    "sarah's", "sara's", "sarahs", "sarah us", "sara us", "sarah as", "sara as",
    "sir us", "sir as", "said us", "hey sarah", "hi sarah", "okay sarah", "hello sarah",
]


def _load(path):
    if not path.exists():
        print(f"[wake] Vosk model missing: {path} (run ./scripts/download_models.sh)")
        return None
    from vosk import Model, SetLogLevel
    SetLogLevel(-1)
    return Model(str(path))


def load_vosk_models():
    """Returns (english_model, hindi_model). Either can be None."""
    return _load(config.VOSK_MODEL_DIR), _load(config.VOSK_MODEL_HI_DIR)


class _Listener(threading.Thread):
    """One recognizer running in its own thread (so the Pi can use 2 CPU cores)."""

    def __init__(self, model, pattern, found):
        super().__init__(daemon=True)
        from vosk import KaldiRecognizer
        self.rec = KaldiRecognizer(model, config.SAMPLE_RATE)
        self.pattern = pattern
        self.found = found
        self.q = queue.Queue(maxsize=200)
        self.start()

    def run(self):
        while True:
            chunk = self.q.get()
            if chunk is _RESET:
                self.rec.Reset()
                continue
            if self.rec.AcceptWaveform(chunk):
                text = json.loads(self.rec.Result()).get("text", "")
            else:
                text = json.loads(self.rec.PartialResult()).get("partial", "")
            if not text:
                continue
            if config.DEBUG:
                print(f"[wake] heard: {text}")
            if self.pattern.search(text):
                self.found.set()
                self.rec.Reset()

    def feed(self, chunk):
        try:
            self.q.put_nowait(chunk)
        except queue.Full:  # CPU too slow: skip audio rather than lag behind
            if config.DEBUG:
                print("[wake] CPU busy, skipping audio (try WAKE_ENGLISH=false)")


_RESET = object()


class WakeWordDetector:
    def __init__(self, english_model, hindi_model):
        self.found = threading.Event()
        self.listeners = []
        if hindi_model:
            self.listeners.append(_Listener(hindi_model, re.compile("|".join(HINDI_WORDS)), self.found))
        if english_model and config.WAKE_ENGLISH:
            pattern = re.compile("|".join(rf"\b{re.escape(w)}\b" for w in ENGLISH_WORDS))
            self.listeners.append(_Listener(english_model, pattern, self.found))

    def process(self, chunk):
        """Feed 32 ms of audio. Returns True once the wake word was heard."""
        for i, listener in enumerate(self.listeners):
            if i > 0 and health.level() >= health.WARM:
                continue  # Pi is warm: only the main (Hindi) listener works
            listener.feed(chunk)
        return self.found.is_set()

    def wait(self, timeout):
        return self.found.wait(timeout)

    def end_of_sound(self):
        """The room went quiet: tell the recognizers to start fresh.
        Without this they keep adding to one never-ending sentence, get
        slower and slower, and start missing the wake word."""
        for listener in self.listeners:
            listener.feed(_RESET)

    def reset(self):
        self.found.clear()
        for listener in self.listeners:
            while not listener.q.empty():
                try:
                    listener.q.get_nowait()
                except queue.Empty:
                    break
            listener.q.put(_RESET)
