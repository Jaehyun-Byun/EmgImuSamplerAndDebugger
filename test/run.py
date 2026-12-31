"""Runs the unchanged library code on the PC to check the timetable and the packets. No board needed.

    uv run --no-project --with ziglang python test/run.py

Only the clock, the pins, I2C and FreeRTOS are imitated. 60 us per pin read is an assumption, not a measurement.
Sensors return the number of the tick at which they were read, so a misplaced sample shows up at once.
The packets the library writes are then decoded by the PC program and compared with the frames.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(ROOT / "pc"))
from emg_imu_debugger.packets import Info, Stream

ARDUINO_H = r"""
#pragma once
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
extern uint64_t T;
uint32_t micros();
inline uint32_t millis() { return (uint32_t)(T / 1000); }
inline void delay(int ms) { T += ms * 1000ull; }
uint16_t analogRead(int pin);
inline void analogReadResolution(int) {}
enum { ADC_11db = 3 };
inline void analogSetAttenuation(int) {}
uint32_t esp_random();
struct Print {
  virtual size_t write(const uint8_t*, size_t n) { return n; }
  void printf(const char* f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); }
};
typedef struct Queue* QueueHandle_t;
typedef void* TaskHandle_t;
enum { pdTRUE = 1, pdPASS = 1 };
void vTaskDelay(int);
QueueHandle_t xQueueCreate(int, size_t);
int xQueueReceive(QueueHandle_t, void*, int);
int xQueueSend(QueueHandle_t, const void*, int);
int xTaskCreatePinnedToCore(void (*)(void*), const char*, int, void*, int, TaskHandle_t*, int);
"""

WIRE_H = r"""
#pragma once
#include "Arduino.h"
struct TwoWire {
  bool begin(int, int, uint32_t) { return true; }
  void end() {}
  void setTimeOut(int) {}
  void beginTransmission(uint8_t) {}
  size_t write(uint8_t) { return 1; }
  uint8_t endTransmission(bool = true) { return 0; }
  size_t requestFrom(int, int n, int) { T += 383; return n; }
  int read() { return 32; }
};
extern TwoWire Wire;
"""

MAIN_CPP = r"""
#include <cmath>
#include <deque>
#include <functional>
#include <string>
#include <vector>
#include "EmgImuSamplerAndDebugger.h"

uint64_t T = 0;
TwoWire Wire;
uint32_t esp_random() { return 0xDEADBEEF; }
struct Done {};
struct Queue { size_t cap, size; std::deque<std::vector<uint8_t>> q; };
static uint64_t t0 = 0, endAt = 0;
static void (*job)(void*) = nullptr; static void* jobArg = nullptr;
static std::function<void()> onIdle;

uint32_t micros() { T++; if (endAt && T > endAt) throw Done{}; return (uint32_t)T; }
static int nowTick(int us = 1000) { if (!endAt) return 0; if (!t0) t0 = T; return (int)((T - t0 + 50) / us); }
uint16_t analogRead(int) { int v = nowTick(); T += 60; return v % 4096; }
void vTaskDelay(int n) { T = (T / 1000 + n) * 1000; if (onIdle) onIdle(); }
QueueHandle_t xQueueCreate(int n, size_t s) { return new Queue{(size_t)n, s, {}}; }
int xQueueReceive(QueueHandle_t h, void* o, int) { if (h->q.empty()) return 0; memcpy(o, h->q.front().data(), h->size); h->q.pop_front(); return 1; }
int xQueueSend(QueueHandle_t h, const void* v, int) { if (h->q.size() >= h->cap) return 0; auto b = (const uint8_t*)v; h->q.emplace_back(b, b + h->size); return 1; }
int xTaskCreatePinnedToCore(void (*f)(void*), const char*, int, void* a, int, TaskHandle_t* h, int) { job = f; jobArg = a; *h = a; return 1; }

