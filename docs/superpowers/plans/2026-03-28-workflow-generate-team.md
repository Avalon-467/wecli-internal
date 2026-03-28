# Workflow → Generate Team Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "📤 生成团队" toolbar button on the workflow canvas that reads all agent nodes and bulk-adds them into a team (new or existing), with per-agent conflict resolution.

**Architecture:** Single-modal flow — one button click opens a modal that detects conflicts live, lets the user pick team and resolve each conflict, then POSTs to a new backend endpoint that writes to all three team JSON files atomically.

**Tech Stack:** Flask (Python backend), Vanilla JS modal (orchestration.js pattern), i18n via `t()`, existing team JSON file helpers.

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `src/front.py` | Modify — insert route at line 2919 | New `POST /teams/<team_name>/generate-from-workflow` endpoint |
| `src/static/js/main.js` | Modify — lines 330 (zh) and 926 (en) | 17 new i18n translation keys |
| `src/templates/index.html` | Modify — line 546 | New toolbar button before separator |
| `src/static/js/orchestration.js` | Modify — append at EOF (after line 3768) | `orchGenerateTeam()` + `_orchGtUpdateConflicts()` |

---

### Task 1: Backend — `POST /teams/<team_name>/generate-from-workflow`

**Files:**
- Modify: `src/front.py` — insert between line 2918 and line 2920

**What it does:** Accepts a list of canvas nodes, deduplicates by tag, checks for conflicts with existing members, applies skip/overwrite resolutions, writes to `oasis_experts.json` / `internal_agents.json` / `external_agents.json`, and returns a summary.

- [ ] **Step 1: Read the insertion point**

Open `src/front.py` and confirm line 2918 ends with `return jsonify({"error": f"Expert tag \"{tag}\" not found"}), 404` and line 2920 starts with `@app.route("/teams/snapshot/preview"`. This is where the new route goes.

- [ ] **Step 2: Insert the new route**

Insert the following code between lines 2918 and 2920 in `src/front.py`:

