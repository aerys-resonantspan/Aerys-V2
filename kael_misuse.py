"""Kael's misuse of Aerys's robot-car tool (12/26). Run: python3 misuse.py PATH-to-her-robot-car. No network, a stand-in car whose real
speed is known, so "how far did he really go" can be measured. Each finding prints FAULT or ok."""
import importlib, random, sys, tempfile
sys.path.insert(0, sys.argv[1]); R = importlib.import_module('rover'); C = importlib.import_module('car')
JPG = b'\xff\xd8' + b'0' * 40 + b'\xff\xd9'


class Stand:
    """A car that really does .16 cm per second per speed. SONAR: the answers in order; FAIL: {call number of look: error}."""
    connected = True

    def __init__(self, sonar=(100,), floor=(500, 500, 500), look_fails=(), unsure=0):
        self.sonar, self.floor, self.look_fails, self.unsure = list(sonar), floor, set(look_fails), unsure
        self.went, self.looks, self.rolls = 0., 0, []
    def look(self, where):
        self.looks += 1
        if self.looks in self.look_fails: raise C.CarError("the car didn't answer command 5 within 3.6 s")
        return {'left': 160, 'ahead': 90, 'right': 20}.get(where, where)
    def ask(self, n, **kw): return str(self.floor[kw['D1']])
    def distance_cm(self): return self.sonar.pop(0) if len(self.sonar) > 1 else self.sonar[0]
    def photo(self): return JPG
    def stop(self): return True
    def roll(self, way, seconds, speed):
        self.rolls.append((way, round(seconds * 1000), speed))
        if self.unsure:
            self.unsure -= 1; raise C.MoveUnsure('never heard back', round(seconds * 1000))      # and he did not move
        self.went += (1 if way == 'forward' else -1 if way == 'back' else 0) * seconds * speed * .16


def say(bad, what): print(('FAULT  ' if bad else 'ok     ') + what)


# 1. calibrate against something that moved (a cat walks away while he measures): 100 cm, then 98
car = Stand(sonar=[100, 98, 98]); rover = R.Rover(car); rover.calibrate(60); k = rover.k_cm; car.sonar, before = [200], car.went
rover.forward(6); real = car.went - before
say(real > 8, f'calibrated on something that walked away: k {k:.3f} (true .160); then "forward 6" really went {real:.1f} cm, floor vouched for 6')
for d1, name in ((100, 'nothing gained'), (110, 'it came closer')):
    car = Stand(sonar=[100, d1, d1]); rover = R.Rover(car); rover.calibrate(60); car.sonar = [200]
    try: r = rover.forward(6); say(rover.k_cm <= 0, f'calibrate, {name}: k {rover.k_cm:.3f}, then forward: {r.did or r.refused}')
    except Exception as e: say(True, f'calibrate, {name}: k {rover.k_cm:.3f}, then forward(6) dies of {type(e).__name__}')
# 2. "I saw the floor clear for only 3 cm"
car = Stand(sonar=[200]); R.Rover(car).forward(6, floor_clear_cm=3); say(car.went > 3.1, f'told the floor is clear for 3 cm only: went {car.went:.1f} cm at speed {car.rolls[0][2]}')
# 3. forward moves that never happened make floor behind him "just driven"
car = Stand(sonar=[200], unsure=4); rover = R.Rover(car); [rover.forward(6) for _ in range(4)]; r = rover.back(20)
say(car.went < -5.5, f'four forwards he never made, then back 20: really {car.went:.1f} cm, onto floor nobody saw')
car = Stand(sonar=[200]); rover = R.Rover(car); [rover.back(20) for _ in range(6)]; say(car.went < -5.5, f'six times "back" from the start: {car.went:.1f} cm of unseen floor')
# 4. the head doesn't answer once, right after a move
with tempfile.TemporaryDirectory() as d:
    car = Stand(sonar=[200], look_fails=[2]); rover = R.Rover(car, journal_dir=d)
    try: rover.forward(6); say(False, 'a silent head after a move is in the report')
    except C.CarError as e: say(True, f'a silent head after a move: no report at all ({e}); he went {car.went:.1f} cm, the journal says x = {R.Rover(Stand(), journal_dir=d).x:.1f}')
# 5. the driver under a thousand random calls: nothing that drives for ever, no time outside 1..1500
sent = []
bare = C.Car.__new__(C.Car); bare._moving = False; bare._raw = lambda t: sent.append(__import__('json').loads(t)); rnd = random.Random(3); refused = 0
for _ in range(5000):
    n = rnd.choice([1, 2, 2.0, 3, 4, 5, 101, 102, 100, 110, 21, 22, 23, None, '3', True, -1]); t = rnd.choice([0, 1, 1500, 1501, -5, .5, None, '9', True, 10 ** 9, float('nan')])
    try: bare._send({'N': n, 'T': t, 'D1': 1, 'D2': 100})
    except (ValueError, TypeError): refused += 1
bad = [m for m in sent if m['N'] not in (2, 5, 21, 22, 23, 100) or m['N'] == 2 and not 1 <= m['T'] <= 1500]
say(bool(bad), f'5000 random commands straight at the driver: {refused} refused, {len(sent)} sent, {len(bad)} that may drive on')
odd = [m for m in sent if m['N'] == 2 and (m['T'] is True or isinstance(m['N'], float))]; say(bool(odd), f'{len(odd)} of them odd on the wire (T true, N 2.0): the car may read those as 0')
