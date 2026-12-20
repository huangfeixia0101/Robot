# Robot

### An AI-Powered Voice-Controlled and FPV Robot Car

## 🎬 Demo



https://github.com/user-attachments/assets/17ff8774-f215-4393-bfad-942093cfbe18



PocketRover is an open-source AI-powered robotic car project built with an Android smartphone, ESP32-S3, and locally running AI models.

The Android smartphone acts as the brain of the robot. It uses wake word detection, speech recognition, and a Large Language Model (LLM) to understand natural language commands and control the vehicle through a direct USB connection to the ESP32-S3.

The goal is to build a low-cost, modular, and extensible robotics platform that brings local AI intelligence into real-world robotic applications.

**Key Features**

- **AI on Phone:** Use smartphone computing resources to run AI models locally.
- **Voice Interaction:** Control the robot using natural language.
- **Offline AI Processing:** Speech recognition and language understanding run locally without requiring cloud APIs.
- **Direct USB Communication:** Communicate with ESP32-S3 through USBFS.
- **Modular Architecture:** Separate AI processing, command orchestration, and hardware control.
- **Expandable Platform:** Designed for future integration with cameras, sensors, and autonomous navigation.

---

## 1. System Architecture

```text
                  Android Phone
               (AI Brain / Termux)
                        |
                        v
                Sherpa-ONNX KWS
                  Wake Word
                        |
                        v
                 Audio Recording
                        |
                        v
                    Whisper
                Speech-to-Text
                        |
                        v
                    Qwen LLM
                Intent Parsing
                        |
                        v
                Command Validation
                        |
                        v
                Python Controller
                auto_car_brain.py
                        |
                        v
                   USB / USBFS
                        |
                        v
                    ESP32-S3
                 Motion Controller
                        |
                  +-----+-----+
                  |           |
                  v           v
               Steering   Brushless ESC
                 Servo    (Bidirectional)
```

### Component Responsibilities

| Component | Responsibility |
|---|---|
| Android / Termux | AI computing platform |
| Sherpa-ONNX | Wake word detection |
| Whisper | Speech recognition |
| Qwen | Natural language understanding |
| Python | Command orchestration and USB communication |
| ESP32-S3 | Real-time motion control |
| Steering Servo | Vehicle steering |
| Bidirectional ESC | Brushless motor control |

---

## 2. Hardware

### Hardware Components

| Component | Description |
|---|---|
| Android Smartphone | Main AI computing platform |
| ESP32-S3 | Motion controller |
| Steering Servo | Steering mechanism |
| Bidirectional Brushless ESC | Motor speed and direction control |
| Brushless Motor | Vehicle propulsion |
| USB OTG Cable | Android-to-ESP32 communication |

### ESP32-S3 Pin Configuration

| Function | GPIO |
|---|---|
| Steering Servo | GPIO 6 |
| ESC Signal | GPIO 7 |
| WS2812 LED | GPIO 48 |

### Control Parameters

| Parameter | Value |
|---|---:|
| Servo Center | 1500 μs |
| Servo Left | 2000 μs |
| Servo Right | 1000 μs |
| ESC Neutral | 1500 μs |
| Forward Maximum | 1600 μs |
| Reverse Maximum | 1380 μs |

*Note: These are current firmware configuration values. Actual ESC calibration and reverse activation behavior depend on the ESC model and manufacturer specifications.*

---

## 3. Software Architecture

### 3.1 Wake Word Detection

Sherpa-ONNX continuously monitors the microphone input for the configured wake word.

Current wake word:

```text
乖儿子
```

Once detected, the system activates the voice command processing pipeline.

### 3.2 Speech Recognition

Whisper converts recorded audio into text.

**Service endpoint:**

```text
http://127.0.0.1:8081
```

**Current model:**

```text
ggml-base.bin
```

### 3.3 Natural Language Understanding

Qwen interprets recognized text and generates structured JSON commands.