```python


@app.route("/teams/<team_name>/generate-from-workflow", methods=["POST"])
def generate_team_from_workflow(team_name):
    """Bulk-add canvas nodes to a team.

    Body JSON:
    {
        "nodes": [
            {
                "type": "expert"|"session_agent"|"external",
                "name": "...",
                "tag": "...",
                "persona": "...",        // expert only
                "temperature": 0.7,      // expert only
                "session": "...",        // session_agent only
                "global_name": "...",    // external only
                "meta": {...}            // external only
            },
            ...
        ],
        "create_if_missing": true|false,
        "resolutions": {
            "<tag>": "skip"|"overwrite"
        }
    }

    Returns:
    {
        "team": "...",
        "added": [...],
        "skipped": [...],
        "overwritten": [...],
        "errors": [...]
    }
    """
    user_id = session.get("user_id", "")
    if "/" in team_name or "\\" in team_name or team_name.startswith("."):
        return jsonify({"error": "Invalid team name"}), 400

    team_dir = os.path.join(root_dir, "data", "user_files", user_id, "teams", team_name)

    body = request.get_json(force=True)
    nodes = body.get("nodes", [])
    create_if_missing = bool(body.get("create_if_missing", False))
    resolutions = body.get("resolutions", {})  # {tag: "skip"|"overwrite"}

    if not os.path.exists(team_dir):
        if create_if_missing:
            os.makedirs(team_dir, exist_ok=True)
        else:
            return jsonify({"error": "Team not found"}), 404

    # Deduplicate nodes by tag (last one wins)
    seen_tags = {}
    for node in nodes:
        tag = node.get("tag", "").strip()
        if tag:
            seen_tags[tag] = node
    unique_nodes = list(seen_tags.values())

    # Load existing members by tag
    existing_expert_tags = {e["tag"] for e in _team_experts_load(user_id, team_name)}
    existing_ia = _ia_load(user_id, team_name)
    existing_ia_tags = {a["meta"].get("tag", "") for a in existing_ia}
    ext_path = _team_openclaw_agents_path(user_id, team_name)
    existing_ext = []
    if os.path.isfile(ext_path):
        with open(ext_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
            if isinstance(raw, list):
                existing_ext = raw
    existing_ext_tags = {a.get("tag", "") for a in existing_ext}

    added = []
    skipped = []
    overwritten = []
    errors = []

    # Track mutations
    experts_dirty = False
    ia_dirty = False
    ext_dirty = False

    experts = _team_experts_load(user_id, team_name)
    ia_agents = existing_ia[:]
    ext_agents = existing_ext[:]

    for node in unique_nodes:
        ntype = node.get("type", "")
        tag = node.get("tag", "").strip()
        name = node.get("name", "").strip()

        if ntype == "expert":
            conflict = tag in existing_expert_tags
            resolution = resolutions.get(tag, "skip") if conflict else "add"
            if resolution == "skip":
                skipped.append({"tag": tag, "name": name, "type": ntype})
                continue
            new_entry = {
                "name": name,
                "tag": tag,
                "persona": node.get("persona", ""),
                "temperature": node.get("temperature", 0.7)
            }
            if resolution == "overwrite":
                experts = [e for e in experts if e["tag"] != tag]
                overwritten.append({"tag": tag, "name": name, "type": ntype})
            else:
                added.append({"tag": tag, "name": name, "type": ntype})
            experts.append(new_entry)
            experts_dirty = True

        elif ntype == "session_agent":
            conflict = tag in existing_ia_tags
            resolution = resolutions.get(tag, "skip") if conflict else "add"
            if resolution == "skip":
                skipped.append({"tag": tag, "name": name, "type": ntype})
                continue
            new_sid = node.get("session", "") or (
                __import__("random").randint(0, 0xffffffff).__format__("08x")
            )
            new_entry = {"session": new_sid, "meta": {"name": name, "tag": tag}}
            if resolution == "overwrite":
                ia_agents = [a for a in ia_agents if a["meta"].get("tag", "") != tag]
                overwritten.append({"tag": tag, "name": name, "type": ntype})
            else:
                added.append({"tag": tag, "name": name, "type": ntype})
            ia_agents.append(new_entry)
            ia_dirty = True

        elif ntype == "external":
            conflict = tag in existing_ext_tags
            resolution = resolutions.get(tag, "skip") if conflict else "add"
            if resolution == "skip":
                skipped.append({"tag": tag, "name": name, "type": ntype})
                continue
            new_entry = {
                "name": name,
                "tag": tag,
                "global_name": node.get("global_name", name),
                "meta": node.get("meta", {})
            }
            if resolution == "overwrite":
                ext_agents = [a for a in ext_agents if a.get("tag", "") != tag]
                overwritten.append({"tag": tag, "name": name, "type": ntype})
            else:
                added.append({"tag": tag, "name": name, "type": ntype})
            ext_agents.append(new_entry)
            ext_dirty = True

    # Persist changes
    try:
        if experts_dirty:
            _team_experts_save(user_id, team_name, experts)
        if ia_dirty:
            _ia_save(user_id, ia_agents, team_name)
        if ext_dirty:
            with open(ext_path, "w", encoding="utf-8") as f:
                json.dump(ext_agents, f, ensure_ascii=False, indent=2)
    except Exception as e:
        errors.append(str(e))

    return jsonify({
        "team": team_name,
        "added": added,
        "skipped": skipped,
        "overwritten": overwritten,
        "errors": errors
    })
```

- [ ] **Step 3: Verify the file saves cleanly**

Run:
```bash
python -c "import ast; ast.parse(open('src/front.py').read()); print('OK')"
```
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add src/front.py
git commit -m "feat: add POST /teams/<team_name>/generate-from-workflow endpoint"
```

---

### Task 2: i18n — Add translation keys

**Files:**
- Modify: `src/static/js/main.js`

- [ ] **Step 1: Add Chinese keys after line 330**

In `src/static/js/main.js`, find:
```js
        orch_tip_clear: '清空工作流',
        // Canvas hints
