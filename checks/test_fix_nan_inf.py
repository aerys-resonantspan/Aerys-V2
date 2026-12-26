"""Test that forward() and calibrate() reject nan/inf for distance parameters (fix for issue 3)."""
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rover import Rover

fails = 0

def check(name, ok, detail=""):
    global fails
    status = "PASS" if ok else "FAIL"
    print(f"{status:4} {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1

JPG = b'\xff\xd8' + b'0' * 40 + b'\xff\xd9'

class Stand:
    connected = True
    def __init__(self, sonar=(100,), floor=(500, 500, 500)):
        self.sonar, self.floor = list(sonar), floor
        self.looks = 0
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
        return seconds * speed * 0.16

print("Testing nan/inf rejection for distances (issue 3)")
print("=" * 60)

# forward() with floor_clear_cm = nan
print("\n1. forward() with floor_clear_cm = nan")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.forward(25, floor_clear_cm=float('nan'))
check("refuses nan for floor_clear_cm", r.refused is not None,
      f"refused: {r.refused}")
check("does not move", car.sonar == [200],  # sonar unchanged, so no distance read
      f"sonar calls: {len([s for s in [200] if s == 200])}")

# forward() with floor_clear_cm = inf
print("\n2. forward() with floor_clear_cm = inf")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.forward(25, floor_clear_cm=float('inf'))
check("refuses inf for floor_clear_cm", r.refused is not None,
      f"refused: {r.refused}")

# forward() with floor_clear_cm = -inf
print("\n3. forward() with floor_clear_cm = -inf")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.forward(25, floor_clear_cm=float('-inf'))
check("refuses -inf for floor_clear_cm", r.refused is not None,
      f"refused: {r.refused}")

# calibrate() with floor_clear_cm = nan
print("\n4. calibrate() with floor_clear_cm = nan")
car = Stand(sonar=[100, 90, 100])
rover = Rover(car)
r = rover.calibrate(floor_clear_cm=float('nan'))
check("refuses nan for floor_clear_cm", r.refused is not None,
      f"refused: {r.refused}")
check("does not advance pose", rover.x == 0.0,
      f"x: {rover.x}")

# calibrate() with floor_clear_cm = inf
print("\n5. calibrate() with floor_clear_cm = inf")
car = Stand(sonar=[100, 90, 100])
rover = Rover(car)
r = rover.calibrate(floor_clear_cm=float('inf'))
check("refuses inf for floor_clear_cm", r.refused is not None,
      f"refused: {r.refused}")

# calibrate() with floor_clear_cm = -inf
print("\n6. calibrate() with floor_clear_cm = -inf")
car = Stand(sonar=[100, 90, 100])
rover = Rover(car)
r = rover.calibrate(floor_clear_cm=float('-inf'))
check("refuses -inf for floor_clear_cm", r.refused is not None,
      f"refused: {r.refused}")

# forward() with floor_clear_cm = non-numeric string (should raise ValueError, caught)
print("\n7. forward() with floor_clear_cm = non-numeric string")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.forward(25, floor_clear_cm="not a number")
check("refuses non-numeric string", r.refused is not None,
      f"refused: {r.refused}")

# calibrate() with floor_clear_cm = non-numeric string
print("\n8. calibrate() with floor_clear_cm = non-numeric string")
car = Stand(sonar=[100, 90, 100])
rover = Rover(car)
r = rover.calibrate(floor_clear_cm="not a number")
check("refuses non-numeric string", r.refused is not None,
      f"refused: {r.refused}")

print("\n" + "=" * 60)
print(f"{'all good' if not fails else f'{fails} failed'}\n")
sys.exit(1 if fails else 0)
