"""
SARAS's wheels: 4 DC motors on one L298N driver board (2 motors per side).

Wiring (BCM numbering), the same as motor_test_v2.py which is known to work:
    Left  side (Motor A):  ENA = GPIO12 (pin 32)  IN1 = GPIO23 (pin 16)  IN2 = GPIO24 (pin 18)
    Right side (Motor B):  ENB = GPIO13 (pin 33)  IN3 = GPIO5  (pin 29)  IN4 = GPIO6  (pin 31)
    Pi GND -> L298N GND (common ground with the motor battery).
    ENA/ENB jumpers removed, so the Pi sets the speed with PWM.
Pins, speed and timing can be changed in .env (see .env.example).

Safety:
  - Every move stops by itself after a few seconds (MOTOR_SECONDS).
  - Pins are set to "off" as soon as SARAS starts, so the wheels can't twitch.
  - Motors are stopped when SARAS exits or crashes.

Needs gpiozero + lgpio (installed by scripts/setup_pi.sh). On a laptop
without GPIO, motor commands just print a message.
"""
import atexit
import os
import subprocess
import threading
import time

from . import config

_lock = threading.RLock()
_robot = None          # the Robot once the pins are set up
_error = None          # why the motors are off (e.g. "no GPIO on this computer")
_timer = None          # auto-stop timer
_moving = None         # current command, or None when stopped


class _Motor:
    """One side of the robot (one half of the L298N). speed: -1.0 .. +1.0"""

    def __init__(self, pins, invert):
        from gpiozero import DigitalOutputDevice, PWMOutputDevice
        enable, in_a, in_b = pins
        self.invert = invert
        self.enable = PWMOutputDevice(enable, frequency=config.MOTOR_PWM_FREQ, initial_value=0)
        self.in_a = DigitalOutputDevice(in_a, initial_value=False)
        self.in_b = DigitalOutputDevice(in_b, initial_value=False)

    def drive(self, speed):
        speed = max(-1.0, min(1.0, float(speed)))
        if abs(speed) < 1e-3:
            self.coast()
            return
        forward = (speed > 0) != self.invert
        self.in_a.value = forward          # direction first...
        self.in_b.value = not forward
        duty = abs(speed)
        if config.MOTOR_MIN_DUTY:          # ...then speed
            duty = config.MOTOR_MIN_DUTY + (1.0 - config.MOTOR_MIN_DUTY) * duty
        self.enable.value = duty

    def coast(self):
        """Free-wheel: EN off, both IN low."""
        self.enable.value = 0
        self.in_a.off()
        self.in_b.off()

    def brake(self):
        """Quick stop: EN on, both IN low (the motor holds itself still)."""
        self.in_a.off()
        self.in_b.off()
        self.enable.value = 1

    def close(self):
        for dev in (self.enable, self.in_a, self.in_b):
            try:
                dev.off()
                dev.close()
            except Exception:
                pass


class _Robot:
    def __init__(self):
        self.left = _Motor(config.MOTOR_LEFT_PINS, config.MOTOR_INVERT_LEFT)
        self.right = _Motor(config.MOTOR_RIGHT_PINS, config.MOTOR_INVERT_RIGHT)
        import os
        self.rear = []
        if os.getenv("MOTOR_REAR_ENABLED", "true").lower() not in ("0", "false", "no"):
            rl = config._pins("MOTOR_REAR_LEFT_PINS", "17,27,22")
            rr = config._pins("MOTOR_REAR_RIGHT_PINS", "16,25,4")
            inv_l = os.getenv("MOTOR_REAR_INVERT_LEFT", "false").lower() == "true"
            inv_r = os.getenv("MOTOR_REAR_INVERT_RIGHT", "false").lower() == "true"
            self.rear_left = _Motor(rl, inv_l)
            self.rear_right = _Motor(rr, inv_r)
            self.rear = [self.rear_left, self.rear_right]
            print(f"[motor] Board 2 ready (rear left {rl}, rear right {rr})")

    def drive(self, left, right):
        self.left.drive(left)
        self.right.drive(right)
        if self.rear:
            self.rear_left.drive(left)
            self.rear_right.drive(right)

    def closed(self):
        return any(getattr(d, "closed", False) for m in (self.left, self.right)
                   for d in (m.enable, m.in_a, m.in_b))

    def stop(self):
        if self.closed():   # pins already released (e.g. at exit): nothing to stop
            return
        for m in [self.left, self.right] + self.rear:
            m.brake()
        time.sleep(0.05)
        for m in [self.left, self.right] + self.rear:
            m.coast()

    def close(self):
        for m in [self.left, self.right] + self.rear:
            try:
                m.coast()
            except Exception:
                pass
            m.close()


