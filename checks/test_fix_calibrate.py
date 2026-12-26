"""Test calibrate's validation of sonar readings (fix for issue 1 in REVIEW-kael.md)."""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import car as C
from pretend_world import PretendCar
from rover import Rover

fails = 0

def check(name, ok, detail=""):
    global fails
    status = "PASS" if ok else "FAIL"
    print(f"{status:4} {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1

# Misuse harness: a stand-in car whose real speed is known
JPG = b'\xff\xd8' + b'0' * 40 + b'\xff\xd9'

class Stand:
    connected = True
    def __init__(self, sonar=(100,), floor=(500, 500, 500)):
        self.sonar, self.floor = list(sonar), floor
        self.looks, self.rolls = 0, []
    def look(self, where):
        self.looks += 1
        return {'left': 160, 'ahead': 90, 'right': 20}.get(where, where)
    def ask(self, n, **kw):
        return str(self.floor[kw['D1']])
    def distance_cm(self):
        return self.sonar.pop(0) if len(self.sonar) > 1 else self.sonar[0]
    def photo(self):
        return JPG
    def stop(self):
        return True
    def roll(self, way, seconds, speed):
        self.rolls.append((way, round(seconds * 1000), speed))
        return seconds * speed * 0.16  # real distance in cm

print("Testing calibrate validation (issue 1)")
print("=" * 60)

# Case 1: target walked away (sonar shows only 2 cm moved: should refuse)
print("\n1. Target moved away during calibration (100 -> 98 cm)")
car = Stand(sonar=[100, 98])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when sonar shows only 2 cm moved", r.refused is not None,
      f"refused: {r.refused}")

# Case 2: nothing gained (sonar unchanged: should refuse)
print("\n2. Nothing gained (100 -> 100 cm)")
car = Stand(sonar=[100, 100])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when sonar unchanged", r.refused is not None,
      f"refused: {r.refused}")

# Case 3: target came closer (100 -> 110 cm, so moved = -10 cm: should refuse)
print("\n3. Target came closer (100 -> 110 cm, so moved = -10 cm)")
car = Stand(sonar=[100, 110])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when sonar says negative movement", r.refused is not None,
      f"refused: {r.refused}")

# Case 4: impossibly fast (sonar says 60 cm moved in 0.6 s: should refuse)
print("\n4. Impossibly fast (sonar says 60 cm moved in 0.6 s)")
car = Stand(sonar=[200, 140])  # 200 - 140 = 60 cm (> 50 threshold)
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when sonar shows impossibly fast", r.refused is not None,
      f"refused: {r.refused}")

# Case 5: valid calibration (100 -> 90 cm, so moved = 10 cm, reasonable)
print("\n5. Valid calibration (100 -> 90 cm, moved = 10 cm)")
car = Stand(sonar=[100, 90])
rover = Rover(car)
r = rover.calibrate(60)
check("accepts reasonable reading", r.refused is None,
      f"refused: {r.refused}")
check("learned speed", rover.calibrated)

# Case 6: edge case - exactly 1 cm moved (should refuse, too small)
print("\n6. Edge case: 1 cm moved (100 -> 99 cm)")
car = Stand(sonar=[100, 99])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses at edge (1 cm is too small)", r.refused is not None,
      f"refused: {r.refused}")

print("\n" + "=" * 60)
print(f"{'all good' if not fails else f'{fails} failed'}\n")
sys.exit(1 if fails else 0)
