# Voice: plan to get the most from this laptop

Status date: 2026-12-03. Everything marked **measured** has a number in
`docs/VOICE-PERF.md`; everything else is a hypothesis to be measured before it ships.

## 1. Where we are

| Stage | Today | Measured |
|---|---|---|
| Capture + VAD | Silero VAD v5 in the browser, 700 ms silence ends a turn | not measured end to end |
| STT | faster-whisper `base`, GPU float16 (when cuBLAS/cuDNN are installed in the `.venv`), whole clip after upload | 0.06–0.20 s per clip (GPU), 0.33–0.41 s (CPU) |
| Voice ID | TitaNet-small via sherpa-onnx, CPU, runs before whisper | not measured |
| Reply | Architect/supervisor through the Hermes CLI | first greeting 5–7 s warm, 17 s with a new profile |
| TTS | Piper, one WAV per sentence, next sentence prefetched | RTF 0.02 (English), 0.05–0.08 (Arabic) |
| Barge-in | VAD at 320 ms of strong speech, browser echo cancellation + text overlap check | not measured |

Fixed in this round: GPU selection with self-test and CPU fallback; GPU DLLs found on Windows;
silence hallucinations (English and Arabic subtitle credits, and segments whisper marks silent);
audio decoded once per request instead of twice when Voice ID is on; per-turn timing in the browser.

## 2. What the research says (December 2026)

- **Whisper size.** large-v3-turbo has 4 decoder layers instead of 32. On a LibriSpeech benchmark
  faster-whisper turbo used about 2.5 GB VRAM in fp16 (1.5 GB in int8) with WER 1.92, against 2.39 for
  distil-large-v3. Distil models are English-focused, so they do not fit an Arabic + English product.
- **Arabic is the risk.** One 2025 study found large-v3-turbo much worse than large-v3 on children's
  Arabic speech, and a community fine-tune exists for dialectal Arabic. Do not assume turbo wins:
  decide on your own recordings.
- **Streaming ASR.** `whisper_streaming` is described by its authors as outdated (replaced by
  SimulStreaming); WhisperLiveKit packages incremental decoding with VAD and runs locally. sherpa-onnx
  has true streaming models, mostly English/Chinese; I found no Arabic streaming model there.
- **TTS.** Piper's maintained code is now GPL-3.0-or-later and each voice has its own licence;
  Kokoro-82M (Apache-2.0) is the usual open pick for natural English on CPU or GPU but has no Arabic;
  Qwen3-TTS (Apache-2.0) is reported at about 100 ms to first audio and streams: its Arabic quality is unverified.
- **Silence hallucinations.** Whisper invents text on silence (Arabic: "Translation by Nancy Qunqar").
  Standard fix: VAD first, `condition_on_previous_text=False` (already on), and drop segments with
  high no-speech probability AND low log-probability (now on).

## 3. Decisions

1. Keep Piper for Arabic (the only Arabic voice we have working), keep it for English until a natural-voice test favours Kokoro.
2. Keep whisper through `faster-whisper`/CTranslate2: it is already working on the GPU. Candidates are `base` (now), `small`, `large-v3-turbo`, `large-v3`: chosen by T1 on real clips.
3. Do not stream LLM tokens into speech (control markers and verification, see VOICE-PERF.md).
4. Licence check before shipping Piper in anything distributed: GPL-3.0 engine, per-voice licences.

## 4. Tasks (do them in this order; each ends with a number or a test)

### T0. Know the laptop (10 min)
- Run `.venv\\Scripts\\python.exe scripts/hw_probe.py` and paste it. VRAM decides T1/T7.
- Done when: GPU name, VRAM, RAM, CPU cores are in this file.
- **Done 2026-12-03:** Windows 11, Intel 24 logical cores, 31.6 GB RAM, NVIDIA RTX 5060 Laptop GPU with 8 GB VRAM (driver 591.91), CTranslate2 4.9.0 sees the GPU (float16, int8_float16 supported). onnxruntime is CPU-only here, which is fine for the VAD, Voice ID and Piper.
- Consequence: an 8 GB card fits whisper turbo (about 2.5 GB) or large-v3 (about 4.5 GB, check) next to Piper, but not next to a local 14B model: `qwen2.5:14b` (the cheap tier) needs about 9 GB on its own, so Ollama and a large whisper would fight for VRAM. T7 measures this.

