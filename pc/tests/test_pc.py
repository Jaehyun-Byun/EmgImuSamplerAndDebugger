"""Tests of the PC program with a made-up board. Run in the pc folder:  uv run python -m unittest discover tests"""

import csv
import http.client
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

from emg_imu_debugger.board import Board, Hub
from emg_imu_debugger.packets import Data, Info, PacketError, Samples, Sensor, Stream, decode, encode
from emg_imu_debugger.server import make_server
from emg_imu_debugger.sources import HELLO, Demo, Wifi

SENSORS = [Sensor("EMG", 1000, 1, 100, True, 1, ["ch1"]), Sensor("IMU/../x", 100, 10, 400, True, 2, ["ax", "ay"])]


class Source:
    damaged = 0


def info(seq, session=7):
    return Info(1, session, seq, 1000, 20, SENSORS)


def data(seq, index, session=7, imu_ok=True, **counters):
    c = {"late": 0, "skipped": 0, "dropped": 0, "unsent": 0, **counters}
    return Data(1, session, seq, index, c["late"], c["skipped"], c["dropped"], c["unsent"],
                [Samples(0, [True] * 20, [(float(index * 20 + i),) for i in range(20)]), Samples(3, [imu_ok] * 2, [(1.5, -2.5), (2.5, -3.5)])])


def rows(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.reader(f))


class Packets(unittest.TestCase):
    def test_round_trip(self):
        for p in (info(0), data(1, 5, imu_ok=False, late=3)):
            self.assertEqual(decode(encode(p)), p)

    def test_every_flipped_byte_is_refused(self):
        raw = encode(data(1, 5))
        for i in range(len(raw)):
            with self.assertRaises(PacketError):
                decode(raw[:i] + bytes([raw[i] ^ 0x10]) + raw[i + 1:])

    def test_stream_with_text_splits_and_damage(self):
        good = [encode(data(i, i)) for i in range(30)]
        raw = b"boot text ED\x01 EDED\r\n"
        for i, p in enumerate(good):
            if i == 10:
                p = p[:50] + p[51:]                         # a byte is missing
            if i == 20:
                p = p[:50] + bytes([p[50] ^ 1]) + p[51:]    # a byte is wrong
            raw += p + (b"some text\n" if i % 3 == 0 else b"")
        for size in (1, 7, 4096):
            stream, seen = Stream(), []
            for k in range(0, len(raw), size):
                seen += stream.feed(raw[k:k + size])
            self.assertEqual([p.seq for p in seen], [i for i in range(30) if i not in (10, 20)])
            self.assertEqual(stream.damaged, 2)


class Boards(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.board = Board("1", Source(), self.dir.name)

    def feed(self, *packets, now=0.0):
        for p in packets:
            self.board.feed(p, now)

    def test_lost_and_out_of_order(self):
        self.feed(info(0), data(1, 0), data(4, 3), data(3, 2), data(4, 3), data(5, 4))
        self.assertEqual((self.board.lost, len(self.board.frames)), (2, 3))

    def test_counter_wraps(self):
        self.feed(info(2**32 - 1), data(0, 0))
        self.assertEqual(self.board.lost, 0)

    def test_advice(self):
        self.feed(info(0), data(1, 0))
        self.assertEqual(self.board.advice(0), [])
        self.assertIn("No packets", self.board.advice(3)[0])
        cases = [({"imu_ok": False}, "cannot be read"), ({"skipped": 9}, "missed samples"), ({"late": 90}, "were late"), ({"dropped": 1}, "fast enough")]
        for change, text in cases:
            board = self.board = Board("1", Source(), self.dir.name)
            self.feed(info(0), data(1, 0))
            for i in range(6):
                self.feed(data(2 + i, 1 + i, **change))
            self.assertEqual([text in a for a in board.advice(0)], [True], change)

    def test_recording(self):
        self.board.want_record = True
        self.feed(info(0), data(1, 0), data(2, 1, imu_ok=False), data(4, 3))
        self.feed(info(0, session=8), data(1, 0, session=8))        # the board restarts
        self.board.stop_files()
        first, second = sorted(Path(self.dir.name).iterdir(), key=lambda p: len(rows(p / "0_EMG.csv")), reverse=True)
        emg, imu, status = rows(first / "0_EMG.csv"), rows(first / "1_IMU____x.csv"), rows(first / "status.csv")
        self.assertEqual(emg[0], ["time_ms", "ok", "ch1"])
        self.assertEqual([float(r[0]) for r in emg[1:]], [*range(40), *range(60, 80)])      # frame 2 is missing, times stay right
        self.assertTrue(all(float(r[0]) == float(r[2]) for r in emg[1:]))
        self.assertEqual(imu[:4], [["time_ms", "ok", "ax", "ay"], ["3.0", "1", "1.5", "-2.5"], ["13.0", "1", "2.5", "-3.5"], ["23.0", "0", "", ""]])
        self.assertEqual(status[-1], ["60.0", "0", "0", "0", "0", "1"])
        self.assertEqual(len(rows(second / "0_EMG.csv")), 21)
        self.assertEqual(json.loads((first / "info.json").read_text(encoding="utf-8"))["session"], 7)


class Live(unittest.TestCase):
    def test_wifi_with_a_board_that_answers(self):
        board = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(board.close)
        board.bind(("127.0.0.1", 0))
        board.settimeout(5)
        hub = Hub()
        threading.Thread(target=Wifi("127.0.0.1", board.getsockname()[1]).run, args=(hub,), daemon=True).start()
        hello, pc = board.recvfrom(100)
        self.assertEqual(hello, HELLO)
        for p in (info(0), data(1, 0), data(2, 1)):
            board.sendto(encode(p), pc)
        board.sendto(b"ED\x01 broken", pc)
        self.wait(lambda: hub.boards and hub.boards["1 at 127.0.0.1"].number == 2 and hub.boards["1 at 127.0.0.1"].source.damaged == 1)

    def test_page_live_data_and_record_button(self):
        with tempfile.TemporaryDirectory() as d:
            hub = Hub(d)
            threading.Thread(target=Demo(faults=False).run, args=(hub,), daemon=True).start()
            server = make_server(hub, 0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.wait(lambda: hub.boards)

            def ask(method, path, body=None, **headers):
                c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
                c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
                return c.getresponse()

            self.assertIn(b"EMG IMU debugger", ask("GET", "/").read())
            events, count = ask("GET", "/events"), 0
            while count < 25:
                line = events.fp.readline()
                if line.startswith(b"data: "):
                    count += len(json.loads(line[6:]).get("frames", []))
            start = json.dumps({"board": "1 (demo)", "on": True})
            self.assertEqual(ask("POST", "/record", start, Origin="http://evil.example").status, 403)
            self.assertEqual(ask("GET", "/", Host="evil.example").status, 403)
            self.assertEqual(ask("POST", "/record", "nonsense").status, 400)
            self.assertFalse(any(Path(d).iterdir()))
            self.assertEqual(ask("POST", "/record", start).status, 200)
            time.sleep(0.5)
            self.assertEqual(ask("POST", "/record", json.dumps({"board": "1 (demo)", "on": False})).status, 200)
            folder, = Path(d).iterdir()
            self.assertGreater(len(rows(folder / "0_EMG.csv")), 200)
            server.shutdown()
            server.server_close()

    def wait(self, ready):
        end = time.monotonic() + 5
        while not ready():
            self.assertLess(time.monotonic(), end, "took too long")
            time.sleep(0.02)


if __name__ == "__main__":
    unittest.main()
