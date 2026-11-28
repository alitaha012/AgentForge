# Voice ID plan: the builder answers only its owner

Goal: the person enrolls their voice once. When they say the trigger word, the builder starts a conversation, keeps going with them, and **ignores anyone else who speaks** (no reply, no action). Fully local; no audio leaves the machine.

## 1. How it works (the best fit for this project)

A speaker-verification model turns a short clip of speech into a fixed-size vector (a *voiceprint*). Enrollment stores the average of a few clips. Later, each spoken turn is turned into a vector and compared to the stored one with cosine similarity; above a threshold = same person. This is the standard method (ECAPA-TDNN style embeddings + cosine score) and the threshold trades false accepts against false rejects.

**Engine choice: sherpa-onnx (speaker embedding model, ONNX, CPU).**
- It already offers speaker identification and verification, with Python and JavaScript/WebAssembly APIs, so the same model can run on the server now and in the browser or Flutter later.
- No PyTorch: SpeechBrain and Resemblyzer pull in torch (large). We keep `requirements-voice.txt` light (faster-whisper + sherpa-onnx + a ~30 MB model, downloaded once like the Whisper model).
- Cloud/commercial options (Picovoice Eagle etc.) are rejected: they need a key and cloud licensing, against the local-first rule.
- Model to be fixed in task V1 by a measured comparison (candidates: ECAPA-TDNN, CAM++, ERes2Net).

**Where it runs: the backend**, next to Whisper. The browser already records each utterance (VAD) and uploads it to `/api/voice/transcribe`; the same clip is scored in the same request, so there is no second upload and no second decode.

## 2. Behaviour (state machine)

```
idle ──hears wake word + voice matches owner──► session (owner)
session: every utterance → score
   match      → send to the builder (reply as today)
   no match   → ignore silently, keep the session open, show "Heard someone else — ignored"
   uncertain  → treated as no match; one calm line the first time: "Not sure it was you"
session ends on: silence timeout, "stop" phrase, mode switch
wake word spoken by someone else → ignored (no session)
```
Rules that make it usable:
- **Short utterances** (under ~1 s: "yes", "ok") are unreliable for any voiceprint. Within a continuity window (about 8 s after a verified turn, same VAD segment chain) a short turn inherits the previous verdict; outside it, a short turn needs the wake word again.
- **Own voice echo**: the builder's spoken replies are already excluded (echo check); verification adds a second guard.
- **Audio from a speaker/phone is not a security boundary.** Research shows replayed recordings raise false acceptance more than synthesis does, and replay detectors generalise poorly across devices. So Voice ID is a *convenience filter*, never the approval step: approvals, deletions and spending still need a click.
- **Privacy:** store only the vector (a few hundred numbers), never the enrollment audio. Per user, isolated like all other data, with a delete button and CLI delete. Treat it as biometric data in docs.
- **Off switch:** Voice ID off = today's behaviour. Not enrolled = today's behaviour plus a nudge to enroll.

## 3. Tasks (each is shippable and testable on its own)

