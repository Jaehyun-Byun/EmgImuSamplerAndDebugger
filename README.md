# EmgImuSamplerAndDebugger

**Sample mixed-rate sensors on time, and see what went wrong, over Wi-Fi or USB.**

An ESP32 (Arduino) library with a PC viewer. Made for EMG and IMU, works with any sensor. [한국어](README.ko.md)

![The viewer with a made-up board: graphs with gaps where packets were lost](docs/viewer.png)

*The viewer in demo mode. The signals are made up.*

## Why

Reading a slow sensor takes time. An IMU read can take longer than the 1 ms between two EMG samples, so the EMG sample comes late, and the graph does not show it. This library

- **keeps fast sensors on time.** It measures how long each sensor takes to read and spreads the slow ones over different ticks.
- **tells you when something went wrong, and where.** Late, skipped, unreadable and lost samples are counted and sent along with the data.
- **needs no change on the PC when you change sensors.** The board describes its own sensors.

## Quick start

Try the viewer without a board (needs [uv](https://docs.astral.sh/uv/)):

```bash
uvx --from "git+https://github.com/Jaehyun-Byun/EmgImuSamplerAndDebugger#subdirectory=pc" emg-imu-debugger --demo
```

On the board: download this repository as a ZIP, then in the Arduino IDE choose *Sketch > Include Library > Add .ZIP Library*.

```cpp
#include <EmgImuSamplerAndDebugger.h>

AnalogPins    emg({39, 36});   // pins
Mpu6050Sensor imu(19, 23);     // SDA, SCL

EmgImuSamplerAndDebugger sampler;
UsbLink      usb(Serial);
PacketSender sender(sampler, usb);

void setup() {
  Serial.begin(921600);
  sampler.add("EMG", emg, 1000);   // name, sensor, reads per second
  sampler.add("IMU", imu, 100);    // to remove a sensor, delete its line
  if (!sampler.start()) Serial.println(sampler.error());
}

void loop() {
  sender.update();
  delay(1);
}
```

Then run the same command with `--usb` instead of `--demo`. For Wi-Fi see the `WifiDebug` example, and run the command without options.

## Add your own sensor

Write two functions: prepare and read.

```cpp
class ChipTemperature : public SampledSensor {
 public:
  ChipTemperature() : SampledSensor(1) {}      // number of values per read
  bool begin() override { return true; }       // prepare
  bool read(float* out) override {             // read; return false if it failed
    out[0] = temperatureRead();
    return true;
  }
};
```

## What the viewer shows

| Counter | Meaning | Look at |
|---|---|---|
| Lost | sent by the board, never arrived | Wi-Fi signal, cable |
| Damaged | arrived with a wrong check value, thrown away | cable, baud rate |
| Late | taken more than 0.4 ms late | a sensor that is slow to read |
| Skipped | not taken, the board was busy for more than 5 ms | a sensor that is reconnecting |
| Dropped | thrown away on the board, sending was too slow | baud rate, Wi-Fi signal |
| Unsent | the board failed to send | Wi-Fi signal |

**Record CSV** writes one file per sensor plus `status.csv` with the counters. Samples that could not be read have `ok` = 0 and empty cells. Lost packets leave a gap in `time_ms`.

Without a browser: `emg-imu-debugger --usb --no-browser --record --seconds 10`. All options: `--help`.

To use the samples on the board, or in your own PC program, see the `CustomSensor` example and [docs/packet-format.md](docs/packet-format.md).

## Limits

- Dual-core ESP32 only. One core does nothing but sampling.
- The fastest sensor can run at 1 to 1000 Hz. The other rates must divide it (1000 and 100 work, 1000 and 300 do not).
- At most 8 sensors, 128 values per frame. One sensor is read within one tick, so split a sensor with many pins in two.
- Samples can still be lost. The library reduces that and tells you when it happens.
- Wi-Fi packets are not encrypted, and any computer on the same network can ask for them.
- **Not yet tested on a real board.** So far: the examples compile for the ESP32, and the unchanged library code passes its tests on a PC with an imitated clock and imitated sensors.

## Tests

```bash
uv run --no-project --with ziglang python test/run.py              # library code and packets
cd pc && uv run python -m unittest discover tests                  # PC program
```
