// EMG, FSR and IMU over a USB cable.
// On the PC, close the Serial Monitor and run:  emg-imu-debugger --usb
#include <EmgImuSamplerAndDebugger.h>

AnalogPins    emg({39, 36});
AnalogPins    fsrA({33, 32});  // one sensor is read within one tick, so four FSRs are split in two
AnalogPins    fsrB({35, 34});
Mpu6050Sensor imu(19, 23);     // SDA, SCL

EmgImuSamplerAndDebugger sampler;
UsbLink      usb(Serial);
PacketSender sender(sampler, usb);

void setup() {
  Serial.begin(921600);
  sampler.add("EMG", emg, 1000);  // to remove a sensor, delete its line
  sampler.add("FSR_A", fsrA, 100);
  sampler.add("FSR_B", fsrB, 100);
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
