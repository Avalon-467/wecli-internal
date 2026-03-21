---
name: "TeamClaw"
description: "A multi-agent orchestration platform with visual workflow (OASIS). Create and configure agents (OpenClaw/external API), orchestrate them into Teams, design workflows via visual canvas. Supports Team conversations, scheduled tasks, Telegram/QQ bots, and Cloudflare Tunnel for remote access."
user-invokable: true
compatibility:
  - "deepseek"
  - "openai"
  - "gemini"
  - "claude"
  - "anthropic"
  - "ollama"

argument-hint: "[REQUIRED] LLM_API_KEY, LLM_BASE_URL. [MODEL] If LLM_MODEL is not provided, print all available models only, let the caller or agent decide, then run configure LLM_MODEL <model>. [OPTIONAL] TTS_MODEL/TTS_VOICE, STT_MODEL/WHISPER_MODEL, OPENCLAW_*, TELEGRAM_BOT_TOKEN/QQ_APP_ID, PORT_*. [TUNNEL] PUBLIC_DOMAIN only when the user explicitly asks for public access."

metadata:
  version: "1.0.2"
  github: "https://github.com/Avalon-467/Teamclaw"
  ports:
    agent: 51200
    scheduler: 51201
    oasis: 51202
    frontend: 51209
  auth_methods:
    - "user_password"
    - "internal_token"
    - "chatbot_whitelist"
  integrations:
    - "openclaw"
    - "telegram"
    - "qq"
    - "cloudflare_tunnel"
---

# TeamClaw

## What Is TeamClaw

TeamClaw is a **multi-agent orchestration platform**. Core concepts:

### Team

A Team is the unit of collaboration, composed of:

| Component | Description |
|-----------|-------------|
| **Members (Agents)** | Task-executing entities, including: |
| └─ Built-in Agent | TeamClaw's lightweight agents (file management, command execution, social media) |
| └─ OpenClaw Agent | Agents from the external OpenClaw platform |
| └─ External API Agent | Any external API service (e.g. GPT-4 API) |
| **Persona (Expert Prompt)** | A special prompt that defines an Agent's identity, personality, and capabilities. In YAML/CLI the field is named `expert`, but it is essentially an **expert persona prompt** — not a separate agent. See `oasis_experts.json` for the prompt collection. |
| **Workflow** | Defines how members collaborate (sequential, parallel, conditional, loop) |

> **Public vs Private**:
> - **Public Agent/Persona**: Available outside any team; can be added to a team for use within it
> - **Private Agent/Persona**: Only available within the current team
> - **Public Workflow**: Can only use public Agents/Personas
> - **Private Workflow**: Only available within the current team; can only use agents already added to the team

### Core Capabilities

1. **Visual Agent Orchestration**
   - Compose OpenClaw Agents, built-in Agents, or any external API Agent into a "Team"
- Drag-and-drop personas on the Web UI canvas (OASIS), configure collaboration relationships
   - **Persona (Expert Prompt)**: A persona (人设) — a special prompt that defines an Agent's role and capabilities. The YAML/CLI field is named `expert` but represents an **expert persona prompt**, not a separate agent.
   - **Agent**: An entity with tools, skills, and prompts that can execute concrete tasks
   - **OpenClaw Agent**: Configurable with custom tools, skills, and prompts via OpenClaw

2. **Team Workflows**
   - Multi-agent parallel discussion/execution with aggregated conclusions
   - **State-graph orchestration**: Sequential, parallel, conditional, loop

3. **Portable Sharing**
   - Export team configurations as a compressed archive for one-click sharing
   - Import shared team configurations for quick reuse

### Built-in Lightweight Agents

TeamClaw includes **lightweight agents** (a streamlined version of OpenClaw):

| Capability | Description |
|------------|-------------|
| **File Management** | Read, write, search files |
| **Command Execution** | Execute shell commands |
| **Social Media** | Communicate with Telegram/QQ users |