# command -> (left speed, right speed) as a fraction of MOTOR_SPEED / MOTOR_TURN_SPEED
_MOVES = {
    "forward": (1, 1),
    "backward": (-1, -1),
    "left": (-1, 1),    # spin on the spot
    "right": (1, -1),
}


_handed = False

def _handoff_stop():
    """If the controller-only service holds the wheels, stop it so SARAS can use them."""
    global _handed
    if os.getenv("SARAS_DRIVE_SERVICE") == "1":
        return
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", "saras-drive"],
                           capture_output=True, text=True, timeout=5)
        if r.stdout.strip() == "active":
            subprocess.run(["systemctl", "--user", "stop", "saras-drive"], timeout=10)
            _handed = True
            time.sleep(0.5)
    except Exception:
        pass

def _handoff_restart():
    if _handed:
        try:
            subprocess.Popen(["systemctl", "--user", "start", "--no-block", "saras-drive"])
        except Exception:
            pass


def init():
    """Set up the GPIO pins (all off). Safe to call many times.
    Returns True if the motors are ready."""
    global _robot, _error
    with _lock:
        if _robot is not None:
            return True
        if not config.MOTOR_ENABLED:
            _error = "turned off in .env (MOTOR_ENABLED=false)"
            return False
        _handoff_stop()
        try:
            _robot = _Robot()
            _error = None
            # Registered after gpiozero, so it runs BEFORE gpiozero closes the pins at exit.
            atexit.register(cleanup)
            print(f"[motor] Ready (left pins {config.MOTOR_LEFT_PINS}, right pins {config.MOTOR_RIGHT_PINS})")
            return True
        except Exception as e:
            _robot = None
            _error = f"{type(e).__name__}: {e}"
            print(f"[motor] Motors off: {_error}")
            if isinstance(e, ImportError):
                print("[motor] On the Pi run: sudo apt install python3-gpiozero python3-lgpio "
                      "(and make sure .venv can see them, see COMMANDS.md)")
            return False


def is_moving():
    return _moving is not None


def last_error():
    return _error


def stop():
    """Stop both sides right away."""
    global _timer, _moving
    with _lock:
        if _timer is not None:
            _timer.cancel()
            _timer = None
        _moving = None
        if _robot is not None:
            try:
                _robot.stop()
            except Exception as e:
                print(f"[motor] Error while stopping: {e}")
    return True


def move(command, seconds=None):
    """Move 'forward', 'backward', 'left' or 'right' for a few seconds, or 'stop'.
    Returns True if the command was carried out."""
    global _timer, _moving
    if command == "stop":
        stop()
        print("[motor] STOP")
        return True
    if command not in _MOVES:
        print(f"[motor] Unknown command: {command}")
        return False
    if not init():
        return False
    turning = command in ("left", "right")
    speed = config.MOTOR_TURN_SPEED if turning else config.MOTOR_SPEED
    if seconds is None:
        seconds = config.MOTOR_TURN_SECONDS if turning else config.MOTOR_SECONDS
    left, right = _MOVES[command]
    with _lock:
        try:
            if _timer is not None:
                _timer.cancel()
            if _moving and _moving != command:
                _robot.stop()   # brake briefly before changing direction
            _robot.drive(left * speed, right * speed)
            _moving = command
            _timer = threading.Timer(seconds, _auto_stop)
            _timer.daemon = True
            _timer.start()
            print(f"[motor] {command.upper()} at {int(speed * 100)}% for {seconds:g}s")
            return True
        except Exception as e:
            print(f"[motor] Error: {e}")
            stop()
            return False


def pad_drive(left, right):
    global _timer, _moving
    if not init():
        return False
    with _lock:
        if _timer is not None:
            _timer.cancel(); _timer = None
        try:
            _robot.drive(left, right)
            _moving = "gamepad"
            return True
        except Exception as e:
            print(f"[motor] Error: {e}"); stop(); return False


def pad_stop():
    if _moving == "gamepad" or _moving is None:
        stop()


def _auto_stop():
    stop()
    print("[motor] Auto stop")


def cleanup():
    """Stop and release the pins (called when SARAS exits)."""
    global _robot
    with _lock:
        stop()
        if _robot is not None:
            _robot.close()
            _robot = None
    _handoff_restart()

