// EMG and IMU over Wi-Fi. On the PC, on the same network, run:  emg-imu-debugger
#include <EmgImuSamplerAndDebugger.h>
#include <WifiLink.h>

// Put your network in a file named secrets.h next to this one (Git ignores it):
//   #define WIFI_SSID "name"
//   #define WIFI_PASSWORD "password"
#if __has_include("secrets.h")
#include "secrets.h"
#else
#define WIFI_SSID "your-network"
#define WIFI_PASSWORD "your-password"
#endif

AnalogPins    emg({39, 36});  // with Wi-Fi on, use ADC1 pins only (32 to 39)
Mpu6050Sensor imu(19, 23);    // SDA, SCL

EmgImuSamplerAndDebugger sampler;
WifiLink     wifi;
PacketSender sender(sampler, wifi, 1);  // 1: number of this board

void setup() {
  Serial.begin(115200);
  wifi.begin(WIFI_SSID, WIFI_PASSWORD);
  sampler.add("EMG", emg, 1000);
  sampler.add("IMU", imu, 100);
  while (!sampler.start()) {
    Serial.println(sampler.error());
    delay(1000);
  }
  sampler.printSchedule(Serial);
}

void loop() {
  sender.update();
  delay(1);
}
