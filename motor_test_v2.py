#!/usr/bin/env python3
"""
motor_test.py - Advanced test tool for a Raspberry Pi + L298N + 2 DC motors.

Wiring (BCM numbering):
    Motor A:  ENA = GPIO12 (pin 32)   IN1 = GPIO23 (pin 16)   IN2 = GPIO24 (pin 18)
    Motor B:  ENB = GPIO13 (pin 33)   IN3 = GPIO5  (pin 29)   IN4 = GPIO6  (pin 31)
    Pi GND (pin 6) -> L298N GND (common ground with the motor battery)
    ENA/ENB jumpers removed so the Pi controls speed with PWM.

L298N output mapping:
    IN1 -> OUT1, IN2 -> OUT2   (Motor A)
    IN3 -> OUT3, IN4 -> OUT4   (Motor B)
    A motor turns when its EN pin is on and exactly one of its two IN pins is high.

Tests (pick with --tests, default runs all in this order):
    pins        Is each GPIO free, or already in use by another program?
    readback    Toggle each pin and read the level back.
                NOTE: on an output pin this only proves the Pi's GPIO driver
                changed state. It does NOT prove the wire reaches the L298N.
    outputs     Energise OUT4, OUT3, OUT2, OUT1 one at a time (original test).
    directions  Each motor forward, then backward, with brake in between.
    ramp        Each motor ramps 0 -> max -> 0 speed, both directions.
    together    Both motors: forward, backward, spin left, spin right.

Examples:
    python3 motor_test.py                        # everything, default settings
    python3 motor_test.py --tests pins readback  # no motor movement at all
    python3 motor_test.py --tests outputs --duration 3 --speed 0.6
    python3 motor_test.py --tests ramp --max-speed 0.8 --ramp-time 3
    python3 motor_test.py --dry-run              # simulated pins, runs anywhere
    python3 motor_test.py -y                     # skip the "wheels off the ground" prompt

Press Ctrl+C at any time: motors are stopped and all pins released.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass

log = logging.getLogger("motor_test")

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class MotorPins:
    name: str
    enable: int        # PWM pin -> ENA / ENB
    in_a: int          # IN1 / IN3
    in_b: int          # IN2 / IN4
    out_a: str         # L298N output driven by in_a
    out_b: str         # L298N output driven by in_b


MOTOR_A = MotorPins("Motor A", enable=12, in_a=23, in_b=24, out_a="OUT1", out_b="OUT2")
MOTOR_B = MotorPins("Motor B", enable=13, in_a=5, in_b=6, out_a="OUT3", out_b="OUT4")

PIN_LABELS = {
    MOTOR_A.enable: "ENA", MOTOR_A.in_a: "IN1", MOTOR_A.in_b: "IN2",
    MOTOR_B.enable: "ENB", MOTOR_B.in_a: "IN3", MOTOR_B.in_b: "IN4",
}
ALL_PINS = list(PIN_LABELS)

ALL_TESTS = ["pins", "readback", "outputs", "directions", "ramp", "together"]
MOVING_TESTS = {"outputs", "directions", "ramp", "together"}


# --------------------------------------------------------------------------- #
# Hardware classes (reuse these later when you add sensors)
# --------------------------------------------------------------------------- #


class Motor:
    """One DC motor on half of an L298N.

    EN is driven with PWM for speed, IN pins are plain digital outputs for
    direction. speed is -1.0 (full reverse) .. 0 .. +1.0 (full forward).
    """

    def __init__(self, pins: MotorPins, pwm_freq: int = 1000,
                 invert: bool = False, min_duty: float = 0.0):
        from gpiozero import DigitalOutputDevice, PWMOutputDevice

        self.pins = pins
        self.name = pins.name
        self.invert = invert
        self.min_duty = min_duty  # duty below which the motor just hums
        self._speed = 0.0
        self.enable = PWMOutputDevice(pins.enable, frequency=pwm_freq, initial_value=0)
        self.in_a = DigitalOutputDevice(pins.in_a, initial_value=False)
        self.in_b = DigitalOutputDevice(pins.in_b, initial_value=False)

    @property
    def speed(self) -> float:
        return self._speed

    def drive(self, speed: float) -> None:
        """Set signed speed. 0 = coast."""
        speed = max(-1.0, min(1.0, float(speed)))
        self._speed = speed
        if abs(speed) < 1e-3:
            self.coast()
            return
        forward = (speed > 0) != self.invert
        # Set direction first while EN is still at the old duty, then speed.
        self.in_a.value = forward
        self.in_b.value = not forward
        duty = abs(speed)
        if self.min_duty:
            duty = self.min_duty + (1.0 - self.min_duty) * duty
        self.enable.value = duty

    def forward(self, speed: float = 1.0) -> None:
        self.drive(abs(speed))

    def backward(self, speed: float = 1.0) -> None:
        self.drive(-abs(speed))

    def coast(self) -> None:
        """Free-wheel: EN off, both IN low."""
        self._speed = 0.0
        self.enable.value = 0
        self.in_a.off()
        self.in_b.off()

    def brake(self) -> None:
        """Active brake: EN on, both IN low (motor terminals shorted together)."""
        self._speed = 0.0
        self.in_a.off()
        self.in_b.off()
        self.enable.value = 1

    def stop(self) -> None:
        self.brake()
        time.sleep(0.05)
        self.coast()

    def energise_output(self, which: str, speed: float) -> None:
        """Drive a single L298N output high (OUTx) and keep its partner low."""
        if which == self.pins.out_a:
            self.in_a.on(); self.in_b.off()
        elif which == self.pins.out_b:
            self.in_a.off(); self.in_b.on()
        else:
            raise ValueError(f"{which} is not on {self.name}")
        self.enable.value = speed

    def ramp(self, target: float, seconds: float, steps: int = 50) -> None:
        """Linearly change speed from current value to target."""
        start = self._speed
        steps = max(1, steps)
        for i in range(1, steps + 1):
            self.drive(start + (target - start) * i / steps)
            time.sleep(seconds / steps)

    def close(self) -> None:
        for dev in (self.enable, self.in_a, self.in_b):
            try:
                dev.off()
                dev.close()
            except Exception:  # pragma: no cover - best effort on shutdown
                pass


class Robot:
    """Two-motor differential drive. Add sensors as new attributes later."""

    def __init__(self, args: argparse.Namespace):
        self.left = Motor(MOTOR_A, args.pwm_freq, args.invert_a, args.min_duty)
        self.right = Motor(MOTOR_B, args.pwm_freq, args.invert_b, args.min_duty)
        self.motors = (self.left, self.right)

    def drive(self, left: float, right: float) -> None:
        self.left.drive(left)
        self.right.drive(right)

    def forward(self, s: float = 1.0) -> None:  self.drive(s, s)
    def backward(self, s: float = 1.0) -> None: self.drive(-s, -s)
    def spin_left(self, s: float = 1.0) -> None: self.drive(-s, s)
    def spin_right(self, s: float = 1.0) -> None: self.drive(s, -s)

    def stop(self) -> None:
        for m in self.motors:
            m.stop()

    def close(self) -> None:
        for m in self.motors:
            try:
                m.coast()
            except Exception:
                pass
            m.close()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def label(pin: int) -> str:
    return f"GPIO{pin:<2} ({PIN_LABELS.get(pin, '?')})"


def pinctrl_info(pin: int) -> str | None:
    """Return the `pinctrl get` line for a pin, if pinctrl exists."""
    exe = shutil.which("pinctrl")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "get", str(pin)], capture_output=True,
                             text=True, timeout=2)
        return out.stdout.strip() or out.stderr.strip() or None
    except Exception:
        return None


def countdown(seconds: float, msg: str) -> None:
    log.info("%s (%.1fs)", msg, seconds)
    time.sleep(seconds)


class Results:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, bool, str]] = []

    def add(self, test: str, item: str, ok: bool, note: str = "") -> None:
        self.rows.append((test, item, ok, note))
        (log.info if ok else log.error)("[%s] %-18s %s %s", test, item,
                                        "PASS" if ok else "FAIL", note)

    def summary(self) -> int:
        failed = [r for r in self.rows if not r[2]]
        log.info("=" * 60)
        log.info("SUMMARY: %d checks, %d passed, %d failed",
                 len(self.rows), len(self.rows) - len(failed), len(failed))
        for test, item, _, note in failed:
            log.info("  FAILED  [%s] %s %s", test, item, note)
        log.info("=" * 60)
        return 1 if failed else 0


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #


def test_pins(res: Results, dry_run: bool) -> bool:
    """Try to claim each pin briefly. Busy pins are reported, not forced."""
    from gpiozero import DigitalOutputDevice
    from gpiozero.exc import GPIOPinInUse

    log.info("--- Pin availability check ---")
    all_ok = True
    for pin in ALL_PINS:
        info = None if dry_run else pinctrl_info(pin)
        try:
            dev = DigitalOutputDevice(pin, initial_value=False)
            dev.close()
            res.add("pins", label(pin), True, "free" + (f" | {info}" if info else ""))
        except GPIOPinInUse:
            res.add("pins", label(pin), False, "busy (already used in this script)")
            all_ok = False
        except Exception as exc:  # lgpio raises its own error for "GPIO busy"
            msg = str(exc)
            reason = "busy (used by another program?)" if "busy" in msg.lower() else msg
            res.add("pins", label(pin), False, reason + (f" | {info}" if info else ""))
            all_ok = False
    if not all_ok:
        log.warning("Close other GPIO programs (or reboot) and check: "
                    "pinctrl get %s", ",".join(map(str, ALL_PINS)))
    return all_ok


def test_readback(res: Results, robot: Robot) -> None:
    log.info("--- Toggle + readback check (EN held off, motors will NOT move) ---")
    log.info("Readback on an output only confirms the Pi-side pin state, not the wiring.")
    devices = []
    for m in robot.motors:
        devices += [(m.pins.enable, m.enable), (m.pins.in_a, m.in_a), (m.pins.in_b, m.in_b)]

    for pin, dev in devices:
        is_enable = pin in (MOTOR_A.enable, MOTOR_B.enable)
        ok = True
        notes = []
        for want in (1, 0, 1, 0):
            # Toggle EN only while both INs are low, so nothing can move.
            if is_enable:
                for m in robot.motors:
                    m.in_a.off(); m.in_b.off()
            else:
                for m in robot.motors:
                    m.enable.value = 0
            dev.value = want
            time.sleep(0.02)
            got = dev.value
            # Also read the real pin level where the pin factory supports it.
            try:
                level = dev.pin.state
            except Exception:
                level = got
            if round(float(got)) != want or round(float(level)) != want:
                ok = False
                notes.append(f"set {want} read {got}/{level}")
        dev.value = 0
        res.add("readback", label(pin), ok, "; ".join(notes) or "toggles OK")


def test_outputs(res: Results, robot: Robot, speed: float, duration: float) -> None:
    log.info("--- Single output test: OUT4, OUT3, OUT2, OUT1 (%.1fs each) ---", duration)
    order = [(robot.right, "OUT4"), (robot.right, "OUT3"),
             (robot.left, "OUT2"), (robot.left, "OUT1")]
    for motor, out in order:
        log.info(">> %s on %s at %d%% (watch: does %s turn?)",
                 out, motor.name, speed * 100, motor.name)
        motor.energise_output(out, speed)
        time.sleep(duration)
        motor.stop()
        time.sleep(0.5)
        res.add("outputs", f"{out} ({motor.name})", True, "ran (check by eye)")


def test_directions(res: Results, robot: Robot, speed: float, duration: float) -> None:
    log.info("--- Direction test, each motor forward then backward ---")
    for m in robot.motors:
        log.info(">> %s FORWARD at %d%%", m.name, speed * 100)
        m.forward(speed); time.sleep(duration)
        m.brake(); time.sleep(0.3); m.coast(); time.sleep(0.3)
        log.info(">> %s BACKWARD at %d%%", m.name, speed * 100)
        m.backward(speed); time.sleep(duration)
        m.stop(); time.sleep(0.5)
        res.add("directions", m.name, True, "fwd+back ran (check by eye)")


def test_ramp(res: Results, robot: Robot, max_speed: float, ramp_time: float) -> None:
    log.info("--- PWM ramp test: 0 -> %d%% -> 0, both directions ---", max_speed * 100)
    for m in robot.motors:
        for sign, word in ((1, "forward"), (-1, "backward")):
            log.info(">> %s ramp %s up", m.name, word)
            m.ramp(sign * max_speed, ramp_time)
            log.info(">> %s ramp %s down", m.name, word)
            m.ramp(0.0, ramp_time)
            m.coast(); time.sleep(0.3)
        res.add("ramp", m.name, True, "ramped (note speed where it starts turning)")


def test_together(res: Results, robot: Robot, speed: float, duration: float) -> None:
    log.info("--- Both motors together ---")
    for name, fn in (("forward", robot.forward), ("backward", robot.backward),
                     ("spin left", robot.spin_left), ("spin right", robot.spin_right)):
        log.info(">> %s at %d%%", name, speed * 100)
        fn(speed); time.sleep(duration)
        robot.stop(); time.sleep(0.5)
        res.add("together", name, True, "ran (check by eye)")


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Raspberry Pi + L298N two-motor test tool",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("--tests", nargs="+", choices=ALL_TESTS + ["all"], default=["all"],
                   help="tests to run, in this order (default: all)")
    p.add_argument("--duration", type=float, default=2.0, help="seconds per step (default 2)")
    p.add_argument("--speed", type=float, default=0.7, help="test speed 0-1 (default 0.7)")
    p.add_argument("--max-speed", type=float, default=1.0, help="ramp peak 0-1 (default 1.0)")
    p.add_argument("--ramp-time", type=float, default=2.0, help="seconds per ramp (default 2)")
    p.add_argument("--pwm-freq", type=int, default=1000, help="PWM Hz on ENA/ENB (default 1000)")
    p.add_argument("--min-duty", type=float, default=0.0,
                   help="duty where motors start to turn; speeds are scaled above it")
    p.add_argument("--invert-a", action="store_true", help="swap Motor A direction")
    p.add_argument("--invert-b", action="store_true", help="swap Motor B direction")
    p.add_argument("--dry-run", action="store_true", help="simulated pins, no hardware")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before moving motors")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    p.add_argument("--log-file", help="also write the log to this file")
    a = p.parse_args(argv)
    for name in ("speed", "max_speed", "min_duty"):
        v = getattr(a, name)
        if not 0.0 <= v <= 1.0:
            p.error(f"--{name.replace('_', '-')} must be between 0 and 1")
    if "all" in a.tests:
        a.tests = ALL_TESTS
    return a


def setup_logging(args: argparse.Namespace) -> None:
    handlers = [logging.StreamHandler(sys.stdout)]
    if args.log_file:
        handlers.append(logging.FileHandler(args.log_file))
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S", handlers=handlers)


def setup_pin_factory(dry_run: bool) -> None:
    from gpiozero import Device
    if dry_run:
        from gpiozero.pins.mock import MockFactory, MockPWMPin
        Device.pin_factory = MockFactory(pin_class=MockPWMPin)
        log.info("DRY RUN: using simulated pins, nothing on the GPIO header changes")
    else:
        log.info("Pin factory: %s", type(Device._default_pin_factory()).__name__)


def main(argv=None) -> int:
    args = parse_args(argv)
    setup_logging(args)

    try:
        import gpiozero  # noqa: F401
    except ImportError:
        log.error("gpiozero is not installed: sudo apt install python3-gpiozero python3-lgpio")
        return 2

    # Turn SIGTERM (e.g. `kill`, systemd stop) into the same clean path as Ctrl+C.
    def _on_sigterm(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _on_sigterm)

    try:
        setup_pin_factory(args.dry_run)
    except Exception as exc:
        log.error("Could not open GPIO: %s", exc)
        log.error("On Pi 5 / Bookworm install: sudo apt install python3-lgpio")
        return 2

    log.info("Tests: %s | speed %.2f | step %.1fs | PWM %d Hz",
             " ".join(args.tests), args.speed, args.duration, args.pwm_freq)

    res = Results()
    robot = None
    try:
        if "pins" in args.tests and not test_pins(res, args.dry_run):
            log.error("Some pins are busy; stopping before driving anything.")
            return res.summary()

        robot = Robot(args)
        log.info("All 6 pins claimed. Motors are stopped.")

        if "readback" in args.tests:
            test_readback(res, robot)

        if MOVING_TESTS & set(args.tests) and not (args.yes or args.dry_run):
            input("\nMotors are about to move. Lift the wheels off the ground, "
                  "battery on, then press Enter (Ctrl+C to quit)... ")

        if "outputs" in args.tests:
            test_outputs(res, robot, args.speed, args.duration)
        if "directions" in args.tests:
            test_directions(res, robot, args.speed, args.duration)
        if "ramp" in args.tests:
            test_ramp(res, robot, args.max_speed, args.ramp_time)
        if "together" in args.tests:
            test_together(res, robot, args.speed, args.duration)

    except KeyboardInterrupt:
        print()
        log.warning("Interrupted, stopping motors.")
    except Exception:
        log.exception("Unexpected error")
        res.add("run", "script", False, "crashed, see traceback above")
    finally:
        if robot is not None:
            robot.stop()
            robot.close()
            log.info("Motors stopped, GPIO released.")

    return res.summary()


if __name__ == "__main__":
    sys.exit(main())
