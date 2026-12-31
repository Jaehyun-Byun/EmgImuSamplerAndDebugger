# EmgImuSamplerAndDebugger

**Wi-Fi 또는 USB를 통해 샘플링 주파수가 서로 다른 센서(EMG 1 kHz, IMU 100 Hz, FSR 등)의 데이터를 제때 샘플링하고, 무엇이 잘못되고 있는지도 PC에서 확인하세요.**

이 오픈소스 ESP32(아두이노) 라이브러리는 EMG와 IMU 센서용으로 만들었으며, ESP32로 읽을 수 있는 센서라면 모두 쓸 수 있습니다. [English](README.md)

![PC 뷰어 데모 화면](docs/viewer.png)

## 샘플링 주파수가 다른 센서를 하나의 시간축으로

신호마다 변하는 빠르기가 달라서, 센서마다 필요한 샘플링 주파수도 다릅니다.

| 센서 | 신호 | 주파수 | 간격 |
|---|---|---|---|
| EMG | 근육의 전기 신호 | 1000 Hz | 1 ms |
| FSR | 압력 | 100 Hz | 10 ms |
| IMU | 가속도와 회전 | 100 Hz | 10 ms |

근육 신호를 그 순간의 움직임과 비교하는 것처럼 여러 센서를 함께 쓰려면, 모든 값이 같은 시간축 위에 있어야 합니다. 그런데 느린 센서도 읽는 데 시간이 걸려서, 읽기가 한꺼번에 몰리면 다음 EMG가 늦어집니다.

이 라이브러리는 센서마다 읽는 시간을 재서, 느린 센서를 서로 다른 1 ms 칸에 나눠 넣습니다. 예를 들면 이렇습니다.

| 칸 | 0 | 1 | 2 | 3~9 |
|---|---|---|---|---|
| 읽는 센서 | EMG, IMU | EMG, FSR 1-2 | EMG, FSR 3-4 | EMG |

## 패킷으로 구별할 수 있는 문제

보드는 20 ms마다 센서 값과 측정 상태를 패킷 하나에 담아 보냅니다. 뷰어는 이것으로 어디가 문제인지 보여 줍니다.

| 패킷에 담는 것 | 알 수 있는 문제 | 화면 표시 | 먼저 볼 곳 |
|---|---|---|---|
| 값마다 읽기 성공 여부 | 센서가 답하지 않음 | *cannot be read* | 배선, 전원 |
| 늦은 횟수 | 0.4 ms 넘게 늦게 잼 | Late | 읽는 데 오래 걸리는 센서 |
| 건너뛴 횟수 | 보드가 5 ms 넘게 바빠 재지 못함 | Skipped | 다시 연결 중인 센서 |
| 버린 수, 보내지 못한 수 | 보드가 제때 보내지 못함 | Dropped, Unsent | 통신 속도, Wi-Fi 신호 |
| 순번 | 오는 길에 패킷이 빠짐 | Lost | Wi-Fi 신호, 케이블 |
| 검사값 (CRC) | 오는 길에 패킷이 깨짐 | Damaged | 케이블, 통신 속도 |

센서 이름, 주파수, 채널 수도 보드가 함께 알려 주므로, 센서를 바꿔도 PC 프로그램은 고치지 않습니다. 형식: [docs/packet-format.md](docs/packet-format.md)

## 사용법

**1. 설치.** 이 저장소를 ZIP으로 받아 아두이노 IDE의 *스케치 > 라이브러리 포함하기 > .ZIP 라이브러리 추가*로 넣습니다. PC에는 [uv](https://docs.astral.sh/uv/)를 설치합니다.

**2. 코드 올리기.** 센서마다 한 줄을 적습니다. 빼려면 그 줄을 지웁니다.

```cpp
#include <EmgImuSamplerAndDebugger.h>

AnalogPins    emg({39, 36});   // 핀
Mpu6050Sensor imu(19, 23);     // SDA, SCL

EmgImuSamplerAndDebugger sampler;
UsbLink      usb(Serial);
PacketSender sender(sampler, usb);

void setup() {
  Serial.begin(921600);
  sampler.add("EMG", emg, 1000);   // 이름, 센서, 주파수(Hz)
  sampler.add("IMU", imu, 100);
  if (!sampler.start()) Serial.println(sampler.error());
}

void loop() {
  sender.update();
  delay(1);
}
```

**3. 뷰어 열기.** 실시간 그래프와 위의 문제들을 보여 주고, **Record CSV**를 누르면 센서마다 파일 하나로 저장합니다.

```bash
uvx --from "git+https://github.com/Jaehyun-Byun/EmgImuSamplerAndDebugger#subdirectory=pc" emg-imu-debugger --usb
```

보드가 없으면 `--usb` 대신 `--demo`를 붙입니다. 모든 옵션은 `--help`로 봅니다.

**Wi-Fi로 쓰기.** USB 부분을 아래로 바꾸고, 뷰어는 `--usb` 없이 엽니다. 같은 네트워크에 있으면 PC와 보드가 서로 찾습니다.

```cpp
#include <WifiLink.h>
WifiLink     wifi;
PacketSender sender(sampler, wifi);
// setup() 안에:
wifi.begin("네트워크 이름", "비밀번호");
```

**다른 센서 추가하기.** 두 함수를 만들고, 다른 센서처럼 `add()`로 더합니다.

```cpp
class ChipTemperature : public SampledSensor {
 public:
  ChipTemperature() : SampledSensor(1) {}      // 한 번에 읽는 값의 수
  bool begin() override { return true; }       // 준비
  bool read(float* out) override {             // 읽기. 실패하면 false
    out[0] = temperatureRead();
    return true;
  }
};
```

**설정**

| 설정 | 바꾸는 곳 |
|---|---|
| USB 속도 | `Serial.begin(921600)`과 `--baud 921600`을 같게 |
| IMU 통신 속도 (기본 400 kHz) | `Mpu6050Sensor imu(19, 23, 100000)` |
| 핀을 바꾼 뒤 버리는 횟수 (기본 1) | `AnalogPins emg({39, 36}, 0)` |
| 보드 번호 (여러 개를 쓸 때) | `PacketSender sender(sampler, wifi, 2)` |
| 전송이 늦을 때 보관할 묶음 수 (기본 16, 0.32초) | `EmgImuSamplerAndDebugger::Options o; o.bufferFrames = 32; sampler.start(o);` |

**알아둘 것**

- 코어가 두 개인 ESP32가 필요합니다. 가장 빠른 센서는 1000 Hz까지이고, 나머지 주파수는 그 수를 나누어떨어지게 해야 합니다(100은 되고 300은 안 됨).
- Wi-Fi를 켜면 아날로그 센서는 32~39번 핀에서만 됩니다. 패킷은 암호화하지 않으니 믿을 수 있는 네트워크에서 쓰세요.
- 아직 실제 보드에서 시험하지 않았습니다. 예제가 컴파일되고, PC에서 보드를 흉내 낸 시험을 통과한 것까지 확인했습니다.
