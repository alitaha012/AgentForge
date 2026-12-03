# Voice test clips

Record each line in the matching `.txt` file and save the audio next to it with
the same name (`en01.txt` -> `en01.wav`). WAV, M4A, MP3, WEBM, OGG and FLAC all work.

How: Windows "Sound Recorder" (or Voice Recorder), mic at normal distance, then rename the file.
Read the sentence naturally, as you would speak to the assistant. Do not read the punctuation aloud.

| Files | How to record |
|---|---|
| en01-en06 | English, normal voice, quiet room |
| ar01-ar04 | Arabic (standard), quiet room |
| ar05 | Lebanese colloquial |
| mx01-mx04 | Mixed Arabic and English, exactly as written (the English words in English) |
| noisy01, noisy02 | Same text as en02 / ar02, with a fan, TV or street noise behind you |
| pause01 | Say "Start the report", stay silent about two seconds, then "and send it to Sara" |
| long01 | One breath-length run of about 12 seconds |

If you say something different from the text, edit the `.txt` to what you really said.
Audio files are ignored by git; the texts are tracked.

Run:  `.venv\Scripts\python.exe scripts/voice_bench.py stt --clips tests/voice_clips --models base,small,large-v3-turbo,large-v3 --device cuda`
