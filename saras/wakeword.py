"""
Wake word: SARAS waits until somebody says "Hey SARAS" (or just "SARAS").

Uses Vosk, a small speech recognizer that runs on the Pi without internet.
Two tiny recognizers listen to every bit of sound:
  - Hindi model (main): "सरस" is a real Hindi word, so it recognises it well.
    It runs with a small word list (a "grammar"): "सरस" plus ~150 everyday
    Hindi words that sound similar (सर, से, सरसों, सारा, सरस्वती...). The
    recognizer must pick the best match from that list, so it notices "सरस"
    much more reliably, and it uses about 6x less CPU than free listening.
  - English model (helper): free listening, catches how English speech
    "hears" Saras (cyrus, sarah's...).

Words are matched whole, so "सरसों" (mustard) or "Sarah is my sister" do not
wake SARAS. When a sound ends, each recognizer finishes its sentence before
starting fresh, so a short "Saras" said on its own is not lost.

Tested with recorded voices (clean, noisy, quiet mic): this setup caught
"सरस" in nearly every try, and almost never woke up by mistake.
"""
import json
import queue
import re
import threading

from . import config, health

HINDI_WAKE = {"सरस", "सारस"}
# Everyday Hindi words, especially ones that sound like "सरस". They give the
# recognizer something else to choose, so normal speech isn't heard as "सरस".
HINDI_DECOYS = """
सर से सरसों सारा सारी सब रस सस्ता सर्दी सरकार सरल सैर सौ सात साथ सवाल सपना
समय सच हम तुम आप मैं वह यह है हैं था थी थे हो क्या कैसे कहाँ कब क्यों कौन नहीं
हाँ और या पर में को का की के ने भी तो ही अब फिर आज कल अभी यहाँ वहाँ बहुत थोड़ा
अच्छा बुरा बड़ा छोटा नया पुराना लड़का लड़की बच्चा दोस्त भाई बहन माँ पापा घर
स्कूल कक्षा किताब पानी खाना गाना बात काम नाम दिन रात मौसम तेल चाय दूध फल आम
चलो चलाओ सुनाओ बताओ करो जाओ आओ देखो सुनो बोलो लाओ रुको हेलो हाय नमस्ते
धन्यवाद ठीक जी हे ओ अरे एक दो तीन चार पाँच मेरा मेरी तेरा उसका हमारा राहुल
सर्विस सायरस सरसरी असर सरस्वती रास्ता
""".split()

# What the English model "hears" when someone says Saras (found by testing).
# Plain "sarah"/"sara" are left out on purpose: "Sarah is my sister" would
# wake SARAS up by mistake.
ENGLISH_WORDS = [
    "saras", "sarus", "sorus", "sarras", "cyrus", "sirus", "serus",
    "sarah's", "sara's", "sarahs", "sarah us", "sara us", "sarah as", "sara as",
    "sir us", "sir as", "said us", "hey sarah", "hi sarah", "okay sarah", "hello sarah",
    "saurus", "sarous", "surus", "cirrus", "sirrus", "serous", "sorry us", "hey sara", "hey cyrus",
    "hey saras", "hi saras", "a saras", "the saras",
]
if config.WAKE_WORD == "hey":  # just "Hey" wakes SARAS
    HINDI_WAKE = HINDI_WAKE | {"हे"}
    ENGLISH_WORDS = ENGLISH_WORDS + ["hey", "hay", "hey hey"]
ENGLISH_PATTERN = re.compile("|".join(rf"\b{re.escape(w)}\b" for w in ENGLISH_WORDS))


def _hindi_match(text):
    return any(word in HINDI_WAKE for word in text.split())


def _english_match(text):
    return bool(ENGLISH_PATTERN.search(text))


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

    def __init__(self, name, model, match, found, grammar=None):
        super().__init__(daemon=True)
        from vosk import KaldiRecognizer
        if grammar:
            self.rec = KaldiRecognizer(model, config.SAMPLE_RATE, json.dumps(grammar, ensure_ascii=False))
        else:
            self.rec = KaldiRecognizer(model, config.SAMPLE_RATE)
        self.name = name
        self.match = match
        self.found = found
        self.q = queue.Queue(maxsize=200)
        self.start()

    def _check(self, text):
        if not text:
            return
        if config.DEBUG:
            print(f"[wake:{self.name}] heard: {text}")
        if self.match(text):
            self.found.set()
            self.rec.Reset()

    def run(self):
        while True:
            chunk = self.q.get()
            if chunk is _DISCARD:  # start over, ignoring old audio
                self.rec.Reset()
                continue
            if chunk is _RESET:
                # Finish the current sentence first: a short "Saras" followed
                # by silence often only shows up in this final result.
                self._check(json.loads(self.rec.FinalResult()).get("text", ""))
                self.rec.Reset()
                continue
            if self.rec.AcceptWaveform(chunk):
                self._check(json.loads(self.rec.Result()).get("text", ""))
            else:
                self._check(json.loads(self.rec.PartialResult()).get("partial", ""))

    def feed(self, chunk):
        try:
            self.q.put_nowait(chunk)
        except queue.Full:  # CPU too slow: skip audio rather than lag behind
            if config.DEBUG:
                print("[wake] CPU busy, skipping audio (try WAKE_ENGLISH=false)")


_RESET = object()    # sound ended: finish the sentence, then start fresh
_DISCARD = object()  # throw away everything heard so far


class WakeWordDetector:
    def __init__(self, english_model, hindi_model):
        self.found = threading.Event()
        self.listeners = []
        if hindi_model:
            grammar = None
            if config.WAKE_HINDI_GRAMMAR:
                grammar = sorted(set(HINDI_DECOYS)) + sorted(HINDI_WAKE) + ["[unk]"]
            self.listeners.append(_Listener("hi", hindi_model, _hindi_match, self.found, grammar))
        if english_model and config.WAKE_ENGLISH:
            self.listeners.append(_Listener("en", english_model, _english_match, self.found))

    def process(self, chunk):
        """Feed 32 ms of audio. Returns True once the wake word was heard."""
        for i, listener in enumerate(self.listeners):
            if i > 0 and health.level() >= health.WARM:
                continue  # Pi is warm: only the main (Hindi) listener works
            listener.feed(chunk)
        return self.found.is_set()

    def heard(self):
        """True if a listener has heard the wake word (it may finish a moment
        after the sound ended, because the recognizers run in the background)."""
        return self.found.is_set()

    def wait(self, timeout):
        return self.found.wait(timeout)

    def end_of_sound(self):
        """The room went quiet: tell the recognizers to finish and start fresh.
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
            listener.q.put(_DISCARD)
