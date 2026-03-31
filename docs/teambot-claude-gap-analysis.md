# TeamBot vs Claude Code Gap Analysis

This page tracks what TeamBot has already adopted from Claude Code's architecture, and what now remains after the main runtime-alignment pass.

Use it when deciding the next upgrade phase for TeamBot's agent runtime.

## Already Landed

TeamBot now has these Claude-Code-inspired foundations:

- profile-based delegated subagents
- independent side-session ids for delegated work
- persisted subagent metadata
- MCP tools for spawn / continue / inspect
- profile-bound tool filtering
- profile-level preferred model support
- custom user-defined agent profiles from `data/user_files/{user_id}/teambot_agent_profiles.json`
- profile-level `max_turns` defaults plus per-request override
- parent-session callbacks for background completion / failure
- session-list isolation for `subagent__...` sidechains
- approval-aware permission context with remembered allow rules
- hook pipeline with `before / after / after_error / permission_request / permission_resolved`
- durable delegated run records and restart recovery
- first-class session plan / todo / verification primitives
- per-session workspace isolation for file and command tools
- transcript compaction and tool-result budgeting

Core implementation files:

- `src/agent.py`
- `src/teambot_profiles.py`
- `src/teambot_runtime.py`
- `src/teambot_runtime_store.py`
- `src/teambot_subagents.py`
- `src/teambot_workspace.py`
- `src/teambot_context.py`
- `src/teambot_permission_context.py`
- `src/mcp_teambot.py`

## Remaining Gaps

### 1. Durable Worker Control Plane

Claude Code treats background execution as a real control plane with lease, heartbeat, and interrupt semantics.

TeamBot still lacks:

- a lease / heartbeat model for delegated runs beyond in-process task bookkeeping
- cancellation semantics that survive process boundaries without depending on `_BACKGROUND_TASKS`
- true remote worker execution beyond local metadata and local isolation

Likely files:

- `src/teambot_runtime_store.py`
- `src/mcp_teambot.py`
- `src/agent_runtime_state.py`

### 2. Session-Lifecycle Permission Pipeline

Claude Code's permission system spans session lifecycle events, not just tool calls.

TeamBot still lacks:

- lifecycle hooks such as `session_start`, `user_prompt_submit`, `pre_compact`, `stop`, `subagent_stop`, and `session_end`
- layered permission sources such as built-in, project, user, session, and request overlays
- session-scoped permission mode and `additional_directories`-style overrides

Likely files:

- `src/teambot_policy.py`
- `src/teambot_permission_context.py`
- `src/agent.py`
- `src/mcp_teambot.py`

### 3. Plan Mode and Execution Discipline

Claude Code's planning flow is a runtime mode, not just stored plan state.

TeamBot still lacks:

- a first-class `plan` versus `execute` session mode
- an `exit_plan_mode` transition primitive
- stronger Todo discipline and reminder logic when execution drifts without todo updates

Likely files:

- `src/mcp_teambot.py`
- `src/teambot_runtime_store.py`
- `src/agent.py`

### 4. Compaction and Budget Fidelity

Claude Code has a richer compact / boundary / artifact pipeline than TeamBot's current single-pass summary approach.

TeamBot still lacks:

- replay-safe compact boundary events with pre-compact metadata
- budget tiers for recent turns, tool results, and large user pastes
- artifact manifests for oversized user inputs in addition to tool outputs

Likely files:

- `src/teambot_context.py`
- `src/agent.py`
- `src/openai_service.py`

### 5. Runtime Visibility and Artifacts

Claude Code exposes more transcript-native runtime state than TeamBot's current sidebar panels.

TeamBot still lacks:

- child-edge and run-attempt visibility beyond flat subagent lists
- transcript archive browsing for budgeted tool results and future compact artifacts
- richer parent/child graph visualization and checkpoint-style progress summaries
- more explicit verifier-gate automation for non-trivial coding turns

Likely files:

- `src/teambot_workspace.py`
- `src/static/js/main.js`
- `src/templates/index.html`
- `src/front_teambot_routes.py`
- `src/teambot_service.py`

## Testing Gaps To Close Next

The current TeamBot test coverage now includes:

- profile parsing and custom profile loading
- runtime `max_turns` helper logic
- subagent metadata store behavior
- session filtering / cleanup for sidechains
- permission context and approval flow
- tool-result budgeting and transcript compaction helpers
- workspace isolation, including git worktree creation
- durable orchestration recovery
- existing integration smoke around the Flask frontend
- browser smoke for the `/studio` TeamBot runtime sidebar

Still missing:

- `TeamAgent._call_model` integration coverage for runtime context injection and compaction
- main-loop coverage for permission hooks, approval reuse, `after_error`, and `max_turns` stop conditions inside `agent.py`
- deeper MCP-layer coverage for `send_subagent_message`, plan/todo tools, verification tools, approval listing/resolution, and callback failure paths
- failure-path tests for shell hooks and callback retries
- broader browser interaction coverage beyond the current TeamBot runtime smoke

## Suggested Next Phases

### Phase 6

- Upgrade delegated runs into a lease / heartbeat control plane
- Add lifecycle-capable permission overlays and hook events

### Phase 7

- Add plan mode / execute mode transitions and stronger Todo discipline
- Add compact-boundary artifacts, richer runtime visibility, and observability / tracing

## Related Docs

- [teambot-agent-runtime.md](./teambot-agent-runtime.md)
- [runtime-reference.md](./runtime-reference.md)
- [repo-index.md](./repo-index.md)