### T1. Record the real test set and choose the whisper model (1 evening)
- Record 12–20 clips of you: 6 English, 6 Arabic, 4 mixed, 2 noisy, each with a `name.txt` of what you said.
- `python scripts/voice_bench.py stt --clips clips/ --models base,small,large-v3-turbo,large-v3 --device cuda`
- Choose by WER/CER first, then time; keep the table in VOICE-PERF.md. Set `AGENTFORGE_WHISPER_MODEL`.
- If Arabic WER of every model is bad, test the dialectal Arabic fine-tune converted with `ct2-transformers-converter` (check its licence).

### T2. Cut the wait after you stop talking
- Measure first: `console.table(voiceTurns)` after ~10 live turns.
- Speculative decode: start whisper at 250–300 ms of silence; discard it if speech resumes; confirm at the real endpoint. Expected saving: most of the 400 ms between the early start and the 700 ms endpoint, since whisper itself takes about 0.1 s on the GPU.
- Adaptive endpoint: shorter silence after a finished sentence, longer after a trailing "and…/و…". Settings stay in `live.py` env.
- Done when: `total_ms` median drops against the T2 baseline, with no rise in cut-off sentences in the T1 pause clips.

### T3. Architect first-message latency
- Provision the per-user Hermes profile in the background at sign-in (saves ~12 s on the first message).
- Read `/api/health` `retries`/`fallbacks_used` after a slow turn to find the 68 s cause; fix what it shows.
- Done when: first message after sign-in is within ~2 s of a warm one.

### T4. Server-side streamed TTS
- `POST /api/voice/speak/stream`: Piper yields audio per phrase; the browser plays chunks as they arrive (first audio after the first phrase, not the whole sentence).
- Add a small phrase cache for repeated narration lines ("Working…", "Agent X finished").
- Done when: first-audio time for a 25-word sentence drops against the T4 baseline from `voice_bench.py tts`.

### T5. Streaming partial transcripts for long speech
- Evaluate WhisperLiveKit and a local-agreement loop over faster-whisper behind `AGENTFORGE_STT_STREAM=1`.
- Show partial text while talking; send the final text at the endpoint.
- Done when: a 20 s utterance returns its final text within 0.5 s of the endpoint (measure), and WER is not worse.

### T6. Better voice
- Blind-listen test: Piper vs Kokoro-82M for English, and the best Arabic Piper-compatible voice (e.g. the OpenVoiceOS ar-SA model, check its licence).
- Done when: you pick by listening; the choice is a setting (`AGENTFORGE_TTS_VOICE_*`) not code.

### T7. Resource budget on this laptop
- Record VRAM and RAM with whisper loaded, TTS loaded and Ollama/Hermes running together; set the model sizes so they fit with headroom.
- Unload whisper after N idle minutes if VRAM is needed elsewhere (setting).
- Done when: a table of idle/peak VRAM and RAM is in VOICE-PERF.md.

### T8. Reliability
- Mic unplugged / device changed: detect `track.onended` and `devicechange`, show a clear state, recover without reload.
- Timeouts on STT/TTS requests with a visible state ("speech model is slow", not a silent hang).
- Structured per-turn log line (stt/reply/tts ms, device, model) and `/api/voice/metrics`.
- Never lose speech: queue a clip if the server is busy; never answer the same clip twice.

### T9. Echo and barge-in
- Test with speakers (not headphones): play a long reply and measure false barge-ins in 10 minutes.
- Tune `barge_ms` and the echo overlap threshold from that test; keep headphone mode as the safe default advice.

### T10. Regression
- Keep the T1 clips and their baseline JSON in `tests/voice_clips/` (no private data).
- `scripts/voice_bench.py` run before/after every voice change; fail the check if WER rises or latency rises more than 20 %.

