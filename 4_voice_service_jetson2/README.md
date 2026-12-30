# Jetson 2: LLM, Voice, and Camera Services for the Guide Robot

Jetson 2 replaces the laptop's role: language model (LLM), voice (STT and TTS), and Brio camera perception.
Jetson 1 (on the robot) remains responsible for navigation (Nav2), touchscreen UI, microphone, speaker, and the physical Brio camera.

Dedicated wired network (no Wi-Fi dependency): `jetson1` `192.168.77.1`, `jetson2` `192.168.77.2`, laptop `192.168.77.10`.

## Folder Map
| Folder | Contents |
|---|---|
| `llm/` | Ollama and language model (currently `qwen2.5:1.5b`), model notes, speed tests |
| `voice/` | Voice service: speech recognition (Whisper) and synthesis (Supertonic), port 8768; `audio_cache/` for fixed phrases |
| `camera/` | Guide camera service: person detection, user lock, face/body embeddings; `model/` stores weights; port 8766 (presence to Jetson 1) |
| `config/` | Configuration files (addresses, ports, secrets). The HMAC secret `~/.robot_presence_secret` remains in home with permission 600 |
| `scripts/` | Scripts to start, stop, and health-check all services |
| `log/` | Service logs |
| `backup/` | Backups prior to changes |

## Ports
| Service | Port | Caller |
|---|---|---|
| Voice (STT and TTS) | 8768 | Jetson 1 (`remote_voice.py`) |
| LLM Ollama | 11434 | Jetson 1 (`OLLAMA_URL`) |
| Camera: presence state sent to | 8766 on Jetson 1 | from Jetson 2 |
| Brio video read from | 8767 on Jetson 1 | by camera service |

Convention: folder and file names in this repository are in English. The robot itself (Jetson 1 and Jetson 2) may still use the earlier Indonesian names.
