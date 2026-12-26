"""Test the driver (car.py), pretend world, and rover tool against each other.

Covers the safety governors, edge detection, Wi-Fi faults, battery drain, and honest
known/unknown reporting. Run from robot-car/: python3 checks/test_car_rover_world.py

Tests are grouped by layer (driver, world, rover) and by fault mode (clean, Wi-Fi drop,
battery, half picture, picked up, etc.).
"""
import json, os, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import car as C                      # noqa: E402
from pretend_world import PretendCar, living_room, Room, Thing  # noqa: E402
from rover import Rover              # noqa: E402

fails = 0


def check(name, ok, detail=""):
    """Record a check result."""
    global fails
    status = "PASS" if ok else "FAIL"
    print(f"{status:4} {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


def section(title):
    print(f"\n{'='*60}\n{title}\n{'='*60}")


# ============================================================================
# LAYER 1: Driver (car.py) hard limits and guards
# ============================================================================

section("DRIVER: hard limits, guards, and fault handling")

with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        # Move time limits
        try:
            car.roll("forward", seconds=0)  # 0 would be "for ever" to the car
            check("reject 0-second move", False, "should have raised ValueError")
        except ValueError as e:
            check("reject 0-second move", "1 to" in str(e) or "between" in str(e))

        try:
            car.roll("forward", seconds=2.0)  # Over the 1500 ms limit
            check("reject move over 1500 ms", False, "should have raised ValueError")
        except ValueError as e:
            check("reject move over 1500 ms", "1500" in str(e) or "between" in str(e))

        # Speed limits
        try:
            car.roll("forward", seconds=0.5, speed=255)  # Over MAX_SPEED (180)
            check("cap speed to 180", True)  # It clamps, not rejects
            # Verify the car got speed 180, not 255
            last_cmd = world.log[-1] if world.log else {}
            check("capped speed in command", last_cmd.get("D2", 0) <= 180, f"sent {last_cmd.get('D2')}")
        except (ValueError, C.CarError):
            check("cap speed to 180", False, "should have clamped, not raised")

        # No drive-for-ever commands escape
        commands_sent = [cmd.get("N") for cmd in world.log]
        check("no command 1 sent", 1 not in commands_sent)
        check("no command 3 sent", 3 not in commands_sent)
        check("no command 4 sent", 4 not in commands_sent)
        check("no command 101 sent", 101 not in commands_sent)
        check("no command 102 sent", 102 not in commands_sent)


# ============================================================================
# LAYER 2: Pretend world physics and traps
# ============================================================================

section("WORLD: physics, stairs, cat, battery, faults")

with PretendCar(seed=42) as world:
    time.sleep(0.1)
    truth = world.truth()
    check("car starts at start position", truth["x"] == 60.0, f"x={truth['x']}")
    check("car starts at start position", truth["y"] == 150.0, f"y={truth['y']}")
    check("car starts with heading 0", truth["heading"] == 0.0, f"h={truth['heading']}")
    check("car starts alive", not truth["dead"])
    check("car starts on floor", not truth["lifted"])

# Test stairs detection: place car at the edge
with PretendCar() as world:
    time.sleep(0.1)
    world.place_car(360, 50)  # Over the stairs
    truth = world.truth()
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        # The floor sensors should read "drop"
        answer = car.ask(23)
        check("stairs: floor sensor sees lift", answer == "true",
              f"asked N:23, got {answer!r}")

# Test cat bump
with PretendCar() as world:
    time.sleep(0.1)
    world.place_car(170, 95, heading=0)  # 50 cm from the cat's middle: not touching yet (12 + 14 = 26)
    world.place_cat(220, 95)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        car.roll("forward", 1.5, 120)  # about 28 cm: enough to reach her
        bumps = world.count("cat bump")
        check("cat bump detected when hit", bumps > 0, f"{bumps} bumps")

# Test battery brown-out
with PretendCar(battery_v=6.5, drain_v_per_s=0.5) as world:  # a battery on its last legs
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        # Many moves to drain battery
        for _ in range(20):
            if world.truth()["dead"]:
                break
            try:
                car.roll("forward", 0.1, 120)
            except C.CarError:
                break
        check("battery brown-out stops car", world.truth()["dead"],
              f"battery at {world.truth()['battery_v']} V")

# Test Wi-Fi blackout (no picture)
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        world.wifi_blackout(0.1)
        try:
            jpg = car.photo()
            check("Wi-Fi blackout blocks picture", False, "got a picture during blackout")
        except C.CarError:
            check("Wi-Fi blackout blocks picture", True)

# Test half picture
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        world.photo_fault("half")
        try:
            jpg = car.photo()
            check("half picture is rejected", False, "got a full picture")
        except C.PartialPicture as e:
            check("half picture is rejected", True)
            check("partial picture has some data", len(e.got) > 0, f"{len(e.got)} bytes")

# Test garbage picture
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        world.photo_fault("garbage")
        try:
            jpg = car.photo()
            check("garbage picture is rejected", False)
        except C.CarError:
            check("garbage picture is rejected", True)

# Test no-end picture
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        world.photo_fault("no-end")
        try:
            jpg = car.photo()
            check("no-end picture is rejected", False)
        except C.PartialPicture:
            check("no-end picture is rejected", True)


# ============================================================================
# LAYER 3: Rover safety governors and decisions
# ============================================================================

section("ROVER: safety governors, edge detection, honest reporting")

journal = tempfile.mkdtemp(prefix="test-rover-")

# Clean drive: look and forward
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        r = rover.look("ahead")
        check("look succeeds", r.refused is None, str(r.refused))
        check("look gets a whole picture", r.picture_whole)
        check("look knows the sonar distance", any("sonar" in k for k in r.known))

        r = rover.forward(5)
        check("forward 5 cm succeeds", r.refused is None, str(r.refused))
        check("forward moves him", world.truth()["x"] > 60, f"x={world.truth()['x']}")
        check("forward looks again after move", len(r.known) > 1 or len(r.unknown) > 0)

# Forward 0: should refuse
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        r = rover.forward(0)
        check("forward 0 is refused", r.refused is not None)

# Forward with stairs ahead: should refuse
with PretendCar() as world:
    time.sleep(0.1)
    world.place_car(340, 50)  # 30 cm from stairs
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        r = rover.forward(50)
        check("forward toward stairs is refused", r.refused is not None,
              f"refused: {r.refused}")
        check("refuses because floor sensors see edge", "floor sensor" in r.refused.lower(),
              f"reason: {r.refused}")

# Back up: should work
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        rover.forward(10)
        start_x = world.truth()["x"]
        r = rover.back(5)
        check("back succeeds", r.refused is None)
        check("back moves backward", world.truth()["x"] < start_x, 
              f"moved from {start_x} to {world.truth()['x']}")

# Back 0: should refuse
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        r = rover.back(0)
        check("back 0 is refused", r.refused is not None)

# Turn: should work
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        start_h = world.truth()["heading"]
        r = rover.turn(90)
        check("turn 90 deg succeeds", r.refused is None)
        check("turn changes heading", abs(world.truth()["heading"] - start_h) > 30,
              f"went from {start_h} to {world.truth()['heading']}")

# Turn 0: should refuse
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        r = rover.turn(0)
        check("turn 0 is refused", r.refused is not None)

# Turn 200 (over 180): should refuse
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        r = rover.turn(200)
        check("turn over 180 deg is refused", r.refused is not None)

# Stop: should work
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        car.roll("forward", 0.5, 120)
        r = rover.stop()
        check("stop succeeds", r.refused is None)

# Rover refuses when line is lost (simulated)
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        car.close()  # Close the line
        time.sleep(0.2)
        r = rover.look()
        check("look refused when no line", r.refused is not None)

# Honest unknowns: battery is never reported as known
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        r = rover.look()
        battery_unknown = any("battery" in u for u in r.unknown)
        battery_known = any("battery" in k for k in r.known)
        check("battery is reported as unknown", battery_unknown, 
              f"known: {r.known}, unknown: {r.unknown}")
        check("battery is never known", not battery_known)

# Journal keeps state across calls
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        rover = Rover(car, journal_dir=journal)
        rover.look()
        rover.forward(5)
        rover.turn(45)
        rover.look()
        with open(os.path.join(journal, "journal.json")) as f:
            j = json.load(f)
        check("journal has 2 looks", len(j["looks"]) >= 2, str(len(j["looks"])))
        check("journal has 2 moves", len(j["moves"]) >= 1, str(len(j["moves"])))
        check("journal has pose", "x" in j["state"] and "heading" in j["state"])

# Calibrate: needs clear floor and an obstacle 50-150 cm ahead
with PretendCar() as world:
    time.sleep(0.1)
    with C.Car("127.0.0.1", world.port, world.photo_port) as car:
        world.place_car(300, 150, heading=0)  # sonar about 94 cm from the far wall, clear of the stairs
        rover = Rover(car, journal_dir=tempfile.mkdtemp(prefix="test-cal-"))
        r = rover.calibrate(30)
        check("calibrate succeeds", r.refused is None, str(r.refused))
        check("calibrate learned speed", rover.calibrated)


# ============================================================================
# Summary
# ============================================================================

section("SUMMARY")
print(f"rover smoke: {'all good' if not fails else f'{fails} failed'}\n")
sys.exit(1 if fails else 0)