| # | Task | Output | Done when | Depends |
|---|---|---|---|---|
| V1 | **Model spike + threshold** | script comparing 2–3 models on your voice (EN + Arabic), 2–3 other voices, and Piper TTS voices from `voices/`; chosen model + default threshold + uncertain band | numbers in the doc: false-accept / false-reject at the chosen threshold, on clips of 1 s, 2 s and 4 s | – |
| V2 | **Speaker service** | `backend/features/voice/speaker.py`: lazy model load, `embed(wav)`, `score(a, b)`, `available()`, `how_to_install()`; `sherpa-onnx` added to `requirements-voice.txt`; model downloaded once | unit tests: same clip scores ~1, different synthetic voices score low, clips under 0.5 s rejected | V1 |
| V3 | **Storage** | `voiceprints` table (user, vector, model id, sample count, threshold, created), repository, migration, per-user isolation | two users cannot read or match each other's; delete removes the row | V2 |
| V4 | **API** | `POST /api/voice/enroll` (clips), `GET /api/voice/id` (status), `DELETE /api/voice/id`, `POST /api/voice/verify`; `/transcribe` gains `verify=1` returning text + score + decision in one call | API tests incl. auth, size limits, no-model 501 message, wrong user | V3 |
| V5 | **Enrollment screen** | guided capture: 5 short phrases (EN/AR), live level meter, per-clip quality check (length, loudness, noise), progress, "test it" step, re-record, delete | a person enrolls in about 30 s; a poor clip is rejected with a plain reason | V4 |
| V6 | **Listener gating** | owner-only session in the listener (wake word must also match the voice; non-owner turns ignored; continuity window for short turns; indicator "Only answering you") | jsdom tests of the state machine with fake scores; manual test with two people | V4 |
| V7 | **Settings + tuning** | Voice ID toggle, Strict / Normal / Relaxed (moves the threshold), "last scores" debug line, auto-calibration from enrollment clips | changing strictness changes accept/reject on recorded test clips | V5, V6 |
| V8 | **CLI + modes** | `agentforge voice enroll/status/delete`; LiveKit mode uses the participant identity instead of the voiceprint; Flutter later reuses the same API | CLI test; LiveKit path documented | V4 |
| V9 | **Tests + report** | synthetic two-speaker test suite (Piper voices), full suite green, short results table (accuracy by clip length, latency per turn) | all green; numbers recorded in the doc | V6 |
| V10 | **Docs** | `docs/INTEGRATIONS.md` section, privacy and limits note (replay, twins, illness, noisy rooms) | reproducible install steps | V9 |

Suggested order: V1 → V2 → V3 → V4 → (V5 and V6 in parallel) → V7 → V9 → V8 → V10. V1 to V4 is backend only and can be tested without a microphone.

## 4. Risks and how each is handled

- **Wake word is short** → verify on the whole utterance that contains it (wake word plus the start of the request) and use the continuity window; if still too short, ask for the wake word again rather than guessing.
- **Arabic and accents** → models are trained mostly on English data; V1 measures your Arabic specifically and sets the default threshold from your data.
- **Voice changes (cold, tired, different mic)** → uncertain band instead of a hard cut; optional adding of high-confidence turns to the voiceprint (capped, off by default).
- **Noisy room / two people at once** → overlapped speech scores as "not you"; the builder simply does not answer, which is the safe failure.
- **Latency** → embedding a 2 s clip on CPU should be tens of milliseconds; V9 records the real number.
- **Your uncommitted voice work** (`live.js`, `voice.js`, `listener.js`, `voice/*`) is in the same files as V6. V1–V5 do not touch them; V6 should start after that work is committed.

## 5. Decisions (answered)

1. Language for now: English only.
2. Voice ID is off until a voice is enrolled; once enrolled it is used for the wake word and the session.
3. Each user enrols only their own voice.

## 6. Progress

### V1 – model spike (done)

Setup: 40 synthetic English speakers (LibriTTS-R voices through Piper), 6 clips each (1–2 s commands, 3–5 s requests, one 8 s request). Enrolment = 3 longer clips; tests = the short commands, other texts. 3 models through sherpa-onnx, 16 kHz.

| Model | Size | ms / clip | Short clips: FRR / FAR at equal-error | Medium clips |
|---|---|---|---|---|
| wespeaker ResNet34 | 27 MB | 59 | 8.3 % / 8.2 % | 2.5 % / 2.5 % |
| 3D-Speaker CAM++ | 30 MB | 38 | 1.7 % / 1.6 % | 0 % / 0 % |
| **NeMo TitaNet-small** | 40 MB | 30 | **0.8 % / 0.5 %** | 0 % / 0 % |

TitaNet-small is the default (best on short turns, smallest vector, fastest). Its scores (cosine) in more detail:

| Condition | Owner mean | Other-voice mean (99th pct) | Equal-error point |
|---|---|---|---|
| clean | 0.78 | 0.39 (0.66) | 0.68 |
| 20 dB noise | 0.68 | 0.32 (0.58) | 0.57 |
| 10 dB noise | 0.59 | 0.27 (0.54) | 0.48 |

