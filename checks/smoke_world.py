"""Smoke check: the hardened driver against the rebuilt pretend room. python3 checks/smoke_world.py"""
import os, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import car as C  # noqa: E402
from pretend_world import PretendCar, pretend_eyes  # noqa: E402

ok = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    ok.append(bool(cond))


with PretendCar(beat_s=0.2) as world:
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        car.look("ahead")
        x0 = world.truth()["x"]
        took = car.roll("forward", 1.0)
        moved = world.truth()["x"] - x0
        check("a 1 s move ends by itself and reports back", 0.9 < took < 1.6, f"{took:.2f} s")
        check("it moved about 19 cm", 12 < moved < 25, f"{moved:.1f} cm")
        check("distance ahead is a number", isinstance(car.distance_cm(), int), str(car.distance_cm()))
        check("on the floor at the start", car.on_the_floor())
        seen = pretend_eyes(car.photo()) or {}
        check("the camera sees the cat", any(t["name"] == "grey cat" for t in seen.get("things", [])))

        world.place_car(326, 50, 0)
        check("over the stair edge, it says he left the ground", car.left_the_ground())
        world.place_car(200, 150, 90)

        errors = []
        t = threading.Thread(target=lambda: car.roll("forward", 0.6))
        t.start(); time.sleep(0.15)
        try:
            car.look("left")
        except C.Busy:
            errors.append("busy")
        t.join()
        check("mid-move, a head turn is refused by the driver", errors == ["busy"])
        check("so the car never ran away", world.count("runaway") == 0)
        check("nothing that drives for ever was sent", world.count("forever") == 0)

        # Show the trap is real: bypass the guard once.
        th = threading.Thread(target=lambda: car.roll("back", 0.5))
        th.start(); time.sleep(0.1)
        car._raw('{"H":"9000","N":5,"D1":1,"D2":90}')
        try:
            th.join(timeout=5)
        except Exception:
            pass
        time.sleep(0.3)
        check("bypassing the guard does leave the wheels running (the trap is modelled)", world.count("runaway") == 1)
        check("stop is confirmed", car.stop())

    with C.Car("127.0.0.1", world.port, world.photo_port) as car2:
        world.wifi_blackout(2.0)
        time.sleep(2.5)
        check("a Wi-Fi blackout makes the car drop the line and stop", world.count("heartbeat stop") >= 1)
        try:
            car2.distance_cm()
            lost = False
        except C.CarError:
            lost = True
        check("the driver notices the line is gone", lost)

print("smoke:", "all good" if all(ok) else f"{ok.count(False)} failed")
sys.exit(0 if all(ok) else 1)
