#include "EmgImuSamplerAndDebugger.h"

#include <algorithm>
#include <cstdarg>
#include <numeric>
#include <vector>

bool EmgImuSamplerAndDebugger::fail(const char* format, ...) {
  va_list args;
  va_start(args, format);
  vsnprintf(error_, sizeof(error_), format, args);
  va_end(args);
  return false;
}

int EmgImuSamplerAndDebugger::add(const char* name, SampledSensor& sensor, int hz) {
  if (task_ != nullptr || count_ >= SampleFrame::kMaxSensors) {
    fail("%s: cannot add (at most %d sensors, before start())", name, SampleFrame::kMaxSensors);
    return -1;
  }
  SensorInfo& s = sensors_[count_];
  s = SensorInfo{};
  s.name = name;
  s.sensor = &sensor;
  s.hz = hz;
  return count_++;
}

bool EmgImuSamplerAndDebugger::start(const Options& options) {
  if (task_ != nullptr) return fail("already started");
  if (error_[0] != '\0') return false;  // add() failed
  if (count_ == 0) return fail("no sensors added");
  options_ = options;

  int fastest = 0;
  for (int i = 0; i < count_; i++) fastest = std::max(fastest, sensors_[i].hz);
  if (fastest < 1 || fastest > 1000 || 1000000 % fastest != 0) return fail("the fastest sensor must be 1 to 1000 Hz (now %d Hz)", fastest);
  for (int i = 0; i < count_; i++) {
    SensorInfo& s = sensors_[i];
    if (s.hz < 1 || fastest % s.hz != 0) return fail("%s: %d Hz does not divide the fastest rate, %d Hz", s.name, s.hz, fastest);
    const int channels = s.sensor->channels();
    if (channels < 1 || channels > SampleFrame::kMaxValues) return fail("%s: wrong number of channels (%d)", s.name, channels);
    s.every = fastest / s.hz;
  }
  tickUs_ = 1000000 / fastest;
  frameTicks_ = std::max(1, options.frameMs * fastest / 1000);

  for (int i = 0; i < count_; i++) measure(sensors_[i]);
  if (!schedule() || !layOut()) return false;

  if (queue_ == nullptr) queue_ = xQueueCreate(std::max(1, options.bufferFrames), sizeof(SampleFrame));
  if (queue_ == nullptr) return fail("not enough memory; lower bufferFrames");
  session_ = esp_random();
  if (xTaskCreatePinnedToCore(task, "sampler", 4096, this, options.priority, &task_, options.core) != pdPASS) {
    task_ = nullptr;
    return fail("could not start the sampling task");
  }
  return true;
}

// Prepare a sensor and measure one read: the median of five.
void EmgImuSamplerAndDebugger::measure(SensorInfo& s) {
  std::vector<float> values(s.sensor->channels());
  s.ready = s.sensor->begin();
  if (!s.ready) {
    s.readUs = tickUs_ / 2;  // cannot be measured now. Keep half a tick free for when it comes back
    return;
  }
  uint32_t us[5];
  for (uint32_t& t : us) {
    const uint32_t start = micros();
    s.sensor->read(values.data());
    t = micros() - start;
  }
  std::sort(us, us + 5);
  s.readUs = us[2];
}

// Longest reads first, each into the least busy tick.
bool EmgImuSamplerAndDebugger::schedule() {
  uint32_t cycle = 1;  // ticks until the timetable repeats
  for (int i = 0; i < count_; i++) {
    cycle = std::lcm(cycle, (uint32_t)sensors_[i].every);
    if (cycle > 1000) return fail("%s: these rates make the timetable too long", sensors_[i].name);
    order_[i] = i;
  }
  std::vector<uint32_t> load(cycle, 0);

  std::stable_sort(order_, order_ + count_, [this](int a, int b) {
    const SensorInfo &x = sensors_[a], &y = sensors_[b];
    if ((x.every == 1) != (y.every == 1)) return x.every == 1;  // sensors read in every tick come first
    return x.readUs > y.readUs;
  });

  const uint32_t budget = tickUs_ * kBudgetPercent / 100;
  for (int k = 0; k < count_; k++) {
    SensorInfo& s = sensors_[order_[k]];
    uint32_t best = UINT32_MAX;
    for (uint32_t phase = 0; phase < s.every; phase++) {
      uint32_t busiest = 0;
      for (uint32_t t = phase; t < cycle; t += s.every) busiest = std::max(busiest, load[t]);
      if (busiest < best) {
        best = busiest;
        s.phase = phase;
      }
    }
    if (best + s.readUs > budget) {
      return fail("%s: one read takes %u us and fits in no tick (tick %u us, %u us already used)", s.name,
                  (unsigned)s.readUs, (unsigned)tickUs_, (unsigned)best);
    }
    for (uint32_t t = s.phase; t < cycle; t += s.every) load[t] += s.readUs;
  }
  busiestUs_ = *std::max_element(load.begin(), load.end());

  std::stable_sort(order_, order_ + count_, [this](int a, int b) { return sensors_[a].every < sensors_[b].every; });
  return true;
}