Levels first set below the clean equal-error point to leave room for noise: strict 0.65 · normal 0.55 · relaxed 0.45. **The V9 run below showed that was too lenient, so they are now strict 0.70 · normal 0.60 · relaxed 0.50**, with an "uncertain" band 0.08 under the threshold (treated as not you).

Limits of this test: the "speakers" are synthetic, which is easier than real people, and it covers English only. Real numbers on your own microphone come from the V5 test step and the V7 calibration. The TitaNet licence should be checked before any redistribution; the model is downloaded by the user's own machine on first use, not shipped in the repository.

### V2–V4 (done, commit af5afd9)

- `backend/features/voice/speaker.py`: model download (once, into `voices/speaker/`), `embed`, `verify`, clip checks (too short, quiet, loud).
- `backend/features/voice/voiceprints.py` + table `voiceprints`: vectors only, one row per user, capped at 12 samples, enrolled from 3.
- `backend/features/voice/id_router.py`: `GET /api/voice/id`, `POST /enroll`, `POST /verify`, `PUT /strictness`, `DELETE`.
- Deviation from section 3: `/transcribe` does not get `verify=1` yet, because `router.py` has uncommitted voice work; V6 adds it (the function `speaker.verify` is ready). The listener can call `/api/voice/id/verify` meanwhile.
- Real check through the API with two different voices: owner 0.83 (2.2 s turn) and 0.72 (0.8 s turn); another voice 0.36 and 0.27; about 10–27 ms per turn on CPU.

### V5–V8 (done)

- V5 `frontend/js/features/voiceid.js`: enrolment dialog (five phrases, meter, test, strictness, delete), commit acacf31.
- V6 `backend/features/voice/gate.py` + `verify=1` on `POST /api/voice`: another voice gets no transcription; a short turn is read and marked short. `frontend/js/features/voicegate.js`: match reads, short reads only within 8 s of your last matched turn, standby wake needs a match, no short wake. The `listener.js` / `live.js` wiring is in the working tree with the other voice work (those files are not committed yet).
- V7: last ten checks per user in memory (`GET /api/voice/id/recent`), and a strictness suggestion after three tests in the dialog.
- V8: `agentforge voice status | enroll | test | strictness | recent | delete`; LiveKit rooms are owner-only by participant identity (the worker listens to the first `user-...` participant only), no voiceprint there.

### V10 – docs (done)

`docs/INTEGRATIONS.md`, section "Make the builder answer only you (Voice ID)": install, enrolment, behaviour, strictness table, privacy and limits.

### V9 – benchmark (done)

`python scripts/voiceid_bench.py --voice en_US-libritts_r-medium.onnx` (needs piper-tts and the speaker model). 40 synthetic people (random LibriTTS-R voices), each enrolled on 5 clips, tested with 3 other sentences cut to 0.8 / 1.5 / 3 s, with 4 other people as impostors per person, through the same `speaker.verify()` the server uses.

| clip | level (needs) | own voice rejected | other voice accepted | genuine trials | impostor trials |
|---|---|---|---|---|---|
| 0.8 s | strict (0.7) | 10.0% | 0.0% | 120 | 480 |
| 0.8 s | normal (0.6) | 0.0% | 3.5% | 120 | 480 |
| 0.8 s | relaxed (0.5) | 0.0% | 13.1% | 120 | 480 |
| 1.5 s | strict (0.7) | 0.0% | 1.2% | 120 | 480 |
| 1.5 s | normal (0.6) | 0.0% | 8.8% | 120 | 480 |
| 1.5 s | relaxed (0.5) | 0.0% | 21.5% | 120 | 480 |
| 3 s | strict (0.7) | 0.0% | 2.3% | 120 | 480 |
| 3 s | normal (0.6) | 0.0% | 10.4% | 120 | 480 |
| 3 s | relaxed (0.5) | 0.0% | 24.6% | 120 | 480 |
| 1.5 s at 20 dB | strict (0.7) | 11.7% | 0.2% | 120 | 480 |
| 1.5 s at 20 dB | normal (0.6) | 0.0% | 1.9% | 120 | 480 |
| 1.5 s at 20 dB | relaxed (0.5) | 0.0% | 10.0% | 120 | 480 |
| 1.5 s at 10 dB | strict (0.7) | 62.5% | 0.0% | 120 | 480 |
| 1.5 s at 10 dB | normal (0.6) | 9.2% | 1.0% | 120 | 480 |
| 1.5 s at 10 dB | relaxed (0.5) | 0.8% | 7.1% | 120 | 480 |