## 5. Known issues not caused by voice
- `tests/full_test.py`: "every agent got an available model" fails against the current `.env` model setup (2059 pass, 1 fail). Needs a look at the model policy test.
- The `.venv` needed its own NVIDIA libraries (installed); the system Python and `.venv` are different environments.
- `voice_bench.json` is written to the repo root by the benchmark; delete it or add it to `.gitignore`.

## 6. Research update (2026-12-04) and what it changed

| Finding (source) | Meaning for this laptop | Action |
|---|---|---|
| Best open English ASR on the Open ASR leaderboard: Qwen3-ASR-1.7B 5.4 % WER, Parakeet TDT 0.6B v2 6.0 %, Whisper large-v3 7.2 %. The top models are batch-style and need 2-7 GB and a GPU (Microsoft on-device ASR paper, Apr 2026; pinggy leaderboard summary, Oct 2026). | Our turbo is not the accuracy leader for English, but Parakeet v2/v3 is English/European only and Qwen3-ASR (1.7B) would compete for the same 8 GB as Ollama. | Keep whisper turbo (it is the only one we measured on Arabic). Test Qwen3-ASR later, only if its Arabic is good on our clips. |
| Arabic: whisper-large-v3-turbo fine-tuned for dialectal Arabic reached WER 0.34 vs 0.59 zero-shot on one 932-clip dialect set (community model card). | Our turbo already scores 0.27 on clean clips; dialect fine-tune may help Lebanese speech. Licence and quality unverified. | Optional T1b: convert one fine-tune with ct2-transformers-converter and run it on the same 19 clips. |
| Turn detection: LiveKit and Pipecat Smart Turn v3.2 (open weights, audio-based, 23 languages) decide if a pause is the end of the turn. | Smart Turn runs on CPU, so it does not touch the VRAM budget. | T2b: after the speculative endpoint is measured, test Smart Turn to decide between short and long waits. |
| TTS: Kokoro-82M (Apache-2.0, English, fast on CPU); Voxtral TTS reports Arabic and ~90 ms first audio but needs ~16 GB GPU; Piper engine is GPL-3.0. | Voxtral TTS does not fit 8 GB next to whisper. | Keep Piper for Arabic. T6 listening test Piper vs Kokoro for English. |

### T2 started: speculative end of turn (done in code, not yet measured live)
- The browser VAD now closes a segment after `AGENTFORGE_VOICE_EARLY_MS` (default 300 ms) of silence and sends the clip to whisper at once.
- The turn is confirmed at `AGENTFORGE_VOICE_SILENCE_MS` (700 ms). If the person speaks again before that, the early result is dropped and both pieces are joined into one clip.
- Expected: whisper's time (about 0.5-0.9 s with turbo) overlaps the 400 ms confirm wait, so `stt_ms` should drop by up to 400 ms. Set `AGENTFORGE_VOICE_EARLY_MS=0` to turn it off.
- To measure: 10 live turns with `AGENTFORGE_VOICE_EARLY_MS=0`, then 10 with the default; compare `console.table(voiceTurns)` medians.

### T3 started: first-message latency (done in code, not yet measured live)
- `profiles.warm(username)` creates the user's interview, supervisor and worker profiles in a background thread. It runs on sign-in, sign-up and every `/api/auth/me` (page load) and does nothing once they exist.
- Creation is now serialised per profile, so two simultaneous first messages cannot both run `hermes profile create`.
- Every Hermes call logs `hermes call role=… profile=… N.Ns`; calls over 20 s log a warning with the model. The next 60 s+ reply will show whether the time is in Hermes (model, tools) or elsewhere (retries: check `/api/health`).
- Done when: first message after sign-in is within ~2 s of a warm one, and the slow-call log explains any reply over 20 s.

### T4 reworked after reading the code: shorter first phrase + phrase cache (done in code, not yet measured live)
- The browser already speaks sentence by sentence and prefetches the next one, so server-side streaming would add little. The remaining wait is the *first* sentence: up to 240 characters is synthesised before any audio plays (about 1.3 s for Arabic at RTF 0.08, by calculation from the measured RTF).
- `splitForSpeech` now cuts a long opening sentence (over 140 characters) at a comma, so audio starts after about a clause (about 0.7 s for the same Arabic sentence, by calculation); the rest is made while that plays. No comma near the start, no cut.
- `tts.synthesize` keeps the last 64 short lines (up to 120 characters) per voice and speed, so repeated narration ("Working…", "Agent X finished") costs nothing the second time.
- To measure: `voiceTurns[].tts_ms` before/after on a reply that opens with a long sentence.