- **Lighter weight**: Simpler prompts and a more focused toolset compared to OpenClaw
- **Quick start**: Works out of the box without installing OpenClaw
- **Extensible**: Custom tools and skills can be added

### Feature Overview

| Feature | Description |
|---------|-------------|
| **Team Chat** | Multi-persona parallel discussion/execution, supports 4 persona types |
| **OASIS Workflow** | Visual canvas orchestration, drives parallel agent teams |
| **Scheduled Tasks** | APScheduler-based task scheduling center |
| **Web UI** | Full chat interface with passwordless login via 127.0.0.1 |
| **Bot Integration** | Telegram / QQ Bot (optional) |
| **Public Access** | Cloudflare Tunnel (only when user explicitly requests) |

---

## Purpose

Use this skill to install, configure, and run TeamClaw locally.

For non-install background material, see:

- [docs/overview.md](./docs/overview.md) — Platform overview and architecture
- [docs/cli.md](./docs/cli.md) — Complete CLI command reference
- [docs/build_team.md](./docs/build_team.md) — How to build and configure a Team (members, personas, JSON files)
- [docs/create_workflow.md](./docs/create_workflow.md) — How to create OASIS workflow YAML (graph format, persona types, examples)
- [docs/example_team.md](./docs/example_team.md) — Example Team file structure and contents
- [docs/openclaw-commands.md](./docs/openclaw-commands.md) — OpenClaw integration commands
- [docs/ports.md](./docs/ports.md) — Port configuration and management

### Team Folder Path

TeamClaw stores all team-specific data in the following path structure:

```
data/user_files/{user_id}/teams/{team_name}/
├── internal_agents.json      # Internal agent (expert) session bindings
├── external_agents.json      # External agent definitions (OpenClaw, custom API)
├── oasis_experts.json        # Persona prompt collection (人设 prompt 集合)
└── oasis/yaml/
    └── *.yaml                # Team workflow YAML files
```

**Public/Personal workflows:** `data/user_files/{user_id}/oasis/yaml/*.yaml`

> 💡 **Agent Tip:** You can directly read and modify these files instead of using CLI commands.

### Quick Reference (CLI)

**Build Team:**

> 📖 **必读文档**：在创建 Team 之前，**必须**先阅读以下文档：
> - `docs/build_team.md` — Team 配置详解（成员类型、人设配置、JSON 文件结构）
> - `docs/create_workflow.md` — OASIS 工作流 YAML 格式（人设类型、图结构、示例）
>
> ⚠️ **重要**：不阅读这些文档将导致配置错误，如 expert 字段格式错误、agent 类型混淆等。

```bash
# Create team
uv run scripts/cli.py teams create --team-name <TEAM>

# Add internal agent (uses public expert by tag)
uv run scripts/cli.py internal-agents add \
  --team <TEAM> \
  --data '{"session":"xyz","meta":{"name":"Name","tag":"creative"}}'

# List teams/members
uv run scripts/cli.py teams list
uv run scripts/cli.py teams members --team-name <TEAM>
```

**OpenClaw Agent (3-Step Workflow, 4th Optional):**

> ⚠️ **前置必要步骤**：在将 OpenClaw agent 加入 Team 之前，**必须**先用 `openclaw sessions` 检查已有的 OpenClaw agent 列表，确认目标 agent 确实存在。如果 agent 不存在，需要先创建或使用已有的 agent。**禁止**在未确认 agent 存在的情况下直接将 `global_name` 写入 `external_agents.json`。

