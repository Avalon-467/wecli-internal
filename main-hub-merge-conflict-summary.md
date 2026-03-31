# main 与 hub 分支合并冲突总结（按 `teamclaw-hub` 对比）

> 说明：仓库中未发现名为 `hub` 的本地分支，以下按 `main` vs `teamclaw-hub` 生成。  
> 对比基线：`git merge-base main teamclaw-hub`

## 1) 冲突文件清单（26 个）

1. `README.md`
2. `SKILL.md`
3. `docs/cli.md`
4. `docs/create_workflow.md`
5. `docs/oasis-reference.md`
6. `oasis/engine.py`
7. `oasis/experts.py`
8. `oasis/forum.py`
9. `oasis/models.py`
10. `oasis/openclaw_cli.py`
11. `oasis/openclaw_routes.py`
12. `oasis/scheduler.py`
13. `oasis/server.py`
14. `scripts/cli.py`
15. `selfskill/scripts/configure_openclaw.py`
16. `selfskill/scripts/run.sh`
17. `src/agent.py`
18. `src/front.py`
19. `src/front_oasis_routes.py`
20. `src/ops_service.py`
21. `src/static/css/style.css`
22. `src/static/js/main.js`
23. `src/static/js/orchestration.js`
24. `src/templates/group_chat_mobile.html`
25. `src/templates/index.html`
26. `visual/main.py`

## 2) 大概差异（按模块）

### A. OASIS 后端核心（高风险）
- 涉及文件：`oasis/engine.py` `oasis/experts.py` `oasis/forum.py` `oasis/models.py` `oasis/openclaw_cli.py` `oasis/openclaw_routes.py` `oasis/scheduler.py` `oasis/server.py`
- 差异特征：
  - `teamclaw-hub` 新增较多运行能力（如 graph/swarm 相关能力与路由扩展）
  - `main` 分支有 ACP/会话编排相关改动（连接池、回调与路由行为等）
  - 两边都改了模型字段、调度与入口初始化，属于“同一业务层重叠修改”

### B. 前端入口与页面结构（高风险）
- 涉及文件：`src/front.py` `src/templates/index.html` `src/templates/group_chat_mobile.html`
- 差异特征：
  - `teamclaw-hub` 增加 TeamBot/Creator 方向页面与能力挂载
  - `main` 在群聊/OASIS 入口和会话行为上有持续更新
  - 模板与入口并发改动，容易出现路由可达但页面脚本不匹配的问题

### C. 前端静态资源（中高风险）
- 涉及文件：`src/static/css/style.css` `src/static/js/main.js` `src/static/js/orchestration.js`
- 差异特征：
  - 两边都在 UI 结构与交互逻辑上大量增量
  - `teamclaw-hub` 增加共享 markdown/creator 相关逻辑；`main` 有现网交互修复
  - 冲突位置集中在主初始化与样式层级，容易引发布局退化或事件重复绑定

### D. 脚本与 CLI（中风险）
- 涉及文件：`scripts/cli.py` `selfskill/scripts/configure_openclaw.py` `selfskill/scripts/run.sh` `oasis/openclaw_cli.py`
- 差异特征：
  - 两边都在命令入口、参数选项、说明文案上有扩展
  - 若只保留一侧，另一侧新命令可能丢失（尤其是 OpenClaw/TeamBot 相关）

### E. 文档与可视化（低风险但量大）
- 涉及文件：`README.md` `SKILL.md` `docs/cli.md` `docs/create_workflow.md` `docs/oasis-reference.md` `visual/main.py`
- 差异特征：
  - 主要是功能说明、命令列表、演示内容同步
  - 风险不在编译而在“文档与实际行为不一致”

## 3) 建议更改方案（可执行）

### 方案原则
- 代码冲突以“功能并集”为目标，不做二选一覆盖。
- 先合并后端行为，再合并前端入口，最后对齐文档。
- 每一类冲突完成后即跑对应测试，避免最后一次性爆雷。

### 实施步骤
1. **创建集成分支**
   - 从 `main` 拉出：`merge/main-teamclaw-hub`
   - 执行：`git merge teamclaw-hub`

2. **先解 OASIS 核心冲突（优先级 P0）**
   - 先保留 `teamclaw-hub` 的新增能力入口（graph/swarm 等），再回填 `main` 的 ACP 与会话稳定性改动
   - 重点核对：
     - 模型字段兼容（默认值/可选字段）
     - 路由参数与返回结构是否保持向后兼容
     - 调度器初始化顺序与依赖注入

3. **再解前端入口与静态资源冲突（优先级 P0）**
   - 保留 `teamclaw-hub` 的新页面挂载，同时并入 `main` 的已有入口行为
   - 重点核对：
     - `index/group_chat_mobile` 对应脚本是否一一匹配
     - `main.js` 初始化是否重复执行
     - `style.css` 选择器优先级是否覆盖旧样式导致 UI 退化

4. **处理 CLI/脚本冲突（优先级 P1）**
   - 采用“命令清单并集”，每个命令保证：
     - 帮助文档可见
     - 参数解析可达
     - 失败分支有可读报错

5. **文档与演示收口（优先级 P2）**
   - 在代码冲突全部解决并通过测试后，再统一更新 `README/docs/*/SKILL.md`
   - 避免先写文档后改代码导致二次返工

### 验证清单
- Python：
  - `pytest -q test/test_openai_protocol.py test/test_agent_runtime_state.py test/test_integration.py`
- Node：
  - `npm run test:node`
- 关键页面冒烟：
  - 首页、群聊页、OASIS 路由可达
  - TeamBot/Creator 入口是否可见并可打开

### 风险提示
- 本次并行开发跨度大（后端编排 + 前端重构 + CLI 扩展），直接一次合并风险较高。
- 建议采用“分段提交”：`oasis`、`front+static`、`cli+docs` 三段，方便回滚与定位。
