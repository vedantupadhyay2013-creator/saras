"""
Keeps the Raspberry Pi cool and healthy.

Reads the CPU temperature every few seconds:
  - below TEMP_WARM (62°C): normal
  - "warm" (62-68°C): save power - slower face animation, Hindi-only wake word
  - "hot"  (68°C+):  face freezes and SARAS pauses a moment between conversations

A Pi 4 slows itself down at 80°C, so we act well before that.
Tip: a small heatsink + fan case keeps the Pi around 45-55°C.
"""
import os
import threading
import time
from pathlib import Path

from . import config

NORMAL, WARM, HOT = 0, 1, 2
NAMES = {NORMAL: "normal", WARM: "warm", HOT: "HOT"}


def _find_sensor():
    """Find the CPU temperature file (cpu-thermal on Pi, x86_pkg_temp on a PC)."""
    zones = sorted(Path("/sys/class/thermal").glob("thermal_zone*"))
    preferred = ("cpu-thermal", "cpu_thermal", "x86_pkg_temp", "soc_thermal")
    for name in preferred:
        for z in zones:
            try:
                if (z / "type").read_text().strip() == name:
                    return z / "temp"
            except OSError:
                pass
    return zones[0] / "temp" if zones else None


class ThermalGuard(threading.Thread):
    def __init__(self, interval=5.0):
        super().__init__(daemon=True)
        self.sensor = _find_sensor()
        self.interval = interval
        self.temp = None
        self.peak = 0.0
        self.level = NORMAL
        self.start()

    def read(self):
        fake = os.getenv("SARAS_FAKE_TEMP")  # for testing: SARAS_FAKE_TEMP=72
        if fake:
            return float(fake)
        if not self.sensor:
            return None
        try:
            return int(self.sensor.read_text()) / 1000.0
        except (OSError, ValueError):
            return None

    def run(self):
        while True:
            t = self.read()
            if t is not None:
                self.temp = t
                self.peak = max(self.peak, t)
                # 2°C "hysteresis" so it doesn't flip back and forth
                if t >= config.TEMP_HOT:
                    new = HOT
                elif t >= config.TEMP_WARM:
                    new = WARM if self.level != HOT or t < config.TEMP_HOT - 2 else HOT
                elif t < config.TEMP_WARM - 2:
                    new = NORMAL
                else:
                    new = self.level
                if new != self.level:
                    print(f"[health] CPU {t:.1f}°C -> {NAMES[new]} mode")
                    self.level = new
                if config.DEBUG:
                    print(f"[health] CPU {t:.1f}°C ({NAMES[self.level]})")
            time.sleep(self.interval)

    def cool_down(self):
        """Wait (up to 60 s) while the Pi is hot, before the next conversation."""
        start = time.time()
        while self.level == HOT and time.time() - start < 60:
            time.sleep(2)


guard = None


def start():
    global guard
    if guard is None:
        guard = ThermalGuard()
    return guard


def level():
    return guard.level if guard else NORMAL
