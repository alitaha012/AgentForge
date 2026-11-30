# Dify and team test, by hand

Files in this folder:
- `knowledge-base.txt`: upload it in Dify (Knowledge > Create > upload a file).
- `brief-formatter.yml`: import it in Dify (Studio > Create from DSL file). If your Dify says it cannot import it, build the workflow with the steps in section 2 instead.
- `team-description.txt`: paste it as your first message in AgentForge's "Build a team" page, and answer its questions.
- `team-spec.json`, `test-request.txt`: the same team as data, and the request to test with.

Everything the script `scripts/e2e_dify_team.py` creates, so you can make it yourself.

## 1. Dify knowledge base
Knowledge > Create > Import from text (or upload `knowledge-base.txt`), name it `agentforge_e2e_kb`.
Index mode: Economy (needs no model). Wait until it says Available.
Knowledge > API: switch API access on, make a knowledge-base key (`dataset-...`), note the knowledge base id.

## 2. Dify workflow
Studio > Create from blank > Workflow, named `brief formatter`.
- Start node: two Short text inputs, variables `title` and `notes`.
- Template node (after Start), variables `title` and `notes` from Start, template:
  `BRIEF: {{ title }} | {{ notes }} | formatted-by: DIFY-FLOW-OK`
- End node: one output variable `brief` = the Template node's output.
Publish, then API Access > make an app key (`app-...`).

## 3. AgentForge connectors (server started with AGENTFORGE_MCP_ALLOW_PRIVATE=1)
Connectors > Add:
- name `e2e_kb`, kind Dify knowledge base, address `http://localhost/v1`, the knowledge base id, the `dataset-` key.
- name `e2e_flow`, kind Dify app, address `http://localhost/v1`, the `app-` key.
Switch their tools on.

## 4. The team
Build a team and paste `team-spec.json` as the spec (or create the three agents by hand with the roles and prompts in it).
Then in Team settings > Connectors give `mcp__e2e_kb__search` to the researcher and `mcp__e2e_flow__ask` to the formatter.

## 5. Trigger and weekly work
- Triggers tab: make a webhook token. Fire it with the text in `test-request.txt`.
- Schedule: weekly, Monday, 08:00, message = the same text (already in the spec).

## 6. Pass marks
The answer contains ORCHID-17 (from the knowledge base) and DIFY-FLOW-OK (from the workflow);
the trace shows the researcher calling e2e_kb and the formatter calling e2e_flow.
