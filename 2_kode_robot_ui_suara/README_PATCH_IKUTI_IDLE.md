# Navigation Wording and Post-Arrival Idle Patch
Patch for an existing `~/robot_pemandu_ta_v9` installation, not a standalone application.
Stop the running app with `Ctrl+C` before applying.

```bash
unzip -o ~/Downloads/patch_v9_ikuti_saya_idle.zip -d ~
cd ~/robot_pemandu_ta_v9
source ~/robot_pemandu_ta/.venv/bin/activate
bash run_v9.sh
```

Both manual and voice navigation-start utterances end with `"Silakan ikuti saya."` ("Please follow me.")
Example: `"Oke, saya antar ke ruangan Pak Sus di ruang Teknik Komputer. Silakan ikuti saya."` The Lobby destination uses the same invitation.

On the arrival screen, the app waits for the arrival utterance to finish. Afterward, if there is no interaction for 10 seconds, the screen automatically returns to idle. Touch/click, keyboard, or scroll resets the timer. Mouse movement without clicking does not reset it. The Return to Home button continues to work immediately.
The timer is cleared when leaving the arrival screen so it cannot interfere with the next user. `ARRIVAL_IDLE_SECONDS` can be configured between 1 and 600 seconds (default: `10`).

The UI remains v9 with no CSS/layout changes, extra buttons, or countdown display.
Location-only rules, automatic navigation from guiding commands, manual speech, nicknames, and hiding technical text are preserved.
Does not overwrite the database, `config.env`, or main project folder.

Returning to idle is a screen transition only, NOT a physical robot return to the lobby.
Navigation in standalone mode remains a 9-second simulation. Browser tests used a 2-second timer for speed; the packaged default remains 10 seconds. Tests used mocked audio; real speakers, Whisper, and live models require on-device verification.
