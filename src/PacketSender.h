/*
 * PacketSender: packs frames together with the debug counters and sends them over a PacketLink.
 *
 * Once a second it also sends a description of the sensors (names, rates, channels),
 * so the PC program needs no change when you add or remove a sensor. Format: docs/packet-format.md
 */
#pragma once

#include "EmgImuSamplerAndDebugger.h"
#include "PacketLink.h"

class PacketSender {
 public:
  // device: number that tells several boards apart
  PacketSender(EmgImuSamplerAndDebugger& sampler, PacketLink& link, uint8_t device = 1)
      : sampler_(sampler), link_(link), device_(device) {}

  // Send every waiting frame. Call this from loop().
  void update();

  // Send one frame, for when you take the frames yourself. Returns false if nobody is listening or it failed.
  bool send(const SampleFrame& frame);

  uint32_t failed() const { return failed_; }  // packets the link could not send

 private:
  static constexpr size_t   kMaxPacket = 1024;
  static constexpr uint32_t kInfoEveryMs = 1000;

  void open(uint8_t type);
  template <typename T>
  void put(T value) {
    memcpy(buffer_ + length_, &value, sizeof(T));  // the ESP32 is little endian, like the packet
    length_ += sizeof(T);
  }
  void putText(const char* text, size_t length) {
    memcpy(buffer_ + length_, text, length);
    length_ += length;
  }
  bool close();
  void sendInfo();

  EmgImuSamplerAndDebugger& sampler_;
  PacketLink&   link_;
  const uint8_t device_;
  SampleFrame   frame_ = {};
  uint8_t       buffer_[kMaxPacket];
  size_t        length_ = 0;
  uint32_t      seq_ = 0, failed_ = 0, infoMs_ = 0;
  bool          infoDue_ = true;
};