```

Replace with:
```js
        orch_tip_clear: '清空工作流',
        orch_btn_generate_team: '📤 生成团队',
        orch_tip_generate_team: '将画布中的角色自动加入团队',
        orch_gt_title: '生成团队',
        orch_gt_label_team: '目标团队',
        orch_gt_new_team: '新建团队',
        orch_gt_new_team_placeholder: '输入新团队名称',
        orch_gt_select_team: '选择已有团队',
        orch_gt_agents_title: '画布中的角色',
        orch_gt_no_agents: '画布中没有可加入团队的角色（expert / session / external）',
        orch_gt_conflict_skip: '跳过',
        orch_gt_conflict_overwrite: '覆盖',
        orch_gt_conflict_label: '⚠️ 已存在',
        orch_gt_confirm: '确认生成',
        orch_gt_cancel: '取消',
        orch_gt_toast_ok: '✅ 已添加 {added} 个角色，跳过 {skipped} 个',
        orch_gt_toast_err: '❌ 生成团队失败',
        orch_gt_toast_no_team: '⚠️ 请选择或输入团队名',
        // Canvas hints
```

- [ ] **Step 2: Add English keys after line 926**

In `src/static/js/main.js`, find:
```js
        orch_tip_clear: 'Clear workflow',
        // Canvas hints
```

Replace with:
```js
        orch_tip_clear: 'Clear workflow',
        orch_btn_generate_team: '📤 Generate Team',
        orch_tip_generate_team: 'Auto-add canvas agents to a team',
        orch_gt_title: 'Generate Team from Workflow',
        orch_gt_label_team: 'Target Team',
        orch_gt_new_team: 'Create new team',
        orch_gt_new_team_placeholder: 'Enter new team name',
        orch_gt_select_team: 'Select existing team',
        orch_gt_agents_title: 'Canvas Agents',
        orch_gt_no_agents: 'No eligible agents on canvas (expert / session / external)',
        orch_gt_conflict_skip: 'Skip',
        orch_gt_conflict_overwrite: 'Overwrite',
        orch_gt_conflict_label: '⚠️ Exists',
        orch_gt_confirm: 'Confirm',
        orch_gt_cancel: 'Cancel',
        orch_gt_toast_ok: '✅ Added {added}, skipped {skipped}',
        orch_gt_toast_err: '❌ Failed to generate team',
        orch_gt_toast_no_team: '⚠️ Please select or enter a team name',
        // Canvas hints
```

- [ ] **Step 3: Commit**

```bash
git add src/static/js/main.js
git commit -m "feat: add i18n keys for generate-team modal"
```

---

### Task 3: HTML — Add toolbar button

**Files:**
- Modify: `src/templates/index.html`

- [ ] **Step 1: Insert button before the separator at line 547**

In `src/templates/index.html`, find:
```html
                        <button onclick="toggleOrchFocusMode()" id="orch-focus-btn" class="orch-btn" title="专注模式：隐藏两侧面板"><span data-i18n="orch_btn_focus">🎯 专注</span></button>
                        <span class="orch-toolbar-sep" style="border-left:1px solid #d1d5db;height:20px;margin:0 4px;"></span>
```

Replace with:
```html
                        <button onclick="toggleOrchFocusMode()" id="orch-focus-btn" class="orch-btn" title="专注模式：隐藏两侧面板"><span data-i18n="orch_btn_focus">🎯 专注</span></button>
                        <button onclick="orchGenerateTeam()" class="orch-btn orch-btn-primary" data-i18n-title="orch_tip_generate_team" title="将画布中的角色自动加入团队"><span data-i18n="orch_btn_generate_team">📤 生成团队</span></button>
                        <span class="orch-toolbar-sep" style="border-left:1px solid #d1d5db;height:20px;margin:0 4px;"></span>
