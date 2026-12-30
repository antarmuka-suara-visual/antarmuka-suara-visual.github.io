# Guide Camera (Logitech BRIO)

Detects people, locks onto the robot user (facing + near), verifies identity via face embeddings,
and searches for / re-locks the user if lost.

## Run (Laptop)
```bash
cd ~/kamera_pemandu
./.venv/bin/python main.py                  # preview; q = quit, r = reset lock
./.venv/bin/python main.py --no-gui         # JSON events only
./.venv/bin/python calibrate.py 1.0         # distance calibration (stand 1.0 m from lens)
./.venv/bin/python tests_state_machine.py   # state-machine unit tests without camera
```
Preview: thick green box = locked target, `ID` = readable face embedding, `match` = similarity to target.

## States
`IDLE → DETECTED → APPROACHING → LOCKED → LOST_SHORT → SEARCHING → IDLE`
- Locking requires: distance < `near_m`, facing the camera, readable face, held for `engage_frames`.
- While `LOCKED`, identity is checked continuously; if the target track's face mismatches for `verify_frames` consecutive frames → `target_lost (identity_mismatch)`.
- Re-lock attempts start immediately after loss: face must be ≥ `face_accept` and exceed other candidates by `face_margin` for `face_confirm_frames`.
- When the face is hidden (e.g., user turns away): identity uses **body embeddings** (OSNet-AIN). The body gallery learns multiple angles continuously while locked, including back views when the user turns around.
- Visible face always overrides body (face veto). If body matching mistakenly re-locks (e.g., identical outfits), the face corrects it once visible.
- Overlapping people (touching bounding boxes) are not embedded to prevent mixing features.
- **Explicit clothing features** (`guide/clothing.py`): color (hue + black/gray/white, softly weighted for exposure robustness) and pattern (edge orientation & density) for upper and lower garments. Lower garment is skipped when cropped by the bottom frame edge. Body score = `body_embed_weight`·OSNet + (1−weight)·clothing; clearly different clothing suppresses the score (`clothing_veto`).
- **Cohort**: other people seen alongside the target (trusted tracks) are stored; candidates must match the target better than the cohort (`body_neg_margin`). Tracks previously seen alongside the target are blacklisted.
- **`verified`**: body-based re-locks carry `verified=false` until a matching face is seen (`target_verified`). The robot should hold major actions (long speech, moving far) until `verified=true`.

## Events (JSON)
`person_detected, person_approaching, person_engaged, target_lost{reason}, searching, target_reacquired{how,score,verified}, target_verified, give_up, person_lost_before_lock`

## Deploying to Jetson Orin Nano
1. Copy this folder (without `.venv`). Keep the `.task` and `.onnx` models in `models/` (`face_landmarker.task`, `w600k_mbf.onnx`, `osnet_ain_x0_5.onnx`).
2. Install JetPack-built PyTorch + torchvision (from NVIDIA/jetson-ai-lab), then:
   `pip install ultralytics opencv-python-headless mediapipe pyyaml` and Jetson `onnxruntime-gpu` (optional; CPU suffices for embeddings).
3. Run `python export_tensorrt.py` once, then update `detector.model` in `config.yaml` to `yolo11n.engine`.
4. The camera is discovered automatically by name (`camera.name_match: BRIO`); no hardcoded `/dev/videoN` needed.
5. ROS 2: `source /opt/ros/humble/setup.bash && python3 ros2/guide_node.py --ros-args -p config:=config.yaml`
   → publishes to `/guide/event` and `/guide/state` (JSON strings).
6. Headless on the robot: pass `--no-gui`.

Note: MediaPipe `aarch64` wheels target Python 3.10 (JetPack 6). If unavailable, replace only `_face_info` in `guide/perception.py`.

## Body Re-ID Model
`models/osnet_ain_x0_5.onnx` is exported via `tools/export_reid_onnx.py` (Torchreid OSNet-AIN, MIT license, weights from LibreYOLO). Weights were trained on research datasets (MSMT17, DukeMTMC-reID, CUHK03); verify their license terms for commercial deployment.

## Daily Laptop Commands (Integrated with UI + Nav2)
| Command | Function |
|---|---|
| `robot nyala` | Start Nav2 + UI app + kiosk **+ Brio camera** (robot streamer starts once, laptop perception connects). Safe to re-run. |
| `robot ulang` | Restart UI app + kiosk only. **Camera is untouched**; perception reconnects automatically. |
| `robot berhenti` | Stop UI app + kiosk (refused while guiding). Camera keeps running. |
| `robot status` | Full health check, including camera, USB status, and perception service. |
| `robot kamera status\|nyala\|berhenti\|log\|log-robot` | Control the camera service only. |
| `robot kamera aktifkan` | Enable autostart at laptop login and Jetson boot (optional). |
| `robot kamera pasang` | Redeploy camera/backend code to the robot without restarting. |

## Robot User-Interaction Rules (Camera)
**Greeting and user locking are decoupled.** Approaching and looking triggers only a greeting; identity locking happens only when the robot is actually used.

