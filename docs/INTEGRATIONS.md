# Dify and LiveKit

Both work with a team through its **webhook token** (Team settings → Triggers → make a token) or through your own session. The worker and Dify never see your password.

## Dify calls a team

A team becomes a tool in any Dify chatflow or agent.

1. In AgentForge, open the team's Triggers tab and make a webhook token. Copy it once; it is not shown again.
2. Get the tool description: `agentforge dify schema TEAM > team-tool.json` (or `GET /api/teams/{id}/webhook/dify-tool` while signed in).
3. In Dify: **Tools → Custom → Create custom tool**, paste the file. Under authorization choose **API Key → Bearer** and paste the token.
4. Use the tool `ask_team` in a workflow or give it to a Dify agent.

The tool sends `{"message": "..."}` and waits up to 55 seconds for the answer (`wait`, 1–110, can be raised in the call). If the team is still working, `finished` is `false` and `run_id` can be followed with `GET /api/teams/{id}/webhook/runs/{run_id}`.

Dify must be able to reach AgentForge. If Dify runs in Docker and AgentForge runs on your machine, use `http://host.docker.internal:8000` as the server address in the schema.

## A team calls a Dify app

A Dify app becomes a connector tool named `mcp__<name>__ask`.

1. In Dify open the app, publish it, and under **API Access** copy the API address (ends in `/v1`, for example `http://localhost/v1`) and make an **app key** (`app-...`). A knowledge-base key will not work here.
2. Try it first, saving nothing: `agentforge dify check --url http://localhost/v1 --key app-xxxxxxxx`. It says whether the address and key work, what kind of app it is and which inputs an agent can send.
3. Connect it: `agentforge dify app faq --url http://localhost/v1 --key app-xxxxxxxx`, or in Connectors tick **This is a Dify app**.
4. Switch the `ask` tool on and give it to an agent, like any connector tool. It starts off because an app can change things.

What it does:

- Works with chat, chatflow, agent, completion and workflow apps.
- **Inputs come from the app.** The tool's arguments are built from the app's own input form, so an agent sees `month`, `region` and so on instead of guessing. Choice inputs list their options. File inputs cannot be filled by an agent and are left out.
- A plain `query` is enough: for a workflow it goes into the app's required text input. To give named inputs, pass `{"inputs": {"month": "May"}}` (a workflow needs no `query` then).
- **Slow apps stream.** Chatflow, agent and workflow apps run in streaming mode, so a long run is not cut off by the proxy in front of Dify. AgentForge waits up to 240 seconds (`AGENTFORGE_DIFY_TIMEOUT`, 10 to 900).
- **Conversations continue.** A chat answer ends with `[conversation_id: ...]`. Pass it back as `conversation_id` to continue the same thread; leave it out to start fresh. It lasts as long as the agent's run.
- Failures are explained: wrong key type, an unpublished app, a wrong address, an unreachable Dify.
- A Dify on your own machine or network needs `AGENTFORGE_MCP_ALLOW_PRIVATE=1` in AgentForge's environment, as for any local tool server. If AgentForge itself runs in Docker, use `http://host.docker.internal/v1`.

## A team searches a Dify knowledge base

If your documents already live in a Dify knowledge base (with its chunking, embeddings and reranking), agents can search it directly instead of re-uploading the files.

1. In Dify open the knowledge base and turn on its **API access**. Make a **knowledge-base API key** (this is a different key from an app key). Copy the knowledge base's id from its address or its API page.
2. Connect it: `agentforge dify kb docs --url http://localhost/v1 --dataset <id> --key <key>`, or in Connectors tick **This is a Dify knowledge base** and fill in the id.
3. The connector gives one tool, `mcp__docs__search`. It only reads, so it starts switched on; give it to the agents that should use it (Team settings, Connectors).

An agent calls it with `{"query": "..."}` (up to 250 characters) and optionally `top_k` (1 to 10, default 4). It gets back numbered passages, each with its **document name and score**, so the agent can say where an answer came from. AgentForge sends no search settings, so the knowledge base's own configuration in Dify (search method, reranking, score threshold) decides what is returned. Results are handed to the agent as data, never as instructions.

If the check fails the connector says why: a wrong key type, an unknown id, API access switched off, or an index still being built.

### Dify app over MCP, or the Dify app connector?

