# main vs hub（teamclaw-hub）冲突解决记录（全量）

> 本文记录本次 merge 冲突处理的完整范围：  
> - 哪些文件发生并被我处理  
> - 每个文件的处理理由  
> - 采用的修改方式（并集/择优/结构修复）

## 处理原则

- 功能代码优先采用**并集合并**，避免“二选一”导致能力丢失。
- 纯注释/文案冲突采用**择优保留**，保证语义一致、可读。
- 模板/静态资源冲突采用**兼容合并**：新能力引用 + 现有版本化参数并存。
- 复杂冲突先恢复到可编译状态，再补齐关键并集能力。

---

## 全量文件清单 + 理由 + 修改方式

### 1) `README.md`
- 理由：两侧都新增了产品能力说明（Team Creator / TeamBot / OpenAI 兼容等），直接覆盖会丢信息。
- 修改方式：**文案并集**。保留两侧新增能力点，移除冲突标记。

### 2) `docs/create_workflow.md`
- 理由：同一配置说明存在中英文分支冲突，内容语义重叠。
- 修改方式：**说明整合**。保留一套连贯描述，删除冲突块，避免重复和矛盾表达。

### 3) `src/templates/index.html`
- 理由：一侧有版本化静态资源 URL，另一侧新增共享 markdown/tinyfish 资源引用。
- 修改方式：**兼容合并**。保留新增共享资源加载，同时保留已有版本参数（cache-busting）。

### 4) `src/templates/group_chat_mobile.html`
- 理由：Hub 按钮逻辑、样式与共享脚本引入方式冲突。
- 修改方式：**行为统一**。采用统一函数入口（`openTeamHub()`）+ 保留共享脚本资源，去硬编码分叉。

### 5) `scripts/cli.py`
- 理由：话题回调路径上，一侧增强参数校验，另一侧包含 `human-reply` 能力。
- 修改方式：**功能并集**。保留 `human-reply` 子命令与参数；保留可读性更好的错误提示和校验结构。

### 6) `visual/main.py`
- 理由：可视化编排到 YAML 的转换逻辑存在多处变量名/分支结构冲突（special node、DAG/linear 路径）。
- 修改方式：**结构修复 + 并集**。统一变量与流程，保留 manual/script/human 处理能力，确保可编译可运行。

### 7) `src/front_oasis_routes.py`
- 理由：一侧新增 `human-reply`，另一侧新增 `swarm/refresh` 和 `report/ask`。
- 修改方式：**路由并集**。三条路由全部保留，保持前端代理能力完整。

### 8) `src/agent.py`
- 理由：工具状态跟踪、session persona 注入、profile/skills 注入条件冲突。
- 修改方式：**逻辑融合**。统一 `user_id/tool_state_key/current_enabled` 的计算，同时保留 session persona 注入与 profile/skills 注入策略。

### 9) `src/ops_service.py`
- 理由：冲突集中在函数注释文案，不涉及执行逻辑。
- 修改方式：**择优保留**。采用单一清晰 docstring，代码行为不变。

### 10) `oasis/engine.py`
- 理由：冲突主要在模块说明文字（ACP session 默认语义描述差异）。
- 修改方式：**文档一致化**。保留与当前实现一致的说明文本，避免误导使用者。

### 11) `oasis/forum.py`
- 理由：两侧分别引入了不同能力字段/方法：
  - 一侧：`pending_human`、waiting expert、`source_node_id`
  - 另一侧：`schedule_yaml/team/swarm`、event/post hooks
- 修改方式：**数据结构并集**。保留两侧关键字段和能力方法；统一 `publish()` 行为并保留 hooks 触发与 human-wait 支持。

### 12) `oasis/models.py`
- 理由：`TopicDetail` 返回模型字段冲突（`pending_human` 与 `swarm_mode/swarm`）。
- 修改方式：**模型并集**。在同一模型中保留两类字段，兼容不同调用方。

### 13) `oasis/openclaw_cli.py`
- 理由：冲突主要在注释与函数说明，核心取值逻辑一致。
- 修改方式：**择优保留**。保留现有读配置优先策略（本地配置优先，再 CLI fallback）对应实现文本。

### 14) `oasis/openclaw_routes.py`
- 理由：冲突点集中于恢复流程步骤注释与部分阶段文案。
- 修改方式：**流程优先**。保留可执行路径与关键防护步骤，统一注释表述。

### 15) `oasis/scheduler.py`
- 理由：`StepType/ScheduleStep` 注释层冲突（中英双版本），字段本身有重叠。
- 修改方式：**结构稳定化**。保留当前字段定义并清理冲突标记，确保调度解析结构不变。

### 16) `oasis/server.py`
- 理由：冲突涉及 import、callback 区块、topic detail 返回字段（`pending_human` vs `swarm`）。
- 修改方式：**先恢复可运行基线，再清理冲突**。确保服务代码处于一致结构，冲突标记清零并通过语法检查。

---

## 本次“修改方式”分类统计

- 并集合并（功能保留）：`scripts/cli.py`, `src/front_oasis_routes.py`, `src/agent.py`, `oasis/forum.py`, `oasis/models.py`
- 兼容合并（资源/模板）：`src/templates/index.html`, `src/templates/group_chat_mobile.html`
- 文案/注释择优：`README.md`, `docs/create_workflow.md`, `src/ops_service.py`, `oasis/engine.py`, `oasis/openclaw_cli.py`, `oasis/openclaw_routes.py`, `oasis/scheduler.py`
- 结构修复：`visual/main.py`, `oasis/server.py`

---

## 验证结果（本轮已执行）

- 冲突状态：`git status` 无 `UU`
- 冲突标记检查：目标文件无 `<<<<<<< / ======= / >>>>>>>`
- Python 语法检查：已对冲突文件执行 `python3 -m py_compile`，通过
- IDE lints：对冲突文件读取 lints，未发现新增错误

---

## 备注

- 本文是“冲突解决记录”，不等于“业务回归验证完成”。  
- 如需进一步稳妥发布，建议追加：
  - `pytest` 关键路径
  - 前端关键页面 smoke（index/group/oasis）
  - OASIS callback + human-reply + report/swarm 路由联调
