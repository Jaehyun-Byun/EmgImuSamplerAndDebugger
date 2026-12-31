"""The web page and its live data. Only this computer can open it."""

import json
import math
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PAGE = Path(__file__).with_name("viewer.html")


def snapshot(hub, key, after):
    """State of all boards plus the frames of one board that are newer than `after`."""
    now = time.monotonic()
    with hub.lock:
        board = hub.boards.get(key) or next(iter(hub.boards.values()), None)
        out = {"boards": list(hub.boards), "message": hub.message, "board": None}
        if board is None:
            return out, after
        out.update(board=board.key, session=board.session, total=board.counters(), recent=board.recent(), advice=board.advice(now),
                   recording=board.recorder is not None, rows=board.recorder.rows if board.recorder else 0,
                   folder=str(board.recorder.folder.resolve()) if board.recorder else board.saved, record_error=board.record_error)
        if board.info:
            out["info"] = {"tick_us": board.info.tick_us, "frame_ticks": board.info.frame_ticks, "sensors": [vars(s) for s in board.info.sensors]}
            frames = [f for n, f in board.frames if n > after]
        else:
            frames = []
        after = board.number
    out["frames"] = [{"index": f.index, "sensors": [
        [s.first, [[v if ok and math.isfinite(v) else None for v in row] for ok, row in zip(s.ok, s.rows)]] for s in f.sensors]} for f in frames]
    return out, after


def make_server(hub, port):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *args):
            pass

        def allowed(self):
            """Refuse other web pages that try to reach this server through the browser."""
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            return host.rsplit(":", 1)[0] in ("127.0.0.1", "localhost") and origin in (None, f"http://{host}")

        def reply(self, code, body=b"", kind="text/plain"):
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            if not self.allowed():
                return self.reply(403)
            if url.path == "/":
                return self.reply(200, PAGE.read_bytes(), "text/html")
            if url.path != "/events":
                return self.reply(404)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            key, after = parse_qs(url.query).get("board", [""])[0], 0
            try:
                while True:
                    state, after = snapshot(hub, key, after)
                    key = key or state["board"] or ""
                    self.wfile.write(b"data: " + json.dumps(state).encode() + b"\n\n")
                    time.sleep(0.05)
            except OSError:
                pass                        # the page was closed

        def do_POST(self):
            if not self.allowed():
                return self.reply(403)
            if self.path != "/record":
                return self.reply(404)
            try:
                ask = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 10_000)))
                done = hub.record(ask["board"], bool(ask["on"]))
            except (ValueError, KeyError, TypeError):
                return self.reply(400)
            self.reply(200 if done else 404)

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False         # on Windows, reuse would let two viewers share a port

    try:
        return Server(("127.0.0.1", port), Handler)
    except OSError:
        return Server(("127.0.0.1", 0), Handler)    # the port is taken: use any free one
