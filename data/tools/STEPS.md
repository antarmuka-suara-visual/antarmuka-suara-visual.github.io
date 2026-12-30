# Data Collection Steps (Ordered)

## Before the Session
- [ ] Jetson 1 and Jetson 2 powered on, inter-Jetson LAN cable connected, laptop on same Wi-Fi. Check: `robot ip`, `robot status`.
- [ ] Floor tape marked at `0.5`, `1.0`, and `1.5 m` from the robot microphone.
- [ ] Noise speaker at a fixed position, crowd audio ready. Smartphone dB meter ready.
- [ ] Participant consent form signed.

## Voice Session (45 utterances, ~30 minutes)
1. `cd ~/data_real_rio/data_baru_fix` then `tools/record_voice.sh siap` (must show "SIMULATION mode").
2. Run 3 pilot utterances first; once smooth, delete pilot output on the robot: `ssh ros@$(cat ~/.cache/robot_ctl_ip) rm -r uji_rio/hasil`.
3. `tools/record_voice.sh mulai`
   - Enter measured dB when prompted (quiet max 48, 55, 65 dB(A) at mic position).
   - Per row: press Enter → tap **Speak** on screen → say the sentence ONCE.
   - Wait for the robot to finish speaking; press Back if still on the Speak screen.
   - Do not repeat failed attempts. Use `u` only for clear external disturbances (reason required).
   - `q` quits; running `mulai` again resumes.
4. `tools/record_voice.sh selesai` (restores real mode).

## Other Tests (Manual Form Entry)
5. Camera greeting (18 trials, Jetson 2 camera enabled), lost user (4 scenarios).
6. Finally, one real-robot trial (after `selesai`, lock localization first).

## After Data Collection
7. Back up `data/mentah/`; compute WER, capture rate, and latency by distance and noise.
8. Replay audio on alternative Whisper models offline.

## Status on November 27 (Paused, Resumed Next Day)
- Completed: voice 45/45, camera greeting 18/18. Tables in `data/hasil` (`analyze.py`, `analyze_greeting.py`).
- Pending: lost-user test (real robot; "replaced by another person" scenario recommended), one real-robot run.
- Before resuming: check `robot ip`; Jetson 2 camera does not autostart on boot (`sudo systemctl start guide-camera`, then `robot kamera nyala`).