### T7 started: resource budget (code done, numbers need your laptop)
- `AGENTFORGE_WHISPER_IDLE_MIN=N` (default 0 = never) drops whisper from memory after N minutes without speech and reloads it on the next clip (turbo loaded in 2.5 s on this laptop). Use it if a local LLM needs the GPU.
- `scripts/vram_budget.py [--need-mb 9000]` prints VRAM total/used/free, RAM, and whether a model of that size fits next to what is loaded. Measured so far: whisper turbo 2258 MB, small 648 MB, base 159 MB (voice_bench, float16).
- To fill in the table: start the server, make one voice turn, run the script; then start Ollama with the model you use and run it again. Paste both outputs.
- Ollama unloads idle models by itself after its keep-alive time (`OLLAMA_KEEP_ALIVE`), so the two can share the GPU if whisper is also set to unload.

### T7 measured on the RTX 5060 Laptop (2026-12-04, `tools/measure_budget.bat`)
| State | VRAM used | VRAM free |
|---|---|---|
| Windows + browsers only | 252 MiB | 7899 MiB |
| whisper large-v3-turbo loaded and used (float16) | 2260 MiB (turbo itself about 2008 MiB) | 5640 MiB |
| + Piper English and Arabic | 2260 MiB (Piper runs on the CPU, no VRAM) | 5640 MiB |

- whisper turbo load 2.5 s; first Arabic clip 894 ms (includes warm-up); Piper first synth 1.2 s (en) and 1.9 s (ar) including voice load.
- With whisper loaded 5.6 GB is free: a local model up to about 5 GB (for example a 7-8B model at 4-bit) fits; `qwen2.5:14b` (about 9 GB) does not fit either way and would spill into RAM. With `AGENTFORGE_WHISPER_IDLE_MIN` the 2 GB come back when you are not talking.
- Ollama was not running during this measurement; run `scripts/vram_budget.py` again with it loaded to confirm its real size.

### T8 started: reliability (code done, tested in node and Python; not yet exercised with a real unplugged mic)
- **No lost speech on a hiccup:** a whisper request that times out (45 s), fails the network or returns 5xx is retried twice (0.4 s, 0.8 s); the screen shows "Speech model is slow - trying again". A 4xx refusal is not retried. If all tries fail the person is told once per three failures, with the reason (timeout / server error / unreachable), instead of the sentence silently vanishing.
- **Mic unplugged or taken by another app:** the audio track's `ended` event is caught; live mode says so, stops, and restarts by itself when the browser reports a device change.
- **Metrics:** `GET /api/voice/metrics` returns turns, errors, heard vs nothing-heard, whisper median/p95/max ms, device and model, last errors (last 200 turns since start).
- Not done yet from T8: queueing a clip while the server is busy (whisper already runs one clip at a time behind a lock; the retry covers a busy server), and an automatic test with a real device change (needs a mic to unplug).