**Service endpoint:**

```text
http://127.0.0.1:8080/v1/chat/completions
```

**Current model:**

```text
qwen2.5-0.5b-instruct-q4_k_m.gguf
```

Example:

**Voice input:**

```text
Move backward while turning left for two seconds.
```

**Expected JSON output:**

```json
{
  "commands": [
    {
      "steering": "left",
      "throttle": "backward",
      "duration": 2.0
    }
  ]
}
```

The Python controller validates the generated commands before executing them.

### 3.4 USB Communication

The main Python application communicates directly with ESP32-S3 through Linux USBFS.

Normal operation does not require a separate USB daemon.

The USB communication layer handles:

- ESP32-S3 USB device discovery.
- USB device node access.
- USB interface claiming.
- CDC configuration.
- USB Bulk OUT command transmission.

### 3.5 ESP32-S3 Motion Control

The ESP32-S3 receives compact control characters and translates them into servo and ESC signals.

**Command Protocol**

| Command | Description |
|---|---|
| `F` | Move forward |
| `B` | Move backward |
| `L` | Turn left while moving forward |
| `R` | Turn right while moving forward |
| `G` | Turn left while moving backward |
| `H` | Turn right while moving backward |
| `S` | Stop and center steering |

The firmware also implements:

- Non-blocking throttle transitions.
- Steering control.
- ESC control.
- Communication watchdog.
- Automatic throttle neutralization after communication timeout.

---

## 4. Project Structure

```text
PocketRover/
│
├── README.md
├── LICENSE
├── requirements.txt
├── .gitignore
│
├── app/
│   └── auto_car_brain.py
│
├── firmware/
│   └── esp32_car/
│       └── esp32_car.ino
│
├── scripts/
│   ├── start_services.sh
│   ├── run_usb.sh
│   └── start_car.sh
│
├── tools/
│   ├── usb/
│   │   ├── usb_daemon.py
│   │   ├── usb_send.py
│   │   ├── usb_diag.py
│   │   ├── usb_bulk_test.py
│   │   ├── usb_claim_test.py
│   │   ├── usb_control_test.py
│   │   └── usb_esp32_test.py
│   │
│   └── voice/
│       └── voice_to_json.py
│
├── tests/
│   └── test_brain.py
│
├── models/
│   └── kws/
│       └── README.md
│
├── docs/
│   ├── architecture.md
│   ├── command-protocol.md
│   ├── usb-debugging.md
│   └── hardware.md
│
└── data/
    ├── audio/
    ├── logs/
    └── storage/
```

### Directory Description

| Directory | Purpose |
|---|---|
| `app/` | Main application |
| `firmware/` | ESP32-S3 firmware |
| `scripts/` | Startup and utility scripts |
| `tools/` | USB and voice debugging tools |
| `tests/` | Automated and manual tests |
| `models/` | AI model assets |
| `docs/` | Technical documentation |
| `data/` | Runtime data, audio, and logs |

The `llama.cpp` and `whisper.cpp` runtime engines are maintained separately from the main repository.

---

## 5. Requirements

### Android Environment

- Android smartphone with USB OTG support.
- Termux.
- Termux:API.
- Python 3.
- USB device access.
- Microphone permissions.

### Python Dependencies

Typical Python dependencies include:

```bash
pip install requests pyaudio numpy
```

The exact dependency list should match the imports and runtime requirements of the application.

### External Software

