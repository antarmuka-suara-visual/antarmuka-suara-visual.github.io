# Voice Test Session Notes (Rio), November 27, 2026 (45 utterances, 1 speaker)
Noise measured at the microphone: quiet `48`, medium `56`, loud `67 dB(A)` (uncalibrated smartphone; one reading per level). Distances `0.5 / 1.0 / 1.5 m`. App in simulation mode, camera disabled, Brio mic gain `125%`.
Tables regenerated with: `python3 alat/olah.py`

## Deviations from Protocol (Logged)
1. Items 3 and 5 were re-recorded: the recorder failed to save audio on the first attempt (initial outcomes were also correct; logged in `dikeluarkan.csv`). Button missed due to tool lag; fixed before item 6.
2. Item 6 first attempt excluded: recorded utterance was not the test phrase (researcher decision); re-recorded in the next session.
3. Multi-hour break after block 1; Jetson 1 restarted between items 11 and 12 (mic gain restored to `125%`).
4. Items 21–25: initially logged as 1.5 m (56 dB); actual distance was 0.5 m per researcher and corrected (pre-correction file preserved). Items 16–20 were subsequently recorded at 1.5 m.
5. Block order followed the researcher's sequence (at 56 dB: 0.5, 1.0, 1.5 m) rather than the randomized form order.
6. Item 19: researcher confirmed the correct phrase was spoken; misrecognition counted in results.
7. Item 32: robot self-triggered on a short ambient sound (67 dB; `kejadian.csv`, `audio_kejadian/`). The speaker's first actual utterance was scored from the log; audio file missing (44/45 audio files present).
8. First row of several blocks had a higher capture threshold (`0.160`) than usual (`0.045–0.12`).

## Scope & Limitations
5 utterances per combination, single speaker: confidence intervals are wide. Do not claim differences between combinations as statistically significant.

# Camera Greeting Session, November 27, 2026 (18 trials, 1 person: Rio)
3 distances × (3 facing + 3 not facing), randomized order per distance. Background noise off, simulation mode, Brio camera, perception on Jetson 2.
Cue: 1 beep = enter, 2 beeps (10 s later) = exit; 20 s gap between trials. "Greeted" = app log recorded a greeting within the 10 s window.
Latency is measured FROM THE BEEP, so it includes walking time and the 1.5 s gaze requirement — not pure system latency.
Gaze direction followed the checklist and was not instrument-verified. One initial trial (0.5 m, facing) was excluded.
Greeting threshold in code is roughly 1.5–1.6 m, putting 1.5 m right at the boundary.
Jetson 2 had ~145 MB RAM free when camera, voice, and LLM ran simultaneously. Voice tests were run with the camera OFF.
Camera-estimated distances upon greeting (`log_kamera_jetson2.txt`, `person_engaged`): tape 0.5 m → `0.79 / 0.78 / 0.82 m`; tape 1.0 m → `1.31 / 1.19 / 1.26 m`.
The camera reads ~0.2–0.3 m farther than tape distance. At 1.5 m (~1.75 m estimated), it exceeds the 1.5 m threshold, and zero `person_engaged` events fired in that block.

# User Lock / Lost-User Test, SIMULATION Mode, November 28, 2026 (`sim_02`, 1 run, 3 people)
Simulation app (`SIM_SPEED 0.3`, physical robot stationary), live camera and perception (Jetson 2). Brio tilt readjusted compared to Nov 27 greeting trials.
Earlier runs: `uji_diam_01` (recorder test) and `sim_01` (removed per researcher request).
`sim_02` accepted despite deviating from planned order. Untested: another person lingering until give-up; obstacle blocking.

# User Lock / Lost-User Test, REAL ROBOT, November 28, 2026 (`real_02`)
Destination: Pak Rian's desk. Recording accepted and trimmed at 235 s (before the researcher intentionally pressed Pause during the return trip). Lobby arrival untested.
Excluded runs: `real_01` (route rejected), `coba_pintu_01` (canceled; obstacle moved to hallway). Navigation software was fixed prior to `real_02`.
Comparison table: `PERBANDINGAN_SIM_REAL.md` / `.csv`.
