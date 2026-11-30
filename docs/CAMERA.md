# Camera awareness

An optional, opt-in feature. The agent gets a short, hedged hint about how you look and sound while you talk, so it can ask instead of guess. It is for you using it on yourself.

## What happens to your picture
- The camera runs in your browser. Pictures never go to the server and are never saved.
- A worker in the browser turns each picture into numbers (face expressions, head movement, posture). The pictures are shrunk to 480 px wide first.
- Only a short list of words and levels (for example `smile: strong`) is sent with your message, once, and only while the camera is on and detection is running. The server turns it into one hedged line for that turn and does not store it.
- Nothing is sent between your messages.

## Turning it on
1. Account menu or the camera button next to the microphone: agree to the note, pick a camera, switch on.
2. The first time, the two model files (about 4 MB) are downloaded to `voices/vision/`. Check them any time with `agentforge camera status`; fetch them ahead of time with `agentforge camera prepare`.
3. Optional: open the cue panel and press Calibrate (20 s, relaxed face) so cues are relative to you.
4. Voice hints (pace, loudness, pauses) are added for turns you speak when Voice ID accepts the voice.

## What it does when conditions are bad
| Situation | What happens |
|---|---|
| Too dark (three dark readings in a row) | Camera hints are paused. Status shows "paused: too dark". Voice hints still work. It resumes after two bright readings. |
| Camera covered, blocked or switched off by the system | Same pause, "paused: camera blocked". Resumes when the picture returns. |
| Camera unplugged or taken by another app | The track ends and the camera is switched off with a message. |
| More than one face | Only the largest face is used. If two faces are about equal in size, no face cue is read. |
| Glasses, beard, a high camera angle | Cues get noisier. Calibrating helps. Without calibration, face and posture cues must be strong to be mentioned. |
| Low battery (under 20 percent, not charging) | Detection runs at 4 frames a second instead of 8. |
| Tab hidden | No pictures are processed. |
| Detector stops answering for 5 s | Detection is stopped and the panel says why. |

## Limits
- Cues are noisy and differ between people and cultures. The agent is told to treat them as a hint and ask.
- No mood, stress or honesty verdicts are made.
- Not a medical or safety tool.
- Employers and schools, especially in the EU, should keep it off for staff and students unless a lawyer has reviewed it; the EU AI Act restricts inferring emotions from biometric data in those settings.
- The MediaPipe code and model licences have not been formally checked.

## Command line
```
agentforge camera status            # are the model files here?
agentforge camera prepare           # download them once; waits until done
agentforge camera prepare --no-wait
agentforge --json camera status
```
The camera itself cannot be started from the command line; it needs your browser's permission.

## Tests
`tests/frontend_camera.mjs`, `frontend_cues.mjs`, `frontend_cuescalib.mjs`, `frontend_cuesdetect.mjs`, `frontend_fusion.mjs`, `frontend_awareness.mjs`, `frontend_camguard.mjs`, `tests/awareness_context_test.py`, `tests/camera_cli_test.py`.