// Give every sensor its place inside the frame.
bool EmgImuSamplerAndDebugger::layOut() {
  uint32_t used = 0;
  for (int i = 0; i < count_; i++) {
    const uint32_t most = (frameTicks_ + sensors_[i].every - 1) / sensors_[i].every;
    if (most > SampleFrame::kMaxCount) return fail("%s: %u samples per frame are too many; lower frameMs", sensors_[i].name, (unsigned)most);
    offsets_[i] = used;
    used += most * sensors_[i].sensor->channels();
  }
  if (used > SampleFrame::kMaxValues) return fail("%u values per frame are too many (at most %d); lower frameMs", (unsigned)used, SampleFrame::kMaxValues);
  return true;
}

void EmgImuSamplerAndDebugger::printSchedule(Print& out) const {
  out.printf("tick %u us, busiest tick reads for %u us\n", (unsigned)tickUs_, (unsigned)busiestUs_);
  for (int i = 0; i < count_; i++) {
    const SensorInfo& s = sensors_[i];
    out.printf("  %-8s %4d Hz | every %u ticks, at tick %u | %u us per read%s\n", s.name, s.hz, (unsigned)s.every, (unsigned)s.phase,
               (unsigned)s.readUs, s.ready ? "" : " (no answer, assumed)");
  }
}

bool EmgImuSamplerAndDebugger::read(SampleFrame& out) {
  return queue_ != nullptr && xQueueReceive(queue_, &out, 0) == pdTRUE;
}

void EmgImuSamplerAndDebugger::run() {
  vTaskDelay(1);  // start on the system tick, so the short rest after every frame ends right at a sampling time
  nextUs_ = micros() + tickUs_;
  tick_ = 0;
  openFrame(0);
  while (true) {
    waitForTick();
    if (tick_ / frameTicks_ != work_.index) {  // skipped into a later frame
      closeFrame();
      openFrame(tick_ / frameTicks_);
    }
    readTick();
    tick_++;
    if (tick_ % frameTicks_ == 0) {
      closeFrame();
      openFrame(tick_ / frameTicks_);
      vTaskDelay(1);  // let this core rest, or the watchdog restarts the board after 5 s
    }
  }
}

// Wait until the next sampling time. The time is fixed in advance, so lateness does not add up.
// When far too late, skip the missed ticks. Their numbers are skipped too, so later samples stay in place.
void EmgImuSamplerAndDebugger::waitForTick() {
  while (true) {
    while ((int32_t)(nextUs_ - micros()) > 1000) vTaskDelay(1);
    while ((int32_t)(nextUs_ - micros()) > 0) {
      // the last millisecond: watch the clock
    }
    const int32_t late = (int32_t)(micros() - nextUs_);
    if (late > kSkipUs && late >= (int32_t)tickUs_) {
      const uint32_t missed = late / tickUs_ + 1;
      skipped_ = skipped_ + missed;
      tick_ += missed;
      nextUs_ += missed * tickUs_;
      continue;
    }
    if (late > kLateUs) late_ = late_ + 1;
    nextUs_ += tickUs_;
    return;
  }
}

void EmgImuSamplerAndDebugger::readTick() {
  for (int k = 0; k < count_; k++) {
    const int id = order_[k];
    const SensorInfo& s = sensors_[id];
    if (tick_ % s.every != s.phase) continue;
    SampleFrame::Part& part = work_.parts[id];
    const uint32_t i = (tick_ - work_.tick - part.first) / s.every;
    float* out = &work_.values[part.offset + i * part.channels];
    if (s.sensor->read(out)) {
      part.okBits |= 1UL << i;
    } else {
      std::fill(out, out + part.channels, 0.0f);
    }
  }
}

void EmgImuSamplerAndDebugger::openFrame(uint32_t index) {
  work_ = SampleFrame{};
  work_.index = index;
  work_.tick = index * frameTicks_;
  work_.tickUs = tickUs_;
  for (int i = 0; i < count_; i++) {
    const SensorInfo& s = sensors_[i];
    SampleFrame::Part& part = work_.parts[i];
    part.channels = s.sensor->channels();
    part.offset = offsets_[i];
    part.every = s.every;
    part.first = (s.phase + s.every - work_.tick % s.every) % s.every;
    part.count = part.first < frameTicks_ ? (frameTicks_ - 1 - part.first) / s.every + 1 : 0;
  }
}

// Hand over the frame. If there is no room, throw away the oldest one and count it.
void EmgImuSamplerAndDebugger::closeFrame() {
  if (xQueueSend(queue_, &work_, 0) == pdTRUE) return;
  SampleFrame oldest;
  if (xQueueReceive(queue_, &oldest, 0) == pdTRUE) dropped_ = dropped_ + 1;
  if (xQueueSend(queue_, &work_, 0) != pdTRUE) dropped_ = dropped_ + 1;
}
