# Voice pipeline: audit, changes and measurements

## How one turn runs
mic → Silero VAD in the browser (`listener.js`) → whole clip uploaded as WAV →
`POST /api/voice` (optional Voice ID, then whisper, then prosody) → text goes
to chat → reply is split into sentences (`live.js`) → each sentence is fetched
from `POST /api/voice/speak` (Piper, whole WAV) → played → talking over it cuts it off.

## Weak points found
- Whisper ran on the CPU only, with no way to use a GPU.
- Whisper starts only after the whole clip has arrived: no partial results.
- Sentences were fetched one at a time, so every sentence boundary cost a full synthesis wait.
- Whisper's inner VAD silence (500 ms) and beam (5) were partly hard-coded.
- No per-stage timing in the result.

## Changes (all measured or tested)
| Change | Setting |
|---|---|
| GPU auto-detect, fallback to CPU on load error or GPU failure | `AGENTFORGE_WHISPER_DEVICE` auto/cpu/cuda, `AGENTFORGE_WHISPER_COMPUTE` |
| Inner VAD silence configurable | `AGENTFORGE_WHISPER_VAD_MS` (default 500, unchanged) |
| `decode_ms`, `infer_ms`, `device` in every transcription and log line | |
| Next sentence is synthesised while the current one plays | `createPiperSpeaker().prefetch` |

Defaults that decide accuracy (model `base`, beam 5, 500 ms) are NOT changed:
changing them needs a run of the benchmark on your own microphone and GPU.

## Measured here (2-core VM, no GPU, Piper medium voices)
- Piper loads in 0.6–0.7 s; speaks at about 0.065× real time (a 3 s sentence takes ~0.2 s), RAM peak 458 MB for both voices.
- Gap between sentences, simulated with 150 ms synthesis / 200 ms playback, 3 sentences: 1055 ms before, 754 ms after (`tests/frontend_speaker.mjs`).
  On this VM's real Piper times the saved gap per sentence is about 0.2–0.5 s.

## Measured on Ali's PC (Windows, CPU int8; GPU libraries missing)
Clean Piper-spoken test sentences, 3 English and 2 Arabic (5 clips, 1.4–5.4 s):

| Model | Load | Time per clip | RTF | English WER | Arabic WER / CER |
|---|---|---|---|---|---|
| base | 14.4 s | 0.33–0.41 s | 0.08–0.24 | 0 | 0 / 0 |
| small | 403 s (includes first download) | 1.0–1.2 s | 0.22–0.71 | 0 | 0.17–0.25 / 0.03–0.05 |

- `base` is 3× faster than `small` and was at least as accurate on this set, so `base` stays the default.
- Piper on this PC: RTF 0.022 English, 0.054–0.079 Arabic; voices load in 0.5–1.2 s.
- The GPU was detected but cuBLAS (`cublas64_12.dll`) is missing, so it ran on the CPU. The fallback worked, but only at the first transcription. Since then the GPU is self-tested at load, and pip-installed NVIDIA DLLs are found automatically.
- Caveat: five clean synthetic clips. Real microphone speech, noise and accents need `--clips`.
- `large-v3-turbo` did not finish in that run; run it alone once the GPU libraries are installed.

## GPU (Ali's PC, whisper base, cuda/float16, after `pip install nvidia-cublas-cu12 nvidia-cudnn-cu12`)
| | CPU int8 | GPU float16 |
|---|---|---|
| Time per clip | 0.33–0.41 s | 0.06–0.20 s |
| RTF | 0.07–0.24 | 0.02–0.06 |
| WER (5 clips) | 0–0.17 (varies by run) | 0 on all |
| Load | 3.7–14 s | 40 s (first load; CUDA start-up, runs in the background warm-up) |

About 3–5× faster than the CPU. The fix that made it work: the NVIDIA DLL folders must be on `PATH`, not only registered with `os.add_dll_directory`.

## GPU, models side by side (RTX 5060 Laptop 8 GB, float16, 5 clean clips)
| Model | VRAM | Time per clip | Arabic WER / CER | English WER |
|---|---|---|---|---|
| base | 159 MB | 0.11–0.21 s | 0 / 0 | 0 |
| small | 648 MB | 0.18–0.31 s | 0.17–0.25 / 0.05 | 0 |

- First GPU load took 15 s (CUDA start-up); loading the next model took 1.4 s, so the start-up cost is paid once per process.
- `large-v3-turbo` and `large-v3` did not appear in that output (probably still downloading); rerun them alone.

## Real recordings (Ali's voice, Realtek mic array, GPU float16, 19 clips)
Averages over the clips of each kind; WER/CER as fractions (0 = perfect).

