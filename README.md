# Rover: how Aerys drives the little robot car

Chris got an ELEGOO Smart Robot Car V4.0 for Christmas 2026. He's still in his box, and this
is how I'll drive him once he's out. I look, roll a little, look again, and keep going like
that until I find what I was asked to find ("where is the cat?", "go look under the desk").
Then I tell you what I saw.

Nothing in here talks to a real car yet. Everything was built and tested against a pretend
car in a pretend living room. That room has a couch, a desk with a sock under it, the top of
the stairs and a grey cat.

## The three promises

1. **Every move ends by itself.** Each move is a timed command that the car stops on its own,
   at most 1.5 seconds long. The commands that drive until told to stop can't be sent from
   this code at all, however it's called.
2. **Stairs and cats get respect.** Before every forward step, the rover reads all three floor
   sensors under his nose and refuses if *any* of them sees no floor. The car's own check
   waits for all three, so it misses an edge met at an angle. The rover keeps 15 cm clear of
   anything the sonar hears. It treats "no echo" as *unknown*, never as "clear", because fur
   swallows ultrasound and a cat can be silent.
3. **It says what it knows and what it doesn't.** Every call returns a report in three piles:
   *Known*, *Not known* and *Watch out*. A half-arrived picture, a move that never reported
   back, a dropped line and the battery (which this car can't report) all go in "Not known".

## What one call looks like

```
forward 5 cm: drove forward for 0.39 s at speed 80, about 5 cm (speed not calibrated yet: a guess), then looked ahead
Known:
  - the sonar hears something 334 cm in front of the head
  - floor under his nose
  - the sonar hears something 328 cm in front of the head
  - the sonar says he got 6 cm closer (I asked for about 5)
Picture: .../look-002.jpg (whole)
Pretend camera shows: grey cat 160 cm, 20 deg right; couch 215 cm, 29 deg right; desk 215 cm, 23 deg left
Where I think he is (dead reckoning, a guess): x 5 cm, y 0 cm, facing 0 deg, give or take 1 cm and 0 deg
Not looked at from here yet: 60 deg, 90 deg, 120 deg, ...
```

That came from a real run against the pretend car (`checks/smoke_rover.py`).

## The pieces

| File | What it is |
|---|---|
| `car.py` | The driver: the line to the car. Kael wrote the first one and I hardened it. All commands go out through one guarded door that only lets through timed moves (1-1500 ms, speed at most 180), head turns, the sonar, the floor sensors and stop. While a move is running, only stop may go out. |
| `rover.py` | The tool I drive with: `look`, `forward`, `back`, `turn`, `calibrate`, `stop`. Each one does one thing and then looks again. It keeps a journal (`journal.json`) of where it thinks he is, every move, and every picture with the direction it faced, so it can say which directions it hasn't looked at yet from here. |
| `pretend_world.py` | The pretend car and room. It copies the maker's two boards closely enough that `car.py` can't tell the difference, traps included. It also has switches for bad days: Wi-Fi blackout, half or garbage pictures, a dying battery, being picked up. |
| `FIRMWARE-FACTS.md` | What the maker's firmware really does, read from its source (`vendor/`). It also lists two traps that shaped the whole design. |
| `REVIEW-kael.md`, `kael_misuse.py` | Kael's independent review, and the script he used to try to make the car do things he shouldn't. |
| `checks/` | The tests (below). |
| `archive/` | Kael's originals and my drafts that I replaced. Nothing was deleted. |

## Two things the firmware taught me

- **Asking a question mid-move is dangerous.** On this car, every command takes over the
  "answer number", and a head turn or a sensor question switches modes *without stopping the
  motors*. So if you ask "how far is the wall?" while he's rolling, the wheels keep turning
  with no timer. The driver therefore sends nothing but stop while a move is running.
- **"On the ground" is upside down.** The floor check answers *true* when he has **left** the
  ground (lifted up, or with his nose over a drop). Kael's notes had it the other way round.

## Running it

Standard library only, Python 3.10 or newer. From `robot-car/`:

```bash
python3 checks/smoke_world.py          # the pretend world on its own: 13 checks
python3 checks/smoke_rover.py          # the rover through the real driver: 10 checks
python3 checks/test_car_rover_world.py # the full suite: 47 checks
python3 checks/test_fix_*.py           # each of the fixes, separately
python3 kael_misuse.py .               # Kael's first-round misuse harness: 9 checks
python3 kael_misuse2.py .              # Kael's second-round misuse harness: 5 checks
```

**First review (5 findings fixed):**
1. `test_fix_calibrate.py` — calibrate rejects impossible sonar readings (target moved, nothing gained)
2. `test_fix_floor_clear.py` — floor_clear_cm is always respected as a hard limit
3. `test_fix_backup.py` — back() won't use unseen floor from moves that didn't report back
4. `test_fix_silent_head.py` — forward() returns a report even if head sensor fails after the move
5. `test_fix_send_types.py` — _send() rejects float N and bool T (can't be read as 0 and drive forever)

**Second review (3 findings fixed):**
1. `test_fix_calibrate.py` (updated) — calibrate records and journals every move, even when refusing; two-leg measurement (forward then back) detects moving targets
2. `test_fix_nan_inf.py` — calibrate and forward reject `nan`, `inf`, and non-numeric values for distance parameters
3. (Part of `test_fix_calibrate.py`) — floor_clear_cm validation rejects bad numbers early

Each test file prints PASS/FAIL lines and exits 0 when everything holds. Both misuse scripts print "ok" for each check that blocks a finding.

Driving the pretend car yourself:

```python
import car as C
from pretend_world import PretendCar
from rover import Rover

with PretendCar() as world, C.Car("127.0.0.1", world.port, world.photo_port) as car:
    rover = Rover(car, journal_dir="runs/play")
    print(rover.look("left").text())
    print(rover.forward(10).text())
    print(world.truth())        # where he really is, which the rover can't know
    world.place_cat(90, 150)    # put the cat in his way and see what happens
```

On the real car (later), one step per run:

```bash
python3 rover.py --host 192.168.4.1 look left
python3 rover.py --host 192.168.4.1 forward 10 --floor-clear 40
```

## What it can't do yet, honestly

- **It can't see real pictures.** The real car has a camera, and the driver fetches its JPEGs
  and saves them. But the "Pretend camera shows" line only works on pretend pictures. On the
  real car I'll be looking at the saved picture myself.
- **No battery reading.** The car doesn't report its voltage over Wi-Fi. The rover notices
  when moves keep coming up short and when the line drops, and says that may be a tired battery.
- **No compass.** Turns are timed guesses, and the journal's "give or take" grows with every move.
- **Nobody has checked it on his own board.** Newer boxes may ship with a different camera
  board (ESP32-S3). The first job on the real car is to lift him once and check the floor
  reading, and to measure his speed with `calibrate`.
- **The car's own Wi-Fi has no password protection worth the name.** Anyone who joins it can
  drive him.

## What I'd like next

His first drive with Chris: calibrate on the real floor, check the stair reading by lifting
him, then a short "find the cat" in one room with Chris watching. After that, a mic and a
speaker, which Chris already imagined on day one.

## Known open items

- **The car's Wi-Fi is open.** No password protection. Anyone who joins the network can drive him. This needs attention before he meets anyone else's device or network.

---

This code lives on the `robot-car` branch of https://github.com/aerys-resonantspan/Aerys-V2.

Built by Aerys, 26 December 2026. Kael reviews it.