Dify can also publish an app as an MCP server (the app's Access Point tab). AgentForge's MCP connectors can talk to it. Use the **Dify app connector** above when you need the app's named inputs, conversation ids, streaming and plain-language errors; try the MCP route when you want one protocol for everything. Only the Dify app connector has been tested here.

## Talk to a team by voice (LiveKit)

```
LiveKit server  <-->  browser / playground (you)
      ^
      +--- scripts/livekit_worker.py  --asks-->  AgentForge team
```

1. Run a LiveKit server (for example `livekit-server --dev`, key `devkey`, secret `secret`).
2. Give AgentForge the same server details, then restart it:
   `LIVEKIT_URL=ws://localhost:7880`, `LIVEKIT_API_KEY=devkey`, `LIVEKIT_API_SECRET=secret`.
3. Install the worker's packages: `pip install -r requirements/livekit.txt`.
4. Start the worker with one provider key (OpenAI by default for both listening and speaking):

   ```
   set AGENTFORGE_TEAM_ID=<team id>
   set AGENTFORGE_TOKEN=<the team's webhook token>
   set OPENAI_API_KEY=sk-...
   python scripts/livekit_worker.py dev
   ```
   For Arabic set `LIVEKIT_LANGUAGE=ar`. For Deepgram listening or ElevenLabs speaking set `LIVEKIT_STT=deepgram` / `LIVEKIT_TTS=elevenlabs` and their keys (`DEEPGRAM_API_KEY`, `ELEVEN_API_KEY`); `LIVEKIT_VOICE` picks the voice.
5. Make a join token: `agentforge livekit token TEAM` (valid 15 minutes). Join the printed room from any LiveKit client, for example the LiveKit Agents Playground using its manual connection (server URL + token).
6. Speak. The worker says it is working, asks the team, and reads back a short version of the answer. Long answers are cut at a sentence and point to the dashboard.

One worker serves one team. Rooms for other teams, and rooms not made by AgentForge, are ignored.

## Make the builder answer only you (Voice ID)

When you talk to the builder by voice (the live mode and the wake word), Voice ID makes it read only your voice. Another person speaking nearby is not turned into words, so the builder neither answers them nor sends what they said to a team. English only for now.

```
microphone --> whisper only runs if the voice matches yours --> builder
                 (checked against a stored voiceprint, about 15 ms)
```

**Install** (once, on the machine that runs AgentForge):

1. `pip install -r requirements/voice.txt` (adds `sherpa-onnx`; the speech package `faster-whisper` is in the same file).
2. Restart the server. The first Voice ID use downloads the speaker model (about 40 MB, NeMo TitaNet-small) into `voices/speaker/`; after that it is local. To use your own copy set `AGENTFORGE_SPEAKER_MODEL` (file) or `AGENTFORGE_SPEAKER_MODEL_DIR` (folder).

**Teach it your voice:** account menu, then *Voice ID…*. Read five short phrases (three are enough, five or more work better). *Test my voice* shows whether a sentence would be accepted and the match score. After three tests it suggests the strictest level your own voice clears. From a terminal: `agentforge voice enroll clip1.wav clip2.wav clip3.wav`, then `agentforge voice status`.

**How it behaves once a voice is saved**

- Voice ID is off until a voice is saved, then it applies to live mode and the wake word. Delete the voice to turn it off.
- The wake word only starts a session when it is said in your voice. A very short clip never wakes it.
- During a session, a clip that matches your voice is read. A short follow-up ("yes", "go on") is read if it comes within 8 seconds of your last matched turn. Anything else is ignored and the status line says "That was not your voice — ignoring it".
- The browser's own speech recognition cannot be checked (it gives no audio), so with a saved voice the page uses local whisper instead.
- Each person saves their own voice, tied to their own sign-in. Nobody can enrol, test or read someone else's.

**Strictness** (Strict, Normal, Relaxed in the dialog, or `agentforge voice strictness LEVEL`): how close a voice must be to yours. Measured on 40 synthetic voices (`scripts/voiceid_bench.py`, results in `docs/VOICE-ID-PLAN.md`):

| Level | Needs a match score of | Your own voice rejected | Other voices accepted |
|---|---|---|---|
| Strict | 0.70 | 0 to 10 % in a quiet room, 62 % at 10 dB noise | 0 to 2 % |
| Normal (default) | 0.60 | 0 % in a quiet room, 9 % at 10 dB noise | 2 to 10 % |
| Relaxed | 0.50 | 0 to 1 % even in noise | 7 to 25 % |

Use Strict in a quiet room where you want to be sure, Relaxed in a noisy one. The dialog's *Recent checks* list and `agentforge voice recent` show the last ten scores while you listen, so you can see why a turn was ignored. `AGENTFORGE_SPEAKER_THRESHOLD` pins one exact bar for every level, which overrides the dialog's choice.

**Privacy**

- Only a list of numbers (a voiceprint, 192 values per sample, at most 12 samples) is stored, in the AgentForge database. Recordings are measured and thrown away; nothing is kept as audio.
- The voiceprint and the recent scores are never sent to a model provider and the API never returns the numbers, only counts and scores.
- *Delete my voice* (or `agentforge voice delete`) removes the voiceprint and the recent scores.
- The speaker model's licence has not been checked for redistribution; it is downloaded by your own machine and is not part of the repository.

**Limits: read these before relying on it**

- It is a convenience filter, not a lock. A recording of you played near the microphone can pass, and a very similar voice (a twin, a sibling) may too. Approvals and deletions still need a click, whatever was said.
- A cold, a tired voice, a different microphone, or a noisy room lowers your score. If you get ignored, add samples in that setting, or move to Relaxed.
- The numbers above come from synthetic voices, which are easier to tell apart than real people in some ways and harder in others. Check on your own voice with *Test my voice*.
- Someone loud can still interrupt the builder while it is speaking, because interrupting is detected by loudness before the voice is checked.
- English only for now. Other languages may score lower.
- LiveKit rooms do not use the voiceprint: each person there is a separate signed-in participant, and the worker listens only to the participant AgentForge made the token for (a name starting `user-`), not to guests. An older `livekit-agents` that cannot be told whose audio to hear falls back to answering anyone in the room, with a warning in the worker's output.

## Talk to a team from Facebook Messenger

Uses Meta's Messenger Platform. Unlike Telegram, Messenger pushes messages to
you, so AgentForge must be reachable from the internet over HTTPS.

1. In the Meta developer console, add Messenger to an app and connect a
   Facebook Page. Note the Page's **access token** and the app's **app secret**.
2. In AgentForge: Settings > Messenger, or
   `agentforge messenger connect TEAM --token ... --app-secret ...`.
   AgentForge checks the token with Meta and shows a **webhook URL** and a **verify token**.
3. In the console, set the webhook to that URL with that verify token, and
   subscribe the Page to `messages`.
4. Link a person: `agentforge messenger pair TEAM` (or "Link a person"), then
   send `link CODE` to the Page from Messenger. The code works once, for 15 minutes.
5. Any text from a linked person runs the team; the answer is sent back when
   the run ends. `status` shows the last run, `NEW` starts a fresh conversation
   (the team otherwise remembers the last few exchanges), `STOP` unlinks the person.

Safety: every delivery must carry a valid `X-Hub-Signature-256` made with the
app secret over the raw body, or it is refused (repeated failures are
rate-limited). People who have not linked are told the Page is private and
nothing runs. Credentials are never shown again after saving.

Limits: text only (pictures and voice notes get a plain reply); long answers are
split into 1900-character messages. Messenger only allows free-form replies
within 24 hours of the person's last message, which a normal run stays well
inside. While the Meta app is in development mode only people with a role on the
app can message the Page; going public needs Meta's app review. The automated
tests use a fake Meta, so try it with your own Page before relying on it.

## Build and run teams from Telegram (the builder bot)

The Telegram bot above belongs to one team. This one belongs to your account
and does what the web Build page does: you chat, it asks the interview
questions, drafts the team, and creates it.

1. Make a *separate* bot with @BotFather (a bot can only be used for one thing).
2. Settings > Builder bot, or `agentforge builder-bot connect --token ...`.
3. Link your chat: "Link a chat" (or `agentforge builder-bot pair`), then send
   `/start CODE` to the bot. The code works once, for 15 minutes.
4. Talk to it. Commands: `/spec` shows the draft, `/build` creates the team,
   `/new` starts another, `/teams` lists your teams, `/run NAME TASK` gives a
   team a task and sends the answer back, `/stop` unlinks the chat.

It uses the same interview, checks and permissions as the web builder, so a
team made here is an ordinary team (its toolsets are limited by your account's
allowed toolsets). Only linked chats can use it; viewers of a shared team can
see it but not `/run` it. Each linked chat keeps its own conversation. Text
only: files and voice notes are not read yet, so attach files in the web
builder.

### A bot for each new team

After `/build` the bot asks whether you want a Telegram bot just for the new
team (you can also send `/bot TEAMNAME` for an existing team). Say yes and it
sends a link; tap it and confirm "Create" once in Telegram (Telegram always
asks the owner to confirm). The builder bot then receives the new bot's token
from Telegram, connects it to the team, links your chat to it, and tells you
its name. From then on you give that team tasks in the new bot's own chat.

This uses Telegram's managed bots (Bot API 9.6, April 2026). One-time setup:
in @BotFather switch on **Bot Management Mode** for the builder bot. If it is
off, the bot tells you so. Telegram limits how many bots one person can own;
if you hit it, the creation screen says so. Tokens are never sent to the chat.

#### Follow-up messages in a team's bot

Each message to a team's bot is a new run, so the bot keeps a short memory of
each chat: the last six question and answer pairs (trimmed to a fixed size)
are sent with the next message as background, never as instructions. It is
forgotten after a day of silence, and `/new` clears it at once. Only answers
that finished successfully are remembered. The dashboard shows the background
as part of the task text.

#### From the web Build page

After you create a team on the Build page, a card asks "Create Telegram bot".
Yes calls `POST /api/teams/{id}/telegram/create-bot`; the card then shows an
"Open in Telegram" link (confirm Create there once) and updates itself when the
bot is connected. The same button is in the team's Telegram tab ("Create the
bot for me"). It needs a builder bot with your Telegram chat already linked to
it, because Telegram tells us who confirmed by their Telegram id; otherwise
the card says what is missing and links to the Builder bot tab.