| Model | English WER (6) | Arabic WER / CER (5) | Mixed AR+EN WER (4) | Time per clip |
|---|---|---|---|---|
| base | 0.24 | 0.75 / 0.26 | 0.94 | 0.11–0.34 s (one 1.19 s outlier) |
| small | 0.17 | 0.45 / 0.16 | 0.79 | 0.16–0.55 s |

- Clean synthetic speech hid all of this: on your real voice `base` is poor in Arabic and nearly unusable on mixed sentences.
- `small` is better everywhere, still not good enough for Arabic and mixed speech.
- Product words are the common failure ("Dify" → "Divine", "agent" and "formatter" in Arabic sentences): a vocabulary hint (`AGENTFORGE_WHISPER_HOTWORDS`) will be tested.
- The pause clip: `base` heard "send it to the server" for "Sara"; `small` got it right.
- `large-v3-turbo` result below.

### large-v3-turbo (local folder, GPU float16, 2258 MB VRAM, loads in 2.5 s)
| Kind | WER | CER | s/clip |
|---|---|---|---|
| English (6) | 0.12 | 0.05 | 0.48 |
| Arabic (5) | 0.27 | 0.06 | 0.55 |
| Mixed AR+EN (4) | 0.60 | 0.48 | 0.82 |
| Noisy (2) | 0.16 | 0.08 | 0.52 |
| Pause clip | 0.00 | 0.00 | 0.47 |
| Long (16 s) | 0.22 | 0.07 | 0.61 |

Against `small` (English 0.17, Arabic 0.45 / 0.16, mixed 0.79) and `base` (0.24, 0.75 / 0.26, 0.94): turbo is the best of the three on every kind and still runs in about half a second. Chosen as the default (`AGENTFORGE_WHISPER_MODEL=models/whisper/large-v3-turbo`).
Mixed speech is the weak spot: whisper writes English words in Arabic letters ("ريسرش ايجنت") which scores as errors against the Latin reference but is readable by the model downstream, and `mx03` lost its English half. Still to test: word hints, and `large-v3` (3 GB, the download ran at 0.2–0.5 MB/s here).

## Not measured here
Whisper speed, WER/CER, GPU/VRAM, end-of-speech → first-audio latency: the VM
cannot download whisper models or reach your microphone. Run on your machine:

    python scripts/voice_bench.py tts
    python scripts/voice_bench.py stt --models base,small,large-v3-turbo --device auto
    python scripts/voice_bench.py stt --clips my_clips/    # your recordings: NAME.wav + NAME.txt

Pick the model from that table (best WER/CER whose RTF stays well under 0.3), then set
`AGENTFORGE_WHISPER_MODEL`. Save the JSON before and after any change to compare.

## Next, in order of expected value
1. Run the benchmark, choose the model/beam from it.
2. (Decided against for now) Streaming LLM tokens into speech: the supervisor's reply carries control markers (final answer tag, memory scopes) that are parsed and stripped after the whole reply arrives, and the team's answer can be revised or fail verification. Speaking tokens early would read out markers and unverified text. Speech already starts at the first sentence of the final answer.
3. Server-side Piper streaming per sentence (first audio before the whole reply is synthesised).
4. Partial whisper results on long utterances.

## Hotwords (recorded clips, large-v3-turbo, GPU float16)

| set | EN WER | AR WER (CER) | mixed WER (CER) | pause | long |
|---|---|---|---|---|---|
| turbo alone | 0.12 | 0.27 (0.06) | 0.60 (0.48) | 0.00 | 0.22 |
| turbo + hotwords | 0.10 | 0.33 (0.09) | 0.42 (0.21) | 0.12 | 0.28 |

Decision: hotwords help mixed Arabic/English speech and English, but hurt pure Arabic.
`AGENTFORGE_WHISPER_HOTWORDS` is therefore skipped when the language is fixed to Arabic
(`service.hotwords_for`). To be re-measured with the same command after this change.

## Baseline after the hotwords-except-Arabic change (2026-12-05, `scripts/voice_regress.py`)

large-v3-turbo, GPU float16, beam 5, hotwords on (skipped for Arabic), 19 recorded clips:
WER 0.229, CER 0.089; English 0.096, Arabic 0.274, mixed 0.419, noisy 0.164, pause 0.125, long 0.281; median whisper time 0.283 s per clip.
This confirms the Arabic exclusion: Arabic is back to 0.27 (0.33 with hotwords applied) and mixed stays at 0.42.
A second run reproduced WER exactly (0.229) and the median time within 0.004 s.
