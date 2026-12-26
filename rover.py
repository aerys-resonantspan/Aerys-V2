"""rover.py: look, roll a bit, look again. The tool Aerys drives the robot car with.

One call does one thing: look somewhere, creep forward, back up, or turn, and then look
again. Every call returns a Report that keeps three piles apart: what I know, what I don't,
and what to watch out for. Nothing in here guesses quietly.

    rover = Rover(Car("192.168.4.1"), journal_dir="runs/today")
    print(rover.look().text())
    print(rover.forward(10).text())

The safety governor stands in front of every move (FIRMWARE-FACTS.md explains why):
- The car itself never checks for stairs during a timed move, so the rover checks first, with
  ALL THREE floor sensors. One sensor over a drop is enough to refuse, while the car's own
  "left the ground" check waits for all three, which misses an edge met at an angle.
- Forward never goes further than the floor has been vouched for: the floor sensors sit
  under the nose and see only a few cm ahead. A longer step needs me to say I've seen the floor
  clear in the picture (floor_clear_cm).
- It keeps a gap from anything the sonar hears. No echo means unknown, never "clear":
  fur swallows ultrasound, so a cat can be silent.
- Nothing watches behind him, so back only retraces floor he just drove over.
- Every move is still a timed car move capped at 1.5 s (car.py), so it ends by itself.

Command line, one step per run (the journal file keeps the pose between runs):
    python3 rover.py --host 192.168.4.1 look left
    python3 rover.py --host 127.0.0.1 --port P --photo-port Q forward 10 --floor-clear 40
"""
import argparse, json, math, os, sys, time
from typing import Any

import car as C

DROP_ABOVE = 950          # the firmware's own threshold: a floor sensor above this sees no floor
FLOOR_REACH_CM = 6.0      # how far ahead the floor sensors vouch for the floor
MAX_STEP_CM = 25.0        # the longest forward step in one call
NOSE_CM = 6.0             # body in front of the sonar, generously
GAP_CM = 15.0             # air kept between the nose and anything the sonar hears
BLIND_BACK_CM = 5.0       # backing onto floor nobody has seen: this much at most
CREEP_SPEED, CRUISE_SPEED = 80, 120
GUESS_DRIFT = 0.15        # dead reckoning is wrong by about this fraction of each move
NEAR_CM = 50.0            # looks taken within this distance count as "from here"
AGREE_CM = 2.0            # calibrate's forward and back legs must agree within this many cm


def _pretend_eyes(jpg):
    try:
        from pretend_world import pretend_eyes
    except ImportError:
        return None
    return pretend_eyes(jpg)


class Report:
    """What one call did, and what it knows and doesn't."""

    def __init__(self, action: str) -> None:
        self.action: str = action
        self.did: str = ""
        self.refused: str | None = None
        self.known: list[str] = []
        self.unknown: list[str] = []
        self.warnings: list[str] = []
        self.distance_cm: int | None = None
        self.floor: list[int] | None = None
        self.picture: bytes | None = None
        self.picture_path: str | None = None
        self.picture_whole: bool = False
        self.scene: dict[str, Any] | None = None
        self.pose: dict[str, Any] | None = None
        self.not_looked: list[int] | None = None

    def as_dict(self):
        return {k: v for k, v in self.__dict__.items() if k != "picture"}

    def text(self):
        out = [f"{self.action}: " + (f"REFUSED, {self.refused}" if self.refused else self.did or "nothing done")]
        for title, items in (("Known", self.known), ("Not known", self.unknown), ("Watch out", self.warnings)):
            out += [f"{title}:"] + [f"  - {i}" for i in items] if items else []
        if self.picture_path:
            out.append(f"Picture: {self.picture_path} ({'whole' if self.picture_whole else 'PART of one'})")
        if self.scene:
            seen = [f"{t['name']} {t['distance_cm']} cm, {abs(t['bearing_deg'])} deg "
                    f"{'left' if t['bearing_deg'] > 0 else 'right' if t['bearing_deg'] < 0 else 'ahead'}"
                    for t in self.scene.get("things", [])]
            edge = self.scene.get("edge")
            if edge:
                seen.append(f"FLOOR ENDS {edge['distance_cm']} cm away ({edge['note']})")
            out.append("Pretend camera shows: " + ("; ".join(seen) or "nothing in view"))
        if self.pose:
            p = self.pose
            out.append(f"Where I think he is (dead reckoning, a guess): x {p['x']:.0f} cm, y {p['y']:.0f} cm, "
                       f"facing {p['heading']:.0f} deg, give or take {p['drift_cm']:.0f} cm and {p['heading_err']:.0f} deg")
        if self.not_looked:
            out.append("Not looked at from here yet: " + ", ".join(f"{b} deg" for b in self.not_looked))
        return "\n".join(out)


