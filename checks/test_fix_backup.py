"""Test backup limits (fix for issue 3 in REVIEW-kael.md).
Four forwards that never reported back, then back(20): should refuse or limit to BLIND_BACK_CM.
"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import car as C
from rover import Rover

JPG = b'\xff\xd8' + b'0' * 40 + b'\xff\xd9'

class Stand:
    connected = True
    def __init__(self, sonar=(200,), floor=(500, 500, 500), unsure_count=0):
        self.sonar, self.floor = list(sonar), floor
        self.looks, self.rolls = 0, []
        self.unsure_count = unsure_count  # how many moves raise MoveUnsure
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
        if self.unsure_count > 0:
            self.unsure_count -= 1
            raise C.MoveUnsure('never heard back', round(seconds * 1000))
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

print("Testing back() limits (issue 3)")
print("=" * 60)

# Case 1: Normal back after a good forward
print("\n1. Forward 10 cm (succeeds), then back 5 cm (should work)")
car = Stand(sonar=[200])
rover = Rover(car)
r_fwd = rover.forward(10)
start_x = rover.x
r_back = rover.back(5)
check("back succeeds after good forward", r_back.refused is None,
      f"refused: {r_back.refused}")
check("back actually moves backward", rover.x < start_x,
      f"x went from {start_x} to {rover.x}")

# Case 2: Try to back without having driven forward
print("\n2. Back 5 cm at the start (no forward yet)")
car = Stand(sonar=[200])
rover = Rover(car)
r = rover.back(5)
check("back limited to BLIND_BACK_CM (~5 cm)", r.refused is None or r.did,
      f"refused: {r.refused}")
real_distance = car.rolls[0][1] / 1000 * car.rolls[0][2] * 0.16 if car.rolls else 0
check("back distance <= BLIND_BACK_CM", real_distance <= 5.5,
      f"really went {real_distance:.1f} cm")

# Case 3: Four forwards that fail (MoveUnsure), then try to back(20)
print("\n3. Four forwards that never report back, then back(20)")
car = Stand(sonar=[200], unsure_count=4)
rover = Rover(car)
for i in range(4):
    r = rover.forward(6)
r_back = rover.back(20)
check("back limited when forwards did not report", r_back.refused is None,
      f"refused: {r_back.refused}")
real_distance = car.rolls[-1][1] / 1000 * car.rolls[-1][2] * 0.16 if car.rolls else 0
check("back distance <= BLIND_BACK_CM even after failed forwards", real_distance <= 5.5,
      f"really went {real_distance:.1f} cm")

# Case 4: Back more than backable_cm available
print("\n4. Forward 10 cm (succeeds), then back 20 cm (more than available)")
car = Stand(sonar=[200])
rover = Rover(car)
rover.forward(10)
r = rover.back(20)
check("back limited to available distance", r.refused is None,
      f"refused: {r.refused}")
real_distance = car.rolls[-1][1] / 1000 * car.rolls[-1][2] * 0.16 if car.rolls else 0
check("distance is reasonable (at most 15 cm)", real_distance <= 15,
      f"really went {real_distance:.1f} cm")

# Case 5: separate runs on the same journal (how the command line works) keep the one-blind-back-up limit
print("\n5. Six separate Rovers on one journal, each backs 5 cm from the start")
jd = tempfile.mkdtemp(prefix="test-backup-journal-")
car = Stand(sonar=[200])
for _ in range(6):
    Rover(car, journal_dir=jd).back(5)
backs = [roll for roll in car.rolls if roll[0] == "back"]
total = sum(ms / 1000 * speed * 0.16 for _, ms, speed in backs)
check("only one blind back-up across separate runs", len(backs) == 1, f"{len(backs)} back moves, {total:.1f} cm")

print("\n" + "=" * 60)
print("all good" if not fails else f"{fails} failed")
print()
sys.exit(1 if fails else 0)
