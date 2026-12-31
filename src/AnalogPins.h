/*
 * AnalogPins: sensors that output a voltage (EMG, FSR, potentiometer...). Values are 0 to 4095.
 * While Wi-Fi is on, only the ADC1 pins work (GPIO 32 to 39 on the original ESP32).
 */
#pragma once

#include <Arduino.h>
#include <initializer_list>
#include "SampledSensor.h"

class AnalogPins : public SampledSensor {
 public:
  // settleReads: reads thrown away after switching to a pin, because the ADC may still hold
  // some of the previous pin's voltage. 0 = off. Each one makes the read longer.
  AnalogPins(std::initializer_list<int> pins, int settleReads = 1, const char* labels = "")
      : SampledSensor((int)pins.size(), labels), settleReads_(settleReads) {
    int i = 0;
    for (int pin : pins) if (i < kMaxPins) pins_[i++] = pin;
  }

  bool begin() override {
    analogReadResolution(12);
    analogSetAttenuation(ADC_11db);
    return true;
  }

  bool read(float* out) override {
    for (int i = 0; i < channels(); i++) {
      if (i >= kMaxPins) return false;
      for (int k = 0; k < settleReads_; k++) (void)analogRead(pins_[i]);
      out[i] = analogRead(pins_[i]);
    }
    return true;
  }

 private:
  static constexpr int kMaxPins = 8;
  int pins_[kMaxPins] = {};
  const int settleReads_;
};
