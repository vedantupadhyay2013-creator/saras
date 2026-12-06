"""Controller vibration: heavy engine, start kick, brake jolt + grinding, boost."""
import threading, time
try:
    from evdev import InputDevice, list_devices, ecodes, ff
except Exception:
    ff = None

_lock = threading.Lock()
_st = {"level": 0.0, "boost": False, "load": 0.0, "braking": False}
_kick_until, _kick_mag = 0.0, 0.0

def drive(level, boost=False, load=0.0, braking=False):
    with _lock:
        _st.update(level=max(0.0, min(1.0, level)), boost=bool(boost),
                   load=max(0.0, min(1.0, load)), braking=bool(braking))

def kick(mag=1.0, ms=180):
    global _kick_until, _kick_mag
    with _lock:
        _kick_mag, _kick_until = mag, time.time() + ms / 1000.0

def jolt():
    kick(1.0, 350)

def _find():
    for p in list_devices():
        try:
            d = InputDevice(p)
            if ecodes.EV_FF in d.capabilities() and "Controller" in d.name:
                return d
        except OSError:
            pass
    return None

def _set(dev, eid, strong, weak):
    if strong <= 0 and weak <= 0:
        if eid >= 0:
            dev.write(ecodes.EV_FF, eid, 0)
        return eid
    eff = ff.Effect(ecodes.FF_RUMBLE, eid, 0, ff.Trigger(0, 0), ff.Replay(300, 0),
                    ff.EffectType(ff_rumble_effect=ff.Rumble(strong_magnitude=int(min(1, strong) * 65535),
                                                             weak_magnitude=int(min(1, weak) * 65535))))
    eid = dev.upload_effect(eff)
    dev.write(ecodes.EV_FF, eid, 1)
    return eid

def _loop():
    dev, eid, last, tick = None, -1, None, 0
    while True:
        if dev is None:
            dev = _find(); eid = -1; last = None
            if dev is None:
                time.sleep(2); continue
            print("[haptics] Rumble ready:", dev.path)
        with _lock:
            s = dict(_st); kmag, kuntil = _kick_mag, _kick_until
        tick += 1
        level, load = s["level"], s["load"]
        if time.time() < kuntil:
            strong = weak = kmag
        elif s["braking"]:
            g = tick % 3 != 0                          # grinding "khrrr" while braking
            strong, weak = (0.85 if g else 0.35), 0.6
        elif level > 0.02 or load > 0.05:
            on = (tick // 2) % 2 == 0                  # slow heavy "dug-dug-dug"
            strong = (0.2 + 0.35 * level + 0.6 * load) * (1.0 if on else 0.25)
            weak = 0.12 + 0.3 * level
            if s["boost"]:
                strong, weak = strong * 1.5 + 0.15, weak * 1.4 + 0.15
        else:
            strong = weak = 0.0
        cur = (round(strong, 2), round(weak, 2))
        try:
            if cur != last:
                eid = _set(dev, eid, strong, weak); last = cur
        except OSError:
            dev = None
        time.sleep(0.045)

_started = False
def start():
    global _started
    if _started: return
    if ff is None:
        print("[haptics] evdev missing, vibration off"); return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="haptics").start()
