"""
Microphone + speaker helpers.

We use the ALSA command-line tools `arecord` and `aplay` (pre-installed on
Raspberry Pi OS) instead of a Python audio library. This avoids tricky
installs and works the same on a laptop and on the Pi.
"""
import io
import queue
import os
import subprocess
import threading
import time
import wave
from collections import deque

import numpy as np

from . import config

CHUNK_MS = 32
CHUNK_SAMPLES = config.SAMPLE_RATE * CHUNK_MS // 1000  # 512 samples
CHUNK_BYTES = CHUNK_SAMPLES * 2  # 16-bit audio = 2 bytes per sample


def _alsa_args(device):
    return ["-D", device] if device else []


class Microphone:
    """Reads the mic non-stop in a background thread and puts small chunks
    of audio into a queue. Other parts of SARAS read from that queue."""

    def __init__(self):
        self.q = queue.Queue(maxsize=500)
        self.muted = False  # True while SARAS is talking (so she doesn't hear herself)
        self.noise_level = 300.0  # background noise estimate, updated over time
        self.proc = None
        self._start()
        threading.Thread(target=self._reader, daemon=True).start()

    def _start(self):
        cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(config.SAMPLE_RATE),
               "-c", "1", "-t", "raw", *_alsa_args(config.MIC_DEVICE)]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def ensure_running(self):
        if self.proc.poll() is not None:
            self._start()

    def _reader(self):
        """Read the mic forever. If the USB mic disconnects, keep retrying."""
        while True:
            data = self.proc.stdout.read(CHUNK_BYTES)
            if not data:
                err = self.proc.stderr.read().decode(errors="ignore").strip()
                print(f"[mic] Microphone stopped ({err or 'no data'}). Retrying in 2 s...")
                time.sleep(2)
                self._start()
                continue
            if self.muted:
                continue
            try:
                self.q.put_nowait(data)
            except queue.Full:  # nobody is reading: drop the oldest audio
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    pass

    def read(self, timeout=None):
        return self.q.get(timeout=timeout)

    def clear(self):
        """Throw away old audio (e.g. after SARAS finished speaking)."""
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break

    @staticmethod
    def loudness(chunk):
        samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32)
        return float(np.sqrt(np.mean(samples ** 2))) if len(samples) else 0.0

    def track_noise(self, chunk):
        """Slowly learn how loud the room is when nobody is talking."""
        level = self.loudness(chunk)
        self.noise_level = 0.95 * self.noise_level + 0.05 * level

    def record_utterance(self, start_timeout=5.0, on_speech_start=None):
        """Record until the user stops talking.

        Returns raw 16-bit PCM bytes, or None if nobody spoke within
        `start_timeout` seconds.
        """
        threshold = max(self.noise_level * 2.5, 500)
        pre_roll = deque(maxlen=10)  # keep ~0.3 s before speech starts
        frames = []
        speaking = False
        silent_chunks = 0
        silence_limit = int(config.SILENCE_SECONDS * 1000 / CHUNK_MS)
        max_chunks = int(config.MAX_RECORD_SECONDS * 1000 / CHUNK_MS)
        start = time.time()

        while True:
            try:
                chunk = self.read(timeout=1.0)
            except queue.Empty:  # mic sent nothing (unplugged?) - don't wait forever
                if not speaking and time.time() - start > start_timeout:
                    return None
                if speaking:
                    break
                continue
            level = self.loudness(chunk)

            if not speaking:
                pre_roll.append(chunk)
                if level > threshold:
                    speaking = True
                    frames.extend(pre_roll)
                    if on_speech_start:
                        on_speech_start()
                elif time.time() - start > start_timeout:
                    return None
                else:
                    self.track_noise(chunk)
                continue

            frames.append(chunk)
            silent_chunks = silent_chunks + 1 if level < threshold else 0
            if silent_chunks >= silence_limit or len(frames) >= max_chunks:
                break

        # Ignore tiny noises (shorter than ~0.4 s of real sound)
        if len(frames) - silent_chunks < 12:
            return None
        return b"".join(frames)


def pcm_to_wav(pcm, sample_rate=config.SAMPLE_RATE):
    """Wrap raw PCM bytes in a WAV header (APIs want a real audio file)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


class AudioOut:
    """Plays raw 16-bit mono audio through `aplay` on Linux or pygame on Windows."""

    def __init__(self, sample_rate):
        self.sample_rate = sample_rate
        self.windows = os.name == "nt"
        self.proc = None
        self.buffer = bytearray()
        if self.windows:
            import pygame
            pygame.mixer.init(frequency=sample_rate, size=-16, channels=1)
        else:
            cmd = ["paplay", "--raw", "--format=s16le",
                   "--rate", str(sample_rate), "--channels", "1"]
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def write(self, pcm):
        if self.windows:
            self.buffer.extend(pcm)
            return
        try:
            self.proc.stdin.write(pcm)
        except BrokenPipeError:
            pass

    def close(self):
        """Finish playing everything and wait until the sound is done."""
        if self.windows:
            if self.buffer:
                import pygame
                wav = io.BytesIO()
                with wave.open(wav, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(self.sample_rate)
                    w.writeframes(bytes(self.buffer))
                wav.seek(0)
                sound = pygame.mixer.Sound(wav)
                channel = sound.play()
                if channel:
                    while channel.get_busy():
                        time.sleep(0.02)
                self.buffer.clear()
            return
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        self.proc.wait()

    def kill(self):
        if self.windows:
            import pygame
            pygame.mixer.stop()
            self.buffer.clear()
        elif self.proc:
            self.proc.kill()


def beep(freq=880, ms=120, volume=0.3):
    """Short 'ding' so the user knows SARAS is listening."""
    rate = 22050
    t = np.linspace(0, ms / 1000, int(rate * ms / 1000), endpoint=False)
    tone = np.sin(2 * np.pi * freq * t) * np.hanning(len(t)) * volume
    out = AudioOut(rate)
    out.write((tone * 32767).astype(np.int16).tobytes())
    out.close()
