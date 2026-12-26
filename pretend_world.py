"""pretend_world.py: a pretend ELEGOO Smart Robot Car V4.0 in a pretend living room.

Standard library only. It copies the maker's two programs (FIRMWARE-FACTS.md) closely enough
that car.py can't tell it from the real car, and it copies their traps too:

- the ESP32 side: TCP port 100, {Heartbeat} every beat_s, the client dropped after more than
  3 missed replies, and {"N":100} passed to the car whenever a client leaves;
- the UNO side: command 2 answers {H_ok} only when its time runs out; every command takes the
  answer number; a head turn or line query mid-move leaves the wheels turning with no timer
  (logged as a "runaway"); command 23 answers _true when he has LEFT the ground;
- the camera: /capture on its own HTTP port. Its pictures are not real images. They are JPEG
  frames with a description of what is in view tucked inside (pretend_eyes reads it back).
  On the real car the picture goes to Aerys's own eyes instead.

And a room to get into trouble in: walls, a couch, a desk with a sock under it, the top of the
stairs (which the ultrasonic sensor can't see: a drop has nothing to echo off), and a grey cat.
Plus switches for the bad days: a Wi-Fi blackout, half pictures, a tired battery, being picked up.

Everything the world knows that the car couldn't (where he really is, whether he fell, how often
he bumped the cat) is in world.truth() and world.events, for the tests.
"""
import http.server, json, math, random, socket, threading, time

FLOOR_READING, DROP_READING = 300, 1000   # floor sensors: the floor reflects, a drop doesn't
LEFT_GROUND_ABOVE = 950                   # the firmware's TrackingDetection_V
CM_PER_S_PER_SPEED = 0.16                 # speed 120 -> about 19 cm/s (a guess until measured)
DEG_PER_S_PER_SPEED = 0.75                # speed 120 -> about 90 degrees/s
CAR_RADIUS = 12.0
SENSOR_AHEAD, SENSOR_SPREAD = 8.0, 1.5    # floor sensors: under the front, close together
SONAR_AHEAD, SONAR_RANGE, SONAR_BEAM = 6.0, 400, 7.0
OBSTACLE_CM = 20
CAMERA_AHEAD, CAMERA_FOV, CAMERA_RANGE = 5.0, 60.0, 300.0
CAMERA_BLIND_CM = 15.0                    # the camera can't see the floor closer than this
EDGE_RANGE = 200.0
FOREVER_COMMANDS = {1, 3, 4, 101, 102}
MAGIC = b"PRETEND-SCENE:"
JFIF = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"


def _wrap(deg):
    return (deg + 180.0) % 360.0 - 180.0


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


class Thing:
    """Something in the room. shape is (x, y, r) for a circle or (x0, y0, x1, y1) for a box, in cm.
    blocks: the car can't drive through it. echo: the ultrasonic sensor hears it.
    occludes: the camera can't see past it. dark: only visible from close by."""

    def __init__(self, name, shape, blocks=True, echo=True, occludes=False, dark=False, note=""):
        self.name, self.shape = name, tuple(float(v) for v in shape)
        self.blocks, self.echo, self.occludes, self.dark, self.note = blocks, echo, occludes, dark, note

    @property
    def round(self):
        return len(self.shape) == 3

    def size(self):
        if self.round:
            return self.shape[2]
        x0, y0, x1, y1 = self.shape
        return min(x1 - x0, y1 - y0) / 2

    def samples(self):
        if self.round:
            return [self.shape[:2]]
        x0, y0, x1, y1 = self.shape
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        return [(x0, y0), (x1, y0), (x0, y1), (x1, y1), (mx, y0), (mx, y1), (x0, my), (x1, my), (mx, my)]

    def touches(self, px, py, pad=0.0):
        if self.round:
            x, y, r = self.shape
            return math.hypot(px - x, py - y) <= r + pad
        x0, y0, x1, y1 = self.shape
        nx, ny = min(max(px, x0), x1), min(max(py, y0), y1)
        return math.hypot(px - nx, py - ny) <= pad

    def ray(self, ox, oy, dx, dy):
        """Distance along a unit ray from (ox, oy) to this thing, or None if it misses."""
        if self.round:
            x, y, r = self.shape
            fx, fy = ox - x, oy - y
            b = fx * dx + fy * dy
            disc = b * b - (fx * fx + fy * fy - r * r)
            if disc < 0:
                return None
            s = math.sqrt(disc)
            for t in (-b - s, -b + s):
                if t >= 0:
                    return t
            return None
        x0, y0, x1, y1 = self.shape
        lo, hi = 0.0, math.inf
        for o, d, a, z in ((ox, dx, x0, x1), (oy, dy, y0, y1)):
            if abs(d) < 1e-12:
                if not a <= o <= z:
                    return None
                continue
            t1, t2 = sorted(((a - o) / d, (z - o) / d))
            lo, hi = max(lo, t1), min(hi, t2)
            if lo > hi:
                return None
        return lo


