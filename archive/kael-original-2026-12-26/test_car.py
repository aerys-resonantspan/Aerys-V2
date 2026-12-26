"""A pretend car that behaves like the maker's two programs, and the driver against it. python3 test_car.py"""
import json, socket, threading, time, http.server
import car as C


class Pretend:
    def __init__(self, hang_up_after=None):
        self.log, self.stops, self.beats, self.hang = [], 0, 0, hang_up_after
        self.s = socket.create_server(("127.0.0.1", 0)); self.port = self.s.getsockname()[1]
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"\xff\xd8pretend" if self.path == "/capture" else b"?")
            def log_message(self, *a): pass
        self.h = http.server.HTTPServer(("127.0.0.1", 0), H); self.http = self.h.server_port
        threading.Thread(target=self.h.serve_forever, daemon=True).start(); threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        c, _ = self.s.accept(); c.settimeout(.05); buf, beat, missed, t0 = "", time.time(), 0, time.time()
        while True:
            if self.hang and time.time() - t0 > self.hang: break
            if time.time() - beat > .2:                 # five times as fast as the real one
                beat = time.time(); missed += 1
                if missed > 3: break
                c.sendall(b"{Heartbeat}")
            try: d = c.recv(200)
            except socket.timeout: continue
            except OSError: break
            if not d: break
            buf += d.decode()
            while "}" in buf:
                m, buf = buf[:buf.index("}") + 1], buf[buf.index("}") + 1:]
                if m == "{Heartbeat}": missed = 0; self.beats += 1; continue
                q = json.loads(m); self.log.append(q); n, k = q["N"], q.get("H", "")
                if n == 100: self.stops += 1; c.sendall(b"{ok}")
                elif n == 2: threading.Timer(q["T"] / 1000, lambda k=k: c.sendall(f"{{{k}_ok}}".encode())).start()
                elif n == 21: c.sendall(f"{{{k}_".encode()); time.sleep(.02); c.sendall(b"37}")       # an answer in two pieces
                elif n == 23: c.sendall(f"{{{k}_true}}".encode())
                else: c.sendall(f"{{{k}_ok}}".encode())
        self.stops += 1; c.close()                       # line gone: the car stops


def raises(kind, f, *a, **k):
    try: f(*a, **k)
    except kind: return True
    return False


p = Pretend()
with C.Car("127.0.0.1", p.port, p.http) as car:
    t = time.time(); assert car.roll("forward", .4) == "ok" and .35 < time.time() - t < 1
    assert p.log[-1] == {"H": "1", "N": 2, "D1": 3, "D2": 120, "T": 400}
    assert car.look("left") == "ok" and p.log[-1]["D2"] == 160 and car.look(400) == "ok" and p.log[-1]["D2"] == 170
    assert car.distance_cm() == 37 and car.on_the_floor() and car.photo().startswith(b"\xff\xd8")
    n = len(p.log); assert raises(ValueError, car.roll, "forward", 0) and raises(ValueError, car.roll, "up") and len(p.log) == n, "never 'for ever'"
    time.sleep(1.2); assert p.beats >= 4 and car.distance_cm() == 37, "still there after a while of saying nothing"
time.sleep(.2); assert p.stops >= 1, "leaving stops the car"
q = Pretend(hang_up_after=.5); lost = C.Car("127.0.0.1", q.port, q.http); t = time.time()
assert raises(C.CarError, lost.roll, "forward", 3) and time.time() - t < 2, "a lost car is noticed at once"
assert raises(C.CarError, C.Car, "127.0.0.1", 1)
print("all good")
