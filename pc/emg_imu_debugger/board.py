"""What the PC knows about each board: recent samples, health, and the recording."""

import csv
import json
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from .packets import Info

RECENT_S = 5            # "now" in the health table and in the advice
SILENT_S = 2


class Recorder:
    """One folder per recording: a CSV per sensor, status.csv and info.json. Empty cells were not readable."""

    def __init__(self, root, info):
        root = Path(root)
        base = f"{datetime.now():%Y-%m-%d_%H-%M-%S}_board{info.device}"
        for n in range(1, 1000):
            self.folder = root / (base if n == 1 else f"{base}_{n}")
            try:
                self.folder.mkdir(parents=True)
                break
            except FileExistsError:
                continue
        self.info, self.rows, self.flushed = info, 0, time.monotonic()
        self.files, self.sheets = [], []
        for i, s in enumerate(info.sensors):
            # the name comes from the network: keep only characters that are safe in a file name
            self.sheets.append(self._open(f"{i}_{re.sub(r'[^0-9A-Za-z_-]', '_', s.name)}.csv", ["time_ms", "ok", *s.labels]))
        self.status = self._open("status.csv", ["time_ms", "late", "skipped", "dropped", "unsent", "lost"])
        (self.folder / "info.json").write_text(json.dumps({
            "started": datetime.now().astimezone().isoformat(), "board": info.device, "session": info.session,
            "tick_us": info.tick_us, "sensors": [vars(s) for s in info.sensors]}, indent=2, ensure_ascii=False), encoding="utf-8")

    def _open(self, name, header):
        f = open(self.folder / name, "w", newline="", encoding="utf-8")
        self.files.append(f)
        sheet = csv.writer(f)
        sheet.writerow(header)
        return sheet

    def write(self, data, lost):
        ms = self.info.tick_us / 1000
        start = data.index * self.info.frame_ticks
        for sensor, samples, sheet in zip(self.info.sensors, data.sensors, self.sheets):
            for i, (ok, row) in enumerate(zip(samples.ok, samples.rows)):
                t = round((start + samples.first + i * sensor.every) * ms, 3)
                sheet.writerow([t, int(ok), *([f"{v:.7g}" for v in row] if ok else [""] * len(row))])
                self.rows += 1
        self.status.writerow([round(start * ms, 3), data.late, data.skipped, data.dropped, data.unsent, lost])
        if time.monotonic() - self.flushed > 1:         # lose at most a second if the PC stops
            self.flushed = time.monotonic()
            for f in self.files:
                f.flush()

    def close(self):
        for f in self.files:
            f.close()


class Board:
    COUNTERS = ("packets", "lost", "damaged", "late", "skipped", "dropped", "unsent")

    def __init__(self, key, source, record_root):
        self.key, self.source, self.record_root = key, source, record_root
        self.info = None
        self.session = None
        self.recorder, self.record_error = None, ""
        self.want_record = False
        self.frames = deque(maxlen=600)     # (number, Data)
        self.number = 0                     # frames received so far
        self._new_session(None)

    def _new_session(self, session):
        self.stop_files()
        self.session, self.info, self.seq = session, None, None
        self.packets = self.lost = 0
        self.last = None
        self.failing = {}                   # sensor id -> samples in a row that could not be read
        self.history = deque()              # (time, counters)
        self.frames.clear()

    def feed(self, packet, now):
        self.heard = now
        if packet.session != self.session:  # the board restarted
            self._new_session(packet.session)
        if self.seq is not None:
            step = (packet.seq - self.seq) & 0xFFFFFFFF
            if step == 0 or step > 1 << 31:
                return                      # a copy, or overtaken by a newer packet
            self.lost += step - 1
        self.seq = packet.seq
        self.packets += 1

        if isinstance(packet, Info):
            if self.info is None:
                self.info = packet
                if self.want_record:
                    self.start_files()
            return
        self.last = packet
        for i, samples in enumerate(packet.sensors):
            for ok in samples.ok:
                self.failing[i] = 0 if ok else self.failing.get(i, 0) + 1
        self.history.append((now, self.counters()))
        while now - self.history[0][0] > RECENT_S and len(self.history) > 1:
            self.history.popleft()
        if self.info is None or len(self.info.sensors) != len(packet.sensors):
            return
        self.number += 1
        self.frames.append((self.number, packet))
        if self.recorder:
            try:
                self.recorder.write(packet, self.lost)
            except OSError as e:
                self.record_error, self.want_record = f"Recording stopped: {e}", False
                self.stop_files()

    def counters(self):
        d = self.last
        return {"packets": self.packets, "lost": self.lost, "damaged": self.source.damaged,
                "late": d.late if d else 0, "skipped": d.skipped if d else 0,
                "dropped": d.dropped if d else 0, "unsent": d.unsent if d else 0}

    def recent(self):
        """How much each counter grew in the last RECENT_S seconds."""
        now = self.counters()
        before = self.history[0][1] if self.history else now
        return {k: now[k] - before[k] for k in self.COUNTERS}

    def advice(self, now):
        """What looks wrong, and where to look first. Empty when all is well."""
        if now - self.heard > SILENT_S:
            return ["No packets are arriving. Check the board's power, and the cable or Wi-Fi."]
        if self.info is None:
            return ["Waiting for the board to describe its sensors."]
        out, new = [], self.recent()
        for i, s in enumerate(self.info.sensors):
            if self.failing.get(i, 0) * s.every * self.info.tick_us >= 100_000:   # for 0.1 s
                out.append(f"{s.name} cannot be read. Check its wiring and power.")
        if new["skipped"]:
            out.append("The board missed samples: something kept it busy for more than 5 ms. A sensor that reconnects does this.")
        elif new["late"] > 0.01 * RECENT_S * 1e6 / self.info.tick_us:
            out.append("More than 1% of the samples were late. Look for a sensor that is slow to read.")
        if new["dropped"] or new["unsent"]:
            out.append("The board cannot send fast enough. Raise the USB baud rate, or check the Wi-Fi signal.")
        if new["damaged"]:
            out.append("Damaged packets arrived. Check the USB cable and the baud rate.")
        elif new["lost"]:
            out.append("Packets were lost on the way. Check the Wi-Fi signal or the USB cable.")
        return out

    def start_files(self):
        try:
            self.recorder = Recorder(self.record_root, self.info)
            self.record_error = ""
        except OSError as e:
            self.record_error, self.want_record = f"Cannot record: {e}", False

    def stop_files(self):
        if self.recorder:
            try:
                self.recorder.close()
            except OSError as e:
                self.record_error = f"Recording may be incomplete: {e}"
            self.saved = str(self.recorder.folder.resolve())
        self.recorder = None

    saved = ""


class Hub:
    """All boards. The source thread feeds it, the web server reads it; both hold the lock."""

    def __init__(self, record_root="recordings", record_all=False):
        self.lock = threading.Lock()
        self.boards = {}
        self.record_root, self.record_all = record_root, record_all
        self.message = "Waiting for a board."

    def feed(self, key, source, packet):
        with self.lock:
            if key not in self.boards:
                board = self.boards[key] = Board(key, source, self.record_root)
                board.want_record = self.record_all
            self.boards[key].feed(packet, time.monotonic())

    def record(self, key, on):
        with self.lock:
            board = self.boards.get(key)
            if board is None:
                return False
            board.want_record = on
            if on and board.recorder is None and board.info:
                board.start_files()
            elif not on:
                board.stop_files()
            return True

    def close(self):
        with self.lock:
            for board in self.boards.values():
                board.want_record = False
                board.stop_files()