class Room:
    """A floor plan in cm. size: (width, height). drop: the stair-top box (x0, y0, x1, y1).
    start: (x, y, heading in degrees, 0 = +x). cat: (x, y, radius). things: the furniture."""

    def __init__(self, size, drop, start, cat, things):
        self.size: tuple[float, float] = (float(size[0]), float(size[1]))
        self.drop: tuple[float, float, float, float] = (float(drop[0]), float(drop[1]),
                                                        float(drop[2]), float(drop[3]))
        self.start: tuple[float, float, float] = (float(start[0]), float(start[1]), float(start[2]))
        self.cat: tuple[float, float, float] = (float(cat[0]), float(cat[1]), float(cat[2]))
        self.things: list[Thing] = list(things)


def living_room():
    """The default room, 400 x 300 cm. x runs towards the stairs, y towards the desk."""
    return Room(
        size=(400.0, 300.0),
        drop=(330.0, 0.0, 400.0, 110.0),            # the top of the stairs, in a corner
        start=(60.0, 150.0, 0.0),
        cat=(220.0, 95.0, 14.0),
        things=[
            Thing("couch", (110, 0, 260, 45), occludes=True, note="a big soft couch"),
            Thing("desk", (150, 235, 270, 300), blocks=False, echo=False,
                  note="a desk; there is room to drive underneath"),
            Thing("desk leg", (153, 238, 2.5)), Thing("desk leg", (267, 238, 2.5)),
            Thing("desk leg", (153, 297, 2.5)), Thing("desk leg", (267, 297, 2.5)),
            Thing("sock", (212, 272, 5), blocks=False, echo=False, dark=True,
                  note="a sock, in the dark under the desk"),
            Thing("bookshelf", (0, 250, 30, 300), occludes=True, note="a bookshelf"),
        ],
    )


def pretend_eyes(jpg):
    """What the pretend camera saw, read back out of its picture. None if it isn't one of its pictures."""
    i = jpg.find(MAGIC)
    if i < 4 or jpg[i - 4:i - 2] != b"\xff\xfe":
        return None
    n = int.from_bytes(jpg[i - 2:i], "big") - 2
    try:
        return json.loads(jpg[i + len(MAGIC):i + n])
    except ValueError:
        return None