class Rover:
    def __init__(self, car, journal_dir=None, cm_per_s_per_speed=0.16, deg_per_s_per_speed=0.75):
        self.car = car
        self.k_cm, self.k_deg, self.calibrated = cm_per_s_per_speed, deg_per_s_per_speed, False
        self.x = self.y = self.heading = 0.0
        self.drift_cm = self.heading_err = 0.0
        self.backable_cm = 0.0
        self.blind_backup_used = False  # Track if we've backed onto unseen floor since last forward
        self.short_moves = 0
        self.head = None
        self.looks, self.moves = [], []
        self.line_ok = True
        self.journal_dir = journal_dir
        if journal_dir:
            os.makedirs(journal_dir, exist_ok=True)
            self._load()

    # ---- the journal
    def _journal_path(self):
        return os.path.join(self.journal_dir, "journal.json") if self.journal_dir else None

    def _load(self):
        path = self._journal_path()
        if not path or not os.path.exists(path):
            return
        with open(path) as f:
            j = json.load(f)
        s = j.get("state", {})
        for k in ("x", "y", "heading", "drift_cm", "heading_err", "backable_cm", "k_cm", "k_deg", "calibrated", "blind_backup_used"):
            if k in s:
                setattr(self, k, s[k])
        self.looks, self.moves = j.get("looks", []), j.get("moves", [])

    def _save(self):
        path = self._journal_path()
        if not path:
            return
        state = {k: getattr(self, k) for k in ("x", "y", "heading", "drift_cm", "heading_err", "backable_cm",
                                               "k_cm", "k_deg", "calibrated", "blind_backup_used")}
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"state": state, "looks": self.looks, "moves": self.moves}, f, indent=1)
        os.replace(tmp, path)

    def pose(self):
        return {"x": round(self.x, 1), "y": round(self.y, 1), "heading": round(self.heading % 360, 1),
                "drift_cm": round(self.drift_cm, 1), "heading_err": round(self.heading_err, 1)}

    def not_looked_from_here(self):
        """30-degree sectors (room bearings) no picture has covered from within NEAR_CM of here."""
        covered = set()
        for look in self.looks:
            if look.get("whole") and math.hypot(look["x"] - self.x, look["y"] - self.y) <= NEAR_CM:
                for s in range(0, 360, 30):
                    diff = (s - look["bearing"] + 180) % 360 - 180
                    if abs(diff) <= 30:
                        covered.add(s)
        return [s for s in range(0, 360, 30) if s not in covered]

    # ---- senses
    def _face(self, where, r):
        angle = self.car.look(where)
        if angle != self.head:
            self.head = angle
        return angle

    def _floor(self, r):
        try:
            readings = [int(self.car.ask(22, D1=i)) for i in (0, 1, 2)]
        except (C.CarError, ValueError) as e:
            if isinstance(e, C.LineLost):
                raise
            r.unknown.append(f"the floor under his nose: the floor sensors didn't answer ({e})")
            return None
        r.floor = readings
        return readings

    @staticmethod
    def _edge(readings):
        """None if all floor, 'some' if part of the nose is over no floor, 'all' if all of it is."""
        if readings is None:
            return "unknown"
        over = [v > DROP_ABOVE for v in readings]
        return "all" if all(over) else "some" if any(over) else None

    def _distance(self, r):
        try:
            d = self.car.distance_cm()
        except C.LineLost:
            raise
        except C.CarError as e:
            r.unknown.append(f"what is ahead: the sonar didn't answer ({e})")
            return None
        r.distance_cm = d
        if d is None:
            r.unknown.append("whether anything is in front of the head: the sonar heard no echo "
                             "(open floor, or something soft like a cat or a curtain)")
        else:
            r.known.append(f"the sonar hears something {d} cm in front of the head")
        return d

    def _photo(self, r):
        last = ""
        for _ in range(2):                                # one retry: he is standing still
            try:
                jpg = self.car.photo()
                self._keep_picture(r, jpg, True)
                return
            except C.PartialPicture as e:
                last = str(e)
                if e.got:
                    self._keep_picture(r, e.got, False)
            except C.LineLost:
                raise
            except C.CarError as e:
                last = str(e)
        r.unknown.append(f"what he sees right now: no whole picture, twice ({last})")

    def _keep_picture(self, r, jpg, whole):
        r.picture, r.picture_whole = jpg, whole
        r.scene = _pretend_eyes(jpg) if whole else None
        n = len(self.looks) + 1
        if self.journal_dir:
            name = f"look-{n:03d}" + ("" if whole else ".partial") + ".jpg"
            r.picture_path = os.path.join(self.journal_dir, name)
            with open(r.picture_path, "wb") as f:
                f.write(jpg)
        if whole:
            bearing = round((self.heading + (self.head or 90) - 90) % 360)
            self.looks.append({"n": n, "t": time.strftime("%Y-%m-%dT%H:%M:%S"), "x": round(self.x, 1),
                               "y": round(self.y, 1), "head": self.head, "bearing": bearing, "whole": True,
                               "sonar_cm": r.distance_cm, "picture": r.picture_path})

    def _look_ahead_after(self, r):
        try:
            self._face("ahead", r)
        except C.CarError as e:
            r.unknown.append(f"the head direction after the move ({e})")
            # Still try to read sensors and distance even if the head didn't answer
        readings = self._floor(r)
        edge = self._edge(readings)
        if edge in ("some", "all"):
            r.warnings.append("the floor sensors see NO FLOOR under " + ("his whole nose" if edge == "all"
                              else "part of his nose") + ": an edge, a very dark rug, or he's been picked up")
        elif edge is None:
            r.known.append("floor under his nose")
        self._distance(r)
        self._photo(r)
        return edge

    def _finish(self, r):
        r.pose = self.pose()
        r.not_looked = self.not_looked_from_here()
        self._save()
        return r

    def _line_lost(self, r, e):
        self.line_ok = False
        r.warnings.append(f"lost the line to the car ({e})")
        r.known.append("he stops by himself: every move ends on its own timer within 1.5 s, and his "
                       "camera board sends stop about 4 s after it stops hearing from me")
        r.unknown.append("where he is now, and whether he still has power: a line that drops "
                         "during a move can be a tired battery")
        return self._finish(r)

    def _check_line(self, r):
        if not self.line_ok or not self.car.connected:
            self.line_ok = False
            r.refused = "there's no line to the car; reconnect first"
            return False
        return True

    # ---- moving
    def _roll(self, way, ms, speed, r):
        """One timed move. Returns True if the car said it finished, False if we don't know."""
        try:
            self.car.roll(way, ms / 1000, speed)
            return True
        except C.MoveUnsure as e:
            r.unknown.append(f"how far that move went: {e}")
            return False

    def _record(self, kind, amount, sure):
        self.moves.append({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
                           "amount": round(amount, 1), "sure": sure})

    def _advance(self, cm, sure):
        rad = math.radians(self.heading)
        self.x += math.cos(rad) * cm
        self.y += math.sin(rad) * cm
        self.drift_cm += abs(cm) * (GUESS_DRIFT if sure else 1.0)

    # ---- the calls
    def look(self, where="ahead"):
        """Turn the head ('left', 'ahead', 'right' or degrees), then take a sonar reading and a picture."""
        r = Report(f"look {where}")
        if not self._check_line(r):
            return self._finish(r)
        try:
            angle = self._face(where, r)
            r.did = f"turned the head to {angle} deg and looked"
            edge = self._edge(self._floor(r))
            if edge in ("some", "all"):
                r.warnings.append("the floor sensors see no floor under " +
                                  ("his whole nose" if edge == "all" else "part of his nose"))
            self._distance(r)
            self._photo(r)
            r.unknown.append("the battery: this car doesn't report it")
        except C.LineLost as e:
            return self._line_lost(r, e)
        return self._finish(r)

    def forward(self, cm, floor_clear_cm=None):
        """Creep forward. Without floor_clear_cm (how far I've seen the floor clear in the picture)
        it goes at most FLOOR_REACH_CM, slowly."""
        r = Report(f"forward {cm} cm")
        cm = float(cm)
        if not cm > 0:
            r.refused = "forward needs a distance above 0"
            return self._finish(r)
        if floor_clear_cm is not None:
            try:
                fc = float(floor_clear_cm)
                if math.isnan(fc) or math.isinf(fc):
                    r.refused = "floor_clear_cm must be a valid number (not nan or inf)"
                    return self._finish(r)
                if fc <= 0:
                    r.refused = "floor_clear_cm must be positive"
                    return self._finish(r)
            except (ValueError, TypeError):
                r.refused = "floor_clear_cm must be a valid number"
                return self._finish(r)
        if not self._check_line(r):
            return self._finish(r)
        try:
            self._face("ahead", r)
            edge = self._edge(self._floor(r))
            if edge == "unknown":
                r.refused = "I can't read the floor sensors, so I don't know if there's floor ahead"
                return self._finish(r)
            if edge:
                r.refused = ("the floor sensors see no floor under " +
                             ("his whole nose (an edge, or he's been picked up)" if edge == "all"
                              else "part of his nose (an edge met at an angle)"))
                r.unknown.append("whether it's really a drop: a very dark rug reads the same way")
                return self._finish(r)
            d = self._distance(r)
            reach = FLOOR_REACH_CM
            limits = [(MAX_STEP_CM, "one step is at most 25 cm")]
            if floor_clear_cm is not None:
                # What I saw always counts. Less than the sensors vouch for: what I saw wins.
                # More: I may go further, keeping 10 cm of it in hand for misreading the picture.
                fc = float(floor_clear_cm)
                if fc - 10 > FLOOR_REACH_CM:
                    reach = min(fc - 10, MAX_STEP_CM)
                    r.known.append(f"going on your word that the floor is clear for {fc:.0f} cm "
                                   "(I keep 10 cm of that in hand)")
                else:
                    reach = min(fc, FLOOR_REACH_CM)
                    r.known.append(f"you saw the floor clear for only {fc:.0f} cm, so I go no further than that")
            limits.append((reach, f"the floor is vouched for only {reach:.0f} cm ahead"))
            if d is not None:
                limits.append((d - NOSE_CM - GAP_CM, f"something is {d} cm ahead and I keep {GAP_CM:.0f} cm clear"))
            allowed, why = min(limits)
            if allowed < 1:
                r.refused = why
                return self._finish(r)
            go = min(cm, allowed)
            if go < cm:
                r.warnings.append(f"shortened from {cm:.0f} to {go:.0f} cm: {why}")
            # Cruise only when what I saw gave a longer step than the floor sensors vouch for.
            speed = CRUISE_SPEED if (d is not None and reach > FLOOR_REACH_CM) else CREEP_SPEED
            ms = min(C.MAX_MOVE_MS, max(1, round(go / (self.k_cm * speed) * 1000)))
            go = ms / 1000 * self.k_cm * speed
            sure = self._roll("forward", ms, speed, r)
            self._advance(go, sure)
            if sure:
                self.backable_cm += go  # Only trust floor if move reported back
                self.blind_backup_used = False  # Reset: one blind backup allowed again after good forward
            self._record("forward", go, sure)
            r.did = (f"drove forward for {ms / 1000:.2f} s at speed {speed}, about {go:.0f} cm"
                     + ("" if self.calibrated else " (speed not calibrated yet: a guess)") + ", then looked ahead")
            before = d
            edge = self._look_ahead_after(r)
            if sure and before is not None and r.distance_cm is not None:
                measured = before - r.distance_cm
                r.known.append(f"the sonar says he got {measured} cm closer (I asked for about {go:.0f})")
                if measured < 0.6 * go - 2:
                    self.short_moves += 1
                    if self.short_moves >= 2:
                        r.warnings.append("moves keep coming up short: a tired battery, something holding "
                                          "him, or what's ahead moved")
                else:
                    self.short_moves = 0
            if edge in ("some", "all"):
                back = min(go, BLIND_BACK_CM)
                ms_b = max(1, round(back / (self.k_cm * CREEP_SPEED) * 1000))
                ok = self._roll("back", ms_b, CREEP_SPEED, r)
                self._advance(-back, ok)
                self.backable_cm = max(0.0, self.backable_cm - back)
                self._record("back", back, ok)
                r.did += f"; saw no floor ahead, so backed off about {back:.0f} cm onto floor he'd just crossed"
        except C.LineLost as e:
            return self._line_lost(r, e)
        return self._finish(r)

    def back(self, cm):
        """Back up. Nothing watches behind him, so only over floor he just drove forward on."""
        r = Report(f"back {cm} cm")
        cm = float(cm)
        if not cm > 0:
            r.refused = "back needs a distance above 0"
            return self._finish(r)
        if not self._check_line(r):
            return self._finish(r)
        allowed, why = self.backable_cm, "that's as far as I just came forward in a straight line"
        if allowed < 1:
            # Only allow one blind backup (onto unseen floor) per forward\
            if self.blind_backup_used:
                r.refused = "nothing watches behind him and I've already backed onto unseen floor since the last forward"
                return self._finish(r)
            allowed, why = BLIND_BACK_CM, "nothing watches behind him and I haven't driven that floor"
            self.blind_backup_used = True  # Mark that we've used our one blind backup
        go = min(cm, allowed)
        if go < cm:
            r.warnings.append(f"shortened from {cm:.0f} to {go:.0f} cm: {why}")
        try:
            ms = min(C.MAX_MOVE_MS, max(1, round(go / (self.k_cm * CREEP_SPEED) * 1000)))
            go = ms / 1000 * self.k_cm * CREEP_SPEED
            sure = self._roll("back", ms, CREEP_SPEED, r)
            self._advance(-go, sure)
            self.backable_cm = max(0.0, self.backable_cm - go)
            self._record("back", go, sure)
            r.did = f"backed up for {ms / 1000:.2f} s, about {go:.0f} cm, then looked ahead"
            self._look_ahead_after(r)
        except C.LineLost as e:
            return self._line_lost(r, e)
        return self._finish(r)

    def turn(self, degrees):
        """Turn on the spot: positive is left, negative right, at most 180 either way."""
        r = Report(f"turn {degrees} deg")
        deg = float(degrees)
        if not 1 <= abs(deg) <= 180:
            r.refused = "turn between 1 and 180 degrees, positive for left"
            return self._finish(r)
        if not self._check_line(r):
            return self._finish(r)
        try:
            way, left, sure_all = ("left" if deg > 0 else "right"), abs(deg), True
            while left >= 1:
                ms = min(C.MAX_MOVE_MS, max(1, round(left / (self.k_deg * CRUISE_SPEED) * 1000)))
                part = ms / 1000 * self.k_deg * CRUISE_SPEED
                sure = self._roll(way, ms, CRUISE_SPEED, r)
                sure_all = sure_all and sure
                self.heading = (self.heading + (part if deg > 0 else -part)) % 360
                self.heading_err += part * (GUESS_DRIFT if sure else 1.0)
                left -= part
                if not sure:
                    break
            self.backable_cm = 0.0                       # the way back is no longer straight behind
            self._record("turn", deg, sure_all)
            r.did = f"turned {way} about {abs(deg):.0f} deg (a timed guess: he has no compass I can read), then looked ahead"
            self._look_ahead_after(r)
        except C.LineLost as e:
            return self._line_lost(r, e)
        return self._finish(r)

    def stop(self):
        r = Report("stop")
        confirmed = self.car.stop()
        r.did = "sent stop"
        (r.known if confirmed else r.unknown).append(
            "the car confirmed it stopped" if confirmed else "whether he heard it: no answer came")
        return self._finish(r)

    def calibrate(self, floor_clear_cm):
        """Measure how far a move really goes, against something the sonar hears 50-150 cm ahead.
        Needs my word that the floor is clear for at least 30 cm."""
        r = Report("calibrate")
        # Validate floor_clear_cm early: reject nan, inf, non-numbers
        try:
            fc = float(floor_clear_cm)
            if math.isnan(fc) or math.isinf(fc) or fc < 30:
                reason = ("not a valid number" if (math.isnan(fc) or math.isinf(fc))
                         else "less than 30 cm")
                r.refused = f"I need the floor clear for at least 30 cm ahead to calibrate ({reason})"
                return self._finish(r)
        except (ValueError, TypeError):
            r.refused = "floor_clear_cm must be a valid number"
            return self._finish(r)
        if not self._check_line(r):
            return self._finish(r)
        try:
            self._face("ahead", r)
            if self._edge(self._floor(r)) is not None:
                r.refused = "I can't vouch for the floor under his nose"
                return self._finish(r)
            d0 = self._distance(r)
            if d0 is None or not 50 <= d0 <= 150:
                r.refused = "I need something solid 50 to 150 cm straight ahead to measure against"
                return self._finish(r)
            # Two legs of the same timed move: forward, then back over the floor he just crossed.
            # Every leg is journaled by its timer (the only thing I know he did), whatever the sonar says.
            ms, speed = 600, CRUISE_SPEED
            t = ms / 1000
            guess = t * self.k_cm * speed
            if not self._roll("forward", ms, speed, r):
                self._advance(guess, False)
                self._record("forward", guess, False)
                r.refused = "the forward leg didn't report back, so there's nothing to measure"
                r.did = f"tried to drive forward {t:.1f} s at speed {speed}; it never reported back"
                self._look_ahead_after(r)
                return self._finish(r)
            self._advance(guess, True)
            self.backable_cm += guess
            self.blind_backup_used = False
            self._record("forward", guess, True)
            r.did = f"drove forward {t:.1f} s at speed {speed} (about {guess:.0f} cm by the timer)"
            d1 = self._distance(r)
            if d1 is None:
                r.refused = "the sonar lost what I was measuring against after the forward leg"
                r.known.append(f"he did drive: about {guess:.0f} cm by the timer")
                self._look_ahead_after(r)
                return self._finish(r)
            fwd = d0 - d1
            if not 5 <= fwd <= 30:
                r.refused = (f"the sonar says {fwd} cm for a move that should be about {guess:.0f}; "
                             "what I measured against may have moved, or the reading is unreliable")
                r.known.append(f"he did drive: about {guess:.0f} cm by the timer (the sonar's number isn't believable)")
                self._look_ahead_after(r)
                return self._finish(r)
            back_ok = self._roll("back", ms, speed, r)
            # Back the same timer distance (guess) so both legs are comparable
            self._advance(-guess, back_ok)
            self.backable_cm = max(0.0, self.backable_cm - guess)
            self._record("back", guess, back_ok)
            r.did += f"; then backed the same {t:.1f} s over the floor he'd just crossed"
            if not back_ok:
                r.refused = "the back leg didn't report back, so I can't check the forward measurement"
                self._look_ahead_after(r)
                return self._finish(r)
            d2 = self._distance(r)
            if d2 is None:
                r.refused = "the sonar lost what I was measuring against after the back leg"
                self._look_ahead_after(r)
                return self._finish(r)
            bak = d2 - d1
            if abs(fwd - bak) > AGREE_CM:
                r.refused = (f"forward leg measured {fwd} cm, back leg {bak} cm: they disagree, so what I "
                             "measured against moved (a slow car and a walking cat look the same in one leg)")
                r.known.append("he drove both legs and should be about where he started")
                self._look_ahead_after(r)
                return self._finish(r)
            moved = (fwd + bak) / 2
            self.k_cm, self.calibrated = moved / (t * speed), True
            r.did += f"; the sonar says {fwd} cm out and {bak} cm back"
            r.known.append(f"he goes about {self.k_cm * speed:.0f} cm/s at speed {speed} on this floor")
            r.unknown.append("whether it holds on other floors, or when the battery is lower")
            self._look_ahead_after(r)
        except C.LineLost as e:
            return self._line_lost(r, e)
        return self._finish(r)


