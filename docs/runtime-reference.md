# Runtime Reference

This page collects runtime-oriented technical details that do not belong in `README.md`.

Use it when you need:

- the high-level service architecture
- which service owns which responsibility
- authentication and isolation rules
- where the main runtime files live
- a lightweight runtime map before diving into code

For exhaustive port and frontend proxy route details, read [ports.md](./ports.md).
For code indexing, read [repo-index.md](./repo-index.md).

## Architecture Overview

```text
Browser / Web UI
    -> front.py (Flask UI + proxy gateway)
        -> mainagent.py (OpenAI-compatible agent API)
        -> oasis/server.py (OASIS orchestration service)
            -> swarm_engine.py (Town Genesis scaffold / blueprint generation)
            -> graph_memory.py (living graph persistence + ReportAgent retrieval)
                -> SQLite (`data/oasis_graph_memory.db`)
                -> optional Zep mirror / retrieval
        -> time.py (scheduler service)
        -> team_creator_service.py (Team Creator discovery / build pipeline)
        -> tinyfish_monitor_service.py (TinyFish status / run / live crawl helper)

Scheduler:
    time.py
        -> tinyfish_monitor_service.py
            -> TinyFish Web Agent API

Bots:
    telegrambot.py / QQbot.py
        -> call mainagent.py through the OpenAI-compatible API
```

## Core Services

| Service | Main File | Role |
|---|---|---|
| Frontend | `src/front.py` | Web UI, login/session handling, proxy gateway |
| Agent API | `src/mainagent.py` | OpenAI-compatible API, chat/session/settings system |
| Scheduler | `src/time.py` | scheduled task runner and trigger source |
| OASIS | `oasis/server.py` | workflows, experts, topics, Town Mode, swarm graph APIs, ReportAgent, OpenClaw-related orchestration |
| Team Creator pipeline | `src/team_creator_service.py` | discovery, extraction, build jobs, ZIP generation, dynamic translation |
| TinyFish monitor | `src/tinyfish_monitor_service.py` | TinyFish API client, SQLite persistence, price change detection, live crawl stream persistence |

## MCP Tool Layer

TeamClaw integrates multiple tool services through MCP.

Common tool areas:

- web search
- scheduler
- file management
- shell / Python command execution
- OASIS operations
- TeamBot subagent orchestration
- Bark notifications
- Telegram messaging

The tool implementations live under `src/mcp_*.py`.

For the TeamBot delegated runtime specifically, read [teambot-agent-runtime.md](./teambot-agent-runtime.md).

## Authentication and Isolation

### Main auth modes

- local browser access on `127.0.0.1`
- password-based user login
- internal service-to-service token (`INTERNAL_TOKEN`)
- chatbot allowlists / user mapping

### Isolation rules

- conversation history is isolated by user
- user files are isolated by user
- custom experts are isolated by user or Team
- bot sessions route through user-scoped identities

### Secret masking

External keys such as OpenClaw-related keys should not be exposed in workflow YAML or frontend forms. Masked values like `api_key: "****"` should resolve from environment at runtime.

## Runtime Data Layout

Important runtime data locations:

```text
config/.env
config/users.json
config/tinyfish_targets.json
data/agent_memory.db
data/group_chat.db
data/oasis_graph_memory.db
data/teambot_subagents.db
data/team_creator_jobs.db
data/tinyfish_monitor.db
data/prompts/
data/user_files/{user_id}/...
```

The Team-specific working set is usually:

```text
data/user_files/{user_id}/teams/{team_name}/
├── internal_agents.json
├── external_agents.json
├── oasis_experts.json
└── oasis/yaml/*.yaml
```

Related docs:

- [example_team.md](./example_team.md)
- [build_team.md](./build_team.md)

## Main Runtime Code Areas

| Area | Files |
|---|---|
| Agent API | `src/openai_routes.py`, `src/openai_service.py`, `src/mainagent.py` |
| TeamBot delegated runtime | `src/agent.py`, `src/teambot_context.py`, `src/teambot_permission_context.py`, `src/teambot_policy.py`, `src/teambot_profiles.py`, `src/teambot_runtime.py`, `src/teambot_runtime_store.py`, `src/teambot_subagents.py`, `src/teambot_workspace.py`, `src/teambot_service.py`, `src/teambot_routes.py`, `src/mcp_teambot.py` |
| Sessions | `src/session_routes.py`, `src/session_service.py` |
| Groups | `src/group_routes.py`, `src/group_service.py` |
| Settings / ops | `src/settings_routes.py`, `src/settings_service.py`, `src/ops_routes.py`, `src/ops_service.py` |
| Frontend proxy | `src/front.py`, `src/front_group_routes.py`, `src/front_oasis_routes.py`, `src/front_session_routes.py`, `src/front_teambot_routes.py` |
| OASIS runtime | `oasis/server.py`, `oasis/engine.py`, `oasis/scheduler.py`, `oasis/experts.py`, `oasis/forum.py`, `oasis/swarm_engine.py`, `oasis/graph_memory.py` |
| Team Creator | `src/team_creator_service.py`, `src/front.py`, `src/static/js/creator.js`, `src/templates/creator.html` |
| TinyFish monitor | `src/tinyfish_monitor_service.py`, `src/front.py`, `src/time.py` |

For the full repo map, read [repo-index.md](./repo-index.md).

## API Surface

At a high level, TeamClaw exposes:

- OpenAI-compatible chat endpoints
- session and settings endpoints
- group chat endpoints
- OASIS topics / experts / workflows endpoints
- OASIS swarm refresh / ReportAgent endpoints
- Team Creator page, SSE discovery / extraction endpoints, build-job endpoints, and workflow-to-team endpoint
- TinyFish monitor endpoints for status, manual runs, live crawl SSE, and stored site snapshots
- frontend proxy endpoints

Use [ports.md](./ports.md) for the fuller route inventory.

## Tech Stack

| Layer | Technology |
|---|---|
| LLM integration | OpenAI-compatible providers via LangChain / custom routing |
| Agent runtime | LangGraph + LangChain |
| Web backend | FastAPI + Flask |
| Orchestration | OASIS runtime in `oasis/` |
| Scheduling | APScheduler |
| Persistence | SQLite + JSON + filesystem + optional Zep GraphRAG mirror |
| Frontend | HTML templates + JS assets in `src/static/` |

## Related Docs

- [overview.md](./overview.md)
- [teambot-agent-runtime.md](./teambot-agent-runtime.md)
- [team-creator.md](./team-creator.md)
- [ports.md](./ports.md)
- [repo-index.md](./repo-index.md)
- [tinyfish-monitor.md](./tinyfish-monitor.md)
- [migration-playbook.md](./migration-playbook.md)