- [Termux](https://termux.dev/)
- [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx)
- [Whisper.cpp](https://github.com/ggml-org/whisper.cpp)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)
- [FFmpeg](https://ffmpeg.org/)
- [ESP32 Arduino Core](https://github.com/espressif/arduino-esp32)

---

## 6. Installation

### Step 1: Prepare Termux

Install the required packages:

```bash
pkg update && pkg upgrade
pkg install python ffmpeg curl git
```

Install the Termux:API application and grant microphone permissions.

### Step 2: Prepare AI Models

Download and configure the required models.

**Whisper Model**

```text
~/whisper.cpp/models/ggml-base.bin
```

**Qwen Model**

```text
~/llama.cpp/models/qwen2.5-0.5b-instruct-q4_k_m.gguf
```

**Sherpa-ONNX Wake Word Model**

```text
~/kws_model/
```

Ensure that all model paths match the application configuration and startup scripts.

### Step 3: Build AI Engines

Build llama.cpp and whisper.cpp using their respective installation instructions.

The startup script expects:

```text
~/llama.cpp/build/bin/llama-server
~/whisper.cpp/build/bin/whisper-server
```

### Step 4: Flash ESP32-S3 Firmware

Open the firmware project:

```text
firmware/esp32_car/esp32_car.ino
```

Compile and flash it using Arduino IDE or a compatible ESP32 development environment.

Verify GPIO assignments and ESC calibration before connecting the motor.

### Step 5: Connect the Hardware

Connect the Android smartphone to ESP32-S3 using a USB OTG connection.

Verify that the ESP32-S3 is detected by the Android environment before starting the application.

---

## 7. Running PocketRover

Start the complete system:

```bash
bash ~/start_services.sh
```

The startup script performs the following operations:

1. Terminates previous AI and controller processes.
2. Enables the Termux wake lock.
3. Initializes the audio environment.
4. Starts the Qwen LLM server on port `8080`.
5. Starts the Whisper server on port `8081`.
6. Checks backend service availability.
7. Starts `auto_car_brain.py` when both services are reachable.

### Log Files

Runtime logs are stored in:

```text
~/ai_logs/
```

| File | Description |
|---|---|
| `llama.log` | LLM server logs |
| `whisper.log` | Whisper server logs |
| `car_brain.log` | Main controller logs |

Monitor the main application:

```bash
tail -f ~/ai_logs/car_brain.log
```

Monitor Whisper:

```bash
tail -f ~/ai_logs/whisper.log
```

Monitor Qwen:

```bash
tail -f ~/ai_logs/llama.log
```

---

## 8. Safety

PocketRover includes several software-level safety mechanisms:

- ESP32-S3 communication watchdog.
- Automatic ESC neutralization after communication timeout.
- Bounded action duration.
- Command validation.
- Explicit stop command.

**Important safety precautions:**

- Keep the vehicle wheels lifted during initial testing.
- Verify ESC neutral, forward, and reverse calibration.
- Keep a physical power disconnect accessible.
- Test USB disconnection and communication failure behavior.
- Do not rely on the software watchdog as an emergency stop.
- Never leave the vehicle operating unattended.

---

## 9. Roadmap

Planned features and improvements:

- [ ] Improve speech recognition accuracy.
- [ ] Expand natural language command support.
- [ ] Improve real-time command interruption.
- [ ] Implement an independent emergency stop mechanism.
- [ ] Add battery voltage monitoring.
- [ ] Add ESP32-S3 telemetry reporting.
- [ ] Integrate camera-based object detection.
- [ ] Implement obstacle avoidance.
- [ ] Explore autonomous navigation.
- [ ] Add remote monitoring and control.
- [ ] Integrate multimodal AI agents.

---

## 10. Design Philosophy

PocketRover separates high-level intelligence from low-level hardware control.

**Android Smartphone — The Brain**

Responsible for wake word detection, speech recognition, natural language understanding, and command orchestration.

**ESP32-S3 — The Motion Controller**

Responsible for real-time servo control, ESC control, and hardware safety mechanisms.

**USB — The Communication Bridge**

Provides a direct connection between the AI platform and the motion controller.

This architecture makes it possible to replace AI models, extend voice interaction, and add new robotic capabilities without redesigning the entire control system.

---

## 11. License

This project is intended for educational, experimental, and further development purposes.

See the `LICENSE` file for licensing details.

---

**PocketRover — Give your robot a voice, and let AI bring it to life.**