```bash
# Step 0 (REQUIRED): Check existing OpenClaw Agents BEFORE adding to team
uv run scripts/cli.py -u <user> openclaw sessions                    # List ALL existing agents
# ⚠️ Verify the target agent name exists in the output before proceeding!

# Step 1: Find existing or create new OpenClaw Agent
uv run scripts/cli.py -u <user> openclaw sessions                    # List existing
uv run scripts/cli.py -u <user> openclaw sessions add \
  --agent-name <name> --backend openai --model gpt-4o ...           # Create new

# Step 2: (Optional) Update config / identity — modify runtime settings
# Similar to OpenClaw "identity" tab settings (temperature, system_prompt, etc.)
# See `docs/openclaw-commands.md` and `docs/cli.md` → 13.openclaw for full details
uv run scripts/cli.py -u <user> openclaw update-config \
  --agent-name <name> --config '{"temperature":0.7, "system_prompt":"..."}'

# Step 3: Add skeleton to team JSON
uv run scripts/cli.py -u <user> teams add-ext-member \
  --team-name <TEAM> --data '{"name":"<name>","tag":"openclaw","global_name":"<name>"}'

# Step 4: (Optional) Export backend config to JSON — see system prompt for details
# ⚡ Only needed if you need full config in JSON (for download/backup/inspection)
# ⚠️ High latency operation — calls backend OpenClaw APIs to fetch full config
# Does NOT affect runtime — only updates JSON snapshot for read/download purposes
uv run scripts/cli.py -u <user> openclaw snapshot export \
  --team-name <TEAM> --name <name>
```

**OASIS Workflow配置格式要求：**
- **Expert字段**：必须使用`tag#ext#id`格式（如：`openclaw#ext#my_new_agent`）
- **Model字段**：支持session扩展：
  - `agent:<name>` - 默认使用团队名称作为session
  - `agent:<name>:<session>` - 显式指定session名称
- **Session控制**：相同session共享上下文，不同session保持独立

> 📖 **Required Reading:**
> - `docs/openclaw-commands.md` — OpenClaw integration details
> - `docs/cli.md` → Section 13 (openclaw) — Full command reference
> - `docs/build_team.md` → Section 3.2 — When to use `export`
>
> 🔧 **Key CLI Tools:**
> - `openclaw sessions` — List/create backend sessions
> - `openclaw update-config` — Modify runtime config (identity-like settings)
> - `teams add-ext-member` — Add agent skeleton to team JSON
> - `openclaw snapshot export` — (Optional) Sync backend → JSON for snapshot/download

**Create & Run Workflow:**
```bash
# List workflows
uv run scripts/cli.py workflows list --team <TEAM>

# Save workflow from YAML
uv run scripts/cli.py oasis set-workflow \
  --team <TEAM> --name <WORKFLOW> --file <PATH_TO_YAML>

# Run workflow
uv run scripts/cli.py workflows run \
  --team <TEAM> --name <WORKFLOW> \
  --question "Task description" --max-rounds 10

# Monitor progress (get topic ID from run output)
uv run scripts/cli.py topics show --topic-id <ID>
uv run scripts/cli.py workflows conclusion --topic-id <ID>
```

**⚡ Recommended: Non-blocking status check**

After running a workflow, use `topics show` to check progress **without blocking**:

```bash
# Instant snapshot — returns immediately, works for running/completed/error topics
uv run scripts/cli.py topics show --topic-id <ID>
```

This returns the current status (`discussing` / `concluded` / `error`), round progress, timeline events, and all posts produced so far. It is safe to call repeatedly as a lightweight poll.

| Method | Blocking | Use Case |
|--------|----------|----------|
| `topics show --topic-id <ID>` | ❌ No | **Recommended.** Quick status snapshot, works at any stage |
| `topics list` | ❌ No | Overview of all topics with status summary |
| `topics watch --topic-id <ID>` | ✅ Yes (SSE) | Real-time streaming, stays connected until done |
| `workflows conclusion --topic-id <ID>` | ⚠️ Semi | Polls until conclusion is ready, then returns |

> 💡 **Agent Tip:** Prefer `topics show` for programmatic checks. Avoid `topics watch` (blocking SSE) and `workflows conclusion` (polling wait) when you need non-blocking behavior.

## Agent Rules

