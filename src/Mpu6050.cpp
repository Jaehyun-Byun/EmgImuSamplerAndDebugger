#include "Mpu6050.h"

bool Mpu6050::begin(const Mpu6050Config& config) {
  config_ = config;
  failStreak_ = 0;
  zeroStreak_ = 0;
  openBus();
  connected_ = configure();
  nextRetryMs_ = millis() + kRetryMs;
  return connected_;
}

bool Mpu6050::read(ImuSample& out) {
  if (!connected_) {
    out = ImuSample{};
    uint32_t now = millis();
    if ((int32_t)(now - nextRetryMs_) >= 0) {
      nextRetryMs_ = now + kRetryMs;
      wire_.end();  // keeps the bus from staying stuck
      openBus();
      if (configure()) {
        failStreak_ = 0;
        zeroStreak_ = 0;
        connected_ = true;
      }
    }
    return false;
  }

  if (!readRaw(out)) {
    out = ImuSample{};
    if (++failStreak_ >= kMaxFails) disconnect(kRetryMs);
    return false;
  }
  failStreak_ = 0;

  // After a short power loss the sensor sleeps and returns only zeros. If that lasts, wake it.
  bool allZero = true;
  for (int i = 0; i < 3; i++) {
    if (out.acc[i] != 0 || out.gyr[i] != 0) allZero = false;
  }
  if (!allZero) {
    zeroStreak_ = 0;
  } else if (++zeroStreak_ >= kMaxZeros) {
    disconnect(kZeroRetryMs);
  }
  return !allZero;
}

void Mpu6050::openBus() {
  wire_.begin(config_.sdaPin, config_.sclPin, config_.clockHz);
  wire_.setTimeOut(5);
}

bool Mpu6050::configure() {
  wire_.beginTransmission(config_.address);
  if (wire_.endTransmission() != 0) return false;
  writeRegister(0x6B, 0x00);  // wake up
  delay(20);
  writeRegister(0x1B, 0x08);  // rotation ±500 deg/s
  writeRegister(0x1C, 0x08);  // acceleration ±4 g
  writeRegister(0x1A, 0x03);  // low-pass filter in the sensor, about 44 Hz
  return true;
}

void Mpu6050::writeRegister(uint8_t reg, uint8_t value) {
  wire_.beginTransmission(config_.address);
  wire_.write(reg);
  wire_.write(value);
  wire_.endTransmission();
}

bool Mpu6050::readRaw(ImuSample& out) {
  wire_.beginTransmission(config_.address);
  wire_.write(0x3B);
  if (wire_.endTransmission(false) != 0) return false;
  if (wire_.requestFrom((int)config_.address, kReadBytes, (int)true) != kReadBytes) return false;
  uint8_t b[kReadBytes];
  for (int i = 0; i < kReadBytes; i++) b[i] = wire_.read();
  for (int i = 0; i < 3; i++) {
    out.acc[i] = (int16_t)((b[2 * i] << 8) | b[2 * i + 1]);
    out.gyr[i] = (int16_t)((b[8 + 2 * i] << 8) | b[9 + 2 * i]);  // b[6] and b[7] are temperature
  }
  return true;
}

void Mpu6050::disconnect(uint32_t retryAfterMs) {
  connected_ = false;
  failStreak_ = 0;
  zeroStreak_ = 0;
  nextRetryMs_ = millis() + retryAfterMs;
}
