"""Controller driving on its own, without the voice/face (systemd: saras-drive)."""
import os, time
os.environ["SARAS_DRIVE_SERVICE"] = "1"
from . import motors, gamepad

def main():
    print("[drive] SARAS controller driving starting")
    motors.init()
    gamepad.start()
    while True:
        time.sleep(60)

if __name__ == "__main__":
    main()