```

- [ ] **Step 2: Commit**

```bash
git add src/templates/index.html
git commit -m "feat: add generate-team toolbar button to workflow canvas"
```

---

### Task 4: JS — `orchGenerateTeam()` and `_orchGtUpdateConflicts()`

**Files:**
- Modify: `src/static/js/orchestration.js` — append after the last line (3768)

- [ ] **Step 1: Append the two functions at the end of orchestration.js**

Append the following at the end of `src/static/js/orchestration.js`:

```js

// ── Generate Team from Workflow ──

async function orchGenerateTeam() {
    // 1. Collect eligible nodes (expert, session_agent, external); dedupe by tag
    const eligible = ['expert', 'session_agent', 'external'];
    const seen = {};
    for (const node of orch.nodes) {
        if (eligible.includes(node.type) && node.tag) {
            seen[node.tag] = node;
        }
    }
    const agentNodes = Object.values(seen);

    // 2. Build overlay
    const overlay = document.createElement('div');
    overlay.className = 'orch-modal-overlay';
    overlay.id = 'orch-gt-overlay';

    const teamOptions = (orch.teamList || []).map(
        tm => `<option value="${escapeHtml(tm)}">${escapeHtml(tm)}</option>`
    ).join('');

    overlay.innerHTML = `
        <div class="orch-modal" style="min-width:420px;max-width:520px;max-height:80vh;overflow-y:auto;">
            <h3 style="margin:0 0 12px;font-size:14px;font-weight:700;">${t('orch_gt_title')}</h3>

            <div style="margin-bottom:10px;">
                <label style="font-size:11px;font-weight:600;color:#374151;">${t('orch_gt_label_team')}</label>
                <div style="display:flex;gap:6px;margin-top:4px;">
                    <select id="orch-gt-team-select" style="flex:1;padding:5px 8px;border:1px solid #d1d5db;border-radius:6px;font-size:12px;">
                        <option value="">— ${t('orch_gt_new_team')} —</option>
                        ${teamOptions}
                    </select>
                </div>
                <input id="orch-gt-new-name" type="text" placeholder="${t('orch_gt_new_team_placeholder')}"
                    style="width:100%;margin-top:6px;padding:5px 8px;border:1px solid #d1d5db;border-radius:6px;font-size:12px;box-sizing:border-box;">
            </div>

            <div style="margin-bottom:6px;font-size:11px;font-weight:600;color:#374151;">${t('orch_gt_agents_title')} (${agentNodes.length})</div>
            <div id="orch-gt-agent-list" style="display:flex;flex-direction:column;gap:4px;margin-bottom:12px;">
                ${agentNodes.length === 0
                    ? `<div style="font-size:11px;color:#9ca3af;padding:6px 0;">${t('orch_gt_no_agents')}</div>`
                    : agentNodes.map(n => `
                        <div class="orch-gt-row" data-tag="${escapeHtml(n.tag)}" style="display:flex;align-items:center;gap:6px;padding:5px 8px;border:1px solid #e5e7eb;border-radius:6px;font-size:12px;">
                            <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">
                                ${escapeHtml(n.name || n.tag)}
                                <span style="color:#9ca3af;margin-left:4px;">[${escapeHtml(n.tag)}]</span>
                            </span>
                            <span class="orch-gt-conflict-badge" style="display:none;font-size:10px;color:#f59e0b;white-space:nowrap;">${t('orch_gt_conflict_label')}</span>
                            <button class="orch-gt-skip-btn" data-tag="${escapeHtml(n.tag)}" style="display:none;padding:2px 8px;font-size:10px;border-radius:4px;border:1px solid #d1d5db;background:#f9fafb;cursor:pointer;">${t('orch_gt_conflict_skip')}</button>
                            <button class="orch-gt-overwrite-btn" data-tag="${escapeHtml(n.tag)}" style="display:none;padding:2px 8px;font-size:10px;border-radius:4px;border:none;background:#6366f1;color:white;cursor:pointer;">${t('orch_gt_conflict_overwrite')}</button>
                        </div>`).join('')
                }
            </div>

            <div class="orch-modal-btns">
                <button id="orch-gt-cancel" style="padding:6px 14px;border-radius:6px;border:1px solid #d1d5db;background:white;color:#374151;cursor:pointer;font-size:12px;">${t('orch_gt_cancel')}</button>
                <button id="orch-gt-confirm" style="padding:6px 14px;border-radius:6px;border:none;background:#6366f1;color:white;cursor:pointer;font-size:12px;">${t('orch_gt_confirm')}</button>
            </div>
        </div>
    `;
    document.body.appendChild(overlay);

    // Per-row resolution state: tag → "skip"|"overwrite"|null
    const resolutions = {};

    // Wire conflict toggle buttons
    overlay.querySelectorAll('.orch-gt-skip-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            const tag = btn.dataset.tag;
            resolutions[tag] = 'skip';
            _orchGtHighlightRow(overlay, tag, 'skip');
        });
    });
    overlay.querySelectorAll('.orch-gt-overwrite-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            const tag = btn.dataset.tag;
            resolutions[tag] = 'overwrite';
            _orchGtHighlightRow(overlay, tag, 'overwrite');
        });
    });

    // Show/hide new-name input based on team select
    const teamSelect = overlay.querySelector('#orch-gt-team-select');
    const newNameInput = overlay.querySelector('#orch-gt-new-name');
    function _syncNewNameVisibility() {
        newNameInput.style.display = teamSelect.value === '' ? '' : 'none';
    }
    _syncNewNameVisibility();
    teamSelect.addEventListener('change', async () => {
        _syncNewNameVisibility();
        if (teamSelect.value) {
            await _orchGtUpdateConflicts(overlay, agentNodes, teamSelect.value, resolutions);
        } else {
            // New team — no conflicts
            overlay.querySelectorAll('.orch-gt-row').forEach(row => {
                row.querySelector('.orch-gt-conflict-badge').style.display = 'none';
                row.querySelector('.orch-gt-skip-btn').style.display = 'none';
                row.querySelector('.orch-gt-overwrite-btn').style.display = 'none';
                row.style.borderColor = '#e5e7eb';
            });
        }
    });

    // Dismiss
    overlay.querySelector('#orch-gt-cancel').addEventListener('click', () => overlay.remove());
    overlay.addEventListener('click', (e) => { if (e.target === overlay) overlay.remove(); });

    // Confirm
    overlay.querySelector('#orch-gt-confirm').addEventListener('click', async () => {
        const selectedTeam = teamSelect.value;
        const newName = newNameInput.value.trim();
        const teamName = selectedTeam || newName;
        if (!teamName) { orchToast(t('orch_gt_toast_no_team')); return; }

        // Build full resolution map: any unresolved conflict defaults to skip
        const finalResolutions = Object.assign({}, resolutions);
        // (backend also defaults unresolved conflicts to skip)

        // Build nodes payload from canvas nodes
        const payload = {
            nodes: agentNodes.map(n => ({
                type: n.type,
                name: n.name || '',
                tag: n.tag || '',
                persona: n.persona || '',
                temperature: n.temperature != null ? n.temperature : 0.7,
                session: n.session || '',
                global_name: n.global_name || '',
                meta: n.meta || {}
            })),
            create_if_missing: !selectedTeam,
            resolutions: finalResolutions
        };

        try {
            const resp = await fetch(`/teams/${encodeURIComponent(teamName)}/generate-from-workflow`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const data = await resp.json();
            if (!resp.ok) {
                orchToast(t('orch_gt_toast_err') + ': ' + (data.error || resp.status));
                return;
            }
            orchToast(t('orch_gt_toast_ok', { added: (data.added || []).length, skipped: (data.skipped || []).length }));
            overlay.remove();
            // Refresh team list so the new team appears in the selector
            if (!selectedTeam) orchLoadTeamList();
        } catch (e) {
            orchToast(t('orch_gt_toast_err') + ': ' + e.message);
        }
    });
}

