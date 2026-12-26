"""car.py: the line to the ELEGOO Smart Robot Car V4.0. Standard library only.

The protocol, as read from the maker's own code, is in FIRMWARE-FACTS.md. Kael wrote the
first version (archive/kael-original-2026-12-26/); Aerys hardened it on 2026-12-26.

    with Car("192.168.4.1") as car:
        car.look("left"); jpg = car.photo(); car.roll("forward", seconds=.6); car.distance_cm()

Rules this file keeps, whatever its caller asks:
- Every move is command 2 with a time between 1 ms and MAX_MOVE_MS. The commands that drive
  until told otherwise (3, 4, 101) can't be sent from here at all.
- While a move runs, nothing is sent but heartbeats and stop. On the car, any other command
  takes the move's answer number, and a head turn or line query leaves the wheels turning
  with no timer (FIRMWARE-FACTS.md, "Two traps").
- An answer that doesn't come is reported as unknown, never guessed.
"""
import http.client, json, re, socket, threading, time, urllib.request

MAX_MOVE_MS = 1500          # the longest one move may last: about 30 cm at speed 120
MAX_SPEED = 180             # the car's own ceiling for timed moves
WAY = {"left": 1, "right": 2, "forward": 3, "back": 4}
HEAD = {"left": 160, "ahead": 90, "right": 20}
ALLOWED_N = {2, 5, 21, 22, 23, 100}   # nothing that drives for ever
DISTANCE_MAX_CM = 400       # past this the ultrasonic sensor is guessing


class CarError(Exception):
    """The car can't be reached, or it answered with something we can't use."""


class LineLost(CarError):
    """The connection is gone. The car stops by itself: its board sends stop on a hang-up."""


class Busy(CarError):
    """A move is running. Only stop may be sent until it ends."""


class MoveUnsure(CarError):
    """We asked for a move, and it didn't report back that it had finished.
    It may have moved all the way, part of the way, or not at all."""

    def __init__(self, why, asked_ms):
        super().__init__(f"{why}; asked for {asked_ms} ms, don't know how much of it happened")
        self.why, self.asked_ms = why, asked_ms


class PartialPicture(CarError):
    """Only part of a picture arrived."""

    def __init__(self, why, got):
        super().__init__(why)
        self.got = got