Where the bar could sit (own voice rejected / other voice accepted):

| clip | 0.45 | 0.50 | 0.55 | 0.60 | 0.65 | 0.70 | 0.75 |
|---|---|---|---|---|---|---|---|
| 0.8 s | 0% / 24.0% | 0% / 13.1% | 0% / 8.5% | 0% / 3.5% | 2% / 1.0% | 10% / 0.0% | 46% / 0.0% |
| 1.5 s | 0% / 32.5% | 0% / 21.5% | 0% / 14.0% | 0% / 8.8% | 0% / 5.4% | 0% / 1.2% | 0% / 0.4% |
| 3 s | 0% / 38.3% | 0% / 24.6% | 0% / 16.0% | 0% / 10.4% | 0% / 6.2% | 0% / 2.3% | 0% / 0.8% |
| 1.5 s at 20 dB | 0% / 16.5% | 0% / 10.0% | 0% / 5.4% | 0% / 1.9% | 2% / 0.2% | 12% / 0.2% | 41% / 0.0% |
| 1.5 s at 10 dB | 1% / 12.7% | 1% / 7.1% | 4% / 2.7% | 9% / 1.0% | 34% / 0.0% | 62% / 0.0% | 92% / 0.0% |

Latency per spoken turn (one check, CPU): median 15 ms, p95 33 ms, over 3000 turns.

What it says:

- Re-run on Ali's Windows machine (30 other random voices): same picture within a few points (normal 4 / 10 / 14 % other voices accepted at 0.8 / 1.5 / 3 s, strict 0 / 1 / 3 %, 10 dB noise: strict 64 % own voice lost, normal 8 %, relaxed 1 %), median 12 ms per turn. The result is reproducible, so the levels stay.
- Latency is not a problem: a check takes about 15 ms (p95 33 ms) on CPU.
- Quiet-room speech: at **normal (0.60)** your own voice is never rejected on 0.8–3 s clips, and 4–10 % of other voices get through. At **strict (0.70)** that falls to 0–2 % but a short wake phrase (0.8 s) loses 10 % of your own turns and noise at 20 dB loses 12 %.
- Noise is the real enemy: at 10 dB, strict rejects 62 % of your own turns, normal 9 %, relaxed 1 %.
- Longer clips do not help against other voices here (they score a little higher too). Equal-error is near 0.65–0.70 for clean speech.
- Other voices that get through at normal are mostly synthetic voices that sound alike; real people are usually further apart than LibriTTS-R voices, but this is not measured. Treat the false-accept column as a pessimistic figure and check on real voices with the Test step.
- Voice ID is a convenience filter, not security: a recording of you replayed near the microphone will pass.

## Sources
- SpeechBrain ECAPA-TDNN speaker verification: https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb
- Cosine similarity and threshold trade-off: https://github.com/speechbrain/speechbrain/discussions/2148
- Resemblyzer on-device short commands: https://ceur-ws.org/Vol-4164/paper7.pdf
- sherpa-onnx features: https://pkg.go.dev/github.com/k2-fsa/sherpa-onnx
- Short-duration verification: https://arxiv.org/html/2606.16115
- Replay attacks and ASV: https://ieeexplore.ieee.org/document/7029420 and https://eurecom.fr/publication/5235/download/sec-publi-5235.pdf
