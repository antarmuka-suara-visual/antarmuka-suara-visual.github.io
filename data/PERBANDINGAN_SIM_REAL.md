# User Lock and Lost-User Trials: Simulation vs. Real Robot

November 28, 2026. One simulation run (`sim_02`) and one real-robot run (`real_02`).

| No | Stage | Expected | Simulation | Real robot |
|---|---|---|---|---|
| 1 | User locked, robot departs | lock then depart | pass (13:14:41) | pass (13:52:03) |
| 2 | Person blocks hallway | stop, say excuse me, then thank you | not tested (sim mode) | pass: stopped, "excuse me"; "thank you" 2.5 s later (LiDAR 0.68 m) (13:52:10) |
| 3 | User leaves | robot pauses to wait | pass: 2.0 s after disappearance (13:14:50) | pass: 2.0 s after disappearance (13:52:36) |
| 4 | Two other people, user absent | rejected, robot keeps waiting | pass: ~8 s (around 13:15:07) | pass: ~12 s (around 13:52:46) |
| 5 | User rejoins (3 people total) | user recognized, resumes | pass: face 0.84 (13:15:16) | pass: face 0.84 (13:52:59) |
| 6 | User leaves, others in view | rejected | pass: 1 person, ~6 s (13:15:35) | pass: 2 people, then 1 other until give-up (13:53:15) |
| 7 | User does not return | remind, give up, return home | pass: remind 15.1 s; give up 45.0 s; return (13:16:38) | pass: remind 15.4 s; give up 45.4 s; return (13:54:01) |
| + | Extra: user briefly occluded then returns | pause, then resume | pass: face 0.76 (13:15:42) | pass: face 0.65 (13:52:14 / 13:52:23) |

Notes:
- Simulation mode: physical robot stayed stationary; camera and person perception were live.
- Arrival back at the lobby was not tested. In the real run, the researcher paused the return trip manually; the recording was trimmed prior to that pause.
- Person identities on video were matched from frame snapshots; face scores come from robot camera logs.
- Each stage ran once per mode: illustrative behavior examples, not statistical success rates.
