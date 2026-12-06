"""
Gamepad driving for SARAS with a heavy-vehicle feel.
R2 forward, L2 reverse, R1 brake, L1 boost, left stick steers, 4 buttons / D-pad.
The robot speeds up slowly (heavy), rolls on when you let go, and R1 brakes hard.
Run  python -m saras.gamepad --test  to see button numbers.
"""
import glob, os, struct, sys, threading, time
from . import config  # loads .env

def _i(name, default):
    try: return int(os.getenv(name, default))
    except ValueError: return int(default)
def _f(name, default):
    try: return float(os.getenv(name, default))
    except ValueError: return float(default)

AX_STEER = _i("PAD_AXIS_STEER", 0)
AX_R2, AX_L2 = _i("PAD_AXIS_R2", 5), _i("PAD_AXIS_L2", 2)
BTN_R2, BTN_L2 = _i("PAD_BTN_R2", 7), _i("PAD_BTN_L2", 6)
BTN_R1, BTN_L1 = _i("PAD_BTN_R1", 5), _i("PAD_BTN_L1", 4)
AX_HATX, AX_HATY = _i("PAD_AXIS_HATX", 6), _i("PAD_AXIS_HATY", 7)
BTN_FWD, BTN_REV, BTN_LEFT, BTN_RIGHT = (_i("PAD_BTN_FWD", 3), _i("PAD_BTN_REV", 0),
                                         _i("PAD_BTN_LEFT", 2), _i("PAD_BTN_RIGHT", 1))
BASE  = _f("PAD_SPEED", 0.55)
BOOST = _f("PAD_BOOST_SPEED", 1.0)
TURN  = _f("PAD_TURN_SPEED", 0.6)
ACCEL = _f("PAD_ACCEL", 0.6)              # speed gained per second (lower = heavier)
BOOST_ACCEL = _f("PAD_BOOST_ACCEL", 1.2)
COAST = _f("PAD_COAST_DECEL", 0.5)        # slow-down per second when you let go (rolls on)
BRAKE = _f("PAD_BRAKE_DECEL", 3.0)        # slow-down per second with R1
DEAD = 0.15

_axes, _btns, _rest = {}, {}, {}

def _norm_trigger(n, v):
    if n not in _rest:
        _rest[n] = v
    if _rest[n] < -20000:
        return (v + 32767) / 65534.0
    return max(0.0, v / 32767.0)

def _trig(ax, btn):
    if ax >= 0 and ax in _axes:
        return _norm_trigger(ax, _axes[ax])
    return 1.0 if _btns.get(btn) else 0.0

def _compute():
    """Target (left, right, brake) from the buttons."""
    if _btns.get(BTN_R1):
        return 0.0, 0.0, True
    steer = _axes.get(AX_STEER, 0) / 32767.0
    if abs(steer) < DEAD: steer = 0.0
    hx, hy = _axes.get(AX_HATX, 0), _axes.get(AX_HATY, 0)
    throttle = _trig(AX_R2, BTN_R2) - _trig(AX_L2, BTN_L2)
    spin = 0.0
    if _btns.get(BTN_FWD) or hy < 0:  throttle = max(throttle, 1.0)
    if _btns.get(BTN_REV) or hy > 0:  throttle = min(throttle, -1.0)
    if _btns.get(BTN_LEFT) or hx < 0:  spin = -1.0
    if _btns.get(BTN_RIGHT) or hx > 0: spin = 1.0
    top = BOOST if _btns.get(BTN_L1) else BASE
    if spin and abs(throttle) < 0.1:
        return -spin * TURN, spin * TURN, False
    if abs(throttle) < 0.05 and steer:
        return steer * TURN, -steer * TURN, False
    if abs(throttle) < 0.05:
        return 0.0, 0.0, False
    left = throttle + steer * abs(throttle)
    right = throttle - steer * abs(throttle)
    m = max(1.0, abs(left), abs(right))
    return left / m * top, right / m * top, False