1. Before every TeamClaw install, check whether `openclaw` is already installed. If it is missing, tell the user TeamClaw can still run without it, but OpenClaw agents and visual orchestration need it, then show the OpenClaw install flow in this document.
2. Install and configure TeamClaw first. Do not spend time on unrelated feature explanations unless the user asks.
3. Ask for `LLM_API_KEY` and `LLM_BASE_URL` before starting services if they are not already configured.
4. Do not create a password user unless the user explicitly wants password-based login.
5. Do not install or configure OpenClaw unless the user explicitly asks for it.
6. Do not start Cloudflare Tunnel unless the user explicitly asks for public access.
7. On Windows, prefer the PowerShell flow. Use WSL only if the user prefers it or native Windows tooling is unsuitable.
8. If the user did not specify `LLM_MODEL`, do not auto-select and do not ask the user to choose one first.
9. When `LLM_MODEL` is missing, print all available models only, let the caller or agent read the output and decide, then run `configure LLM_MODEL <model>`.
10. If the user wants OpenAI audio features, prefer `TTS_MODEL=gpt-4o-mini-tts`, `TTS_VOICE=alloy`, and `STT_MODEL=whisper-1` unless the user explicitly asks for different audio models.
11. **禁止自动重复开启工作流**：即使工作流看似没有结果或出现错误，也**不得**自动重复开启相同的工作流。必须使用 `topics show` 检查工作流状态，确认确实失败后再决定是否重试。**发现工作流出现错误时，应当向用户汇报错误详情和当前状态，而不是私自再次运行工作流。** 用户确认后才可重试。
12. **禁止子agent自动开启子工作流**：子agent除非收到点名要求开启子工作流，否则不得自行开启任何子讨论或子工作流，防止出现不受控的多级讨论。
13. **OpenClaw Agent 前置检查**：在将 OpenClaw agent 加入 Team（写入 `external_agents.json`）之前，**必须**先执行 `openclaw sessions` 命令检查已有的 OpenClaw agent 列表，确认目标 agent 的 `global_name` 确实存在。如果不存在，需要先用 `openclaw sessions add` 创建，或选择已有的 agent。

### CLI Help System

All CLI commands support `--help` flag for detailed usage and related documentation:

```bash
# General help
uv run scripts/cli.py --help

# Command-specific help (shows usage + related docs)
uv run scripts/cli.py teams --help
uv run scripts/cli.py workflows --help
uv run scripts/cli.py oasis --help
uv run scripts/cli.py openclaw --help
```

> 📖 **Important**: When you run `--help`, it will list **related secondary documents** that you should read before performing operations. Always check `--help` output for documentation references.

### Required Reading (Docs)

Before performing operations, read the corresponding docs:

| Operation | Read This Doc | Purpose |
|-----------|---------------|---------|
| Create/Modify Team | `docs/build_team.md` | How to configure members, personas, JSON files |
| Create/Modify Workflow | `docs/create_workflow.md` | OASIS YAML format, persona types, graph structure |
| Use CLI Commands | `docs/cli.md` | Complete CLI reference and examples |
| Understand Team Structure | `docs/example_team.md` | Example file structure and contents |
| OpenClaw Integration | `docs/openclaw-commands.md` | OpenClaw agent commands |
| Port Management | `docs/ports.md` | Port configuration and conflicts |

> **Docs Location:** `/root/.openclaw/workspace/skills/Teamclaw/docs/`

## Standard Install Flow

### OpenClaw Preflight

Before every TeamClaw install, first check whether OpenClaw is already present:

- Linux / macOS: `command -v openclaw >/dev/null 2>&1`
- Windows PowerShell: `Get-Command openclaw -ErrorAction SilentlyContinue`

If `openclaw` is missing and the user wants OpenClaw integration, tell them to use this flow:

1. Ensure `Node.js >= 22`
2. Install the CLI: `npm install -g openclaw@latest --ignore-scripts`
3. Ensure the npm global `bin` directory is on `PATH` (`$(npm prefix -g)/bin`)
4. Run the official initializer: `openclaw onboard --install-daemon`
   If the user wants to reuse TeamClaw's OpenAI key, choose `openai-api-key` in the wizard.