| Situation | Robot behavior |
|---|---|
| Person **near (<1 m)**, facing camera continuously for ±2.5 s with readable face (**engaged**). Distant gaze does not greet. | Greets once per **visit** (`welcome`) if ≤1.2 m (engaged retained up to 2.0 m), switches screen to `home`. **Does not lock anyone.** |
| Greeting while **busy** (guiding/returning) or screen not back at idle/home | **Deferred, not dropped**: waits up to 120 s. Dropped only if someone is actively using the screen (<30 s since last touch). |
| Person leaves <8 s and returns | Same visit: does not greet again. |
| Person leaves ≥8 s and re-approaches | **New visit**: greets again. |
| Screen touched / destination selected / voice dialog (robot **in use**) | Locks the **nearest person** (<1.8 m, preferring those facing the camera) within the first 12 s. |
| Crowded room | Selects from people with a readable **face** (face-based distance), not body-height estimate. |
| New visitor touches screen after previous user left | Replaces the old lock. Passers-by during active guiding never replace it. |
| Locked while **unused** for 25 s | Lock released automatically. |
| Locked user disappears while unused for 8 s | Lock released sooner. |
| **Returning** to lobby | Not considered "in use": creates no lock and releases any existing lock. |
| "In use" state unknown (connection drop) | Neither locks nor releases (fail-safe). |
| Guiding, locked user **missing** >4 s (after 6 s grace) | Robot **pauses**, speaks `"It looks like you fell behind…"`, shows banner. Trip stays alive. |
| User returns (face **verified** stably for 1.5 s, <3.5 m) | Trip **resumes** to the same destination. Body similarity alone is insufficient. |
| Waiting 20 s / 45 s | One reminder / gives up, ends trip, returns to lobby. |
| **Cancel** button while paused | Cancels the trip immediately. |
| Camera/perception offline | Robot continues operating normally without pausing for the camera. |
| Greeted person **leaves** during greeting without touching screen | **Greeting speech aborts** after ±1 s (`PRESENCE_GREET_ABORT_S`), screen returns to idle 3 s later (`PRESENCE_IDLE_UNUSED_S`). |
| Greeted person stays but does not touch screen for 10 s | Screen returns to idle. Same visit does not re-wake the screen. |
| Used screen then left | Screen returns to `idle` after 45 s with no person and no touch. |

"In use" = screen touch <10 s ago, active voice dialog, non-return trip, or follow-up prompt.
Settings live in `config.yaml` (`lock.*`, `zones.*`) and `config.jetson.env` (`PRESENCE_*`). Disable holding with `PRESENCE_HOLD=0`.

### Why These Timing Thresholds
The robot moves at ±0.3 m/s. Once the user disappears: tracker coasts 3 frames (±0.25 s), waits `PRESENCE_HOLD_AFTER_S`=**2 s**, then cancels the goal (±0.1–1 s). Total ≈ 2.2–3.5 s (≈ 0.7–1 m traveled).
- **Below ~1.5 s:** risks false stops (passers-by, brief detection flicker, turning head).
- **Above ~3 s:** the robot drifts too far ahead of the user.
`PRESENCE_HOLD_GRACE_S`=4 s lets the user start walking after departure.
Face verification counts only high-quality frames (`yaw<=25`, `pitch<=20`, head uncropped).

### Follower Identity: Preventing Guiding the Wrong Person
The robot treats the follower as PRESENT only when **locked AND verified**.
- **Overlap with another person** (`IoU >= 0.15`, `lock.overlap_iou`) clears verification to guard against tracker ID swaps. Afterward, re-verification requires face >= `lock.face_reverify` (`0.50`) or same-track body+clothing >= `lock.body_reverify` (`0.85`).
- **Re-connected tracks after >= 4 lost frames** (`lock.gap_untrust_frames`) require re-verification; lost tracks are kept for 15 frames (`tracker.max_age_frames`).
- **Body re-locks** remain unverified until a matching face is seen.
- Unverified >2 s while guiding pauses the robot. Resuming requires verified **and** face score >= `PRESENCE_RESUME_FACE_MIN` (`0.48`) when a face is visible.
- Face model: ArcFace ResNet50 (`models/w600k_r50.onnx`, ±7 ms/face on laptop GPU), more discriminative than the earlier MobileFaceNet.
- **Tuning log:** `DATA wajah orang lain vs target: X`. Inspect via `robot kamera log | grep DATA`.

### Watchdogs & Stability
- Laptop perception watchdog: exits with code `77` if a loop stalls >25 s (`service.watchdog_s`), letting systemd restart it.
- Robot video streamer: exits if no frame arrives within 45 s (max 4 restarts/hour, 30 s cooldown).
- Return-to-idle cooldown: 3 s; deferred greetings wait instead of being dropped; hold timeout capped at 45 s.
- Real-data ArcFace R50 thresholds (other people: 0.20–0.30; target user: 0.55–1.0): `face_accept` `0.45`, `face_mismatch` `0.35`, `face_reverify` `0.50`.

### Crowded Lobby Robustness
- **Margin-based verification:** user must clearly beat every other visible person (face margin >= `0.10`; body+clothing without face >= `0.15`). Ties stay unverified.
- **ID-swap recovery:** if the user's identity is clearly verified on ANOTHER track for 8 frames (face >= `0.55` & margin >= `0.15`, or body+clothing >= `0.85` & margin >= `0.20`), the lock switches to that track (`target_switched`).
- **Clothing veto** prevents matching similarly shaped people wearing different outfits.
- **Gallery hygiene:** new body views are learned only when clothing remains consistent (`lock.learn_cloth_min` `0.60`).

### Avoiding Premature Give-Up While Waiting
Previously the tracker gave up after 30 s even though the robot waited up to 45 s (`PRESENCE_HOLD_MAX_S`), erasing the user profile prematurely. While busy (guiding), the limit is now `lock.give_up_busy_s` = `120 s`. When idle, the original 30 s limit and 8 s release still apply.
