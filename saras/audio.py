"""
Microphone + speaker helpers.

We use the ALSA command-line tools `arecord` and `aplay` (pre-installed on
Raspberry Pi OS) instead of a Python audio library. This avoids tricky
installs and works the same on a laptop and on the Pi.
"""
import io
import os
import queue
import shutil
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


_ec_state = None


def echo_cancel_active():
    """True if the echo-cancelled mic/speaker from scripts/enable_echo_cancel.sh exist."""
    global _ec_state
    if _ec_state is None:
        _ec_state = False
        if config.ECHO_CANCEL in ("true", "1", "yes", "on", "auto") and shutil.which("pw-cli"):
            try:
                nodes = subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True, timeout=5).stdout
                _ec_state = "saras_ec_source" in nodes and "saras_ec_sink" in nodes
            except Exception:
                pass
        if _ec_state:
            print("[audio] Echo cancellation ON (using SARAS echo-cancelled mic + speaker)")
        elif config.ECHO_CANCEL in ("true", "1", "yes", "on"):
            print("[audio] ECHO_CANCEL=true but it isn't set up - run ./scripts/enable_echo_cancel.sh")
    return _ec_state


def _device(kind):
    """ALSA arguments + environment for the mic ("mic") or speaker ("speaker")."""
    if echo_cancel_active():
        node = "saras_ec_source" if kind == "mic" else "saras_ec_sink"
        return ["-D", "pipewire"], dict(os.environ, PIPEWIRE_NODE=node)
    device = config.MIC_DEVICE if kind == "mic" else config.SPEAKER_DEVICE
    return _alsa_args(device), None


class Microphone:
    """Reads the mic non-stop in a background thread and puts small chunks
    of audio into a queue. Other parts of SARAS read from that queue."""

    def __init__(self):
        self.q = queue.Queue(maxsize=500)
        self.muted = False  # True while SARAS is talking (so she doesn't hear herself)
        self.noise_level = 300.0  # background noise estimate, updated over time
        self.proc = None
        self.stopping = False
        self._start()
        threading.Thread(target=self._reader, daemon=True).start()

    def _start(self):
        args, env = _device("mic")
        cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(config.SAMPLE_RATE), "-c", "1", "-t", "raw", *args]
        # start_new_session: Ctrl+C goes to SARAS only, so the mic doesn't die
        # first and print a scary "Microphone stopped" message.
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                     start_new_session=True)

    def stop(self):
        """Turn the microphone off for good (when SARAS exits)."""
        self.stopping = True
        try:
            self.proc.kill()
        except Exception:
            pass

    def ensure_running(self):
        if self.proc.poll() is not None:
            self._start()

    def _reader(self):
        """Read the mic forever. If the USB mic disconnects, keep retrying."""
        while True:
            data = self.proc.stdout.read(CHUNK_BYTES)
            if not data:
                if self.stopping:
                    return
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

    def record_utterance(self, start_timeout=5.0, on_speech_start=None, initial=None):
        """Record until the user stops talking.

        `initial`: audio already captured (when the user interrupted SARAS),
        so recording continues from there instead of waiting for speech.
        Returns raw 16-bit PCM bytes, or None if nobody spoke within
        `start_timeout` seconds.
        """
        threshold = max(self.noise_level * 2.5, 500)
        pre_roll = deque(maxlen=10)  # keep ~0.3 s before speech starts
        frames = list(initial or [])
        speaking = bool(frames)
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


class EchoModel:
    """What SARAS has learned about the room (kept between conversations):
    - delay: how late SARAS's voice reaches the mic (speaker buffer + air)
    - ratios: how loud that echo is compared to what was played"""

    def __init__(self):
        self.delay = None
        self.ratios = deque(maxlen=300)
        self.mic = deque(maxlen=160)   # (time, mic loudness) while SARAS talks, ~5 s

    def gain(self):
        if len(self.ratios) < 15:
            return 0.6                 # careful default until the room is learned
        r = sorted(self.ratios)
        # Never trust a tiny echo too much: echo cancellation leaves short bursts
        return max(r[int(len(r) * 0.9)], 0.15)

    def learn_delay(self, speaker):
        """Line up the mic loudness with the played loudness to find the delay."""
        if len(self.mic) < 120:
            return
        times = [t for t, _ in self.mic]
        heard = np.array([lvl for _, lvl in self.mic])
        best, best_corr = None, 0.5    # need a clear match
        for step in range(0, 20):      # try 0 ... 0.6 s
            d = step * 0.032
            played = np.array([speaker.level_at(t - d) for t in times])
            if played.std() < 1 or heard.std() < 1:
                continue
            corr = float(np.corrcoef(played, heard)[0, 1])
            if corr > best_corr:
                best, best_corr = d, corr
        if best is not None:
            self.delay = best
            self.ratios.clear()        # old ratios were measured the rough way
            print(f"[barge-in] Learned the room: speaker delay {best * 1000:.0f} ms (match {best_corr:.2f})")
        self.mic.clear()


