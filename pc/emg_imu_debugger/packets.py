"""Decode the packets sent by the board. Format: docs/packet-format.md"""

import binascii
import struct
from dataclasses import dataclass, field

VERSION = 1
INFO, DATA = 0, 1
HEADER = struct.Struct("<2sBBBBHII")        # magic, version, type, device, reserved, length, session, seq
INFO_HEAD = struct.Struct("<IHH")           # tick_us, frame_ticks, sensors
INFO_SENSOR = struct.Struct("<HHIBBBB")     # hz, every, read_us, ready, channels, name length, labels length
DATA_HEAD = struct.Struct("<IIIIII")        # frame index, late, skipped, dropped, unsent, sensors
DATA_SENSOR = struct.Struct("<HBBI")        # first tick, count, channels, ok bits
MAX_LENGTH = 1024


class PacketError(ValueError):
    pass


@dataclass
class Sensor:
    name: str
    hz: int
    every: int          # read every this many ticks
    read_us: int        # measured time of one read
    ready: bool         # did it answer when the board started
    channels: int
    labels: list


@dataclass
class Info:
    """Which sensors the board has. Sent once a second."""
    device: int
    session: int        # random, new every time the board starts
    seq: int
    tick_us: int
    frame_ticks: int
    sensors: list = field(default_factory=list)


@dataclass
class Samples:
    """One sensor's samples in one frame."""
    first: int          # tick of the first sample, counted from the start of the frame
    ok: list            # False: the board could not read this sample
    rows: list          # one tuple of channel values per sample


@dataclass
class Data:
    """One frame. The counters count from the start of the board."""
    device: int
    session: int
    seq: int
    index: int          # frame number
    late: int           # ticks that started more than 0.4 ms late
    skipped: int        # ticks not sampled because they were too late
    dropped: int        # frames thrown away because sending was too slow
    unsent: int         # packets the board failed to send
    sensors: list = field(default_factory=list)


def crc(data):
    return binascii.crc_hqx(data, 0xFFFF)   # CRC-16/CCITT-FALSE


def decode(packet):
    """bytes of one whole packet -> Info or Data. Raises PacketError if it is damaged."""
    try:
        magic, version, kind, device, _, length, session, seq = HEADER.unpack_from(packet)
        if magic != b"ED" or version != VERSION or length != len(packet):
            raise PacketError("not a packet of this version")
        if crc(packet[:-2]) != int.from_bytes(packet[-2:], "little"):
            raise PacketError("damaged packet")
        at, end = HEADER.size, length - 2
        if kind == INFO:
            tick_us, frame_ticks, n = INFO_HEAD.unpack_from(packet, at)
            at += INFO_HEAD.size
            info = Info(device, session, seq, tick_us, frame_ticks)
            for _ in range(n):
                hz, every, read_us, ready, channels, name_len, labels_len = INFO_SENSOR.unpack_from(packet, at)
                at += INFO_SENSOR.size
                name = packet[at:at + name_len].decode("utf-8", "replace")
                labels = packet[at + name_len:at + name_len + labels_len].decode("utf-8", "replace")
                at += name_len + labels_len
                given = labels.split(",") if labels else []
                labels = [given[c] if c < len(given) else f"ch{c + 1}" for c in range(channels)]
                info.sensors.append(Sensor(name, hz, every, read_us, bool(ready), channels, labels))
            result = info
        elif kind == DATA:
            index, late, skipped, dropped, unsent, n = DATA_HEAD.unpack_from(packet, at)
            at += DATA_HEAD.size
            result = Data(device, session, seq, index, late, skipped, dropped, unsent)
            heads = [DATA_SENSOR.unpack_from(packet, at + i * DATA_SENSOR.size) for i in range(n)]
            at += n * DATA_SENSOR.size
            for first, count, channels, ok_bits in heads:
                values = struct.unpack_from(f"<{count * channels}f", packet, at)
                at += 4 * count * channels
                result.sensors.append(Samples(first, [bool(ok_bits >> i & 1) for i in range(count)],
                                              [values[i * channels:(i + 1) * channels] for i in range(count)]))
        else:
            raise PacketError("unknown packet type")
    except struct.error as e:
        raise PacketError("packet too short") from e
    if at != end:
        raise PacketError("wrong packet length")
    return result


class Stream:
    """Finds packets in a stream of bytes (USB serial), also between lines of text."""

    def __init__(self):
        self.buffer = bytearray()
        self.damaged = 0        # packets thrown away because their check value was wrong

    def feed(self, data):
        self.buffer += data
        found = []
        while True:
            at = self.buffer.find(b"ED" + bytes([VERSION]))
            if at < 0:
                del self.buffer[:-2]        # the start of a packet may be split over two reads
                return found
            del self.buffer[:at]
            if len(self.buffer) < HEADER.size:
                return found
            _, _, kind, _, _, length, _, _ = HEADER.unpack_from(self.buffer)
            if kind not in (INFO, DATA) or not HEADER.size + 2 <= length <= MAX_LENGTH:
                del self.buffer[:1]
                continue
            if len(self.buffer) < length:
                return found
            try:
                found.append(decode(bytes(self.buffer[:length])))
                del self.buffer[:length]
            except PacketError:
                self.damaged += 1
                del self.buffer[:1]         # a good packet may start inside the damaged one


def encode(packet):
    """Info or Data -> bytes. The board does this in C++; here it serves the demo and the tests."""
    if isinstance(packet, Info):
        body = INFO_HEAD.pack(packet.tick_us, packet.frame_ticks, len(packet.sensors))
        for s in packet.sensors:
            name, labels = s.name.encode(), ",".join(s.labels).encode()
            body += INFO_SENSOR.pack(s.hz, s.every, s.read_us, s.ready, s.channels, len(name), len(labels)) + name + labels
        kind = INFO
    else:
        body = DATA_HEAD.pack(packet.index, packet.late, packet.skipped, packet.dropped, packet.unsent, len(packet.sensors))
        for s in packet.sensors:
            channels = len(s.rows[0]) if s.rows else 0
            body += DATA_SENSOR.pack(s.first, len(s.rows), channels, sum(ok << i for i, ok in enumerate(s.ok)))
        for s in packet.sensors:
            for row in s.rows:
                body += struct.pack(f"<{len(row)}f", *row)
        kind = DATA
    head = HEADER.pack(b"ED", VERSION, kind, packet.device, 0, HEADER.size + len(body) + 2, packet.session, packet.seq)
    return head + body + crc(head + body).to_bytes(2, "little")
