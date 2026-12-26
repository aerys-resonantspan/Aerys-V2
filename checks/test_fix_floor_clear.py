"""Test floor_clear_cm limiting movement (fix for issue 2 in REVIEW-kael.md).
When I see the floor clear for only 3 cm, forward should go at most 3 cm, not the full 6 cm reach."""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import car as C
from rover import Rover

JPG = b'\xff\xd8' + b'0' * 40 + b'\xff\xd9'

class Stand:
    connected = True
    def __init__(self, sonar=(200,), floor=(500, 500, 500)):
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

fails = 0

def check(name, ok, detail=""):
    global fails
    status = "PASS" if ok else "FAIL"
    print(f"{status:4} {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1

print("Testing floor_clear_cm limiting movement (issue 2)")
print("=" * 60)

# Case 1: floor_clear_cm smaller than sensor reach
print("\n1. Tell rover 'floor is clear for 3 cm', sensor says 200 cm to obstacle")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.forward(6, floor_clear_cm=3)
real_distance = car.rolls[0][1] / 1000 * car.rolls[0][2] * 0.16 if car.rolls else 0
check("refused or limited to ~3 cm", real_distance <= 3.5, 
      f"really went {real_distance:.1f} cm")
check("did not go full reach", real_distance < 5.5,
      f"really went {real_distance:.1f} cm (should be limited by floor_clear_cm=3)")

# Case 2: floor_clear_cm larger than reach, should use reach (the smaller limit)
print("\n2. Tell rover 'floor is clear for 100 cm', sensor says 200 cm")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.forward(6, floor_clear_cm=100)
real_distance = car.rolls[0][1] / 1000 * car.rolls[0][2] * 0.16 if car.rolls else 0
check("limited to reach (6 cm, the smaller limit)", real_distance <= 7,
      f"really went {real_distance:.1f} cm")

# Case 3: no floor_clear_cm specified, should use sensor reach
print("\n3. No floor_clear_cm, sonar sees 200 cm")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.forward(6)
real_distance = car.rolls[0][1] / 1000 * car.rolls[0][2] * 0.16 if car.rolls else 0
check("goes to reach (6 cm)", real_distance <= 7,
      f"really went {real_distance:.1f} cm")

# Case 4: floor_clear_cm = 0 should refuse
print("\n4. floor_clear_cm = 0 (invalid)")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.forward(6, floor_clear_cm=0)
check("refuses floor_clear_cm=0", r.refused is not None,
      f"refused: {r.refused}")

print("\n" + "=" * 60)
print(f"{'all good' if not fails else f'{fails} failed'}\n")
sys.exit(1 if fails else 0)
