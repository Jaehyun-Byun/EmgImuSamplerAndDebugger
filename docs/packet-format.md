# Packet format, version 1

Little endian. The same packets travel over USB and Wi-Fi (UDP). A decoder in Python is in [`pc/emg_imu_debugger/packets.py`](../pc/emg_imu_debugger/packets.py).

## Every packet

| Bytes | Type | Content |
|---|---|---|
| 0 | 2 chars | `ED` |
| 2 | u8 | version, 1 |
| 3 | u8 | type: 0 = info, 1 = data |
| 4 | u8 | board number |
| 5 | u8 | 0 |
| 6 | u16 | length of the whole packet |
| 8 | u32 | session: random, new at every start |
| 12 | u32 | sequence number, plus one for every packet. A jump means packets were lost |
| 16 | | body |
| last 2 | u16 | CRC-16/CCITT-FALSE of everything before it |

## Info body (once a second)

`u32` tick length in us, `u16` ticks per frame, `u16` number of sensors, then for each sensor:

`u16` rate in Hz, `u16` read every n ticks, `u32` time of one read in us, `u8` answered at start, `u8` channels, `u8` name length, `u8` labels length, name, labels (separated by commas).

## Data body (one frame, every 20 ms by default)

`u32` frame number, then five counters since start as `u32`: late ticks, skipped ticks, dropped frames, unsent packets, and `u32` number of sensors. Then for each sensor:

`u16` tick of the first sample within the frame, `u8` samples, `u8` channels, `u32` one bit per sample: 1 = read correctly.

Then all values as `f32`: sensor by sensor, sample by sample, channel by channel.

Time of a sample in ticks since start = frame number x ticks per frame + first tick + sample number x n.

## Wi-Fi

The PC sends the text `EISD?` to UDP port 6201 (broadcast or to the board) once a second. The board sends its packets to the address and port the text came from, and stops after 5 s without it.