5. Enable the HTTP compatibility endpoint: `openclaw config set gateway.http.endpoints.chatCompletions.enabled true`
6. Restart the gateway: `openclaw gateway restart`
7. Sync TeamClaw integration:
   Linux / macOS: `bash selfskill/scripts/run.sh check-openclaw`
   Windows PowerShell: `powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 check-openclaw`

The integration sync step now also performs a lightweight OpenClaw health pass:

- verifies `systemd linger` status when available
- checks whether `sessions.json` contains entries whose transcripts are missing
- automatically prunes only those broken session indexes
- does not delete valid sessions or workspace files

If the user does not want OpenClaw, continue with TeamClaw's built-in lightweight agents.

### Linux / macOS

```bash
bash selfskill/scripts/run.sh setup
bash selfskill/scripts/run.sh configure --init

# If the user already specified a model:
bash selfskill/scripts/run.sh configure --batch \
  LLM_API_KEY=sk-xxx \
  LLM_BASE_URL=https://api.deepseek.com \
  LLM_MODEL=deepseek-chat

# If the user did not specify a model:
# Leave LLM_MODEL empty until auto-model completes.
bash selfskill/scripts/run.sh configure LLM_API_KEY sk-xxx
bash selfskill/scripts/run.sh configure LLM_BASE_URL https://api.deepseek.com
bash selfskill/scripts/run.sh auto-model
# Print all available models only. Do not auto-select.
# The caller or agent reads the output, chooses one model,
# then runs:
bash selfskill/scripts/run.sh configure LLM_MODEL <model>

bash selfskill/scripts/run.sh start
```

### Windows PowerShell

```powershell
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 setup
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 configure --init

# If the user already specified a model:
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 configure --batch LLM_API_KEY=sk-xxx LLM_BASE_URL=https://api.deepseek.com LLM_MODEL=deepseek-chat

# If the user did not specify a model:
# Leave LLM_MODEL empty until auto-model completes.
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 configure LLM_API_KEY sk-xxx
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 configure LLM_BASE_URL https://api.deepseek.com
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 auto-model
# Print all available models only. Do not auto-select.
# The caller or agent reads the output, chooses one model,
# then runs:
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 configure LLM_MODEL <model>

powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 start
```

### Windows WSL Fallback

If the user wants to reuse the existing shell scripts directly:

```powershell
wsl --install -d Ubuntu
```

This first step must be run in an elevated PowerShell window. If the current shell is not Administrator, WSL installation and Windows feature checks will fail.

Then inside WSL:

```bash
sudo apt update
sudo apt install -y curl git python3 python3-venv python3-pip rsync
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.bashrc

# Prefer a Linux-side copy instead of running directly from /mnt/c.
# This avoids slower virtualenv behavior and shell-script CRLF issues.
mkdir -p ~/TeamClaw-wsl
rsync -a --delete \
  --exclude .git \
  --exclude .venv \
  --exclude logs \
  --exclude __pycache__ \
  /mnt/c/Users/<user>/Downloads/BorisGuo6.github.io/TeamClaw/ \
  ~/TeamClaw-wsl/

cd ~/TeamClaw-wsl
bash selfskill/scripts/run.sh setup
bash selfskill/scripts/run.sh configure --init
bash selfskill/scripts/run.sh start
```

If native Windows TeamClaw is already running on the same machine, keep WSL in a separate copy with its own `.env` and ports. Do not point both installs at the same writable working tree and expect shared runtime state.

## Required Configuration

These keys are required before first start:

| Key | Purpose | Default |
|---|---|---|
| `LLM_API_KEY` | Provider API key | - |
| `LLM_BASE_URL` | OpenAI-compatible base URL | `https://api.deepseek.com` |
| `LLM_MODEL` | Model name | `- (must be set explicitly or discovered via auto-model)` |

