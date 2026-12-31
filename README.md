# EmgImuSamplerAndDebugger

**Sample multi-rate sensors (1 kHz EMG, 100 Hz IMU, FSR...) on time over Wi-Fi or USB, and also check on your PC what is going wrong.**

This open-source ESP32 (Arduino) library was made for EMG and IMU sensors, and works with any sensor your ESP32 can read. [한국어](README.ko.md)

![PC viewer in demo mode](docs/viewer.png)

## Multi-rate sensors on one timeline

Each signal changes at its own speed, so each sensor needs its own sampling rate.

| Sensor | Signal | Rate | Interval |
|---|---|---|---|
| EMG | electrical activity of a muscle | 1000 Hz | 1 ms |
| FSR | pressure | 100 Hz | 10 ms |
| IMU | acceleration and rotation | 100 Hz | 10 ms |

To use them together, for example to compare muscle activity with the movement at that moment, every sample needs a place on the same timeline. But reading a slow sensor takes time, and if the reads pile up, the next EMG sample is late.

This library measures how long each sensor takes to read and spreads the slow ones over different 1 ms ticks, for example:

| Tick | 0 | 1 | 2 | 3 to 9 |
|---|---|---|---|---|
| Read | EMG, IMU | EMG, FSR 1-2 | EMG, FSR 3-4 | EMG |

## What the packets tell you

Every 20 ms the board sends one packet with the samples and the state of the sampling. The viewer uses it to show where a problem is:

| In the packet | Problem it reveals | Shown as | Check first |
|---|---|---|---|
| read result of every sample | a sensor does not answer | *cannot be read* | wiring, power |
| late count | samples taken more than 0.4 ms late | Late | a sensor that is slow to read |
| skipped count | samples missed, the board was busy for over 5 ms | Skipped | a sensor that is reconnecting |
| dropped and unsent counts | the board cannot send fast enough | Dropped, Unsent | baud rate, Wi-Fi signal |
| sequence number | packets lost on the way | Lost | Wi-Fi signal, cable |
| check value (CRC) | packets damaged on the way | Damaged | cable, baud rate |

The board also sends the names, rates and channels of its sensors, so the PC program needs no change when you change sensors. Format: [docs/packet-format.md](docs/packet-format.md)

## How to use

**1. Install.** Download this repository as a ZIP. In the Arduino IDE: *Sketch > Include Library > Add .ZIP Library*. On the PC, install [uv](https://docs.astral.sh/uv/).

**2. Upload a sketch.** Add one line per sensor. To remove a sensor, delete its line.

```cpp
#include <EmgImuSamplerAndDebugger.h>

AnalogPins    emg({39, 36});   // pins
Mpu6050Sensor imu(19, 23);     // SDA, SCL

EmgImuSamplerAndDebugger sampler;
UsbLink      usb(Serial);
PacketSender sender(sampler, usb);

void setup() {
  Serial.begin(921600);
  sampler.add("EMG", emg, 1000);   // name, sensor, rate in Hz
  sampler.add("IMU", imu, 100);
  if (!sampler.start()) Serial.println(sampler.error());
}

void loop() {
  sender.update();
  delay(1);
}
```

**3. Open the viewer.** It shows live graphs and the problems above, and **Record CSV** saves one file per sensor.

```bash
uvx --from "git+https://github.com/Jaehyun-Byun/EmgImuSamplerAndDebugger#subdirectory=pc" emg-imu-debugger --usb
```

Without a board, use `--demo` instead of `--usb`. All options: `--help`.

**Use Wi-Fi.** Replace the USB lines, and start the viewer without `--usb`. The PC and the board find each other on the same network.

```cpp
#include <WifiLink.h>
WifiLink     wifi;
PacketSender sender(sampler, wifi);
// in setup():
wifi.begin("network name", "password");
```

**Add another kind of sensor.** Write two functions, then `add()` it like the others.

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

**Settings**

| Setting | Where |
|---|---|
| USB speed | `Serial.begin(921600)` and `--baud 921600`, the same on both sides |
| IMU bus speed (default 400 kHz) | `Mpu6050Sensor imu(19, 23, 100000)` |
| Reads thrown away after switching pins (default 1) | `AnalogPins emg({39, 36}, 0)` |
| Number of the board, when you use several | `PacketSender sender(sampler, wifi, 2)` |
| Frames kept while sending is slow (default 16, 0.32 s) | `EmgImuSamplerAndDebugger::Options o; o.bufferFrames = 32; sampler.start(o);` |

**Good to know**

- Needs a dual-core ESP32. The fastest sensor runs at up to 1000 Hz, and the other rates must divide its rate (100 works, 300 does not).
- With Wi-Fi on, analog sensors work only on pins 32 to 39. Packets are not encrypted, so use a network you trust.
- Not yet tested on a real board. The examples compile, and the library passes its tests on a PC with an imitated board.
