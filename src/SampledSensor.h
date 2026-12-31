/*
 * SampledSensor: one sensor. To add a new kind of sensor, write two functions.
 *
 *   class MyTemp : public SampledSensor {
 *    public:
 *     MyTemp() : SampledSensor(1) {}              // number of values per read
 *     bool begin() override { return true; }      // prepare
 *     bool read(float* out) override {            // read
 *       out[0] = temperatureRead();
 *       return true;
 *     }
 *   };
 */
#pragma once

class SampledSensor {
 public:
  // labels: optional channel names for the PC viewer, separated by commas ("ax,ay,az")
  explicit SampledSensor(int channels, const char* labels = "") : channels_(channels), labels_(labels) {}
  virtual ~SampledSensor() = default;

  // Prepare the sensor. Called once at start. Return false if it does not answer;
  // the other sensors are still sampled, and read() keeps being called.
  virtual bool begin() = 0;

  // Fill out with channels() values. Return false if the read failed.
  // Must return right away: a slow read delays the fast sensors.
  virtual bool read(float* out) = 0;

  int channels() const { return channels_; }
  const char* labels() const { return labels_; }

 private:
  const int   channels_;
  const char* labels_;
};