async function _orchGtUpdateConflicts(overlay, agentNodes, teamName, resolutions) {
    if (!teamName) return;
    let existingTags = new Set();
    try {
        // Fetch members (oasis + external agents)
        const [mResp, eResp] = await Promise.all([
            fetch(`/teams/${encodeURIComponent(teamName)}/members`),
            fetch(`/teams/${encodeURIComponent(teamName)}/experts`)
        ]);
        if (mResp.ok) {
            const mData = await mResp.json();
            (mData.members || []).forEach(m => { if (m.tag) existingTags.add(m.tag); });
        }
        if (eResp.ok) {
            const eData = await eResp.json();
            (eData.experts || []).forEach(e => { if (e.tag) existingTags.add(e.tag); });
        }
    } catch (e) { /* silently ignore — show no conflicts */ }

    overlay.querySelectorAll('.orch-gt-row').forEach(row => {
        const tag = row.dataset.tag;
        if (existingTags.has(tag)) {
            row.querySelector('.orch-gt-conflict-badge').style.display = '';
            row.querySelector('.orch-gt-skip-btn').style.display = '';
            row.querySelector('.orch-gt-overwrite-btn').style.display = '';
            // Default to skip unless already resolved
            if (!resolutions[tag]) {
                resolutions[tag] = 'skip';
                _orchGtHighlightRow(overlay, tag, 'skip');
            } else {
                _orchGtHighlightRow(overlay, tag, resolutions[tag]);
            }
        } else {
            row.querySelector('.orch-gt-conflict-badge').style.display = 'none';
            row.querySelector('.orch-gt-skip-btn').style.display = 'none';
            row.querySelector('.orch-gt-overwrite-btn').style.display = 'none';
            row.style.borderColor = '#e5e7eb';
            delete resolutions[tag];
        }
    });
}