class BargeInDetector:
    """Decides if the user started talking while SARAS is speaking.

    The mic also hears SARAS's own voice from the speaker (echo). SARAS knows
    exactly what it is playing and when, so for every bit of mic sound we
    predict how loud the echo should be:  echo = room gain x what was played
    (a moment earlier, because of the speaker delay). Only sound clearly
    louder than that prediction, for ~0.3 s, counts as the user talking.
    Tip: keep the speaker a little away from the mic, facing away from it.
    """

    WINDOW = 12   # chunks checked (~0.4 s)
    NEEDED = 8    # how many must be louder than the echo
    SETTLE = 1.0  # seconds at the start of each answer when SARAS can't be interrupted yet

    def __init__(self, noise_level, speaker, room):
        self.noise = noise_level
        self.speaker = speaker
        self.room = room
        self.loud = deque(maxlen=self.WINDOW)
        self.started = time.time()
        self.recent = deque(maxlen=40)     # last ~1.3 s of audio, so the user's first words aren't lost

    def predicted_echo(self, now):
        t = now - self.room.delay
        return max(self.speaker.level_at(t + k * 0.032) for k in (-2, -1, 0, 1, 2))

    def feed(self, chunk, level):
        """Returns True when the user is talking over SARAS."""
        now = time.time()
        self.recent.append(chunk)
        if self.room.delay is None and echo_cancel_active():
            self.room.delay = 0.2      # echo is removed, so it can't be measured: use a typical delay
        if self.room.delay is None:
            # New room: during the first answer SARAS only learns the speaker
            # delay (no interrupting yet - it can't tell echo from people yet).
            self.room.mic.append((now, level))
            self.room.learn_delay(self.speaker)
            return False
        played = self.predicted_echo(now)
        gain = self.room.gain()
        threshold = max(gain * played * config.BARGE_IN_SENSITIVITY, self.noise * 3, 600)
        is_loud = level > threshold
        self.loud.append(is_loud)
        if played > 800 and not is_loud:   # keep learning how much of SARAS's voice reaches the mic
            self.room.ratios.append(level / played)
        if len(self.room.ratios) < 15:     # still learning the echo level
            return False
        if now - self.started < self.SETTLE:  # speaker/echo-canceller still settling
            return False
        if config.DEBUG and sum(self.loud) >= self.NEEDED - 2:
            print(f"[barge-in] mic {level:.0f}, expected echo {gain * played:.0f}, threshold {threshold:.0f}")
        return sum(self.loud) >= self.NEEDED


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
    """Plays raw 16-bit mono audio through `aplay`."""

    def __init__(self, sample_rate):
        args, env = _device("speaker")
        cmd = ["aplay", "-q", "-f", "S16_LE", "-r", str(sample_rate), "-c", "1", "-t", "raw", *args]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)

    def write(self, pcm):
        try:
            self.proc.stdin.write(pcm)
        except BrokenPipeError:
            pass

    def close(self):
        """Finish playing everything and wait until the sound is done."""
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        self.proc.wait()

    def kill(self):
        self.proc.kill()
        try:
            self.proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass


def beep(freq=880, ms=120, volume=0.3):
    """Short 'ding' so the user knows SARAS is listening."""
    rate = 22050
    t = np.linspace(0, ms / 1000, int(rate * ms / 1000), endpoint=False)
    tone = np.sin(2 * np.pi * freq * t) * np.hanning(len(t)) * volume
    out = AudioOut(rate)
    out.write((tone * 32767).astype(np.int16).tobytes())
    out.close()
