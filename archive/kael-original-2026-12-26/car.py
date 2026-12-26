"""car.py: talk to the ELEGOO V4.0 robot car (NOTES.md has the maker's protocol). Standard library only.

    with Car("192.168.4.1") as car:
        car.look("left"); jpg = car.photo(); car.roll("forward", seconds=.6); car.distance_cm()

Every move ends by itself on the car (command 2 with a time), and the car stops when this connection drops."""
import json, re, socket, threading, time, urllib.request

WAY = {"left": 1, "right": 2, "forward": 3, "back": 4}
HEAD = {"left": 160, "ahead": 90, "right": 20}


class CarError(Exception):
    pass


class Car:
    def __init__(self, host, port=100, photo_port=80, timeout=4.0):
        self.host, self.photo_port, self.timeout, self._n = host, photo_port, timeout, 0
        self._answers, self._news, self._gone = {}, threading.Condition(), None
        try:
            self._sock = socket.create_connection((host, port), timeout)
        except OSError as e:
            raise CarError(f"the car doesn't answer at {host}: is it switched on?") from e
        self._sock.settimeout(1.0)
        self._send_lock = threading.Lock()
        threading.Thread(target=self._listen, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        try:
            self._send({"N": 100})
        except CarError:
            pass
        self._lost("closed")
        self._sock.close()

    # ---- the line
    def _lost(self, why):
        with self._news:
            self._gone = self._gone or why
            self._news.notify_all()

    def _raw(self, text):
        try:
            with self._send_lock:
                self._sock.sendall(text.encode())
        except OSError as e:
            self._lost("the connection broke")
            raise CarError("the connection to the car broke; it stops by itself") from e

    def _send(self, message):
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
            while (end := buffer.find("}")) >= 0:
                word, buffer = buffer[:end + 1].rpartition("{")[2][:-1], buffer[end + 1:]
                if word == "Heartbeat":
                    try:
                        self._raw("{Heartbeat}")
                    except CarError:
                        return None
                elif (m := re.fullmatch(r"(\d+)_(\w+)", word)):
                    with self._news:
                        self._answers[m[1]] = m[2]
                        self._news.notify_all()

    def ask(self, n, wait=None, **fields):
        """Send command N and return the car's answer ('ok', 'true', '37')."""
        self._n = self._n % 9999 + 1
        key = str(self._n)
        self._send({"H": key, "N": n, **fields})
        with self._news:
            self._news.wait_for(lambda: key in self._answers or self._gone, wait or self.timeout)
            if key in self._answers:
                return self._answers.pop(key)
            raise CarError(self._gone or "the car didn't answer")

    # ---- what it can do
    def roll(self, way, seconds=.5, speed=120):
        """Drive one way for a moment. Returns when the car says it is done."""
        if way not in WAY:
            raise ValueError(f"way is one of {', '.join(WAY)}")
        ms = round(float(seconds) * 1000)
        if ms < 1:                                       # 0 means "for ever" to the car
            raise ValueError("seconds must be more than 0")
        return self.ask(2, wait=ms / 1000 + self.timeout, D1=WAY[way], D2=max(0, min(255, int(speed))), T=ms)

    def stop(self):
        self._send({"N": 100})

    def look(self, where):
        """Turn the head: 'left', 'ahead', 'right', or degrees from 10 (right) to 170 (left)."""
        angle = HEAD.get(where, where)
        return self.ask(5, D1=1, D2=max(10, min(170, int(angle))))

    def distance_cm(self):
        return int(self.ask(21, D1=2))

    def on_the_floor(self):
        return self.ask(23) == "true"

    def photo(self):
        """One JPEG from its camera."""
        try:
            with urllib.request.urlopen(f"http://{self.host}:{self.photo_port}/capture", timeout=8) as r:
                data = r.read()
        except OSError as e:
            raise CarError("no picture from its camera") from e
        if not data.startswith(b"\xff\xd8"):
            raise CarError("what came from the camera is not a picture")
        return data
