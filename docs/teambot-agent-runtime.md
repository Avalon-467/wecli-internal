# TeamBot Agent Runtime

This page documents the Claude-Code-inspired agent runtime now available inside TeamClaw's TeamBot layer.

Use it when you need to understand:

- how TeamBot delegates work into subagents
- which files implement agent profiles, tool boundaries, and sidecar sessions
- how background delegation is wired back into the parent thread
- where this runtime differs from OASIS workflows or Team-defined internal agents

## Why This Exists

Classic TeamBot chat was strong at "one thread, one agent, all context in one place", but weaker at:

- splitting a large task into bounded sidecar workers
- giving each delegated worker a smaller, role-specific tool surface
- preserving delegated transcripts without dumping every intermediate step into the main chat

The new runtime borrows the useful parts of Claude Code's architecture:

- explicit agent profiles
- delegated subagent sessions
- tool-boundary enforcement per agent type
- background execution with callback into the parent session
- transcript inspection without mixing sidechains into the main flow

## Main Concepts

### Main Agent vs Subagent

- The main TeamBot session is the normal user-facing chat thread.
- A subagent runs in its own hidden session, using a session id shaped like `subagent__{agent_type}__{agent_name}`.
- The parent thread can create, continue, inspect, and receive callbacks from that subagent.

### Agent Profiles

Profiles live in `src/teambot_profiles.py`.

Built-in profiles:

- `general`
- `research`
- `planner`
- `coder`
- `reviewer`
- `verifier`

Each profile defines:

- display name and description
- system prompt fragment
- allowed tool set
- optional preferred model
- optional `max_turns`
- whether user profile / user skills context should be inherited

This is the main mechanism that gives TeamBot Claude-Code-style "role + boundary" behavior instead of one flat tool universe.

TeamBot now supports both:

- built-in profiles shipped in `src/teambot_profiles.py`
- user-defined profiles from `data/user_files/{user_id}/teambot_agent_profiles.json`

User-defined profiles can override built-ins or add new agent types.

### Subagent Registry

Subagent metadata is stored in `data/teambot_subagents.db`, managed by `src/teambot_subagents.py`.

It tracks:

- `agent_id`
- `session_id`
- `agent_type`
- `name`
- `description`
- `parent_session`
- `status`
- `last_result`
- timestamps

This registry is metadata only. The actual conversational transcript still lives in the normal LangGraph checkpoint store.

### MCP Orchestration Tools

`src/mcp_teambot.py` exposes the main orchestration tools:

- `list_teambot_agent_profiles`
- `spawn_subagent`
- `list_subagents`
- `send_subagent_message`
- `get_subagent_history`
- `cancel_subagent`
- `write_session_plan` / `read_session_plan` / `clear_session_plan`
- `write_session_todos` / `read_session_todos` / `clear_session_todos`
- `record_verification` / `list_verifications` / `run_verification`
- `list_tool_approvals` / `resolve_tool_approval`

These tools call back into TeamBot's own internal OpenAI-compatible API and session routes:

- `/v1/chat/completions`
- `/system_trigger`
- `/session_history`

That means TeamBot can delegate work to itself without introducing a second runtime stack.

### Tool Approval / Policy Hooks

TeamBot now also has a centralized tool policy layer in `src/teambot_policy.py`.

It adds one shared decision point for:

- tool-level allow / deny / manual-approval rules
- content or path pattern checks for file / command tools
- before / after / after_error / permission_request / permission_resolved hooks
- per-user policy storage in `data/user_files/{user_id}/teambot_tool_policy.json`

The current hook implementation is still intentionally conservative, but it is now a real runtime pipeline:

- JSONL audit hooks can record tool events under the user workspace
- shell hooks can mutate args or return `allow / deny / ask` decisions
- manual approvals are persisted in the runtime store and can optionally be remembered back into policy rules
- policy decisions are enforced in `src/agent.py` before MCP tools execute
- command/file tools still keep their own local safety checks as a second line of defense

### Plan / Todo / Verification Runtime

TeamBot now exposes first-class runtime primitives for planning and verification:

- `write_session_plan` / `read_session_plan` / `clear_session_plan`
- `write_session_todos` / `read_session_todos` / `clear_session_todos`
- `record_verification` / `list_verifications` / `run_verification`
- `list_tool_approvals` / `resolve_tool_approval`

These states are persisted in `src/teambot_runtime_store.py` and injected back into the agent prompt as live runtime context.

## Runtime Flow

### Synchronous delegation

