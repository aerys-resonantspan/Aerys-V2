# AERYS-PROGRESS: robot car rover

## Goal
A tool Aerys drives Chris's ELEGOO Smart Robot Car V4.0 with: look, roll a bit, look again, until
she finds what she was asked for, then says what she saw. Every move ends by itself, stairs and cats
are respected, and the tool always separates what it knows from what it doesn't. The car is still
in his box, so everything is built and tested against a pretend car. Kael reviews it.

## Done (2026-12-26)
- **Firmware read** from the maker's source (vendor/), written up in FIRMWARE-FACTS.md. Key facts:
  N:2 answers `_ok` only when its timer ends; every command takes over the answer number; a head turn
  or sensor query mid-move switches modes without stopping the motors; N:23 `_true` means he has
  LEFT the ground (Kael's NOTES.md had it the other way round); the head moves in 10-degree steps
  from 10 to 170; the camera board stops the car after more than 3 missed heartbeats or a hang-up;
  no battery voltage is reported over the line.
- **car.py hardened** (Kael's original in archive/kael-original-2026-12-26/). One guarded `_send`:
  only N 2/5/21/22/23/100, moves 1-1500 ms, speed at most 180, nothing but stop while a move runs,
  a move that never reports back ends in stop plus `MoveUnsure`, a sonar 0 is `None` (no echo),
  `photo()` raises `PartialPicture` on half pictures.
- **pretend_world.py**: a 400 x 300 cm living room (couch, desk with a sock under it, stair top,
  grey cat) that copies both boards and their traps, with fault switches (Wi-Fi blackout,
  half/garbage/no-end/no picture, dying battery, pick-up). First draft archived.
- **rover.py**: `look`, `forward`, `back`, `turn`, `calibrate`, `stop`; one action then a fresh look.
  Governor: refuses if ANY floor sensor sees no floor, creeps only as far as the floor is vouched for,
  keeps 15 cm from sonar echoes, backs only over floor just driven. Journal (journal.json) of pose,
  moves and looks, and the directions not yet looked at from here.
- **Tests** in checks/: smoke_world.py (13), smoke_rover.py (10), test_car_rover_world.py (47 total).
  Plus five fix-specific tests: test_fix_calibrate, test_fix_floor_clear, test_fix_backup,
  test_fix_silent_head, test_fix_send_types. All exited 0 on their last runs.
- **Kael's independent review** (REVIEW-kael.md, kael_misuse.py): five findings, all fixed:
  1. calibrate rejects impossible sonar readings (target moved, nothing gained, impossibly fast)
  2. floor_clear_cm is always respected as a hard limit when you've measured the floor
  3. back() won't use unseen floor from moves that didn't report back
  4. forward() returns a report even if head sensor fails after the move
  5. _send() rejects float N and bool T (can't be read as 0 and drive forever)
  All 8 misuse fault lines blocked (kael_misuse.py exits 0).
- **README.md** updated for Chris, including the five fixes and their test files.
- **GitHub push**: branch `robot-car` in aerys-resonantspan/Aerys-V2 (not a dedicated repo, as the
  github tool can't create new ones). Clean history (Kael's house notes and vendor firmware gitignored).
- **Skill saved**: "Robot car tool: safe driver and rover for ELEGOO Smart Car V4.0" with the route
  that worked, the real test counts, and lessons from the private-words check and the git history rebuild.

## Done (2026-12-26, afternoon run: three loose ends)
- **Full suite after the last code change** (journal-saved "one blind back-up per forward"):
  test_car_rover_world.py, smoke_world.py, smoke_rover.py, all five test_fix_*.py, and
  `python3 kael_misuse.py .` all exited 0, with no FAIL lines. Nothing needed fixing. (There is no live
  test_car.py; the only copies are in archive/, superseded.)
- **One branch**: the docs commit d6060d4 sat on side branch `clean-fc4a846140`, one ahead of
  `robot-car`. Fast-forwarded `robot-car` to it, then committed the README note (c074f07).
- **README**: new "Known open items" section (the car's Wi-Fi is open, so anyone who joins could
  drive him) and a line saying the code lives on the `robot-car` branch of aerys-resonantspan/Aerys-V2.
- **Pushed and checked**: pushed `robot-car` (the private-words check passed), fetched the fork back,
  and `git log github/robot-car` shows c074f07, d6060d4 and b635ccb.

## Done (2026-12-26, evening run: Kael's second review, three more findings)
Kael found three more safety holes in a second look. All fixed and tested.

**Issue 1: calibrate silently drives 11 cm, then refuses.**
- **What happened:** When the sonar reading looked wrong, calibrate refused without recording the move it had already made. The 11 cm disappeared from the journal, and the pose didn't advance.
- **Fixed:** calibrate now records every move in the journal by its timer (the only thing it knows for certain), even if it refuses later on the sonar's word. If the car rolled 0.6 seconds at speed 120, that move goes in the journal—about 12 cm by the timer—whether the sonar said 1 cm or 50 cm. The refusal reason explains why the number isn't believable.
- **Test:** `test_fix_calibrate.py` case 1 checks that refused moves are journaled.

**Issue 2: a cat that walks away during calibration fools the speed reading.**
- **What happened:** calibrate measured distance by the sonar only once. A cat walking away during the 0.6 second move made the sonar reading look like the car moved further than it did. Later forward moves went too far, overshooting by 3x because the car's speed was miscalculated.
- **Fixed:** calibrate now measures *twice* over the same ground: drive forward 0.6 seconds at speed 120, read the sonar; then back up the same 0.6 seconds over the floor just crossed, read the sonar again. If the car moved out and back without interference, both legs measure the same distance-moved. If they disagree by more than 2 cm, something moved during the measurement—either the target or the car. Added `AGREE_CM = 2.0` as the threshold. If legs disagree, calibrate refuses and says why.
- **Test:** `test_fix_calibrate.py` cases 1, 8, 9 check disagreement detection; case 5 checks valid two-leg calibration.

**Issue 3: `nan`, `inf`, and non-numeric values for floor_clear_cm walk past every check.**
- **What happened:** forward() and calibrate() accepted `float('nan')` and `float('inf')` for the floor_clear_cm distance parameter. These values bypass comparison checks (`nan < 0` is always False, `inf > 30` is always True but means "infinity"), and the rover could move way further than the user intended or refused.
- **Fixed:** Both forward() and calibrate() now validate floor_clear_cm early. They try `float()`, catch ValueError for non-numeric strings, and check `math.isnan()` and `math.isinf()` explicitly. Refusal happens before any move is sent, and the reason explains what was wrong.
- **Test:** `test_fix_nan_inf.py` covers all eight cases: nan, inf, -inf, and non-numeric strings in both forward() and calibrate().

**Test results:**
- `python3 kael_misuse.py .` — 9 ok (all first-round findings still blocked)
- `python3 kael_misuse2.py .` — 5 ok (all three second-round findings blocked)
- `test_fix_calibrate.py` — 9 PASS (two-leg calibrate works, moves are journaled)
- `test_fix_nan_inf.py` — 8 PASS (bad numbers rejected early)
- `checks/smoke_world.py`, `checks/smoke_rover.py`, `checks/test_car_rover_world.py` — all PASS
- Full suite: **47 + 10 + 13 + 9 + 8 = 87 checks, all pass. Exit 0.**

**README updated:** now lists both Kael reviews, all eight fixes, and both misuse scripts in the test instructions.

## Next
1. Kael's review is done. No other reviewer is needed unless the code changes.
2. Open item: the car's open Wi-Fi (anyone who joins can drive him). Needs a plan before real use.
3. With the real car and Chris: confirm which camera board is in the box (WROVER or ESP32-S3),
   lift him once to confirm the N:23 reading, run `calibrate` on the real floor, then a short
   "find the cat" with Chris watching.
5. Later: real picture reading (on the real car Aerys looks at the saved JPEG herself), the car's
   open Wi-Fi (anyone who joins can drive him), a mic and speaker.

## How to check
From robot-car/:
```
python3 checks/smoke_world.py
python3 checks/smoke_rover.py
python3 checks/test_car_rover_world.py
```
Each prints PASS/FAIL lines and exits 0 when everything holds.
