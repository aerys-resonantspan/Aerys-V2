"""Test that forward() returns a report even if the head doesn't answer after move (issue 4).
When the head sensor fails right after moving, forward() should still report the move and journal it.
"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import car as C
from rover import Rover

JPG = b'\xff\xd8' + b'0' * 40 + b'\xff\xd9'

class Stand:
    connected = True
    def __init__(self, sonar=(200,), floor=(500, 500, 500), fail_look_on_call=None):
        self.sonar, self.floor = list(sonar), floor
        self.look_count, self.rolls = 0, []
        self.fail_look_on_call = fail_look_on_call  # which look() call should fail (1-indexed)
    def look(self, where):
        self.look_count += 1
        if self.fail_look_on_call is not None and self.look_count == self.fail_look_on_call:
            raise C.CarError("the car didn't answer command 5 within 3.6 s")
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
    msg = f"{status:4} {name}"
    if detail:
        msg += f"  ({detail})"
    print(msg)
    if not ok:
        fails += 1

print("Testing forward() with silent head sensor (issue 4)")
print("=" * 60)

# Case 1: Normal forward with head working
print("\n1. Forward 10 cm with head working")
car = Stand(sonar=[200], fail_look_on_call=None)
rover = Rover(car, journal_dir=tempfile.mkdtemp(prefix="test-head-"))
r = rover.forward(10)
check("forward succeeds", r.refused is None, f"refused: {r.refused}")
check("move is recorded in report", r.did and "drove" in r.did, f"did: {r.did}")
check("rover advanced", rover.x > 0, f"x={rover.x}")

# Case 2: Forward with head sensor failing on the second look (after move)
# forward() does: look ahead (1st), move, look ahead after (2nd)
print("\n2. Forward 10 cm, head doesn't answer after move (2nd look)")
car = Stand(sonar=[200], fail_look_on_call=2)
rover = Rover(car, journal_dir=tempfile.mkdtemp(prefix="test-head-"))
r = rover.forward(10)
check("forward returns a report (doesn't crash)", r is not None, "got report")
check("move is recorded in report", r.did and "drove" in r.did, f"did: {r.did}")
check("rover advanced despite head failure", rover.x > 0, f"x={rover.x}")
check("head failure is documented in unknown", any("head" in u.lower() for u in r.unknown),
      f"unknown: {r.unknown}")

# Case 3: Multiple forwards, one has silent head
print("\n3. First forward succeeds, second has silent head")
car = Stand(sonar=[200, 200], fail_look_on_call=None)
rover = Rover(car, journal_dir=tempfile.mkdtemp(prefix="test-head-"))
r1 = rover.forward(5)
start_x = rover.x
check("first forward succeeds", r1.refused is None)

# Now make the head fail on the next look (which will be call 3 for the second forward)
car.fail_look_on_call = 4  # skip calls 1-3, fail on 4
r2 = rover.forward(5)
check("second forward with silent head still returns report", r2 is not None)
check("second move happened (rover advanced again)", rover.x > start_x,
      f"went from {start_x} to {rover.x}")

print("\n" + "=" * 60)
print("all good" if not fails else f"{fails} failed")
print()
sys.exit(1 if fails else 0)