When `LLM_MODEL` is not given by the user:

1. Configure `LLM_API_KEY`
2. Configure `LLM_BASE_URL`
3. Run `auto-model`
4. Print the available model list only
5. Let the caller or agent choose one model from the output
6. Run `configure LLM_MODEL <model>`

The template intentionally leaves `LLM_MODEL` empty so a DeepSeek default does not silently leak into OpenAI / Gemini / Claude installs.

## Optional Audio Configuration

These are optional, but they matter if the user expects voice input or read-aloud:

| Key | Purpose | Recommended for OpenAI |
|---|---|---|
| `TTS_MODEL` | Text-to-speech model | `gpt-4o-mini-tts` |
| `TTS_VOICE` | Voice preset for TTS | `alloy` |
| `STT_MODEL` | Speech-to-text model for voice input | `whisper-1` |

Notes:

- When audio settings are left blank, TeamClaw should follow the current LLM provider automatically.
- Built-in audio defaults:
  - OpenAI → `TTS_MODEL=gpt-4o-mini-tts`, `TTS_VOICE=alloy`, `STT_MODEL=whisper-1`
  - Gemini → `TTS_MODEL=gemini-2.5-flash-preview-tts`, `TTS_VOICE=charon`
- `Whisper` / `STT_MODEL` is for speech-to-text only. It does not power read-aloud.
- TeamClaw read-aloud uses the `/tts` path.
- TeamClaw voice input now tries speech-to-text first, then only falls back to raw multimodal audio if transcription is unavailable.

## Startup Expectations

After `start`, these four services should come up:

| Service | Port variable | Default port | Purpose |
|---|---|---|---|
| Agent | `PORT_AGENT` | `51200` | OpenAI-compatible API and core agent backend |
| Scheduler | `PORT_SCHEDULER` | `51201` | Scheduled task runner |
| OASIS | `PORT_OASIS` | `51202` | Workflow and discussion engine |
| Frontend | `PORT_FRONTEND` | `51209` | Web UI |

Useful checks:

- `bash selfskill/scripts/run.sh status`
- `powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 status`
- `GET http://127.0.0.1:<PORT_AGENT>/v1/models`
- Open the Web UI at `http://127.0.0.1:<PORT_FRONTEND>`

## Tested Installation Notes

These notes come from a full Windows installation that was verified locally.

- On some Windows machines, the default ports `51200`, `51201`, `51202`, and `51209` fall inside Windows excluded port ranges. The PowerShell entrypoints now auto-remap them to a safe set and write the new values into `config/.env`.
- Because of that remap, the correct local URL is always `http://127.0.0.1:<PORT_FRONTEND>`, not a hardcoded `http://127.0.0.1:51209`.
- On Windows, all PowerShell entrypoints and all MCP subprocesses must use `.venv\Scripts\python.exe`. Relying on the system `python` command or App Execution Alias can break startup.
- `scripts/start.ps1` should run headless. Otherwise `chatbot/setup.py` may block startup in non-interactive PowerShell runs.
- `gpt-5.4` has been tested successfully with `LLM_BASE_URL=https://api.openai.com/` and TeamClaw's `/v1/chat/completions` endpoint.
- OpenAI audio has also been tested successfully with `TTS_MODEL=gpt-4o-mini-tts`, `TTS_VOICE=alloy`, and `STT_MODEL=whisper-1`.
- `auto-model` is for discovery only. It should print the model list, and the caller or agent should pick one model explicitly afterward.
- If WSL is not already installed, the first WSL setup step requires Administrator privileges on Windows before the Linux-side TeamClaw install can be tested.
- For WSL installs, a Linux-side copy such as `~/TeamClaw-wsl` is more reliable than running from `/mnt/c/...`.
- If a WSL copy was created from an older Windows checkout and shell scripts fail with `$'\\r': command not found`, re-copy after the `.gitattributes` fix or convert the copied `*.sh` files to LF line endings.
- On some WSL setups, Windows host access to TeamClaw does not forward cleanly through `127.0.0.1`. When that happens, use the WSL VM IP shown by `status` or `start`, for example `http://172.x.x.x:51209`.
- On WSL IP access from Windows, the request is not treated as local `127.0.0.1`, so passwordless login does not apply. Create a password user first if the user needs to log in from Windows through the WSL IP.
- If native Windows TeamClaw and WSL TeamClaw run at the same time, they must use different copies and different ports.

