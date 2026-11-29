"""
Text-to-speech using Piper (runs fully on the Pi, no internet needed).

Two voices: one English, one Hindi. For every sentence we check whether it is
written in Devanagari (हिंदी) and pick the right voice.

Speed trick: sentences go into a queue. While sentence 1 is playing, sentence 2
is already being turned into audio, so there are no gaps.
"""
import queue
import re
import threading
import time
from collections import deque

import numpy as np

from . import config
from .audio import AudioOut

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_DONE = object()


def is_hindi(text):
    return bool(DEVANAGARI.search(text))


def _load_voice(path):
    import onnxruntime
    import piper.voice
    from piper import PiperVoice
    if not path.exists():
        print(f"[tts] Voice file missing: {path} (run ./scripts/download_models.sh)")
        return None

    # Keep the voice engine gentle on the Pi: by default it grabs every CPU
    # core and keeps them spinning (= heat). Two threads, no spinning.
    original = onnxruntime.SessionOptions

    def gentle_options():
        opts = original()
        opts.intra_op_num_threads = config.TTS_THREADS
        opts.inter_op_num_threads = 1
        # Don't keep a big memory pool around between sentences (it grew to
        # ~300 MB extra and never shrank). Speed difference is tiny.
        opts.enable_cpu_mem_arena = False
        opts.enable_mem_pattern = False
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
        return opts

    piper.voice.onnxruntime.SessionOptions = gentle_options
    try:
        return PiperVoice.load(str(path))
    finally:
        piper.voice.onnxruntime.SessionOptions = original


def _synthesize(voice, text):
    """Yield chunks of raw 16-bit audio for `text`. Works with old and new
    versions of the piper-tts package."""
    if hasattr(voice, "synthesize_stream_raw"):  # piper-tts 1.2.x
        yield from voice.synthesize_stream_raw(text, length_scale=config.SPEECH_SPEED)
        return
    from piper import SynthesisConfig  # piper-tts 1.3+
    syn_config = SynthesisConfig(length_scale=config.SPEECH_SPEED)
    for chunk in voice.synthesize(text, syn_config=syn_config):
        yield chunk.audio_int16_bytes


def clean_for_speech(text):
    """Remove things that sound weird when read aloud (emoji, markdown)."""
    text = re.sub(r"[*_#`~>|]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️]", "", text)
    return text.strip()


class Speaker:
    def __init__(self, on_start=None, on_end=None):
        self.voice_en = _load_voice(config.PIPER_VOICE_EN)
        self.voice_hi = _load_voice(config.PIPER_VOICE_HI) or self.voice_en
        self.voice_en = self.voice_en or self.voice_hi
        self.sample_rate = self.voice_en.config.sample_rate if self.voice_en else 22050
        self.on_start = on_start  # called when SARAS starts talking
        self.on_end = on_end      # called when SARAS stops talking
        self._q = queue.Queue()
        self._finished = threading.Event()
        self._finished.set()
        self._stop = threading.Event()
        self._out = None
        # Loudness timeline of what SARAS plays: (time it comes out of the speaker, loudness).
        # Used to tell SARAS's own echo apart from a person talking over it.
        self.played = deque(maxlen=600)
        self._clock = 0.0
        threading.Thread(target=self._worker, daemon=True).start()

    # ---- public API ----
    def say(self, sentence):
        """Add one sentence to the speaking queue (returns immediately)."""
        sentence = clean_for_speech(sentence)
        if sentence:
            self._finished.clear()
            self._q.put(sentence)

    def end_reply(self):
        """Mark the end of a reply, so the speaker can close the audio stream."""
        self._q.put(_DONE)

    def speak(self, text):
        """Say something and wait until it's finished."""
        self.say(text)
        self.end_reply()
        self.wait()

    def wait(self, timeout=None):
        """Wait until SARAS finished talking. Returns False on timeout."""
        return self._finished.wait(timeout)

    def _remember_loudness(self, pcm):
        """Note when each 32 ms piece of this audio will come out of the speaker."""
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        step = int(self.sample_rate * 0.032)
        t = max(self._clock, time.time())
        for i in range(0, len(samples), step):
            block = samples[i:i + step]
            self.played.append((t, float(np.sqrt(np.mean(block ** 2)))))
            t += len(block) / self.sample_rate
        self._clock = t

    def level_at(self, t):
        """Loudness of what came out of the speaker at time t (0 if silent)."""
        for start, lvl in reversed(self.played):
            if start <= t:
                return lvl if t - start < 0.04 else 0.0
        return 0.0

    def expected_echo(self, now, before=0.45, after=0.15):
        """How loud SARAS's own voice is around time `now` (allowing for speaker delay)."""
        return max((lvl for t, lvl in self.played if now - before <= t <= now + after), default=0.0)

    @property
    def talking(self):
        """True while sound is actually coming out of the speaker."""
        return self._out is not None

    def stop(self):
        """Stop talking right now (throws away everything queued)."""
        self._stop.set()
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        if self._out:
            self._out.kill()
        self._q.put(_DONE)

    # ---- background thread ----
    def _worker(self):
        while True:
            item = self._q.get()
            if item is _DONE:
                if self._out:
                    if not self._stop.is_set():
                        self._out.close()
                    self._out = None
                    if self.on_end:
                        self.on_end()
                self._stop.clear()
                if self._q.empty():
                    self._finished.set()
                continue
            if self._stop.is_set() or not self.voice_en:
                if not self.voice_en:
                    print(f"[SARAS would say] {item}")
                continue
            voice = self.voice_hi if is_hindi(item) else self.voice_en
            if self._out is None:
                self._out = AudioOut(self.sample_rate)
                self._clock = time.time() + 0.05
                if self.on_start:
                    self.on_start()
            try:
                for pcm in _synthesize(voice, item):
                    if self._stop.is_set():
                        break
                    self._remember_loudness(pcm)
                    self._out.write(pcm)
            except Exception as e:  # never let one bad sentence crash SARAS
                print(f"[tts] Could not speak '{item}': {e}")
