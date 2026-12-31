"""Where packets come from: USB serial, Wi-Fi, or a made-up board. Each runs in its own thread."""

import math
import random
import socket
import time

from .packets import Data, Info, PacketError, Samples, Sensor, Stream, decode, encode

WIFI_PORT = 6201
HELLO = b"EISD?"


class Usb:
    def __init__(self, port=None, baud=921600):
        self.port, self.baud = port, baud
        self.stream = Stream()

    @property
    def damaged(self):
        return self.stream.damaged

    def find_port(self):
        from serial.tools import list_ports
        ports = [p for p in list_ports.comports() if p.vid is not None]
        if len(ports) == 1:
            return ports[0].device
        if not ports:
            raise OSError("no USB serial port found. Is the board plugged in?")
        raise OSError("several USB ports found, choose one with --usb: " + ", ".join(p.device for p in ports))

    def run(self, hub):
        import serial
        while True:
            try:
                name = self.port or self.find_port()
                s = serial.Serial(None, self.baud, timeout=0.05)
                s.port = name
                s.dtr = s.rts = False       # do not hold the board in reset
                s.open()
                with s:
                    hub.message = f"{name} is open. Waiting for packets at {self.baud} baud."
                    self.stream.buffer.clear()
                    while True:
                        for packet in self.stream.feed(s.read(max(1, s.in_waiting))):
                            hub.feed(f"{packet.device} on {name}", self, packet)
            except (OSError, serial.SerialException) as e:
                hub.message = f"USB: {e}"
                time.sleep(1)


class Wifi:
    """Calls out on the network once a second; boards answer to the address the call came from."""

    def __init__(self, address=None, port=WIFI_PORT):
        self.address, self.port = address, port
        self.damaged = 0

    def targets(self, boards):
        if self.address:
            return {self.address}
        found = {"255.255.255.255", *boards}
        try:                                # a PC with several networks: call on each (assumes a /24 network)
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                found.add(ip.rsplit(".", 1)[0] + ".255")
        except OSError:
            pass
        return found

    def run(self, hub):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", 0))
        sock.settimeout(0.2)
        hub.message = "Looking for boards on this network."
        boards, called = set(), 0.0
        while True:
            if time.monotonic() - called >= 1:
                called = time.monotonic()
                for ip in self.targets(boards):
                    try:
                        sock.sendto(HELLO, (ip, self.port))
                    except OSError:
                        pass                # no network right now; keep trying
            try:
                data, (ip, _) = sock.recvfrom(2048)
                packet = decode(data)
            except PacketError:
                self.damaged += 1
                continue
            except OSError:                 # nothing arrived, or the board just went away
                continue
            boards.add(ip)
            hub.feed(f"{packet.device} at {ip}", self, packet)


class Demo:
    """A made-up board: EMG that tightens now and then, an IMU that is unplugged for 2 s, some lost packets."""

    damaged = 0
    SENSORS = [Sensor("EMG", 1000, 1, 240, True, 2, ["ch1", "ch2"]), Sensor("FSR", 100, 10, 240, True, 2, ["ch1", "ch2"]),
               Sensor("IMU", 100, 10, 384, True, 6, ["ax", "ay", "az", "gx", "gy", "gz"])]

    def __init__(self, faults=True, seed=1):
        self.faults, self.random = faults, random.Random(seed)

    def packets(self):
        """Yields (time in s, bytes) without waiting."""
        rng, seq, late = self.random, 0, 0
        session = rng.getrandbits(32)
        index = 0
        while True:
            t = index * 0.02
            if index % 50 == 0:
                yield t, encode(Info(1, session, seq, 1000, 20, self.SENSORS))
                seq += 1
            unplugged = self.faults and 10 <= t % 20 < 12
            late += self.faults and rng.random() < 0.05
            emg, fsr, imu = [], [], []
            for i in range(20):
                s = t + i / 1000
                grip = max(0.0, math.sin(s * 1.3)) ** 2
                emg.append(tuple(round(1900 + rng.gauss(0, 12 + 260 * grip * k)) for k in (1, 0.6)))
            for i in range(2):
                s = t + i / 100
                grip, turn = max(0.0, math.sin(s * 1.3 - 0.1)) ** 2, math.sin(s * 4)
                fsr.append((round(300 + 1500 * grip + rng.gauss(0, 4)), round(260 + 900 * grip + rng.gauss(0, 4))))
                imu.append((0.0,) * 6 if unplugged else (0.1 * turn + rng.gauss(0, .01), 0.2 * turn + rng.gauss(0, .01), 0.97 + rng.gauss(0, .01),
                                                         90 * turn + rng.gauss(0, 1), 20 * turn + rng.gauss(0, 1), rng.gauss(0, 1)))
            data = Data(1, session, seq, index, late, 0, 0, 0,
                        [Samples(0, [True] * 20, emg), Samples(1, [True] * 2, fsr), Samples(2, [not unplugged] * 2, imu)])
            seq += 1
            index += 1
            if not (self.faults and 5 <= t % 20 < 6 and rng.random() < 0.1):
                yield t, encode(data)

    def run(self, hub):
        start = time.monotonic()
        for t, raw in self.packets():
            time.sleep(max(0.0, start + t - time.monotonic()))
            hub.feed("1 (demo)", self, decode(raw))