struct Probe : SampledSensor {            // returns the number of the tick at which it is read
  int us, tickUs; std::function<bool(int)> hook;
  Probe(int us, int tickUs = 1000) : SampledSensor(1), us(us), tickUs(tickUs) {}
  bool begin() override { return true; }
  bool read(float* out) override { int t = nowTick(tickUs); out[0] = t; T += us; return !(endAt && hook) || hook(t); }
};
struct Dead : Probe { using Probe::Probe; bool begin() override { return false; } };

static std::vector<SampleFrame> run(EmgImuSamplerAndDebugger& s, double seconds, bool drain = true) {
  std::vector<SampleFrame> got; SampleFrame f;
  t0 = 0; endAt = T + (uint64_t)(seconds * 1e6);
  onIdle = [&] { while (drain && s.read(f)) got.push_back(f); };
  try { job(jobArg); } catch (Done&) {}
  endAt = 0; onIdle = nullptr;
  while (s.read(f)) got.push_back(f);
  return got;
}
static int misplaced(const std::vector<SampleFrame>& fs, int id, int modulo = 1 << 30) {   // samples not in their place
  int bad = 0;
  for (auto& f : fs) for (int i = 0; i < f.count(id); i++)
    if (f.ok(id, i) && (int)f.value(id, i) != (int)std::lround(f.timeMs(id, i) * 1000 / f.tickUs) % modulo) bad++;
  return bad;
}
static int total(const std::vector<SampleFrame>& fs, int id, bool okOnly = true) {
  int n = 0; for (auto& f : fs) for (int i = 0; i < f.count(id); i++) n += !okOnly || f.ok(id, i); return n;
}
static int failed = 0;
static void check(const char* name, bool ok, const std::string& info = "") { printf("%s  %s  %s\n", ok ? "ok    " : "FAILED", name, info.c_str()); failed += !ok; }
#define S(x) std::to_string(x)

// Send frames through the library's own PacketSender and write down what they held.
struct File : Print { FILE* f; size_t write(const uint8_t* d, size_t n) override { return fwrite(d, 1, n, f); } };
struct Link : UsbLink { using UsbLink::UsbLink; bool up = true, broken = false; bool ready() override { return up; }
  bool send(const uint8_t* d, size_t n) override { return !broken && UsbLink::send(d, n); } };

static void packets(const char* folder) {
  File port; port.f = fopen((std::string(folder) + "/packets.bin").c_str(), "wb");
  FILE* want = fopen((std::string(folder) + "/frames.txt").c_str(), "w");
  Probe emg(240), temp(100); Mpu6050Sensor imu(19, 23);
  temp.hook = [](int t) { return t < 500 || t >= 900; };
  EmgImuSamplerAndDebugger s; Link link(port); PacketSender sender(s, link, 3);
  s.add("EMG", emg, 1000); s.add("IMU", imu, 100); s.add("A sensor name that is longer than 31 letters", temp, 10); s.start();
  int n = 0;
  for (auto& f : run(s, 3)) {
    T += 20000; n++;
    link.up = n <= 20 || n > 25;                       // nobody listens for five frames
    link.broken = n == 40;                             // one packet cannot be sent
    port.write((const uint8_t*)"some text\r\n", 11);
    if (!sender.send(f)) continue;
    fprintf(want, "%u", (unsigned)f.index);
    for (int id = 0; id < 3; id++) for (int i = 0; i < f.count(id); i++) {
      fprintf(want, " %d:%.3f:%d", id, f.timeMs(id, i), f.ok(id, i));
      for (int c = 0; c < f.parts[id].channels; c++) fprintf(want, ":%.17g", (double)f.value(id, i, c));
    }
    fprintf(want, "\n");
  }
  check("packets: one counted as not sent", sender.failed() == 1);
  fclose(port.f); fclose(want);
}