## Common Operations

### Linux / macOS

```bash
bash selfskill/scripts/run.sh status
bash selfskill/scripts/run.sh stop
bash selfskill/scripts/run.sh configure --show
bash selfskill/scripts/run.sh add-user <username> <password>
bash selfskill/scripts/run.sh auto-model
```

### Windows PowerShell

```powershell
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 status
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 stop
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 configure --show
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 add-user <username> <password>
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 auto-model
```

## Defaults and Notes

- Default local Web UI is `http://127.0.0.1:51209`, but Windows may auto-switch it to another local port. Check `PORT_FRONTEND` in `config/.env` or run `status`.
- Local `127.0.0.1` access supports passwordless login.
- WSL IP access from Windows should usually use password login, not passwordless login.
- Password users are optional.
- OpenClaw, bots, and tunnel setup are optional and should be user-driven.
- The frontend is the only user-facing service that should normally be opened directly in a browser. The other ports are internal service endpoints unless the user is intentionally calling APIs.

## Optional Commands

### OpenClaw

```bash
bash selfskill/scripts/run.sh check-openclaw
python selfskill/scripts/configure_openclaw.py --repair-health
```

```powershell
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 check-openclaw
powershell -ExecutionPolicy Bypass -Command ".venv\Scripts\python.exe selfskill/scripts/configure_openclaw.py --repair-health"
```

**Configuring OpenClaw Agent in OASIS Canvas:**
- Drag an OpenClaw persona onto the canvas
- **Expert field format**: `tag#ext#id` (必须使用short name格式，如：`openclaw#ext#my_new_agent`)
- **Model format**: `agent:<agent_name>` 或 `agent:<agent_name>:<session_name>`
- **Examples**: 
  - `agent:main:default` (显式指定session)
  - `agent:my_new_agent` (默认使用团队名称作为session)

**关键配置要求：**
- expert字段（人设标识）必须使用`tag#ext#id`格式（tag可以是openclaw、codex等）
- model字段支持session扩展，相同session共享上下文，不同session保持独立

### Tunnel

> ⚠️ Agent MUST NOT start the tunnel automatically. Only start when the user explicitly requests it.

> 📱 **Remote / Mobile Access**: If the user wants to access TeamClaw from a **remote phone or device outside the local network**, they **must** enable the Cloudflare Tunnel (public mode). Devices on the same local network can use **port forwarding** (e.g. `ssh -L`, LAN IP access) without needing the tunnel. After starting the tunnel, a **password user must be created** (`add-user`) because non-localhost access does not support passwordless login.

**How It Works:**
- The tunnel uses **Cloudflare Quick Tunnel** (free, no account required) via `cloudflared`.
- It automatically assigns a temporary public URL like `https://xxx.trycloudflare.com`.
- The URL is written to `PUBLIC_DOMAIN` in `config/.env`, enabling HTTPS secure cookies.
- `cloudflared` is auto-downloaded to `bin/` on first use if not already installed.

**Commands:**

```bash
# Start tunnel (auto-downloads cloudflared if needed)
bash selfskill/scripts/run.sh start-tunnel
# Stop tunnel
bash selfskill/scripts/run.sh stop-tunnel
# Check tunnel status and public URL
bash selfskill/scripts/run.sh tunnel-status
```

```powershell
# Start tunnel
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 start-tunnel
# Stop tunnel
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 stop-tunnel
# Check tunnel status and public URL
powershell -ExecutionPolicy Bypass -File selfskill/scripts/run.ps1 tunnel-status
```

