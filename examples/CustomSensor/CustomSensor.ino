// Add your own sensor with two functions. Needs no parts, only the board.
// This one also uses the samples on the board: the LED lights up when the chip is warm.
#include <EmgImuSamplerAndDebugger.h>

class ChipTemperature : public SampledSensor {
 public:
  ChipTemperature() : SampledSensor(1, "celsius") {}  // one value per read
  bool begin() override { return true; }
  bool read(float* out) override {
    out[0] = temperatureRead();
    return true;
  }
};

const int LED = 2;
AnalogPins      knob({34});
ChipTemperature chip;

EmgImuSamplerAndDebugger sampler;
SampleFrame  frame;
UsbLink      usb(Serial);
PacketSender sender(sampler, usb);
int KNOB, TEMP;

void setup() {
  Serial.begin(921600);
  pinMode(LED, OUTPUT);
  KNOB = sampler.add("KNOB", knob, 500);
  TEMP = sampler.add("TEMP", chip, 10);
  while (!sampler.start()) {
    Serial.println(sampler.error());
    delay(1000);
  }
}

void loop() {
  while (sampler.read(frame)) {
    for (int i = 0; i < frame.count(TEMP); i++) {  // 10 Hz: most 20 ms frames hold no temperature
      if (frame.ok(TEMP, i)) digitalWrite(LED, frame.value(TEMP, i) > 60);
    }
    sender.send(frame);
  }
  delay(1);
}
