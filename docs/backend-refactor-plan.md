# Backend Refactor Plan (Current State)

## Goals

- Keep existing API contracts, runtime behavior, and UI routes stable while the team refactors subsystems.
- Move logic into layered services/repositories so upgrades (TeamBot runtime, bridge, voice) can happen without monolithic edits.
- Keep the canonical TeamBot runtime DTO as the single source of truth across FastAPI, Flask/BFF, MCP tools, prompt context injection, and browser runtime panels.

## What’s Done

- `mainagent.py` now focuses on auth bootstrapping, OpenAI-compatible chat endpoints, and router registration; shared helpers like `auth_utils.py`, `logging_utils.py`, and `agent_runtime_state.py` hold the reusable pieces that used to live inline.
- `front.py` remains the UI shell but offloads proxy logic to dedicated routers (`front_group_routes.py`, `front_oasis_routes.py`, `front_session_routes.py`, `front_teambot_routes.py`). TeamBot runtime proxies now surface the full runtime DTO.
- The TeamBot control plane is layered cleanly:
  - `teambot_models.py` defines typed request objects.
  - `teambot_service.py` serializes runtime views and enforces policies.
  - `mcp_teambot.py` now focuses on MOS tasks (spawn, run leasing, ultrareview/ultraplan, inbox delivery, dream gating, bridge/voice/buddy tools) while the runtime store (`teambot_runtime_store.py`) keeps durable state.
  - `teambot_context.py` and `teambot_policy.py` centralize compaction/budgeting and permission hooks.
- The runtime store has already been widened beyond runs/inbox:
  - `teambot_runtime_store.py` now persists memory state, bridge sessions, voice state, and buddy state alongside runs, approvals, plans, todos, and artifacts.
  - `teambot_bridge.py`, `teambot_memory.py`, `teambot_voice.py`, and `teambot_buddy.py` carve product-parity responsibilities out of the older monolith.
- Session, verification, plan, todo, and approval endpoints reside in `teambot_routes.py`/`teambot_service.py`; Flask proxies call them cleanly through the runtime DTO.
- Browser-native parity is no longer speculative:
  - current session runtime card is first-class in Studio
  - bridge attach/detach + websocket transport are live
  - voice, buddy, Kairos, dream, inbox delivery, and run interrupt all have API + BFF + UI entry points
- Existing grids (Group, OASIS, Team Creator, TinyFish) remain extracted into their own service/route layers; TeamBot is the current focal refactor but the architectural discipline applies everywhere.

## Next Phases

1. **Modularize remaining hotspots** – split the still-large `mcp_teambot.py` and the TeamBot slice of `src/static/js/main.js` into smaller submodules without changing public contracts.
2. **Deepen autonomous/runtime behavior** – Kairos/dream already persist and run on demand; the next step is a more durable proactive scheduler and richer remote viewer/editor behavior on top of the bridge socket.
3. **Observability & recovery** – keep structured logging + request IDs (`logging_utils.py`) and extend tests for the runtime control plane (lease tracking, bridge transport, inbox delivery, ultrareview/ultraplan events, policy hooks, restart recovery).

## Runtime Areas to Watch

- TeamBot runtime store tables (`teambot_runtime.db`) must stay schema-compatible while we record new event/lease metadata, bridge sessions, memory state, and buddy/voice state.
- `front/static/js` still contains a large TeamBot block; if it is split further, keep the current runtime DTO and `/proxy_teambot_*` routes stable.
- `ports.md` and `docs/index.md` should reflect the new runtime proxies and TeamBot-specific endpoints so operators know where to look for the product parity flows.
