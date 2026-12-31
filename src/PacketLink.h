/*
 * PacketLink: the way packets travel to the PC. UsbLink is here, WifiLink is in WifiLink.h.
 * For another way (Bluetooth, SD card...), write send() and hand your link to PacketSender.
 */
#pragma once

#include <Arduino.h>

class PacketLink {
 public:
  virtual ~PacketLink() = default;
  virtual void poll() {}                                       // called often: keep the connection alive
  virtual bool ready() { return true; }                        // is someone listening
  virtual bool send(const uint8_t* data, size_t length) = 0;   // one whole packet. false if it could not be sent
};

// USB serial. You may still Serial.print() text: the PC finds the packets in between.
class UsbLink : public PacketLink {
 public:
  explicit UsbLink(Print& port) : port_(port) {}
  bool send(const uint8_t* data, size_t length) override { return port_.write(data, length) == length; }

 private:
  Print& port_;
};
