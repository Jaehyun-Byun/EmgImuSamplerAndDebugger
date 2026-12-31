#include "PacketSender.h"

#include <algorithm>

namespace {
constexpr uint8_t kVersion = 1, kInfo = 0, kData = 1;
constexpr size_t  kLengthAt = 6;
constexpr size_t  kMaxName = 31, kMaxLabels = 63;

uint16_t crc16(const uint8_t* data, size_t length) {  // CRC-16/CCITT-FALSE
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < length; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (int b = 0; b < 8; b++) crc = crc & 0x8000 ? (crc << 1) ^ 0x1021 : crc << 1;
  }
  return crc;
}
}  // namespace

// Largest packets: data 16 + 24 + 8 sensors x 8 + 128 values x 4 + 2 = 618, info 16 + 8 + 8 x (12 + 31 + 63) + 2 = 874
static_assert(16 + 24 + SampleFrame::kMaxSensors * 8 + SampleFrame::kMaxValues * 4 + 2 <= 1024, "data packet too big");
static_assert(16 + 8 + SampleFrame::kMaxSensors * (12 + kMaxName + kMaxLabels) + 2 <= 1024, "info packet too big");

void PacketSender::update() {
  link_.poll();
  while (sampler_.read(frame_)) send(frame_);
}

bool PacketSender::send(const SampleFrame& frame) {
  link_.poll();
  if (!link_.ready()) {
    infoDue_ = true;  // describe the sensors first when someone starts listening
    return false;
  }
  if (infoDue_ || millis() - infoMs_ >= kInfoEveryMs) sendInfo();

  open(kData);
  put<uint32_t>(frame.index);
  put<uint32_t>(sampler_.lateTicks());
  put<uint32_t>(sampler_.skippedTicks());
  put<uint32_t>(sampler_.droppedFrames());
  put<uint32_t>(failed_);
  put<uint32_t>(sampler_.sensorCount());
  for (int id = 0; id < sampler_.sensorCount(); id++) {
    const SampleFrame::Part& part = frame.parts[id];
    put<uint16_t>(part.first);
    put<uint8_t>(part.count);
    put<uint8_t>(part.channels);
    put<uint32_t>(part.okBits);
  }
  for (int id = 0; id < sampler_.sensorCount(); id++) {
    const SampleFrame::Part& part = frame.parts[id];
    for (int k = 0; k < part.count * part.channels; k++) put<float>(frame.values[part.offset + k]);
  }
  return close();
}

void PacketSender::sendInfo() {
  open(kInfo);
  put<uint32_t>(sampler_.tickUs());
  put<uint16_t>(sampler_.frameTicks());
  put<uint16_t>(sampler_.sensorCount());
  for (int id = 0; id < sampler_.sensorCount(); id++) {
    const EmgImuSamplerAndDebugger::SensorInfo& s = sampler_.sensor(id);
    const size_t name = std::min(strlen(s.name), kMaxName), labels = std::min(strlen(s.sensor->labels()), kMaxLabels);
    put<uint16_t>(s.hz);
    put<uint16_t>(s.every);
    put<uint32_t>(s.readUs);
    put<uint8_t>(s.ready);
    put<uint8_t>(s.sensor->channels());
    put<uint8_t>(name);
    put<uint8_t>(labels);
    putText(s.name, name);
    putText(s.sensor->labels(), labels);
  }
  infoDue_ = !close();
  infoMs_ = millis();
}

void PacketSender::open(uint8_t type) {
  length_ = 0;
  putText("ED", 2);
  put<uint8_t>(kVersion);
  put<uint8_t>(type);
  put<uint8_t>(device_);
  put<uint8_t>(0);
  put<uint16_t>(0);  // length, filled in by close()
  put<uint32_t>(sampler_.session());
  put<uint32_t>(seq_++);
}

bool PacketSender::close() {
  const uint16_t total = length_ + 2;
  memcpy(buffer_ + kLengthAt, &total, 2);
  put<uint16_t>(crc16(buffer_, length_));
  if (link_.send(buffer_, length_)) return true;
  failed_++;
  return false;
}
