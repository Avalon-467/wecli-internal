# Runtime Database Notes

This document summarizes the runtime-related databases used by Wecli, what they store, and the current artifact-write behavior.

## Database Roles

- `data/agent_memory.db`
  - LangGraph checkpoint store.
  - Main tables: `checkpoints`, `writes`.
  - Purpose: persist graph state/checkpoint history per thread/session.

- `data/teambot_runtime.db`
  - TeamBot runtime control-plane store (not full chat transcript storage).
  - Stores run lifecycle, runtime artifacts index, session state, approvals, memory/bridge/voice/buddy runtime state.

## `teambot_runtime.db` Core Tables

- `teambot_runs`
  - One record per runtime task execution (`run_id`), including status, timeout, worker lease/heartbeat, result/error.

- `teambot_run_attempts`
  - Event timeline for each run (prepared/started/completed/failed/etc), with details payloads.

- `teambot_session_inbox`
  - Cross-session message delivery queue (`source_session` -> `target_session`).

- `teambot_runtime_artifacts`
  - Index of runtime artifacts with fields such as `kind`, `title`, `summary`, `path`, `metadata_json`.
  - `path` points to on-disk text files in `data/user_files/<user>/...`.

- Other state tables
  - `teambot_session_state`, `teambot_session_plans`, `teambot_session_todos`
  - `teambot_verifications`, `teambot_tool_approvals`
  - `teambot_memory_state`, `teambot_bridge_sessions`, `teambot_voice_state`, `teambot_buddy_state`

## Runtime Artifacts: What Is Stored

Common `kind` values currently observed:

- `user_input`
  - Created when a `HumanMessage` cannot be kept inline due to size or remaining per-round user budget.
  - Full text is written to `teambot_user_inputs/...`, and an artifact index row is inserted.

- `tool_result`
  - Created when a `ToolMessage` exceeds tool-result budget limits.
  - Full text is written to `teambot_tool_results/...`, with an index row.

- `compact_summary`
  - Created during history compaction.
  - Summary text is written to `teambot_compactions/...`, with an index row.

## Important Behavior Notes

- Context compression is real and happens before model invocation:
  - user/tool budgeting
  - history compaction
  - token-level compression

- Artifact index growth can be much larger than unique files:
  - repeated runtime passes may append many index rows pointing to the same path.

## Artifact Write Control (New)

Environment variable:

- `TEAMBOT_RUNTIME_ARTIFACTS_ENABLED`
  - Default: disabled (`0`)
  - Set to `1` / `true` / `on` / `yes` (or any value other than `0` / `false` / `off` / `no`) to enable:
    - writing runtime text files for budgeted user/tool/compaction content
    - inserting `teambot_runtime_artifacts` rows for these events

When disabled, context budgeting/compaction still runs; only artifact persistence is skipped.

