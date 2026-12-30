# Guide Robot v9 — User UI + Latest Integrated Backend

## Run on Laptop
Download the ZIP to Downloads first:

```bash
cd ~
unzip ~/Downloads/robot_pemandu_ta_v9_terintegrasi.zip -d ~
cd ~/robot_pemandu_ta_v9
source ~/robot_pemandu_ta/.venv/bin/activate
bash run_v9.sh
```

The new folder does not overwrite `robot_pemandu_ta` or the earlier v8 version.
The UI opens in the local browser. Press `F11` for fullscreen, `Ctrl+C` in the terminal to stop.
The launcher starts `Robot_Pemandu_v9.py` and attempts to start local Ollama if installed but not running. It does not download the LLM model.
Direct Python: `python Robot_Pemandu_v9.py` (Ollama must already be running).
Alternative entry point: `python ui/touchscreen.py`.
Run the v9 file from this package, not the original Python copy in `reference/`; the original copy is a standalone UI without backend integration.

## UI
HTML/assets are taken from the provided `Robot_Pemandu_v9.py`. The v9 style additions that enlarge the destination and lecturer list menus are preserved verbatim.
CSS, logo, images, layout, eye/mouth animations, and lecturer names are unchanged.
Only event handlers wired to the Python backend and user-friendly conversation messages from earlier updates are retained.
The original version is kept in `reference/Robot_Pemandu_v9_original.py` and the HTML reference.

## Retained Integration Features
- 10 lecturers and 56 aliases linked to SQLite.
- Full names and honorific nicknames: Pak Sus, Pak Ubai, Pak Yani, Pak Pang, Bu Orin, Bu Fanda, Pak Al, Pak Rian, Pak Roni, Pak Isa.
- Laptop microphone -> Faster-Whisper -> local/LLM intent -> SQLite -> TTS response.
- Location questions, "who is Mr. Sus", a lecturer name alone, or "I want to meet Mr. Sus" ONLY answer with the department room; they do not offer or start guiding.
- "Take me to Mr. Sus" or "Bring me to Ms. Orin" starts automatic navigation immediately after the target and waypoint are validated, without waiting for TTS to finish.
- Answering "yes" after location info is not treated as permission to start navigation.
- Manual speech triggers on greeting, selecting a department/lecturer, Start Navigation, cancel, and simulated arrival.
- Guiding utterance: `"Okay, I will guide you to Mr. Sus's room in the Computer Engineering room."`
- Manual speech is interrupted by the next click or microphone press so audio does not overlap.
- The UI does not expose model loading states, raw transcripts, or technical exceptions. The panel shows only simple messages and robot replies.
- Process/error details remain available in the terminal/browser console for debugging.

## Model & Voice Configuration
Defaults: `qwen2.5:1.5b` on Ollama, Faster-Whisper `base` on CPU, and `edge-tts` if Piper is not configured. Models are not bundled.
The LLM/Whisper models must be pre-cached to work offline without an initial download.
Piper and all local models require local setup on the target device.

If `config.env` exists in the v9 folder, the launcher loads it. Otherwise, it falls back to `~/robot_pemandu_ta_v8_nav_otomatis/config.env` if present. Use ABSOLUTE model paths so they remain valid if folders move.
Exported `PIPER_MODEL` / `OLLAMA_MODEL` / `WHISPER_MODEL` environment variables are also supported.
Running Python directly does not read `config.env`; use the shell launcher instead.

Piper: `export PIPER_MODEL='/abs/path/model.onnx'`, then `bash run_v9.sh`.
The Piper CLI must be on `PATH` or specified via `PIPER_BIN`.
The model's JSON configuration must be available alongside it.
If `PIPER_MODEL` is set but loading fails, the error is logged/shown rather than falsely claiming success. Without Piper, `edge-tts` requires internet.
Audio playback uses `ffplay`; Ubuntu may require `ffmpeg` and `libportaudio2`.

## Dependencies
If modules are missing, create a separate v9 virtual environment so the main project environment stays unchanged:

```bash
cd ~/robot_pemandu_ta_v9
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements_v9.txt
```

Optional Piper: `python -m pip install piper-tts`
Optional desktop mode: `python -m pip install pywebview`
Optional desktop command: `python Robot_Pemandu_v9.py --desktop --fullscreen` (requires system GUI support; standard browsers do not need `pywebview`).

## Database, Rooms, and Motion — Important Limits
The packaged database is an updated archive snapshot; local changes made after that archive are not automatically included. Do not overwrite the primary database with the packaged copy.
All Computer Engineering lecturers map to `wp_komputer`, Electrical Engineering to `wp_elektro`, Lobby to `wp_lobi`.
Mappings reflect UI department rooms rather than real-time lecturer presence tracking.
In standalone laptop mode, navigation is a 9-second SIMULATION rather than ROS 2/motor/physical arrival.
Short-term conversation memory resides in RAM and is not persistent.

## Laptop/Jetson and Performance
This package does not claim latency speedups. Default recording duration is 5 s and Whisper/TTS follow previous settings. Latency optimization requires separate measurement. When moving to Jetson, create a fresh ARM64 virtual environment rather than copying the laptop `.venv`. CUDA/Whisper/Piper must match JetPack.

## Tests
```bash
python tests/test_intents.py
python tests/test_strict_navigation.py
python tests/test_manual_speech.py
python tests/test_navigation_wording.py
```

Browser validation compared 16 screenshots of the original and integrated v9 UI at 1366x768 with clock/animations frozen. Manual events, text API, navigation transitions before TTS completes, cancellation/simulated arrival, and hiding of technical status were verified. Voice/mic tests used mocks; physical audio hardware, live models, and Jetson deployment still require on-device testing.
