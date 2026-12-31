/*
 * WifiLink: sends packets over Wi-Fi (UDP). Include this file only if you use Wi-Fi.
 *
 * No address to set: the PC viewer calls out on the network, the board answers that PC, and stops
 * when the viewer has been silent for 5 s. Packets are not encrypted, and any computer on the same
 * network can ask for them, so use a network you trust.
 */
#pragma once

#include <WiFi.h>
#include <WiFiUdp.h>
#include "PacketLink.h"

class WifiLink : public PacketLink {
 public:
  static constexpr uint16_t kPort = 6201;

  // Start connecting. Does not wait; it also reconnects by itself.
  void begin(const char* ssid, const char* password) {
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);  // sleeping saves power but delays packets
    WiFi.begin(ssid, password);
    retryMs_ = millis();
  }

  void poll() override {
    const bool connected = WiFi.status() == WL_CONNECTED;
    if (connected && !connected_) {
      udp_.stop();
      udp_.begin(kPort);
    }
    if (!connected && millis() - retryMs_ >= kRetryMs) {
      retryMs_ = millis();
      WiFi.reconnect();
    }
    if (connected) retryMs_ = millis();
    connected_ = connected;
    if (!connected) return;

    while (udp_.parsePacket() > 0) {
      char hello[5] = {};
      udp_.read(hello, sizeof(hello));
      if (memcmp(hello, "EISD?", sizeof(hello)) != 0) continue;
      pc_ = udp_.remoteIP();
      pcPort_ = udp_.remotePort();
      helloMs_ = millis();
    }
  }

  bool ready() override { return connected_ && pcPort_ != 0 && millis() - helloMs_ < kSilentMs; }

  bool send(const uint8_t* data, size_t length) override {
    return udp_.beginPacket(pc_, pcPort_) && udp_.write(data, length) == length && udp_.endPacket();
  }

 private:
  static constexpr uint32_t kRetryMs = 10000, kSilentMs = 5000;
  WiFiUDP   udp_;
  IPAddress pc_;
  uint16_t  pcPort_ = 0;
  uint32_t  helloMs_ = 0, retryMs_ = 0;
  bool      connected_ = false;
};
