/*
 * Mpu6050Sensor: MPU-6050. Three accelerations (g) and three rotation rates (degrees/s).
 * Reconnects by itself after being unplugged or losing power (see Mpu6050.h).
 */
#pragma once

#include "Mpu6050.h"
#include "SampledSensor.h"

class Mpu6050Sensor : public SampledSensor {
 public:
  Mpu6050Sensor(int sdaPin, int sclPin, uint32_t clockHz = 400000, uint8_t address = 0x68, TwoWire& wire = Wire)
      : SampledSensor(6, "ax,ay,az,gx,gy,gz"), imu_(wire) {
    config_.sdaPin = sdaPin;
    config_.sclPin = sclPin;
    config_.clockHz = clockHz;
    config_.address = address;
  }

  bool begin() override { return imu_.begin(config_); }

  bool read(float* out) override {
    ImuSample s;
    const bool ok = imu_.read(s);
    for (int i = 0; i < 3; i++) {
      out[i] = s.acc[i] / 8192.0f;
      out[3 + i] = s.gyr[i] / 65.5f;
    }
    return ok;
  }

 private:
  Mpu6050 imu_;
  Mpu6050Config config_;
};
