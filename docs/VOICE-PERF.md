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