int main(int, char** argv) {
  Print out;
  T = (1ull << 32) - 3000000;             // the 32-bit clock wraps while running
  {
    AnalogPins emg({39, 36}), a({33, 32}), b({35, 34}); Mpu6050Sensor imu(19, 23);
    EmgImuSamplerAndDebugger s;
    int E = s.add("EMG", emg, 1000), A = s.add("FSR1-2", a, 100), B = s.add("FSR3-4", b, 100), I = s.add("IMU", imu, 100);
    bool ok = s.start(); if (!ok) printf("%s\n", s.error()); s.printSchedule(out);
    auto f = run(s, 10);
    check("EMG, FSR, IMU: every sample in its place", ok && !misplaced(f, E, 4096) && !misplaced(f, A, 4096) && !misplaced(f, B, 4096), "EMG " + S(total(f, E)) + ", IMU " + S(total(f, I)));
    check("EMG, FSR, IMU: none late, skipped or dropped", !s.lateTicks() && !s.skippedTicks() && !s.droppedFrames());
    check("slow sensors are in different ticks", f[0].parts[A].first != f[0].parts[B].first && f[0].parts[A].first != f[0].parts[I].first && f[0].parts[B].first != f[0].parts[I].first);
  }
  {
    Probe emg(240), temp(300); EmgImuSamplerAndDebugger s;
    int E = s.add("EMG", emg, 1000), X = s.add("TEMP", temp, 10); s.start();
    auto f = run(s, 5);
    check("a 10 Hz sensor instead of FSR and IMU", !misplaced(f, E) && !misplaced(f, X) && std::abs(total(f, X) - 50) <= 1, "TEMP " + S(total(f, X)));
  }
  {
    Probe slow(200, 2000), fast(100, 2000); EmgImuSamplerAndDebugger s;
    int L = s.add("SLOW", slow, 50), F = s.add("FAST", fast, 500); s.start();
    auto f = run(s, 5);
    check("fastest sensor 500 Hz, slow one added first", !misplaced(f, F) && !misplaced(f, L) && std::abs(total(f, F) - 2500) <= 20, "FAST " + S(total(f, F)));
  }
  {
    Probe emg(240), imu(383); imu.hook = [](int t) { return t < 1000 || t >= 2000; }; EmgImuSamplerAndDebugger s;
    int E = s.add("EMG", emg, 1000), I = s.add("IMU", imu, 100); s.start();
    auto f = run(s, 4);
    check("one sensor fails for 1 s: only its samples are marked", total(f, I, false) - total(f, I) == 100 && total(f, E) == total(f, E, false) && !s.lateTicks());
  }
  {
    Probe emg(240), imu(383); bool once = false; imu.hook = [&](int t) { if (t > 1000 && !once) { once = true; T += 50000; } return true; }; EmgImuSamplerAndDebugger s;
    int E = s.add("EMG", emg, 1000), I = s.add("IMU", imu, 100); s.start();
    auto f = run(s, 3);
    int hole = total(f, E, false) - total(f, E), lostFrames = 0;
    for (size_t k = 1; k < f.size(); k++) lostFrames += f[k].index - f[k - 1].index - 1;
    check("50 ms stall: later samples still in place", !misplaced(f, E) && !misplaced(f, I));
    check("50 ms stall: missing ticks equal the count", (int)s.skippedTicks() == hole + lostFrames * 20 && s.skippedTicks() >= 49, "skipped " + S(s.skippedTicks()));
  }
  {
    Probe emg(240); EmgImuSamplerAndDebugger s; int E = s.add("EMG", emg, 1000); s.start();
    auto f = run(s, 2.005, false);
    check("frames not taken: oldest dropped and counted", f.size() == 16 && f.back().index - f.front().index == 15 && s.droppedFrames() == f.front().index && !misplaced(f, E), "dropped " + S(s.droppedFrames()));
  }
  {
    Probe emg(240); Dead imu(383); EmgImuSamplerAndDebugger s; s.add("EMG", emg, 1000); int I = s.add("IMU", imu, 100);
    check("starts although one sensor does not answer", s.start() && !s.sensor(I).ready && s.sensor(0).ready);
  }
  auto refused = [](const char* name, std::function<void(EmgImuSamplerAndDebugger&)> set) {
    EmgImuSamplerAndDebugger s; set(s); bool ok = !s.start(); check(name, ok && s.error()[0], s.error());
  };
  static Probe p(240), big(950), wide(100);
  refused("refused: no sensors", [](auto&) {});
  refused("refused: rates that do not divide", [](auto& s) { s.add("EMG", p, 1000); s.add("IMU", wide, 300); });
  refused("refused: a read that fits in no tick", [](auto& s) { s.add("EMG", p, 1000); s.add("SLOW", big, 10); });
  refused("refused: over 1000 Hz", [](auto& s) { s.add("EMG", p, 2000); });
  refused("refused: nine sensors", [](auto& s) { for (int i = 0; i < 9; i++) s.add("X", wide, 10); });
  packets(argv[1]);
  return failed != 0;
}
"""

def compare(folder):
    """The frames as the PC decodes them must equal the frames on the board."""
    seen = Stream()
    got = seen.feed((folder / "packets.bin").read_bytes())
    infos, frames = [p for p in got if isinstance(p, Info)], [p for p in got if not isinstance(p, Info)]
    want = [line.split() for line in (folder / "frames.txt").read_text().splitlines()]
    info, values, wrong = infos[0], 0, 0
    for p, (index, *samples) in zip(frames, want):
        mine = [(sid, (p.index * info.frame_ticks + part.first + i * s.every) * info.tick_us / 1000, ok, row)
                for sid, (s, part) in enumerate(zip(info.sensors, p.sensors)) for i, (ok, row) in enumerate(zip(part.ok, part.rows))]
        theirs = [(int(a), float(b), c == "1", tuple(map(float, d))) for a, b, c, *d in (x.split(":") for x in samples)]
        wrong += mine != theirs or p.index != int(index)
        values += sum(len(row) for *_, row in mine)
    failing = sum(not ok for p in frames for ok in p.sensors[2].ok)
    seqs = [p.seq for p in got]
    checks = [
        ("packets: board and PC agree", len(frames) == len(want) > 100 and not wrong, f"{len(frames)} frames, {values} values"),
        ("packets: sensors described", [(s.name, s.hz, s.channels, s.labels[0]) for s in info.sensors]
         == [("EMG", 1000, 1, "ch1"), ("IMU", 100, 6, "ax"), ("A sensor name that is longer th", 10, 1, "ch1")] and info.device == 3 and info.session == 0xDEADBEEF, ""),
        ("packets: failed reads marked", failing == 4, ""),
        ("packets: described again when someone listens again", [p.index for p in frames if p.seq - 1 in {i.seq for i in infos}][:2] == [0, 25], ""),
        ("packets: one gap in the numbering, none damaged", seqs[-1] - seqs[0] + 1 - len(seqs) == 1 and seen.damaged == 0 and frames[-1].unsent == 1, ""),
    ]
    for name, ok, note in checks:
        print("ok    " if ok else "FAILED", name, note, sep="  ")
    return all(ok for _, ok, _ in checks)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        for name, text in (("Arduino.h", ARDUINO_H), ("Wire.h", WIRE_H), ("main.cpp", MAIN_CPP)):
            (d / name).write_text(text, encoding="utf-8")
        exe = d / "test.exe"
        subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O1", "-w", f"-I{d}", f"-I{SRC}", str(d / "main.cpp"),
                        *map(str, sorted(SRC.glob("*.cpp"))), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe), str(d)], capture_output=True, timeout=60, text=True)
        print(r.stdout, end="")
        good = compare(d) and r.returncode == 0
    print("all passed" if good else "SOME FAILED")
    sys.exit(not good)
