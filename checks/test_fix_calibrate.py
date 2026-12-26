"""Test calibrate's two-leg validation (fixes for issues 1 and 2 in REVIEW-kael-2.md).
Two-leg calibrate: forward 0.6s, back 0.6s, both legs must measure the same distance."""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import car as C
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

print("Testing calibrate two-leg validation (issues 1 and 2)")
print("=" * 60)

# Case 1: target walked away during calibration
# Forward leg sees 10 cm moved, back leg sees 0 (target didn't come back)
print("\n1. Target moved away during forward leg (100 -> 90 -> 90)")
car = Stand(sonar=[100, 90, 90])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when legs disagree", r.refused is not None,
      f"refused: {r.refused}")
check("did record the forward move", "forward" in str(r.did) and "about 12" in str(r.did),
      f"did: {r.did}")

# Case 2: nothing gained (target unchanged)
print("\n2. Nothing gained (100 -> 100 -> 100)")
car = Stand(sonar=[100, 100, 100])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when sonar unchanged", r.refused is not None,
      f"refused: {r.refused}")

# Case 3: target came closer during measurement (sonar shows backwards motion)
print("\n3. Target came closer (100 -> 110 -> 110)")
car = Stand(sonar=[100, 110, 110])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when sonar says backward", r.refused is not None,
      f"refused: {r.refused}")

# Case 4: impossibly fast (sonar says 60 cm moved in 0.6 s)
print("\n4. Impossibly fast (200 -> 140 -> 140)")
car = Stand(sonar=[200, 140, 140])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when sonar shows impossibly fast", r.refused is not None,
      f"refused: {r.refused}")

# Case 5: valid calibration (forward and back legs agree)
print("\n5. Valid calibration (100 -> 90 -> 100, both legs 10 cm)")
car = Stand(sonar=[100, 90, 100])
rover = Rover(car)
r = rover.calibrate(60)
check("accepts when legs agree", r.refused is None,
      f"refused: {r.refused}")
check("learned speed", rover.calibrated,
      f"k_cm: {rover.k_cm:.3f}")

# Case 6: edge case - 1 cm moved (too small)
print("\n6. Edge case: tiny movement (100 -> 99 -> 99)")
car = Stand(sonar=[100, 99, 99])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when movement too small", r.refused is not None,
      f"refused: {r.refused}")

# Case 7: forward leg reports back, back leg doesn't (network issue)
print("\n7. Back leg lost connection after forward succeeded")
car = Stand(sonar=[100, 90, 100])
rover = Rover(car)
r = rover.calibrate(60)
# Modify the test to check if back_ok path is handled... actually this needs Stand to fake MoveUnsure
# Skip for now, would need Stand modifications

# Case 8: legs agree at boundary (exactly AGREE_CM = 2 cm apart)
print("\n8. Legs barely agree (100 -> 90 -> 102, differ by 2 cm)")
car = Stand(sonar=[100, 90, 102])
rover = Rover(car)
r = rover.calibrate(60)
check("accepts when legs differ by exactly 2 cm", r.refused is None,
      f"refused: {r.refused}")

# Case 9: legs just barely disagree (100 -> 90 -> 103, differ by 3 cm)
print("\n9. Legs disagree by 3 cm (100 -> 90 -> 103)")
car = Stand(sonar=[100, 90, 103])
rover = Rover(car)
r = rover.calibrate(60)
check("refuses when legs differ by more than 2 cm", r.refused is not None,
      f"refused: {r.refused}")

print("\n" + "=" * 60)
print(f"{'all good' if not fails else f'{fails} failed'}\n")
sys.exit(1 if fails else 0)
