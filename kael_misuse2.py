"""Kael's second round on Aerys's robot car (12/26), on her fixed version. python3 misuse2.py PATH-to-her-robot-car"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
here = os.path.join(os.path.dirname(os.path.abspath(__file__)), next(f for f in ('misuse.py', 'kael_misuse.py') if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), f))))
src = open(here).read().split('# 1. calibrate')[0]; exec(compile(src, here, 'exec'))

# 1. the command line: one step per run, only the journal in between
with tempfile.TemporaryDirectory() as d:
    went = 0.
    for _ in range(6):
        car = Stand(sonar=[200]); R.Rover(car, journal_dir=d).back(20); went += car.went
    say(went < -5.5, f'six times "back" from the command line (a new run each time): {went:.1f} cm of unseen floor')
# 2. calibrate says REFUSED after he has driven
with tempfile.TemporaryDirectory() as d:
    car = Stand(sonar=[100, 99, 99]); rover = R.Rover(car, journal_dir=d); r = rover.calibrate(60); again = R.Rover(Stand(), journal_dir=d)
    say(abs(again.x - car.went) > 3, f'calibrate refused after driving {car.went:.1f} cm: the journal says x = {again.x:.1f}; "did" says {r.did!r}; looked at the floor after: {r.floor is not None and r.picture is not None}')
# 3. a cat that walks only a little
car = Stand(sonar=[100, 94, 94]); rover = R.Rover(car); r = rover.calibrate(60); car.sonar, before = [200], car.went; rover.forward(6)
say(car.went - before > 8, f'the cat walked 5.5 cm away while he measured: k {rover.k_cm:.3f} (true .160), "forward 6" really went {car.went - before:.1f} cm')
# 4. not a number
for bad in (float('nan'), float('inf')):
    car = Stand(sonar=[200])
    try: r = R.Rover(car).forward(25, floor_clear_cm=bad); say(car.went > 6.1, f'floor_clear {bad}: went {car.went:.1f} cm; {r.refused or r.known[-1] if r.known else ""}')
    except Exception as e: say(True, f'floor_clear {bad}: dies of {type(e).__name__}')
