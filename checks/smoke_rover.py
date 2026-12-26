"""Smoke check: the rover drives the pretend car through the real driver (car.Car).

Run from robot-car/:  python3 checks/smoke_rover.py
"""
import json, os, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import car as C                      # noqa: E402
from pretend_world import PretendCar  # noqa: E402
from rover import Rover              # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


journal = tempfile.mkdtemp(prefix="rover-smoke-")
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)

        r = rover.look("ahead")
        print(r.text(), "\n")
        check("look is not refused", r.refused is None, str(r.refused))
        check("look got a whole picture", r.picture_whole)
        check("look says the battery is unknown", any("battery" in u for u in r.unknown))

        start_x = world.truth()["x"]
        r = rover.forward(5)
        print(r.text(), "\n")
        check("forward 5 is not refused", r.refused is None, str(r.refused))
        moved = world.truth()["x"] - start_x
        check("he really moved about 5 cm", 2 <= moved <= 9, f"{moved:.1f} cm")
        check("no forever command was ever sent", world.count("forever") == 0)
        check("no runaway", world.count("runaway") == 0)
        check("he did not fall", not world.truth()["fell"])

with open(os.path.join(journal, "journal.json")) as f:
    j = json.load(f)
check("journal kept 2 looks", len(j["looks"]) == 2, str(len(j["looks"])))
check("journal kept 1 move", len(j["moves"]) == 1, str(len(j["moves"])))

print("rover smoke:", "all good" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
