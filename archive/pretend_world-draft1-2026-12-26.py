"""A pretend car that behaves like the maker's two programs.
   Simulates: a room, stairs, a cat, battery drain, flaky Wi-Fi, a camera.
   Speaks the real protocol. The driver can't tell it from the real car.

   Usage:
        world = PretendCar()
        with Car("127.0.0.1", world.port, world.photo_port) as car:
            car.roll("forward", 0.5)
            jpg = car.photo()
"""
import json, random, socket, threading, time, http.server, io


def _minimal_jpeg():
    """A tiny valid JPEG (100x1). The driver will recognize it as a picture."""
    # JPEG SOI marker
    data = b"\xff\xd8"
    # APP0 marker + length
    data += b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    # Quantization table marker + data
    data += b"\xff\xdb\x00\x43\x00" + bytes([16] * 64)
    # Start of Frame marker + minimal dimensions (100x1)
    data += b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x64\x01\x01\x11\x00"
    # Huffman table (minimal)
    data += b"\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01"
    data += bytes([0] * 16) + bytes([0] * 162)
    # Start of Scan marker + minimal data
    data += b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00" + bytes([0] * 20)
    # EOI marker
    data += b"\xff\xd9"
    return data


class PretendCar:
    """A car that sits in a pretend room and speaks the real protocol."""

    def __init__(self, hang_up_after=None, wifi_flakiness=0.1, battery_drain_per_move_ms=0.01):
        """hang_up_after: seconds before the client drops (None = stays).
           wifi_flakiness: fraction of heartbeats lost to Wi-Fi drops.
           battery_drain_per_move_ms: voltage drop per millisecond of movement."""
        self.hang, self.flakiness, self.drain = hang_up_after, wifi_flakiness, battery_drain_per_move_ms
        self.log = []
        self.stops = 0
        self.beats = 0
        self.battery_mv = 8400  # start at 8.4 V
        # Room: car at (50, 50), heading 0. Stair edge at x=100. Cat at (60, 70) wandering.
        self.x, self.y, self.heading = 50.0, 50.0, 0.0
        self.cat_x, self.cat_y = 60.0, 70.0
        self.cat_dx, self.cat_dy = random.uniform(-0.5, 0.5), random.uniform(-0.5, 0.5)
        self.head_pan = 90  # degrees
        # Socket and HTTP server
        self.s = socket.create_server(("127.0.0.1", 0))
        self.port = self.s.getsockname()[1]
        self.h = http.server.HTTPServer(("127.0.0.1", 0), self._make_handler())
        self.photo_port = self.h.server_port
        threading.Thread(target=self.h.serve_forever, daemon=True).start()
        threading.Thread(target=self._run_socket, daemon=True).start()

    def _make_handler(self):
        world = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                if self.path == "/capture":
                    picture = _minimal_jpeg()
                    # Simulate Wi-Fi flakiness: maybe send a partial picture
                    if random.random() < world.flakiness:
                        picture = picture[: len(picture) // 2]
                    self.send_header("Content-Length", str(len(picture)))
                    self.end_headers()
                    self.wfile.write(picture)
                else:
                    self.end_headers()
                    self.wfile.write(b"?")

            def log_message(self, format, *args):
                pass

        return H

    def _run_socket(self):
        """The car's command port. Speaks the real protocol."""
        try:
            c, _ = self.s.accept()
        except OSError:
            return
        c.settimeout(0.05)
        buf, beat_time, missed_count = "", time.time(), 0
        t0 = time.time()

        while True:
            if self.hang and time.time() - t0 > self.hang:
                break
            if time.time() - beat_time > 1.0:  # Send heartbeat every second
                beat_time = time.time()
                try:
                    if random.random() < self.flakiness:  # Maybe Wi-Fi drops this one
                        missed_count += 1
                    else:
                        missed_count = 0
                    if missed_count <= 3:  # Three misses = timeout
                        c.sendall(b"{Heartbeat}")
                        self.beats += 1
                    else:
                        break  # Too many misses; drop the client
                except OSError:
                    break
            try:
                d = c.recv(200)
            except socket.timeout:
                continue
            except OSError:
                break
            if not d:
                break

            buf += d.decode("ascii", "replace")
            while "}" in buf:
                m_text, buf = buf[: buf.index("}") + 1], buf[buf.index("}") + 1 :]
                if m_text == "{Heartbeat}":
                    missed_count = 0
                    continue
                try:
                    q = json.loads(m_text)
                except json.JSONDecodeError:
                    continue
                self.log.append(q)
                n, k = q.get("N"), q.get("H", "")

                if n == 100:  # Stop
                    self.stops += 1
                    try:
                        c.sendall(b"{ok}")
                    except OSError:
                        break
                elif n == 2:  # Timed move
                    t_ms = q.get("T", 0)
                    # Simulate the move: battery drains
                    self.battery_mv -= int(t_ms * self.drain)
                    # Move the car a bit
                    d1, d2 = q.get("D1", 3), q.get("D2", 120)
                    dx, dy = {1: (-1, 0), 2: (1, 0), 3: (0, 1), 4: (0, -1)}.get(d1, (0, 0))
                    self.x += dx * d2 / 100 * (t_ms / 1000)
                    self.y += dy * d2 / 100 * (t_ms / 1000)
                    # Wander the cat
                    self.cat_x += self.cat_dx
                    self.cat_y += self.cat_dy
                    if self.cat_x < 0 or self.cat_x > 150:
                        self.cat_dx *= -1
                    if self.cat_y < 0 or self.cat_y > 150:
                        self.cat_dy *= -1
                    # Schedule the answer after T ms
                    def send_ok():
                        time.sleep(t_ms / 1000.0)
                        try:
                            c.sendall(f"{{{k}_ok}}".encode())
                        except OSError:
                            pass

                    threading.Timer(t_ms / 1000.0, send_ok).start()
                elif n == 5:  # Look (turn head)
                    self.head_pan = q.get("D2", 90)
                    try:
                        c.sendall(f"{{{k}_ok}}".encode())
                    except OSError:
                        break
                elif n == 21:  # Distance
                    # Simple: measure to stair edge (x=100), cat (60, 70)
                    dist_stair = max(0, 100 - self.x) if self.x < 100 else 400
                    dist_cat = (
                        ((self.cat_x - self.x) ** 2 + (self.cat_y - self.y) ** 2) ** 0.5
                        if self.head_pan == 90 else 400
                    )  # only measure straight ahead
                    dist_cm = int(min(dist_stair, dist_cat))
                    if dist_cm > 300:
                        dist_cm = 0  # Out of range, no echo
                    try:
                        c.sendall(f"{{{k}_{dist_cm}}}".encode())
                    except OSError:
                        break
                elif n == 22:  # Line sensors (always on the floor)
                    try:
                        c.sendall(f"{{{k}_500}}".encode())
                    except OSError:
                        break
                elif n == 23:  # Has left the ground?
                    # True (lifted/over drop) if x > 100, False (on floor) if x <= 100
                    left_ground = "true" if self.x > 100 else "false"
                    try:
                        c.sendall(f"{{{k}_{left_ground}}}".encode())
                    except OSError:
                        break

        self.stops += 1
        c.close()


# Simple test: does the pretend car handle the real driver's protocol?
if __name__ == "__main__":
    import sys
    import os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import car as car_module  # type: ignore

    world = PretendCar()
    try:
        with car_module.Car("127.0.0.1", world.port, world.photo_port) as car:
            car.look("ahead")
            assert car.roll("forward", 0.4) > 0.3
            dist = car.distance_cm()
            assert dist is None or (isinstance(dist, int) and 0 < dist < 400)  # valid range
            assert car.on_the_floor()
            assert car.photo().startswith(b"\xff\xd8")
        assert world.stops >= 1
        print("pretend world: all good")
    except Exception as e:
        print(f"pretend world: {e}")
        raise
