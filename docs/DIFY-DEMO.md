# Dify and AgentForge: demonstration

Purpose: show the same virtual company working **standalone** and **behind Dify**, and show a team using Dify's strengths (a knowledge base and workflows). About 15 minutes to run once everything is set up; the setup is about an hour.

Setup first: `docs/DEPLOY.md` (Dify and AgentForge running and able to reach each other) and one AgentForge team to demonstrate (any of the three company scenarios).

Dify's screens change between versions, so node and menu names below may differ a little in yours. The steps say what each piece must do.

## A. Build the three Dify apps (once)

### 1. Front door: a chatflow that asks the team
What it shows: customers talk to Dify (web chat, voice via LiveKit); anything that needs real work goes to the AgentForge team.

1. In AgentForge: open the team's Triggers tab and make a webhook token, then export the tool description: `agentforge dify schema "<team>" > team-tool.json`. Edit the server address inside it to the one Dify can reach (`http://agentforge:8000` with the compose setup).
2. In Dify: **Tools > Custom > Create custom tool**, paste the file; authorization **API Key, Bearer**, paste the token.
3. **Studio > Create from blank > Chatflow.** Between *User Input* and *Answer* add an **Agent** node (function calling), attach the `ask_team` tool and give it this instruction: *"Answer simple questions yourself. When the customer wants something done (a report, a calculation, a plan), call ask_team with a clear one-paragraph request, then explain the result plainly."* Point the *Answer* node at the agent's output.
4. Publish. Under **API Access** make an app key: this is `--front-key` for the check script.

### 2. Knowledge assistant (RAG)
1. **Knowledge > Create**: upload two or three real documents of the company (price list, policies, FAQ). Wait until indexing finishes.
2. Open the knowledge base's **API** page, switch API access on and make a **knowledge-base API key**; note the knowledge base **id**. These are `--kb-key` and `--kb-id`.
3. Optional: a **Chat app** over that knowledge base, published with its own app key (`--app-key`), to show Dify answering with citations on its own.

### 3. Workflow: a formatter
1. **Create from blank > Workflow.** *Start* with two text inputs `title` and `notes`; one **LLM** node ("Turn these notes into a one-page brief with a headline, three bullets and a next step"); *End* with one output `brief`.
2. Publish and make an app key. Workflow apps are called with named inputs, so an AgentForge agent that holds this connector sends `{"inputs": {"title": "...", "notes": "..."}}`.

Why these are not shipped as importable files: a Dify export has to match the exact version of the Dify that imports it. Export each app from your Dify (Studio, the app's menu, **Export DSL**) and commit the files under `deploy/dify/`; they then import cleanly into any Dify of that version. Send them to me and I can check them against the connector.

## B. Check the connection (and keep the evidence)

```
python scripts/dify_demo.py --agentforge http://localhost:8000 \
  --user <you> --password '<password>' --team "<team>" \
  --dify-url http://localhost/v1 --app-key <app> \
  --kb-key <kb key> --kb-id <kb id> --front-key <front-door key> \
  --ask "<a real request for this company>" --report dify-report.md
```

It signs in, makes a token, confirms Dify's tool description, runs the team standalone, checks the Dify app and knowledge base, connects them as team tools, and times the same request through the front-door chatflow. Steps whose inputs you leave out are marked SKIPPED. `dify-report.md` goes into the test report. (It was exercised against a stand-in Dify; its first run on your Dify is the real test.)

Give each connector tool to the agents that should use it (Team settings, Connectors); the workflow and chat-app tools start switched off because an app can change things.

## C. The demonstration, in order

| # | Show | Say |
|---|---|---|
| 1 | **Standalone.** Build or open the company; give it a real request in AgentForge. Show the live map (and 3D view), who delegated to whom, the approval step, the run's cost. | Everything needed to run a company is here, without Dify. |
| 2 | **Behind Dify.** Ask the same request in the Dify chat. Show Dify answering small questions itself and calling the team for the real work. Open the run in AgentForge. | Dify is the customer front end; AgentForge does the delegated work and keeps the audit trail and costs. |
| 3 | **Voice.** Join the LiveKit room (`agentforge livekit token "<team>"`) and ask the same thing by voice. | Same team, a voice front. |
| 4 | **Team uses Dify knowledge.** Ask something only the uploaded documents answer. Show the agent's `search` call and the document names it cites. | The company's documents live in Dify; agents cite them. |
| 5 | **Team uses a Dify workflow.** Ask for a brief; show the agent calling the formatter workflow with named inputs. | Existing Dify workflows become tools. |
| 6 | Show `dify-report.md`. | Every integration point was checked and timed. |

## D. Standalone and integrated, side by side

Fill from your own run (the report gives the seconds; the run page gives the cost):

| | Standalone | Through Dify |
|---|---|---|
| Time for the same request | | |
| AgentForge cost for the run | | |
| Extra model cost in Dify (front-door LLM) | none | see Dify's usage page |
| Who sees the conversation history | AgentForge | Dify (front) and AgentForge (run) |
| What you add | | chat UI, web embed, knowledge base, workflows, channels Dify already supports |

Honest framing for the report: Dify adds a second model call and a hop, so integrated requests take somewhat longer and cost slightly more; in return you get Dify's chat front end, knowledge management and ready-made channels without building them.
