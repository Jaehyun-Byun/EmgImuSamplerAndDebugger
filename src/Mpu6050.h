/*
 * Mpu6050: one MPU-6050 (acceleration and rotation).
 *
 * Does: set up, read, and reconnect by itself when unplugged or asleep.
 * Does not: decide when to read, or send values.
 */
#pragma once

#include <Arduino.h>
#include <Wire.h>

struct ImuSample {
  int16_t acc[3];  // ±4 g      (8192 = 1 g)
  int16_t gyr[3];  // ±500 deg/s (65.5 = 1 deg/s)
};

struct Mpu6050Config {
  int      sdaPin  = -1;
  int      sclPin  = -1;
  uint8_t  address = 0x68;    // 0x68 with AD0 at GND, 0x69 with AD0 at 3.3 V
  uint32_t clockHz = 100000;  // I2C bus speed
};

class Mpu6050 {
 public:
  explicit Mpu6050(TwoWire& wire = Wire) : wire_(wire) {}

  // Open the bus and set up the sensor. false if it does not answer.
  bool begin(const Mpu6050Config& config);

  // Read once. On failure fills zeros and returns false.
  // While disconnected it retries now and then. The moment of reconnecting takes a little over 20 ms.
  bool read(ImuSample& out);

  bool connected() const { return connected_; }

 private:
  static constexpr int      kReadBytes    = 14;    // acceleration 6 + temperature 2 + rotation 6
  static constexpr uint8_t  kMaxFails     = 5;     // this many failures in a row: disconnected
  static constexpr uint8_t  kMaxZeros     = 20;    // this many all-zero reads in a row: asleep
  static constexpr uint32_t kRetryMs      = 1000;  // time between reconnect attempts
  static constexpr uint32_t kZeroRetryMs  = 500;   // wait before waking a sleeping sensor

  void openBus();
  bool configure();
  void writeRegister(uint8_t reg, uint8_t value);
  bool readRaw(ImuSample& out);
  void disconnect(uint32_t retryAfterMs);

  TwoWire&      wire_;
  Mpu6050Config config_;
  volatile bool connected_   = false;
  uint8_t       failStreak_  = 0;
  uint8_t       zeroStreak_  = 0;
  uint32_t      nextRetryMs_ = 0;
};