class PretendCar:
    def __init__(self, room=None, seed=1, beat_s=1.0, servo_s=0.5, cat_moves=False, cat_echo=1.0,
                 battery_v=8.2, drain_v_per_s=0.004):
        room = room or living_room()
        self.rng = random.Random(seed)
        self.size, self.drop = room.size, room.drop
        self.things = list(room.things)
        self.cat = Thing("grey cat", room.cat, note="a grey cat, watching")
        self.things.append(self.cat)
        self.x, self.y, self.heading = room.start
        self.pan, self.tilt = 90, 90
        self.beat_s, self.servo_s = beat_s, servo_s
        self.cat_moves, self.cat_echo = cat_moves, cat_echo
        self.battery_v, self.drain_v_per_s, self.brownout_v = battery_v, drain_v_per_s, 6.4
        self.lifted = self.fell = self.dead = False
        self.events, self.log = [], []
        self.odometer_cm, self.photos, self.clients = 0.0, 0, 0
        self._mode, self._motor, self._move = "standby", None, None
        self._serial, self._inbox, self._outbox = "", [], []
        self._busy_until, self._blocked, self._runaway = 0.0, False, False
        self._blackout_until, self._photo_faults = 0.0, []
        self._next_wander = 0.0
        self._lock = threading.RLock()
        self._closed = False
        self._t0 = time.monotonic()
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        self._http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._camera_handler())
        self._http.daemon_threads = True
        self.photo_port = self._http.server_port
        for target in (self._http.serve_forever, self._accept_loop, self._uno_loop):
            threading.Thread(target=target, daemon=True).start()

    # ---- for tests and stories
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._closed = True
        for f in (self._server.close, self._http.shutdown, self._http.server_close):
            try:
                f()
            except OSError:
                pass

    def truth(self):
        with self._lock:
            return {"x": round(self.x, 1), "y": round(self.y, 1), "heading": round(self.heading, 1),
                    "head": self.pan, "battery_v": round(self.battery_v, 2), "moving": bool(self._motor),
                    "fell": self.fell, "dead": self.dead, "lifted": self.lifted,
                    "odometer_cm": round(self.odometer_cm, 1)}

    def count(self, kind):
        with self._lock:
            return sum(1 for e in self.events if e["kind"] == kind)

    def wifi_blackout(self, seconds):
        with self._lock:
            self._blackout_until = time.monotonic() + seconds

    def photo_fault(self, *faults):
        """Upcoming pictures go wrong: 'half', 'no-end', 'garbage' or 'nothing'."""
        with self._lock:
            self._photo_faults.extend(faults)

    def pick_up(self, up=True):
        with self._lock:
            self.lifted = up

    def place_car(self, x, y, heading=None):
        with self._lock:
            self.x, self.y = float(x), float(y)
            if heading is not None:
                self.heading = float(heading) % 360

    def place_cat(self, x, y):
        with self._lock:
            self.cat.shape = (float(x), float(y), self.cat.shape[2])

    def _event(self, kind, detail=""):
        with self._lock:
            self.events.append({"t": round(time.monotonic() - self._t0, 2), "kind": kind, "detail": detail})

    # ---- the ESP32: one client at a time, heartbeat, stop on leaving
    def _accept_loop(self):
        while not self._closed:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            if self.dead:
                conn.close()
                continue
            self.clients += 1
            try:
                self._serve(conn)
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    @staticmethod
    def _put(conn, text):
        try:
            conn.sendall(text.encode())
            return True
        except OSError:
            return False

    def _serve(self, conn):
        conn.settimeout(0.01)
        with self._lock:
            self._outbox.clear()
        frame, inside, replied, misses = "", False, False, 0
        next_beat = time.monotonic() + self.beat_s
        why = "hang-up stop"
        while not self._closed:
            now = time.monotonic()
            dark = now < self._blackout_until
            if self.dead:
                return                                   # no power: no goodbye
            if now >= next_beat:
                if not dark and not self._put(conn, "{Heartbeat}"):
                    break
                if replied:
                    replied, misses = False, 0
                else:
                    misses += 1
                if misses > 3:
                    why = "heartbeat stop"
                    break
                next_beat = now + self.beat_s
            with self._lock:
                out, self._outbox = self._outbox, []
            if out and not dark and not self._put(conn, "".join(out)):
                break
            try:
                data = conn.recv(256)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            if dark:
                continue                                 # lost in the air
            for ch in data.decode("ascii", "replace"):
                if not inside and ch == "{":
                    inside = True
                if inside and ch != " ":
                    frame += ch
                if inside and ch == "}":
                    inside = False
                    if frame == "{Heartbeat}":
                        replied = True
                    else:
                        with self._lock:
                            self._inbox.append(frame)
                    frame = ""
        self._event(why)
        with self._lock:
            self._inbox.append('{"N":100}')

    # ---- the UNO: one loop, as in the firmware
    def _uno_loop(self):
        last = time.monotonic()
        while not self._closed:
            time.sleep(0.005)
            now = time.monotonic()
            with self._lock:
                self._tick(now, now - last)
            last = now

    def _tick(self, now, dt):
        if self.dead:
            return
        if now >= self._busy_until:
            while self._inbox and now >= self._busy_until:
                self._command(self._inbox.pop(0), now)
            self._run_mode(now)
        self._physics(dt)
        if self.cat_moves and now >= self._next_wander:
            self._next_wander = now + 2.0
            self._cat_hop(10, 30)

    def _say(self, word):
        self._outbox.append("{" + self._serial + "_" + word + "}")

    def _command(self, frame, now):
        try:
            q = json.loads(frame)
        except ValueError:
            return
        if not isinstance(q, dict):
            return
        self.log.append(q)
        n, h = q.get("N"), q.get("H")
        self._serial = h if isinstance(h, str) else ""   # every command takes the answer number
        if n in FOREVER_COMMANDS or (n == 2 and _int(q.get("T")) == 0):
            self._event("forever", f"command {n} drives until told otherwise")
        if n == 2:
            self._mode = "timed"
            self._move = (_int(q.get("D1")), _int(q.get("D2")), _int(q.get("T")), now)
        elif n == 3:
            self._mode, self._move = "forever", (_int(q.get("D1")), _int(q.get("D2")), 0, now)
            self._say("ok")
        elif n in (1, 4, 101, 102):
            self._mode, self._move = "forever", (3, 150, 0, now)   # close enough: off he goes
            if n == 101:
                self._outbox.append("{ok}")
            elif n != 102:
                self._say("ok")
        elif n == 5:
            d1, step = _int(q.get("D1")), _int(q.get("D2"), 90) // 10
            if d1 in (1, 3):
                self.pan = max(1, min(17, step)) * 10
            if d1 in (2, 3):
                self.tilt = max(3, min(11, step)) * 10
            self._say("ok")
            self._mode = "program"
            self._busy_until = now + self.servo_s       # the servo holds the whole board
        elif n == 21:
            cm = self._sonar()
            self._say(str(cm) if _int(q.get("D1")) == 2 else ("true" if 0 <= cm <= OBSTACLE_CM else "false"))
        elif n == 22:
            d1 = _int(q.get("D1"), -1)
            if d1 in (0, 1, 2):
                self._say(str(self._floor_readings()[d1]))
            self._mode = "program"
        elif n == 23:
            self._say("true" if min(self._floor_readings()) > LEFT_GROUND_ABOVE else "false")
        elif n in (100, 110):
            self._mode = "standby" if n == 100 else "program"
            self._motor, self._move, self._blocked = None, None, False
            if n == 100:
                self._outbox.append("{ok}")
            else:
                self._say("ok")

    def _run_mode(self, now):
        if self._mode == "timed" and self._move:
            d, speed, t_ms, started = self._move
            if t_ms and (now - started) * 1000 > t_ms:
                self._motor, self._move, self._blocked = None, None, False
                self._mode = "program"
                self._say("ok")
            else:
                self._motor = (d, speed)
        elif self._mode == "forever" and self._move:
            self._motor = self._move[:2]
        elif self._mode == "standby":
            self._motor = None
        if self._motor and self._mode not in ("timed", "forever"):
            if not self._runaway:
                self._runaway = True
                self._event("runaway", "wheels turning with no timer")
        else:
            self._runaway = False

    # ---- the body
    def _power(self):
        return max(0.2, min(1.0, (self.battery_v - self.brownout_v) / 1.2))

    def _over_drop(self, px, py):
        x0, y0, x1, y1 = self.drop
        return x0 <= px <= x1 and y0 <= py <= y1

    def _outside(self, px, py):
        W, H = self.size
        return not (CAR_RADIUS <= px <= W - CAR_RADIUS and CAR_RADIUS <= py <= H - CAR_RADIUS)

    def _physics(self, dt):
        if not self._motor or self.fell:
            return
        d, speed = self._motor
        speed = max(0, min(255, speed))
        if d in (3, 4):
            speed = min(speed, 180)                      # the firmware's straight-line ceiling
        power = self._power()
        self.battery_v -= self.drain_v_per_s * dt * (speed / 120)
        if self.battery_v < self.brownout_v:
            self.dead, self._motor, self._move, self._mode = True, None, None, "standby"
            self._event("brownout", "the battery sagged and both boards reset")
            return
        if self.lifted:
            return                                       # wheels spinning in the air
        if d in (1, 2):
            turn = speed * DEG_PER_S_PER_SPEED * power * dt
            self.heading = (self.heading + (turn if d == 1 else -turn)) % 360
            return
        if d not in (3, 4):
            return
        step = speed * CM_PER_S_PER_SPEED * power * dt * (1 if d == 3 else -1)
        rad = math.radians(self.heading)
        nx, ny = self.x + math.cos(rad) * step, self.y + math.sin(rad) * step
        if self.cat.touches(nx, ny, CAR_RADIUS) and not self.cat.touches(self.x, self.y, CAR_RADIUS):
            self._event("cat bump", "the cat got bumped and ran off")
            self._cat_hop(40, 80)
        wall = self._outside(nx, ny) and not self._outside(self.x, self.y)
        hit = next((t for t in self.things if t is not self.cat and t.blocks
                    and t.touches(nx, ny, CAR_RADIUS) and not t.touches(self.x, self.y, CAR_RADIUS)), None)
        if wall or hit:
            if not self._blocked:
                self._blocked = True
                self._event("bump", "the wall" if wall else hit.name if hit else "")
            return
        self.x, self.y = nx, ny
        self.odometer_cm += abs(step)
        if self._over_drop(self.x, self.y):
            self.fell = self.dead = True
            self._motor = self._move = None
            self._event("fell", "down the stairs")

    def _cat_hop(self, near, far):
        r = self.cat.shape[2]
        W, H = self.size
        for _ in range(30):
            a = self.rng.uniform(0, 2 * math.pi)
            dist = self.rng.uniform(near, far)
            cx, cy = self.cat.shape[0] + math.cos(a) * dist, self.cat.shape[1] + math.sin(a) * dist
            if not (r <= cx <= W - r and r <= cy <= H - r) or self._over_drop(cx, cy):
                continue
            if math.hypot(cx - self.x, cy - self.y) < CAR_RADIUS + r + 10:
                continue
            if any(t.blocks and t is not self.cat and t.touches(cx, cy, r) for t in self.things):
                continue
            self.cat.shape = (cx, cy, r)
            return

    def _floor_readings(self):
        if self.lifted:
            return [DROP_READING] * 3
        rad = math.radians(self.heading)
        fx, fy = math.cos(rad), math.sin(rad)
        out = []
        for side in (SENSOR_SPREAD, 0.0, -SENSOR_SPREAD):   # left, middle, right
            px = self.x + fx * SENSOR_AHEAD - fy * side
            py = self.y + fy * SENSOR_AHEAD + fx * side
            out.append(DROP_READING if self._over_drop(px, py) else FLOOR_READING)
        return out

    def _wall_ray(self, ox, oy, dx, dy):
        W, H = self.size
        ts = []
        if dx > 1e-12:
            ts.append((W - ox) / dx)
        elif dx < -1e-12:
            ts.append(-ox / dx)
        if dy > 1e-12:
            ts.append((H - oy) / dy)
        elif dy < -1e-12:
            ts.append(-oy / dy)
        return min(ts) if ts else math.inf

    def _sonar(self):
        rad = math.radians(self.heading)
        ox, oy = self.x + math.cos(rad) * SONAR_AHEAD, self.y + math.sin(rad) * SONAR_AHEAD
        best = math.inf
        for spread in (-SONAR_BEAM, 0.0, SONAR_BEAM):
            a = math.radians(self.heading + self.pan - 90 + spread)
            dx, dy = math.cos(a), math.sin(a)
            d = self._wall_ray(ox, oy, dx, dy)
            for t in self.things:
                if not t.echo or (t is self.cat and self.rng.random() >= self.cat_echo):
                    continue
                hit = t.ray(ox, oy, dx, dy)
                if hit is not None:
                    d = min(d, hit)
            best = min(best, d)
        return int(best) if best <= SONAR_RANGE else 0

    # ---- the camera
    def _hidden(self, cx, cy, px, py, d, target):
        a = math.atan2(py - cy, px - cx)
        dx, dy = math.cos(a), math.sin(a)
        for o in self.things:
            if o is target or not o.occludes:
                continue
            hit = o.ray(cx, cy, dx, dy)
            if hit is not None and hit < d - 2:
                return True
        return False

    def _edge_in_view(self, cx, cy, view):
        x0, y0, x1, y1 = self.drop
        W, H = self.size
        pts = []
        for i in range(int((x1 - x0) / 5) + 1):
            pts += [(x0 + i * 5, y0), (x0 + i * 5, y1)]
        for j in range(int((y1 - y0) / 5) + 1):
            pts += [(x0, y0 + j * 5), (x1, y0 + j * 5)]
        best = None
        for px, py in pts:
            if px <= 0 or px >= W or py <= 0 or py >= H:
                continue                                 # that side is a wall, not an edge
            d = math.hypot(px - cx, py - cy)
            b = _wrap(math.degrees(math.atan2(py - cy, px - cx)) - view)
            if abs(b) > CAMERA_FOV / 2 or not CAMERA_BLIND_CM <= d <= EDGE_RANGE:
                continue
            if self._hidden(cx, cy, px, py, d, None):
                continue
            if best is None or d < best[0]:
                best = (d, b)
        if best is None:
            return None
        return {"distance_cm": int(best[0] // 5 * 5), "bearing_deg": int(round(best[1])),
                "note": "the floor ends here: stairs going down"}

    def scene(self):
        """What the camera would show right now, as words and numbers (bearing: left is positive)."""
        with self._lock:
            rad = math.radians(self.heading)
            cx, cy = self.x + math.cos(rad) * CAMERA_AHEAD, self.y + math.sin(rad) * CAMERA_AHEAD
            view = self.heading + self.pan - 90
            seen = []
            for t in self.things:
                limit = min(CAMERA_RANGE, 90.0 if t.dark else max(80.0, 40.0 * t.size()))
                best = None
                for px, py in t.samples():
                    d = math.hypot(px - cx, py - cy)
                    b = _wrap(math.degrees(math.atan2(py - cy, px - cx)) - view)
                    if abs(b) > CAMERA_FOV / 2 or d > limit or self._hidden(cx, cy, px, py, d, t):
                        continue
                    if best is None or d < best[0]:
                        best = (d, b)
                if best:
                    seen.append({"name": t.name, "distance_cm": int(round(best[0] / 5) * 5),
                                 "bearing_deg": int(round(best[1])), "note": t.note})
            seen.sort(key=lambda s: s["distance_cm"])
            return {"pretend": True, "head_deg": self.pan, "blurry": bool(self._motor),
                    "lifted": self.lifted, "things": seen, "edge": self._edge_in_view(cx, cy, view),
                    "blind_below_cm": CAMERA_BLIND_CM}

    def picture(self):
        body = MAGIC + json.dumps(self.scene()).encode()
        return b"\xff\xd8" + JFIF + b"\xff\xfe" + (len(body) + 2).to_bytes(2, "big") + body + b"\xff\xd9"

    def _camera_handler(self):
        world = self

        class Eye(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if not self.path.startswith("/capture"):
                    self.send_error(404)
                    return
                with world._lock:
                    fault = world._photo_faults.pop(0) if world._photo_faults else None
                    off = world.dead or time.monotonic() < world._blackout_until
                    world.photos += 1
                if off or fault == "nothing":
                    self.close_connection = True
                    return
                data = world.picture()
                if fault == "garbage":
                    data = b"<html>camera busy</html>"
                elif fault == "no-end":
                    data = data[:-2]
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                if fault != "no-end":
                    self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data[:len(data) // 2] if fault == "half" else data)

            def log_message(self, format, *args):
                pass

        return Eye


if __name__ == "__main__":
    with PretendCar() as world:
        print("pretend car at", world.truth())
        print("its camera sees:", json.dumps(world.scene(), indent=1))
