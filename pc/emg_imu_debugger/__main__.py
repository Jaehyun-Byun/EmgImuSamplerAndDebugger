"""Command line: emg-imu-debugger --help"""

import argparse
import threading
import time
import webbrowser

from .board import Hub
from .server import make_server, snapshot
from .sources import Demo, Usb, Wifi


def line(hub, key):
    """One line of text about a board, for use without the browser."""
    state, _ = snapshot(hub, key, 1 << 62)
    total = "  ".join(f"{k} {v}" for k, v in state["total"].items())
    return f"[{key}] {total}  | {' '.join(state['advice']) or 'all good'}"


def main(argv=None):
    p = argparse.ArgumentParser(prog="emg-imu-debugger", description="Live graphs, sampling health and CSV recording for "
                                "EmgImuSamplerAndDebugger boards. Without options it looks for boards on the Wi-Fi network.")
    where = p.add_mutually_exclusive_group()
    where.add_argument("--usb", nargs="?", const="", metavar="PORT", help="read from a USB cable, e.g. COM3 or /dev/ttyUSB0 (found by itself if left out)")
    where.add_argument("--board", metavar="IP", help="read from the board at this Wi-Fi address")
    where.add_argument("--demo", action="store_true", help="show a made-up board")
    p.add_argument("--baud", type=int, default=921600, help="USB speed, the same as in Serial.begin() (default 921600)")
    p.add_argument("--record", action="store_true", help="record every board from the start")
    p.add_argument("--folder", default="recordings", help="where recordings go (default ./recordings)")
    p.add_argument("--seconds", type=float, help="stop after this many seconds")
    p.add_argument("--no-browser", action="store_true", help="print the health in the terminal instead of opening the page")
    p.add_argument("--port", type=int, default=8765, help="port of the web page (default 8765)")
    a = p.parse_args(argv)

    hub = Hub(a.folder, a.record)
    source = Demo() if a.demo else Usb(a.usb or None, a.baud) if a.usb is not None else Wifi(a.board)
    threading.Thread(target=source.run, args=(hub,), daemon=True).start()
    if not a.no_browser:
        server = make_server(hub, a.port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"
        print(f"{url}   (Ctrl+C to stop)", flush=True)
        webbrowser.open(url)

    end = time.monotonic() + a.seconds if a.seconds else float("inf")
    try:
        while time.monotonic() < end:
            time.sleep(max(0.0, min(1.0, end - time.monotonic())))
            if a.no_browser:
                for text in [line(hub, k) for k in list(hub.boards)] or [hub.message]:
                    print(text, flush=True)
    except KeyboardInterrupt:
        pass
    hub.close()
    for board in hub.boards.values():
        if board.saved:
            print(f"saved: {board.saved}")
    return 0 if hub.boards else 1


if __name__ == "__main__":
    raise SystemExit(main())
