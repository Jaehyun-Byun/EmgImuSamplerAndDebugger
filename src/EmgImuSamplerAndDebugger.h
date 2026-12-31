/*
 * EmgImuSamplerAndDebugger: sample sensors of different rates on time. (dual-core ESP32)
 *
 * The rate of the fastest sensor sets the length of one tick. Slower sensors are spread over
 * different ticks, so their reads do not pile up and delay the fast sensor.
 *
 *   AnalogPins    emg({39, 36});
 *   Mpu6050Sensor imu(19, 23);
 *   EmgImuSamplerAndDebugger sampler;
 *   UsbLink      usb(Serial);
 *   PacketSender sender(sampler, usb);
 *
 *   void setup() {
 *     Serial.begin(921600);
 *     sampler.add("EMG", emg, 1000);   // name, sensor, reads per second
 *     sampler.add("IMU", imu, 100);
 *     if (!sampler.start()) Serial.println(sampler.error());
 *   }
 *   void loop() {
 *     sender.update();                 // send everything to the PC viewer
 *     delay(1);
 *   }
 *
 * To use the samples on the board, take the frames yourself:
 *   while (sampler.read(frame)) { ... frame.value(0, i, 0) ... sender.send(frame); }
 */
#pragma once

#include <Arduino.h>

#if defined(CONFIG_FREERTOS_UNICORE) && CONFIG_FREERTOS_UNICORE
#error "EmgImuSamplerAndDebugger needs a dual-core ESP32 (ESP32 or ESP32-S3): one core does nothing but sampling."
#endif

#include "AnalogPins.h"
#include "Mpu6050Sensor.h"
#include "SampledSensor.h"

// One frame (20 ms by default). Sensor ids are what add() returned: 0, 1, 2... in the order added.
struct SampleFrame {
  static constexpr int kMaxSensors = 8;
  static constexpr int kMaxValues  = 128;  // values in one frame, all sensors together
  static constexpr int kMaxCount   = 32;   // samples of one sensor in one frame

  uint32_t index;   // frame number. A jump means frames are missing in between
  uint32_t tick;    // number of this frame's first tick since start
  uint32_t tickUs;  // length of one tick

  int    count(int id) const { return parts[id].count; }
  float  value(int id, int i, int channel = 0) const { return values[parts[id].offset + i * parts[id].channels + channel]; }
  bool   ok(int id, int i) const { return parts[id].okBits >> i & 1; }  // false: this sample could not be read (value is 0)
  double timeMs(int id, int i) const { return (tick + parts[id].first + (uint32_t)i * parts[id].every) * (tickUs / 1000.0); }  // since start

  struct Part {
    uint8_t  channels, count;
    uint16_t offset, first, every;
    uint32_t okBits;
  };
  Part  parts[kMaxSensors];
  float values[kMaxValues];
};

class EmgImuSamplerAndDebugger {
 public:
  struct Options {
    int frameMs      = 20;  // length of one frame
    int bufferFrames = 16;  // frames that wait to be taken (16 x 20 ms = 0.32 s)
    int core         = 0;   // core that samples. loop() runs on core 1
    int priority     = 2;
  };

  struct SensorInfo {
    const char*    name;
    SampledSensor* sensor;
    int            hz;
    bool           ready;   // did it answer at start
    uint32_t       readUs;  // measured time of one read
    uint16_t       every;   // read every this many ticks
    uint16_t       phase;   // at this tick within them
  };

  EmgImuSamplerAndDebugger() = default;
  EmgImuSamplerAndDebugger(const EmgImuSamplerAndDebugger&) = delete;
  EmgImuSamplerAndDebugger& operator=(const EmgImuSamplerAndDebugger&) = delete;

  // Add a sensor and return its id. Call before start().
  int add(const char* name, SampledSensor& sensor, int hz);

  // Prepare the sensors, measure how long each read takes, build the timetable, start sampling.
  // Returns false if no timetable is possible; error() tells why.
  bool start() { return start(Options()); }
  bool start(const Options& options);

  // Take the next frame. Returns false right away if there is none.
  bool read(SampleFrame& out);

  const char* error() const { return error_; }
  void printSchedule(Print& out) const;

  int sensorCount() const { return count_; }
  const SensorInfo& sensor(int id) const { return sensors_[id]; }
  uint32_t session() const { return session_; }        // random number, new at every start
  uint32_t tickUs() const { return tickUs_; }
  uint32_t frameTicks() const { return frameTicks_; }

  uint32_t lateTicks() const { return late_; }         // ticks that started more than 0.4 ms late
  uint32_t skippedTicks() const { return skipped_; }   // ticks not sampled because they were too late
  uint32_t droppedFrames() const { return dropped_; }  // frames thrown away because nobody took them in time

 private:
  static constexpr int32_t kLateUs = 400;
  static constexpr int32_t kSkipUs = 5000;
  static constexpr int kBudgetPercent = 90;  // share of one tick that may be spent reading

  bool fail(const char* format, ...);
  void measure(SensorInfo& s);
  bool schedule();
  bool layOut();
  static void task(void* self) { static_cast<EmgImuSamplerAndDebugger*>(self)->run(); }
  void run();
  void waitForTick();
  void readTick();
  void openFrame(uint32_t index);
  void closeFrame();

  SensorInfo sensors_[SampleFrame::kMaxSensors] = {};
  int        order_[SampleFrame::kMaxSensors] = {};  // reading order within a tick (fast sensors first)
  int        count_ = 0;
  char       error_[128] = "";
  Options    options_;
  uint32_t   session_ = 0, tickUs_ = 0, frameTicks_ = 0, busiestUs_ = 0;
  uint16_t   offsets_[SampleFrame::kMaxSensors] = {};

  QueueHandle_t queue_ = nullptr;
  TaskHandle_t  task_ = nullptr;
  SampleFrame   work_ = {};
  uint32_t      nextUs_ = 0, tick_ = 0;
  volatile uint32_t late_ = 0, skipped_ = 0, dropped_ = 0;
};

#include "PacketSender.h"
