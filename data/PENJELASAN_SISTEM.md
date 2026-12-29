# How the Tela Guide Robot Works (Voice, UI, and Camera)

## 1. Hardware Split
- **Jetson 1:** touchscreen UI, behavior decisions, Nav2 navigation, Brio video stream (port 8767).
- **Jetson 2:** camera perception (folder 3) and voice services (folder 4).

## 2. YOLO: Source and Person Detection
- Model: Ultralytics **YOLO11n**, pretrained on COCO (80 classes), AGPL-3.0 license (stored in `models/yolo11n_640.onnx` metadata). No custom retraining is performed in this code.
- Executed with ONNX Runtime (`guide/detector.py`). Images are letterboxed to model input size; only class 0 (`person`) scores are used, followed by NMS.
- Thresholds: `0.40` to open a new track, `0.15` to retain an existing track (`config.yaml`).
- `guide/tracker.py` assigns persistent IDs across frames.

## 3. Identifying the Person (`guide/perception.py`)
| Component | Method | File |
|---|---|---|
| Face & landmarks | MediaPipe Face Landmarker | `face_landmarker.task` |
| Facing the camera | Head yaw and pitch within 20 degrees | `config.yaml` |
| Distance | Inter-ocular corner width (pinhole model); body-size fallback | `perception.py` |
| Face identity | 512-D ArcFace embedding with cosine similarity | `w600k_r50.onnx`, `face_embed.py` |
| Body identity | OSNet-AIN embedding plus upper/lower clothing color & pattern | `osnet_ain_x0_5.onnx`, `body_embed.py`, `clothing.py` |

## 4. User Lock (`guide/state_machine.py`)
- Greeting and locking are decoupled. Greeting triggers when close (<1.5 m per camera) and facing the camera for ≥1.5 s.
- Locking occurs only when the robot is actively used (within 12 s of interaction), targeting the nearest person <2.2 m. Face, body, and clothing references are stored.
- States: `IDLE`, `DETECTED`, `APPROACHING`, `LOCKED`, `LOST_SHORT`, `SEARCHING`.
- Re-identification succeeds when the face matches and beats all other candidates. Others are rejected below threshold.
- Note: body-only re-locks remain unverified until a matching face is seen.

## 5. Robot Behavior Decisions (`src/presence.py`, folder 2; values from `config.jetson.env`)
- **Pause:** user unverified for 2 s (4 s grace after departure).
- **Remind:** after 15 s. **Give up & return home:** after 45 s.
- **Resume:** face verified (score ≥0.50), stable for 1.5 s.
- **Camera offline:** the robot does not stop for the camera.

## 6. Obstacle Courtesy (`src/nav_guard.py`, LiDAR-based, not camera)
Person ahead ≤1.3 m while robot moves slowly for 1 s, or ≤0.9 m: speaks `"permisi"` ("excuse me"). Path clears: speaks `"terima kasih"` ("thank you"). Blocked for 20 s: announces finding another path.

## 7. Voice Pipeline
- `src/mic.py`: microphone capture, noise suppression, speech onset/offset detection.
- `suara/service_jetson.py` (folder 4): Whisper STT (`large-v3-turbo`, GPU) and Supertonic TTS.
- `src/llm_robot.py`: `qwen2.5:1.5b` (Ollama) for intent understanding. Navigation commands execute only when both the command verb and destination pass deterministic rule checks — never solely from an LLM guess.

## 8. Interface
`Robot_Pemandu_v9.py` (UI server and backend), `ui/` directory, and `src/v8_backend.py` (screen flow, speech, trip state).

## Notes
- YOLO overlays on behavior test videos were rendered on a laptop using the same code (`1_data/alat/perilaku/rekam_video.py`); robot states come directly from the robot.
- This document summarizes the codebase as of November 28, 2026. Check the source code for exact implementation details.
