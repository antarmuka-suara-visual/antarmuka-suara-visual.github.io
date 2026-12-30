---
title: "Data Collection Protocol: Voice and Interaction for Tela Robot"
subtitle: "Revision 3, November 27, 2026. Single speaker (Rio)."
---

# 1. Noise Levels (Decibels)
Measured at the **robot microphone** in dB(A) using the same smartphone sound-meter app, slow response, over 10 s with no speech.

| Level | Target at mic | Allowed | Method |
|---|---|---|---|
| Quiet | ambient room noise | max 48 dB(A) | speaker off; record measured value |
| Medium | 55 dB(A) | 53–57 | crowd audio playback, adjust volume |
| Loud | 65 dB(A) | 63–67 | same crowd audio, higher volume |

- Measure before each noise block and record in `dba_terukur`.
- Keep speaker placement and audio track fixed.
- Uncalibrated smartphone; document device model and app name in the report.

# 2. Distances
`0.5`, `1.0`, `1.5 m` from robot microphone to speaker's mouth (standing, facing robot). Mark the floor with tape. Speak at a consistent normal volume at every distance.

# 3. Test Utterances (Identical Across Conditions)
*(Kept in Indonesian as spoken to the robot during evaluation.)*

| No | Utterance (ID) | English gloss | Expected intent | Departs? | Words |
|---|---|---|---|---|---|
| 1 | `Antarkan saya ke Pak Rian` | Take me to Mr. Rian | `navigate` (Electrical Eng.) | Yes | 5 |
| 2 | `Di mana ruangan Pak Yani?` | Where is Mr. Yani's room? | `ask_location` (Computer Eng.) | No | 5 |
| 3 | `Tolong antar saya ke Bu Fanda` | Please take me to Ms. Fanda | `navigate` (polite request) | Yes | 6 |
| 4 | `Antar saya ke Lobi` | Take me to the Lobby | `navigate` (room) | Yes | 4 |
| 5 | `Ruangan apa saja yang bisa dituju?` | Which rooms can I go to? | `list_destinations` | No | 6 |

# 4. Trial Counts
| Test | Design | Count | Form |
|---|---|---|---|
| U1 Voice (Rio) | 3 noise × 3 distance × 5 utterances | 45 utterances (5/cell, 9/sentence) | `1_suara.csv` |
| U2 Robot listening test | CANCELED by researcher (Nov 27) | 0 | - |
| U3 Camera greeting | 3 distance × (3 facing + 3 not facing), random order | 18 (3/cell) | `3_sapaan_kamera.csv` |
| U4 Lost user | 4 scenarios × 1 (real robot; qualitative demo) | 4 runs | `4_pengguna_hilang.csv` |
| U5 Blocking person | 1× real robot (LiDAR obstacle alert) | 1 event | `5_orang_menghalangi.csv` |

Estimated total duration: 1–1.5 hours.

# 5. Rules
- One fixed robot configuration (two Jetsons). Camera OFF during voice trials; ON during greeting and lost-user trials.
- Follow the numbered form order.
- Speak each sentence **once**. Uncaptured = scored `0`, not repeated.
- Repeat only for clear external disturbances and log the reason.
- Voice tests run in navigation simulation mode (physical robot stationary). Real-robot motion tested at the end.

# 6. Metrics
| Metric | Definition |
|---|---|
| Capture rate | Captured utterances / 45, broken down by distance and noise |
| WER | (substitutions + deletions + insertions) / reference words. Reported for captured and all (uncaptured = 100%) |
| Correct command | Intent and destination match table / total utterances |
| Wrong movement | Robot would depart when it should not, or to the wrong destination |
| Latency | End of speech to first spoken response (median, min, max) |
| Effective distance | Farthest distance achieving ≥4/5 correct commands per noise level |
| Greeting | Greeted when facing; false greeting when not facing; latency |
| Lost user | Pause, latency, and decision matching scenario |

# 7. Scope & Limitations (Required Disclosure)
Single speaker, 5 trials per cell: results describe performance with one speaker's voice in the test room, not general users. Low-volume utterances are intentionally rejected by the app, influencing capture distance. Distances stop at 1.5 m, so maximum range is untested. Greeting threshold is roughly 1.5–1.6 m.

# 8. Before Starting
1. Install the automated recorder (`tools/record_voice.sh`, see `tools/STEPS.md`) and test 3 pilot utterances.
2. Start and verify the Jetson 2 camera.
3. Run 3 dry-run utterances to confirm the workflow.