def _approach(cur, tgt, dt, brake, boost):
    """Move the real speed towards the target like a heavy vehicle."""
    if brake:
        tgt, rate = 0.0, BRAKE
    elif cur * tgt < 0:
        rate = BRAKE * 0.6                    # changing direction: slow down first
    elif abs(tgt) > abs(cur):
        rate = BOOST_ACCEL if boost else ACCEL
    else:
        rate = COAST
    step = rate * dt
    if abs(tgt - cur) <= step:
        return tgt
    return cur + step if tgt > cur else cur - step

def _find():
    for p in sorted(glob.glob("/dev/input/js*")):
        return p
    return None

def _loop():
    from . import motors, haptics
    while True:
        path = _find()
        if not path:
            time.sleep(2); continue
        try:
            f = open(path, "rb", buffering=0)
        except OSError:
            time.sleep(2); continue
        print(f"[pad] Controller connected: {path}")
        os.set_blocking(f.fileno(), False)
        _axes.clear(); _btns.clear(); _rest.clear()
        cur_l = cur_r = 0.0
        moving = was_brake = was_boost = False
        sent = None
        last = time.time()
        try:
            while True:
                try:
                    while True:
                        data = f.read(8)
                        if not data or len(data) < 8: break
                        _, val, typ, num = struct.unpack("IhBB", data)
                        typ &= ~0x80
                        if typ == 1: _btns[num] = val
                        elif typ == 2: _axes[num] = val
                except BlockingIOError:
                    pass
                now = time.time(); dt = min(0.1, now - last); last = now
                tl, tr, brake = _compute()
                boost = bool(_btns.get(BTN_L1))
                speed_before = max(abs(cur_l), abs(cur_r))
                if brake and not was_brake and speed_before > 0.05:
                    haptics.jolt()                       # hard hit when you brake
                if (tl or tr) and not moving and not brake:
                    haptics.kick(0.8, 160)               # jhatka when it starts
                if boost and not was_boost and (tl or tr):
                    haptics.kick(1.0, 220)
                cur_l = _approach(cur_l, tl, dt, brake, boost)
                cur_r = _approach(cur_r, tr, dt, brake, boost)
                speed = max(abs(cur_l), abs(cur_r))
                load = 0.0 if brake else max(abs(tl - cur_l), abs(tr - cur_r))
                if speed < 0.01:
                    cur_l = cur_r = 0.0
                    if moving:
                        motors.pad_stop(); moving = False; sent = None
                        if brake: haptics.kick(0.6, 120)  # final thud
                else:
                    key = (round(cur_l, 2), round(cur_r, 2))
                    if key != sent:
                        motors.pad_drive(cur_l, cur_r); sent = key
                    moving = True
                haptics.drive(speed, boost, load, brake and moving)
                was_brake, was_boost = brake, boost
                time.sleep(0.02)
        except OSError:
            print("[pad] Controller disconnected - stopping")
        finally:
            try: f.close()
            except Exception: pass
            motors.pad_stop()
            haptics.drive(0.0)

_started = False
def start():
    global _started
    if _started or os.getenv("GAMEPAD_ENABLED", "true").lower() in ("0", "false", "no"):
        return
    _started = True
    from . import haptics; haptics.start()
    threading.Thread(target=_loop, daemon=True, name="gamepad").start()

def _test():
    path = _find()
    if not path: print("No controller at /dev/input/js0 - turn it on."); return
    print("Press buttons / move sticks (Ctrl+C to quit)")
    f = open(path, "rb")
    while True:
        _, val, typ, num = struct.unpack("IhBB", f.read(8))
        if typ & 0x80: continue
        if typ == 1: print(f"button {num} = {val}")
        elif typ == 2 and abs(val) > 8000: print(f"axis {num} = {val}")

if __name__ == "__main__":
    if "--test" in sys.argv: _test()
