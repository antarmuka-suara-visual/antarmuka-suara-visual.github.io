# Integrated Voice and Touchscreen Interface for an Indoor Guide Robot

Source code for the voice interface, touchscreen UI, and camera perception modules of the Tela indoor guide robot.

> **Integrated Voice and Touchscreen Interface for an Indoor Guide Robot**
> Mohammad Rio Fernanda, Mohamad Yani, Moch. Iskandar Riansyah, Naoyuki Kubota, Fajar Hidayatullah, Bharata Kukuh Hariyanto

![Title](static/images/thumbnail.jpg)

## System Overview

```mermaid
flowchart LR
  M[Microphone] --> W[Whisper: speech to text]
  W --> I[Rules + qwen2.5:1.5b: intent & destination]
  T[Touchscreen] --> D[Registered destination]
  I --> D
  D --> N[Nav2 navigation]
  I --> S[Supertonic: spoken response]
  C[Brio camera] --> Y[YOLO11n + face embedding]
  Y --> K[User lock, stop and wait]
  K --> N
```

*The DBL-GNG navigation planner is not included in this repository.*

## Repository Structure

| Folder | Contents | Runs on |
|---|---|---|
| `2_robot_ui_voice` | Touchscreen UI, microphone, voice commands, navigation bridge | Jetson 1 |
| `3_camera_yolo` | Person detection, face/body embeddings, user lock | Jetson 2 |
| `4_voice_service_jetson2` | Whisper STT and Supertonic TTS service | Jetson 2 |
| `data` | Evaluation results, test protocols, and analysis scripts | |

## Setup

```bash
# Voice and touchscreen interface
cd 2_robot_ui_voice
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements_v9.txt
```

```bash
# Camera perception (from repository root, in a new terminal)
cd 3_camera_yolo
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
# Inside 2_robot_ui_voice, then open http://127.0.0.1:8000/
python Robot_Pemandu_v9.py --port 8000
```

```bash
# Inside 3_camera_yolo (q to quit, r to reset user lock)
python main.py
```

Model files (`.pt`, `.onnx`, `.task`, Whisper, Ollama) are not included and must be prepared separately. The commands above have not yet been tested directly from a fresh clone of this repository.

## Service Ports

| Service | Port |
|---|---|
| Web UI | 8000 |
| User presence from camera | 8766 |
| Brio camera stream | 8767 |
| Voice service (STT & TTS) | 8768 |
| Ollama | 11434 |

## Evaluation Results

39 of 45 voice commands were handled correctly (86.7%), with a WER of 13.7% and a median response time of 0.9 s (single speaker, simulation mode, camera disabled). Camera greetings behaved as expected in 15 of 18 trials (one person). Detailed tables and scripts are available in the `data` folder. Speech was recorded in Indonesian, so the tables keep the original sentences and transcripts (columns ending in `_indonesian`) next to an English translation of each test sentence. The analysis scripts in `data/tools` use the original Indonesian column and file names.

## Third-Party License

YOLO11n by Ultralytics is licensed under AGPL-3.0.
