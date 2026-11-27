# Dify integration plan

Goal: use Dify where it is strongest (RAG, chat front-ends, visual workflows, channel/web embedding) and keep AgentForge where it is strongest (multi-agent teams that delegate, run tools, keep state and cost). Deliver the "standalone and Dify/LiveKit-integrated operation" acceptance item with a repeatable demo.

## 1. What exists today

| Direction | What | Where |
|---|---|---|
| Dify calls a team | Team exposed as a Dify custom tool `ask_team` (OpenAPI schema, Bearer webhook token, 55 s wait, then poll by `run_id`) | `channels/dify_tool.py`, `docs/INTEGRATIONS.md` |
| A team calls Dify | A Dify app registered as a connector; one tool `ask`; chat, chatflow, completion and workflow apps; stateless | `mcp/dify.py` |
| Voice | LiveKit worker asks a team | `scripts/livekit_worker.py` |

Gaps found: no Dify conversation continuity; agent-type apps unsupported (stream only); tool input schema is hand-typed instead of read from the app; no Dify knowledge-base access; no MCP bridge; nothing tested against a real Dify (mock only).

## 2. What Dify offers (researched)

- **App API** (app key, `Authorization: Bearer`): workflow run in blocking or streaming mode; run-detail lookup, stop-task, run-by-version-id. Blocking calls can be cut off by the edge proxy on long runs, so streaming is the safe mode for anything slow ([Run Workflow](https://docs.dify.ai/en/api-reference/workflow-runs/run-workflow), [Workflow App API](https://docs.dify.ai/en/api-reference/guides/workflow.md)). Input variable names are discoverable from Get App Parameters (`user_input_form`).
- **Knowledge API** (separate dataset key): `POST /datasets/{dataset_id}/retrieve` returns scored chunks ([docs](https://docs.dify.ai/api-reference/knowledge-bases/retrieve-chunks-from-a-knowledge-base-test-retrieval.md)).
- **External Knowledge API**: Dify can use *our* service as a knowledge source if we implement `POST {endpoint}/retrieval` with a Bearer key; Dify only forwards the key, validation is ours ([spec](https://docs.dify.ai/en/cloud/use-dify/knowledge/external-knowledge-api.md)).
- **MCP both ways (v1.6+)**: Dify can call HTTP MCP servers as tools, and can publish an app as an MCP server from its Access Point tab ([v1.6.0](https://dify.ai/de/blog/v1-6-0-built-in-two-way-mcp-support), [publish as MCP](https://docs.dify.ai/en/guides/application-publishing/publish-mcp)).

## 3. Options and decision

| # | Integration | Value | Effort | Decision |
|---|---|---|---|---|
| A | **Dify front door → AgentForge team** (chatflow/agent calls `ask_team`; LiveKit voice + website chat in front) | High: this is the demo the pilot needs | Low (exists; harden) | Do first |
| B | **Team → Dify app** as tool (RAG assistants, existing workflows) | High | Low-medium (gaps above) | Do first |
| C | **Dify dataset as agent knowledge** (`/retrieve` tool; per-team dataset key) | High: enterprise RAG without rebuilding it | Low | Phase 2 |
| D | **AgentForge as MCP server** so Dify (and Claude Desktop) call teams natively | Medium: cleaner than custom tool, one protocol | Medium | Phase 3 |
| E | **Dify app published as MCP** consumed by our existing MCP connector | Medium: zero new code path, compare with B | Low | Test in Phase 2; keep B for workflow inputs and keys |
| F | **AgentForge as External Knowledge API** (`/retrieval` over team memory/knowledge) | Medium | Medium | Phase 3 |
| G | **A team member backed by a Dify app** (agent kind `dify`) | Medium: mixes both worlds in one org chart | Medium | Phase 3 |
| H | Dify as model gateway | Low: Hermes routing + cost tracking already cover it | - | Skip |

Rule of thumb for users: *knowledge and conversation UX → Dify; delegation, tools, files, approvals, cost → AgentForge.*

## 4. Target architecture

```
 web chat / LiveKit voice / Dify webapp
              |
        Dify chatflow  --(RAG: Dify datasets)-->  answers simple questions itself
              | ask_team (custom tool or MCP)
              v
        AgentForge team  --(tool: ask Dify app / retrieve dataset)--> Dify workflows & knowledge
              |
   agents delegate, run tools, wait for approvals, track cost
```

Security stays as built: webhook token per team (hashed, revocable), Dify keys stored as connector secrets, outbound calls through the address-pinned client, tool starts disabled, replies fenced as data, every call audited.

## 5. Phases

**Phase 1: make A and B solid (about 2 days)**
1. Read an app's `parameters` and generate the connector's input schema automatically (named inputs, types, required).
2. Use streaming for workflow apps; return partial progress; support stop-task when a run is cancelled in AgentForge.
3. Keep the Dify `conversation_id` per AgentForge run/user so chat apps continue a thread.
4. Support agent-type apps (they only stream).
5. Clear error messages: wrong key type (app vs dataset), unpublished workflow, unreachable host, timeout.
6. `agentforge dify check` command: tests URL, key and mode in one step.

**Phase 2: Dify knowledge (about 1.5 days)**
7. Dify-dataset connector: tool `search_knowledge(query, top_k)` over `/datasets/{id}/retrieve`, dataset key stored as a secret, results cited with document name and score.
8. Team setting "Knowledge source": built-in or Dify dataset.
9. Compare E (Dify app as MCP) against B in one short test and record the result.

**Phase 3: deeper links (about 4 days, pick by pilot need)**
10. MCP endpoint exposing teams as tools (D).
11. `/retrieval` endpoint over team knowledge (F).
12. Agent kind `dify` (G).

**Phase 4: proof and docs (about 2 days, needed for acceptance)**
13. `docker-compose` that starts Dify and AgentForge together; documented `host.docker.internal` / network settings.
14. Three exported Dify DSL files committed in the repo: a front-door chatflow, an RAG FAQ app, a workflow (e.g. report formatter).
15. Demo script: (a) standalone company run; (b) same company behind a Dify chatflow; (c) voice via LiveKit; (d) a team using a Dify RAG app. Record the video from it.
16. Test report and short comparison table: standalone vs integrated (latency, cost per run, what each adds).

## 6. Tests

- Unit: schema generation from sample `parameters` JSON; streaming parser (events, errors, stop); conversation-id handling; dataset result mapping.
- Mock server tests in `full_test.py` for every new path (existing pattern).
- **Live checks against a real Dify** (needs Ali's instance or a local compose): one chatflow, one workflow, one dataset. Mark these as manual with a checklist because they cannot run in CI.
- Security: wrong/revoked token rejected; private addresses blocked without the flag; Dify output cannot trigger tools (fenced); keys never appear in logs, audit entries or exports.

## 7. Risks

- Cloud blocking timeout (about 100 s) breaks long workflows: use streaming, and poll for the team side.
- Dify API shape changes between versions: pin a tested Dify version in the compose file, note it in the docs.
- MCP in Dify supports HTTP servers only; our endpoint must be HTTP(S), not stdio.
- Two knowledge stores can confuse users: show clearly which one a team uses.
- Live verification depends on a reachable Dify; until then every claim is "tested against a mock".

## 8. Open questions for Ali

1. Which Dify do you use for the pilot: Dify Cloud, or self-hosted Docker?
2. Which of the three company demos should be the Dify-integrated one?
3. Is Dify mainly the customer-facing front (chat/voice), or also the knowledge layer?