def main(argv=None):
    p = argparse.ArgumentParser(description="One step of the robot car: look, roll a bit, look again.")
    p.add_argument("--host", default="192.168.4.1")
    p.add_argument("--port", type=int, default=100)
    p.add_argument("--photo-port", type=int, default=80)
    p.add_argument("--journal", default="runs/current")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("look"); s.add_argument("where", nargs="?", default="ahead")
    s = sub.add_parser("forward"); s.add_argument("cm", type=float); s.add_argument("--floor-clear", type=float)
    s = sub.add_parser("back"); s.add_argument("cm", type=float)
    s = sub.add_parser("turn"); s.add_argument("degrees", type=float)
    s = sub.add_parser("calibrate"); s.add_argument("floor_clear", type=float)
    sub.add_parser("stop")
    a = p.parse_args(argv)
    try:
        car = C.Car(a.host, a.port, a.photo_port)
    except C.CarError as e:
        print(f"no car: {e}")
        return 2
    with car:
        rover = Rover(car, journal_dir=a.journal)
        if a.cmd == "look":
            r = rover.look(a.where)
        elif a.cmd == "forward":
            r = rover.forward(a.cm, a.floor_clear)
        elif a.cmd == "back":
            r = rover.back(a.cm)
        elif a.cmd == "turn":
            r = rover.turn(a.degrees)
        elif a.cmd == "calibrate":
            r = rover.calibrate(a.floor_clear)
        else:
            r = rover.stop()
    print(json.dumps(r.as_dict(), indent=1) if a.json else r.text())
    return 1 if r.refused else 0


if __name__ == "__main__":
    sys.exit(main())