class Car:
    def __init__(self, host, port=100, photo_port=80, timeout=3.0, photo_timeout=8.0):
        self.host, self.photo_port = host, photo_port
        self.timeout, self.photo_timeout = timeout, photo_timeout
        self._n = 0
        self._answers, self._pending = {}, set()
        self._news = threading.Condition()
        self._gone = None
        self._moving = False
        self._stop_acks = 0
        self.last_heartbeat = None
        try:
            self._sock = socket.create_connection((host, port), timeout)
        except OSError as e:
            raise CarError(f"the car doesn't answer at {host}:{port}: is it switched on, and am I on its Wi-Fi?") from e
        self._sock.settimeout(0.5)
        self._send_lock = threading.Lock()
        self._move_lock = threading.Lock()
        threading.Thread(target=self._listen, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if not self._gone:
            self.stop(wait=0.3)
        self._lost("closed")
        try:
            self._sock.close()
        except OSError:
            pass

    @property
    def connected(self):
        return self._gone is None

    def line_quiet_for(self):
        """Seconds since the car's last heartbeat (None if none yet). Over ~2 s means trouble."""
        return None if self.last_heartbeat is None else time.monotonic() - self.last_heartbeat

    # ---- the line
    def _lost(self, why):
        with self._news:
            self._gone = self._gone or why
            self._news.notify_all()

    def _raw(self, text):
        if self._gone:
            raise LineLost(f"no line to the car ({self._gone})")
        try:
            with self._send_lock:
                self._sock.sendall(text.encode())
        except OSError as e:
            self._lost("the connection broke")
            raise LineLost("the connection to the car broke; it stops by itself") from e

    def _send(self, message):
        """The only way a command leaves this file. It checks every rule above."""
        n = message.get("N")
        # Strictly check that N is an integer, never float or bool (which Python counts as int but we reject)
        if not isinstance(n, int) or isinstance(n, bool):
            raise ValueError(f"command N must be a plain integer, never {type(n).__name__}: {n!r}")
        if n not in ALLOWED_N:
            raise ValueError(f"command {n} is not one this driver sends")
        if n == 2:
            t = message.get("T")
            # Strictly check that T is an integer, never float or bool
            if not isinstance(t, int) or isinstance(t, bool):
                raise ValueError(f"move time T must be a plain integer (ms), never {type(t).__name__}: {t!r}")
            if not 1 <= t <= MAX_MOVE_MS:
                raise ValueError(f"a move lasts 1 to {MAX_MOVE_MS} ms, never {t!r}")
        if n != 100 and self._moving and message.get("_move") is not True:
            raise Busy("a move is running; only stop may be sent now")
        message = {k: v for k, v in message.items() if k != "_move"}
        self._raw(json.dumps(message, separators=(",", ":")))

    def _listen(self):
        buffer = ""
        while not self._gone:
            try:
                data = self._sock.recv(256)
            except socket.timeout:
                continue
            except OSError:
                return self._lost("the connection broke")
            if not data:
                return self._lost("the car hung up")
            buffer += data.decode("ascii", "replace")
            if len(buffer) > 4096:                       # rubbish with no '}': drop it
                buffer = buffer[-256:]
            while (end := buffer.find("}")) >= 0:
                word, buffer = buffer[:end + 1].rpartition("{")[2][:-1], buffer[end + 1:]
                if word == "Heartbeat":
                    self.last_heartbeat = time.monotonic()
                    try:
                        self._raw("{Heartbeat}")
                    except CarError:
                        return None
                elif word == "ok":                       # the stop answer has no number
                    with self._news:
                        self._stop_acks += 1
                        self._news.notify_all()
                elif (m := re.fullmatch(r"(\d+)_(\w+)", word)):
                    with self._news:
                        if m[1] in self._pending:        # late answers to dead questions are dropped
                            self._answers[m[1]] = m[2]
                            self._news.notify_all()

    def _next_key(self):
        self._n = self._n % 9999 + 1
        return str(self._n)

    def _wait_for(self, key, wait):
        with self._news:
            self._news.wait_for(lambda: key in self._answers or self._gone, wait)
            self._pending.discard(key)
            if key in self._answers:
                return self._answers.pop(key)
            if self._gone:
                raise LineLost(f"no line to the car ({self._gone})")
            return None

    def ask(self, n, wait=None, **fields):
        """Send command N and return the car's answer ('ok', 'true', '37'). Raises if none comes."""
        if self._moving:
            raise Busy("a move is running; only stop may be sent now")
        key = self._next_key()
        with self._news:
            self._pending.add(key)
        try:
            self._send({"H": key, "N": n, **fields})
        except Exception:
            with self._news:
                self._pending.discard(key)
            raise
        answer = self._wait_for(key, wait or self.timeout)
        if answer is None:
            raise CarError(f"the car didn't answer command {n} within {wait or self.timeout:.1f} s")
        return answer

    # ---- what it can do
    def roll(self, way, seconds=.5, speed=120):
        """Drive one way for a moment; the car stops by itself when the time is up.
        Returns the seconds it took to hear back. Raises MoveUnsure if it never heard back."""
        if way not in WAY:
            raise ValueError(f"way is one of {', '.join(WAY)}")
        ms = round(float(seconds) * 1000)
        if not 1 <= ms <= MAX_MOVE_MS:                   # 0 would mean "for ever" to the car
            raise ValueError(f"seconds must be between 0.001 and {MAX_MOVE_MS / 1000}")
        speed = max(0, min(MAX_SPEED, int(speed)))
        if not self._move_lock.acquire(blocking=False):
            raise Busy("a move is already running")
        try:
            if self._gone:
                raise LineLost(f"no line to the car ({self._gone})")
            key = self._next_key()
            with self._news:
                self._pending.add(key)
            self._moving = True
            t0 = time.monotonic()
            try:
                self._send({"H": key, "N": 2, "D1": WAY[way], "D2": speed, "T": ms, "_move": True})
                answer = self._wait_for(key, ms / 1000 + self.timeout)
            except LineLost as e:
                raise MoveUnsure(f"the line dropped during the move ({e})", ms) from e
            finally:
                self._moving = False
            if answer is None:
                self.stop()
                raise MoveUnsure("the car never said the move had finished, so I sent stop", ms)
            return time.monotonic() - t0
        finally:
            self._move_lock.release()

    def stop(self, wait=1.0):
        """Stop now. Always allowed. True if the car confirmed it, False if we don't know."""
        before = self._stop_acks
        try:
            self._send({"N": 100})
        except CarError:
            return False
        with self._news:
            return self._news.wait_for(lambda: self._stop_acks > before or self._gone, wait) and self._stop_acks > before

    def look(self, where):
        """Turn the head: 'left', 'ahead', 'right', or degrees from 10 (right) to 170 (left).
        The car turns in 10-degree steps, so the angle is rounded. Returns the angle used."""
        if isinstance(where, str) and where in HEAD:
            degrees = float(HEAD[where])
        else:
            try:
                degrees = float(where)
            except (TypeError, ValueError):
                raise ValueError("look at 'left', 'ahead', 'right' or a number of degrees") from None
        if degrees != degrees:                           # NaN
            raise ValueError("look at 'left', 'ahead', 'right' or a number of degrees")
        angle = max(10, min(170, int(round(degrees / 10) * 10)))
        self.ask(5, wait=self.timeout + .6, D1=1, D2=angle)   # the servo holds the board ~0.5 s
        return angle

    def distance_cm(self):
        """Centimetres to whatever is straight ahead of the head, or None when the sensor heard
        no echo (nothing in reach, or something soft like fur or a curtain swallowed it)."""
        raw = self.ask(21, D1=2)
        try:
            cm = int(raw)
        except ValueError:
            raise CarError(f"the distance sensor answered {raw!r}") from None
        return None if cm <= 0 or cm > DISTANCE_MAX_CM else cm

    def left_the_ground(self):
        """True if the floor sensors see nothing under him: lifted, or the front is over a drop."""
        answer = self.ask(23)
        if answer not in ("true", "false"):
            raise CarError(f"the floor check answered {answer!r}")
        return answer == "true"

    def on_the_floor(self):
        return not self.left_the_ground()

    def photo(self):
        """One whole JPEG from the camera. Raises PartialPicture if only part of it arrived."""
        try:
            with urllib.request.urlopen(f"http://{self.host}:{self.photo_port}/capture",
                                        timeout=self.photo_timeout) as r:
                expected = r.headers.get("Content-Length")
                try:
                    data = r.read()
                except http.client.IncompleteRead as e:
                    raise PartialPicture("the picture stopped arriving halfway", bytes(e.partial or b"")) from e
                except (OSError, http.client.HTTPException) as e:
                    raise PartialPicture("the picture stopped arriving halfway", b"") from e
        except PartialPicture:
            raise
        except (OSError, http.client.HTTPException) as e:
            raise CarError("no picture from the camera") from e
        if expected is not None and expected.isdigit() and len(data) != int(expected):
            raise PartialPicture(f"only {len(data)} of {expected} bytes of the picture arrived", data)
        if not data.startswith(b"\xff\xd8"):
            raise CarError("what came from the camera is not a picture")
        if not data.rstrip(b"\x00").endswith(b"\xff\xd9"):
            raise PartialPicture("the picture has no end: only part of it arrived", data)
        return data