1. Main agent calls `spawn_subagent(wait=True, ...)`.
2. `mcp_teambot.py` creates or resumes a subagent record.
3. It calls TeamBot's internal `/v1/chat/completions`.
4. The subagent session runs with its profile-based tool boundary.
5. If `max_turns` is configured, the runtime stops the delegated loop before it can keep chaining internal tools indefinitely.
6. The result is returned directly to the caller.

### Background delegation

1. Main agent calls `spawn_subagent(wait=False, ...)`.
2. The subagent creates a durable run record with `queued / running / cancelling / completed / failed / cancelled`.
3. The work runs asynchronously against the internal chat API.
4. On success or failure, the result is pushed back to the parent thread through `/system_trigger`.
5. If the MCP process restarts, queued or running delegated jobs can be recovered from the runtime store.
6. The main session can later inspect registry state or transcript history.

### Continuing a subagent

- Use `send_subagent_message` to continue the same sidecar session.
- The reference can be an `agent_id`, the stored `name`, or the full `session_id`.
- Use `get_subagent_history` when the main thread needs a compact look at what the subagent already did.

## Core Files

| File | Responsibility |
|---|---|
| `src/agent.py` | Detects subagent sessions, applies profile prompts, enforces tool filtering, starts `mcp_teambot.py` |
| `src/teambot_context.py` | Tool-result budgeting, transcript compaction, runtime context rendering |
| `src/teambot_permission_context.py` | Approval-aware permission resolution and remembered allow rules |
| `src/teambot_policy.py` | Centralized tool approval, policy evaluation, and hook execution |
| `src/teambot_profiles.py` | Built-in agent profiles, session id helpers, role prompt rendering |
| `src/teambot_runtime.py` | Pure runtime helpers such as `max_turns` resolution and stop conditions |
| `src/teambot_runtime_store.py` | Durable run FSM, plan/todo state, verifications, tool-approval queue |
| `src/teambot_subagents.py` | Persistent subagent metadata store |
| `src/teambot_workspace.py` | Shared / isolated / worktree / remote-style workspace resolution |
| `src/mcp_teambot.py` | MCP tools for spawning, messaging, listing, and inspecting subagents |
| `src/teambot_service.py` | Runtime API for subagent panel data and policy inspection/update |
| `src/teambot_routes.py` | FastAPI routes for TeamBot runtime APIs |
| `src/front_teambot_routes.py` | Flask proxy routes for TeamBot runtime APIs and frontend policy editor |
| `data/prompts/base_system.txt` | Main-agent guidance that teaches delegation tools |
| `data/prompts/base_system_subagent.txt` | Shared subagent base prompt |

## Isolation Rules

- Subagent sessions are treated as internal sidechains, not normal user chats.
- Profile tool boundaries are applied automatically when a subagent session is detected.
- File and command tools now resolve per-session workspaces instead of one shared user root.
- Subagents can use `shared`, `isolated`, `worktree`, `custom`, or `remote`-annotated workspace modes.
- User profile and skills context are not inherited by default for subagents.
- Background results notify the parent session on both success and failure.
- Running subagents can be cancelled from the TeamBot runtime tool or the frontend panel.
- The session sidebar now exposes the subagent runtime panel with workspace, plan, todo, verification, and approval state, plus a JSON policy editor for user-level TeamBot tool policy.
- If a background worker finishes but the callback to the parent thread fails, the worker result stays recorded as completed in metadata.
- Regular session listings should hide `subagent__...` sessions; use the TeamBot subagent tools instead.

## Relationship To Other TeamClaw Systems

### Versus OASIS

OASIS is still the right engine for structured multi-expert workflows, DAGs, Town Mode, and topic memory.

The TeamBot subagent runtime is better for:

- ad hoc delegation inside a chat turn
- bounded research / coding / review side tasks
- iterative "spawn, inspect, continue" loops

### Versus Team Internal Agents

Team-defined internal agents in `internal_agents.json` remain a separate feature. They are user- or Team-configured agents with their own sessions and optional tool whitelists.

The TeamBot runtime is a built-in delegation layer for the core assistant itself. It does not require Team configuration first.

## Current Limitations

- `remote` workspace mode is currently metadata plus local isolation; it is not yet a true remote session transport.
- Transcript compaction is deterministic and local, but still much lighter than Claude Code's multi-stage compact/microcompact pipeline.
- Tool-result budgeting stores oversized outputs on disk, but there is not yet a dedicated browser for those archived payloads in the frontend.

## Related Docs

- [runtime-reference.md](./runtime-reference.md)
- [repo-index.md](./repo-index.md)
- [overview.md](./overview.md)
- [teambot-claude-gap-analysis.md](./teambot-claude-gap-analysis.md)
- [backend-refactor-plan.md](./backend-refactor-plan.md)