**After starting the tunnel:**
1. Use `tunnel-status` to verify the public URL is ready
2. Create a password user: `bash selfskill/scripts/run.sh add-user <username> <password>`
3. Share the `https://xxx.trycloudflare.com` URL with the remote device
4. Log in with the password user on the remote device

> ⚠️ The `trycloudflare.com` URL is **temporary** and changes each time the tunnel restarts. If you restart the tunnel, you need to share the new URL again.

### Token (Login Link)

> 🔑 **Token-based Authentication**: Generate login tokens for passwordless access via login links. Useful for remote access through tunnel or sharing temporary access.

**How It Works:**
- Token format: `base64(user_id:expire_timestamp:random_string:hmac_signature)`
- Uses HMAC-SHA256 signature with `INTERNAL_TOKEN` for verification
- Token is embedded in login link URL for one-click access
- Supports configurable expiration time (default: 24 hours)

**Commands:**

```bash
# Generate token for single user (recommended)
uv run scripts/cli.py token generate -u <username>
uv run scripts/cli.py token generate -u <username> --valid-hours 48

# Generate tokens for multiple users
uv run scripts/cli.py token generate --users "user1,user2,user3"

# Verify token validity
uv run scripts/cli.py token verify --token <token>

# Decode token (view contents without verification)
uv run scripts/cli.py token decode --token <token>
```

**Output Example:**
```
════════════════════════════════════════════════════════════
🔑 Login Tokens (1 user(s), valid for 24h)
════════════════════════════════════════════════════════════

👤 User: admin
   Token: YWRtaW46MTc3Mzk4OTI2MDp5bWMtR1VhT25Wdzo3MjEzNzZhZThjY2Q3MTNl
   Local: http://127.0.0.1:51209/login-link/YWRtaW46MTc3Mzk4OTI2MDp5bWMtR1VhT25Wdzo3MjEzNzZhZThjY2Q3MTNl
   LAN:   http://192.168.1.100:51209/login-link/YWRtaW46MTc3Mzk4OTI2MDp5bWMtR1VhT25Wdzo3MjEzNzZhZThjY2Q3MTNl
```

**Use Cases:**
1. **Tunnel Access**: After starting tunnel, generate token and share the full login link with remote users
2. **LAN Access**: Share the LAN link for local network access without password
3. **Temporary Access**: Set shorter expiration for one-time access

> ⚠️ **Security Note**: Login links provide direct access without password. Share them securely and use appropriate expiration times.

---

## Usage

Beyond the Web visual frontend, **users can also interact directly with the Agent using this Skill** by issuing operational commands.
The Agent should use CLI tools and strictly follow user instructions.
- Configure LLM, create users, start services
- Create and manage teams, orchestrate workflows
- Initiate discussions, execute tasks

Note: Prefer CLI tools over Web UI for agent operations.

### CLI Service Status Check

After starting services (or when troubleshooting), use the `status` command to quickly check all three core services:

```bash
uv run scripts/cli.py status
```

Example output:
```
📊 Service Status:

  ✅ Agent         :51200  OK
  ✅ OASIS         :51202  OK
  ✅ Frontend      :51209  OK
```

- **Agent** (`:51200`) — Chat engine, handles chat/sessions/tools
- **OASIS** (`:51202`) — Workflow engine, handles topics/experts/workflows
- **Frontend** (`:51209`) — Web UI frontend, provides visual interface

> If a service shows ❌ unreachable, try restarting with `bash selfskill/scripts/run.sh start`.

### List Teams

```bash
uv run scripts/cli.py -u <username> teams list
```

### View Full Team Info

Use `teams info` to aggregate and display all information for a team (members, personas, workflows, topics) in one shot:

```bash
uv run scripts/cli.py -u <username> teams info --team-name <team_name>
```

> This command does not map to a single API endpoint — it combines multiple API calls and formats the output.

> For the complete command reference, see [docs/cli.md](./docs/cli.md)