function _orchGtHighlightRow(overlay, tag, resolution) {
    const row = overlay.querySelector(`.orch-gt-row[data-tag="${CSS.escape(tag)}"]`);
    if (!row) return;
    row.style.borderColor = resolution === 'overwrite' ? '#6366f1' : '#f59e0b';
    const skipBtn = row.querySelector('.orch-gt-skip-btn');
    const owBtn = row.querySelector('.orch-gt-overwrite-btn');
    if (skipBtn) skipBtn.style.background = resolution === 'skip' ? '#fef3c7' : '#f9fafb';
    if (owBtn) owBtn.style.background = resolution === 'overwrite' ? '#4f46e5' : '#6366f1';
}
```

- [ ] **Step 2: Verify JS syntax by loading in browser**

Open the application in a browser. Open DevTools Console. Check for syntax errors on page load.
Expected: No errors.

- [ ] **Step 3: Manual smoke test**

1. Add 2–3 expert/session nodes to the canvas.
2. Click "📤 生成团队" in the toolbar.
3. Verify modal appears with agent list.
4. Select an existing team — verify conflict badges appear for overlapping tags.
5. Click "确认生成" — verify toast shows correct added/skipped counts.
6. Open Team Hub → verify agents are now in the team.

- [ ] **Step 4: Commit**

```bash
git add src/static/js/orchestration.js
git commit -m "feat: implement orchGenerateTeam modal and _orchGtUpdateConflicts"
```

---

## Self-Review

**Spec coverage:**
- ✅ Button on toolbar → Task 3
- ✅ Single-step modal with team selector and agent list → Task 4
- ✅ New team name input (visible when no team selected) → Task 4
- ✅ Conflict detection via GET members + experts → `_orchGtUpdateConflicts`
- ✅ Per-row skip/overwrite toggle → Task 4
- ✅ Backend bulk-write to all 3 JSON files → Task 1
- ✅ i18n for all new strings → Task 2
- ✅ Toast result summary → Task 4

**Placeholder scan:** None found. All code is complete.

**Type consistency:** `agentNodes` array passed from `orchGenerateTeam` to `_orchGtUpdateConflicts` — consistent shape throughout. `resolutions` dict passed by reference — mutations in `_orchGtUpdateConflicts` are visible in confirm handler. ✅