### T2b started: Smart Turn end-of-turn model (built; measured offline on your 19 clips, not yet live)
- **Model:** pipecat Smart Turn v3.2, 8.7 MB int8 ONNX (Whisper-tiny encoder, BSD-2, 23 languages including Arabic), downloaded with `tools/fetch_turn_model.bat` into `models/smart-turn/`. It runs on the CPU through onnxruntime (already in the `.venv`) and needs no GPU memory. Features come from faster-whisper's own mel extractor (80 mels, 8 s window, zero-padded at the front), so no `transformers` dependency.
- **Speed:** 44-56 ms per check on a CPU (first call 230-320 ms to load).
- **Use:** the browser asks `POST /api/voice/turn` at the same moment it starts whisper (whisper takes 0.5-0.9 s, the check about 50 ms). `AGENTFORGE_TURN_MODE=extend` (default): if the sentence sounds unfinished (p <= 0.3) the turn waits `AGENTFORGE_VOICE_SLOW_MS` (1300 ms) instead of 700 ms before confirming; speech that resumes still cancels and joins. `full` also confirms at `AGENTFORGE_VOICE_FAST_MS` (400 ms) when it sounds finished (p >= 0.8). `off` keeps the fixed wait. Thresholds: `AGENTFORGE_SMART_TURN_DONE` / `_UNSURE`.
- **What the offline check showed, honestly:** on the 19 whole clips the model judged 16 finished (p >= 0.8); the three below were en05 0.67, en06 0.74 and long01 0.47 (a 16 s run, only its last 8 s are seen). At 13 pauses of 0.3-0.6 s inside clips, 9 were judged finished, 2 unfinished. I cannot tell from the recordings which of those pauses were mid-sentence: `pause01.wav` turned out to have no long pause (the clip is 4.1 s), so there is no labelled mid-sentence pause yet. That is why `full` (answers sooner) is **not** the default: it could cut a sentence at a pause. `extend` can only make a turn wait longer.
- **To decide `full`:** re-record `pause01` with a real 2 s pause after "Start the report", plus 5 sentences with a thinking pause in the middle ("I want to... um... open the dashboard"), then compare the verdict at the pause with the verdict at the end.

### T9 started: echo and barge-in (instrumented; needs one speaker test from you)
- **What the research says:** the cause of self-interruption is the microphone hearing the assistant, so echo cancellation comes first (browsers do it through WebRTC; Chrome does it well, per Deepgram's guide). A published study of rule-based barge-in found most triggers were false (backchannels like "uh-huh", noise, background voices), and LiveKit's newer approach adds a model that separates real interruptions from non-interruptions. We already have echo cancellation on in `getUserMedia`, a 320 ms strong-speech rule before a barge, and a text check that drops transcripts that match what we just said.
- **What I added:** every barge is logged in `window.voiceBarges` and later marked `real`, `echo` (the transcript was our own voice) or `nothing` (whisper heard no words). `voiceBargeStats()` returns the counts and the false-barge percentage. `await voiceEchoTest()` makes the assistant read a long passage twice while you stay silent; every barge in that time is false, and it prints the count.
- **Your test (2 minutes):** live mode on, speakers (not headphones) at your usual volume, then in the browser console: `await voiceEchoTest()`. Send me the printed object. If `false_barges` is 0 the defaults are fine; if not, raise `AGENTFORGE_VOICE_BARGE_MS` (320 now) in steps of 100 and repeat.
- **Not built (needs your data first):** a "duck then confirm" step (lower the volume on a barge and only stop once whisper confirms real words), which would remove the cost of a false barge. It needs a pause/resume on the speaker, so I will only do it if the test shows false barges.

### T10 done: regression gate
- `scripts/voice_regress.py` runs the clips in `tests/voice_clips` with the model, device and hotwords from `.env`, and compares with `tests/voice_clips/baseline.json` (numbers only). `--update` saves a new baseline; `tools\voice_check.bat` / `tools\voice_baseline.bat` run it by double-click and write `voice_regress_log.txt`.
- **Gate:** fails when WER is worse by at least 0.02 *and* the 95 % bootstrap interval of the per-clip difference is entirely above zero (19 clips are few, so one unlucky clip must not decide; the same reasoning as the bootstrap-interval practice in ASR evaluation), or when the median whisper time is more than 20 % and 0.1 s slower on the same model and device. A WER rise inside the interval, or a kind of clip 0.10 worse, is a warning.
- **Baseline taken 2026-12-05:** WER 0.229, CER 0.089, median 0.283 s (details in VOICE-PERF.md). A second run reproduced it exactly (WER +0.000, time 0.283 -> 0.287 s), so the gate does not fire on a repeat.
- **When to run it:** after any change to the whisper model, VAD settings, hotwords, filters, or the decoder code. After an intended change, review the result and run with `--update`.
- 10 checks in `tests/voice_regress_test.py` cover: identical run passes, uniform slip fails, one bad clip warns only, improvement passes, slow median fails, 10 % slower tolerated, a different device is not compared for speed.
