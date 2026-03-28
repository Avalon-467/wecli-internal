"""
OASIS Forum - 讨论调度器（图引擎）

统一有向图模型的工作流编排引擎。
所有工作流——线性、并行、分支、循环——都表示为由边连接节点的单一图。

引擎使用 **Pregel 风格超步迭代** 执行图：
  1. 识别所有入边已满足的节点（触发器就绪）
  2. 并行执行这些节点
  3. 评估出边（固定边始终触发；条件边调用路由函数选择目标）
  4. 重复直到没有更多节点被激活或超过 max_steps

YAML 格式（新统一图格式）：
  version: 2
  plan:
    # 每个节点有唯一 id
    - id: analyze
      expert: "analyst#temp#1"
      instruction: "分析需求"

    - id: review
      expert: "reviewer#temp#1"

    - id: implement
      expert: "coder#temp#1"

    - id: final
      expert: "writer#temp#1"

  # 固定边：源节点完成后始终触发
  edges:
    - [analyze, review]           # analyze → review
    - [review, implement]         # review → implement

  # 条件边：路由函数决定目标
  conditional_edges:
    - source: implement
      condition: "last_post_contains:LGTM"
      then: final                 # 条件为真 → 进入 final
      else: review                # 条件为假 → 循环回 review

向后兼容：
  - version: 1 YAML（无 edges/conditional_edges）自动转换：
    - 没有 'id' 的步骤自动生成 ID（_step_0, _step_1, ...）
    - 线性模式（无 depends_on）：自动创建顺序边
    - DAG 模式（有 depends_on）：将 depends_on 转换为边

专家名称格式：
  "tag#temp#N"          → ExpertAgent（无状态 LLM）
  "tag#oasis#name"      → SessionExpert（名称→会话查找，tag→人设）
  "#oasis#name"         → SessionExpert（名称→会话查找，无 tag）
  "name#ext#id"         → ExternalExpert
  任意名称 + "#new"     → 强制新建会话
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

import os

import yaml

# YAML 中用于表示"使用环境变量"的占位符掩码
_API_KEY_MASK = "****"

# 图入口/出口的特殊节点ID
START = "__start__"
END = "__end__"

# 安全限制
MAX_SUPER_STEPS = 200  # 强制停止前的最大 Pregel 迭代次数


class StepType(str, Enum):
    """调度步骤类型（图节点类型）"""
    EXPERT = "expert"           # 单专家发言
    PARALLEL = "parallel"       # 多专家并行发言
    ALL = "all_experts"         # 所有专家并行发言
    MANUAL = "manual"           # 人工注入帖子（无需LLM）


@dataclass
class ScheduleStep:
    """执行图中的一个节点"""
    step_type: StepType
    node_id: str = ""                                        # 唯一节点标识符（必填）
    expert_names: list[str] = field(default_factory=list)    # 用于 EXPERT / PARALLEL
    instructions: dict[str, str] = field(default_factory=dict)  # expert_name → 指令文本
    manual_author: str = ""                                   # 用于 MANUAL
    manual_content: str = ""                                  # 用于 MANUAL
    manual_reply_to: Optional[int] = None                    # 用于 MANUAL
    # 外部代理配置：expert_name → {api_url, api_key, model}
    external_configs: dict[str, dict] = field(default_factory=dict)
    # 选择器节点：此节点作为 LLM 驱动的路由器
    is_selector: bool = False


@dataclass
class Edge:
    """固定边：源节点完成时始终触发"""
    source: str  # 源节点ID
    target: str  # 目标节点ID


@dataclass
class ConditionalEdge:
    """条件边：评估条件以选择目标

    支持的条件表达式：
      last_post_contains:<keyword>       — 最后一帖内容包含关键字
      last_post_not_contains:<keyword>   — 最后一帖内容不包含关键字
      post_count_gte:<N>                 — 总帖数 >= N
      post_count_lt:<N>                  — 总帖数 < N
      always                             — 始终为真（无条件）
      !<expr>                            — 取反任意表达式
    """
    source: str       # 源节点ID
    condition: str    # 条件表达式
    then_target: str  # 条件为真时的目标节点
    else_target: str = ""  # 条件为假时的目标节点（空=无边）


@dataclass
class SelectorEdge:
    """选择器边：LLM 驱动的路由

    源节点（必须有 is_selector=True）将收到可用选项提示，
    并被要求输出 JSON 对象：
    {"teamclaw_type": "oasis choose", "choose": N, "content": "reason"}
    引擎解析 N 并激活对应的目标节点。
    """
    source: str                              # 源节点ID
    choices: dict[int, str] = field(default_factory=dict)  # 选择编号 → 目标节点ID


@dataclass
class Schedule:
    """解析后的调度计划：节点+边的图"""
    nodes: list[ScheduleStep]                        # 所有执行节点
    edges: list[Edge] = field(default_factory=list)   # 固定边
    conditional_edges: list[ConditionalEdge] = field(default_factory=list)  # 条件边
    selector_edges: list[SelectorEdge] = field(default_factory=list)        # LLM选择器边
    repeat: bool = False      # True=将整个图包装在重复循环中
    max_repeat: int = 1       # 重复次数（仅当 repeat=True 时有效）
    discussion: bool = False  # True=论坛讨论模式; False=执行模式

    # 派生字段：解析后填充
    node_map: dict[str, ScheduleStep] = field(default_factory=dict)
    out_edges: dict[str, list[Edge]] = field(default_factory=dict)              # source_id → 出边列表
    out_cond_edges: dict[str, list[ConditionalEdge]] = field(default_factory=dict)  # source_id → 条件边列表
    out_selector_edges: dict[str, SelectorEdge] = field(default_factory=dict)  # source_id → 选择器边
    in_sources: dict[str, set[str]] = field(default_factory=dict)              # target_id → 前驱节点集合
    entry_nodes: list[str] = field(default_factory=list)                        # 入口节点列表

    def build_indexes(self):
        """从节点/边构建查找索引。解析后调用"""
        self.node_map = {n.node_id: n for n in self.nodes}
        self.out_edges = {}
        self.out_cond_edges = {}
        self.in_sources = {n.node_id: set() for n in self.nodes}
        self.in_sources[END] = set()

        for e in self.edges:
            self.out_edges.setdefault(e.source, []).append(e)
            if e.target != END and e.target in self.in_sources:
                self.in_sources[e.target].add(e.source)
            elif e.target == END:
                self.in_sources[END].add(e.source)

        for ce in self.conditional_edges:
            self.out_cond_edges.setdefault(ce.source, []).append(ce)
            # 条件边目标不加入 in_sources。
            # in_sources 只追踪固定边前驱，使触发检查
            #（"所有固定边前驱已完成"）不会被条件回边/循环边污染。
            # 选择器边同理。

        for ce in self.conditional_edges:
            for t in [ce.then_target, ce.else_target]:
                if t == END:
                    self.in_sources[END].add(ce.source)

        for se in self.selector_edges:
            self.out_selector_edges[se.source] = se
            for t in se.choices.values():
                if t == END:
                    self.in_sources[END].add(se.source)

        # 入口节点：没有来自其他节点入边的节点。
        # 如果一个节点是任意类型边（固定、条件或选择器）的目标，
        # 则它不是入口节点。in_sources 只追踪固定边，
        # 所以还须检查条件边/选择器边的目标。
        cond_sel_targets: set[str] = set()
        for ce in self.conditional_edges:
            if ce.then_target and ce.then_target != END:
                cond_sel_targets.add(ce.then_target)
            if ce.else_target and ce.else_target != END:
                cond_sel_targets.add(ce.else_target)
        for se in self.selector_edges:
            for t in se.choices.values():
                if t and t != END:
                    cond_sel_targets.add(t)

        self.entry_nodes = []
        for n in self.nodes:
            nid = n.node_id
            if not self.in_sources[nid] and nid not in cond_sel_targets:
                self.entry_nodes.append(nid)

    @property
    def steps(self) -> list[ScheduleStep]:
        """向后兼容别名，等同于 nodes"""
        return self.nodes


def _extract_external_config(item: dict) -> dict:
    """从 YAML 步骤项中提取外部代理配置字段"""
    cfg: dict = {}
    if "api_url" in item:
        cfg["api_url"] = str(item["api_url"])
    if "api_key" in item:
        raw_key = str(item["api_key"])
        if raw_key == _API_KEY_MASK:
            cfg["api_key"] = os.getenv("OPENCLAW_GATEWAY_TOKEN", "")
        else:
            cfg["api_key"] = raw_key
    if "model" in item:
        cfg["model"] = str(item["model"])
    if "headers" in item and isinstance(item["headers"], dict):
        cfg["headers"] = {str(k): str(v) for k, v in item["headers"].items()}
    return cfg


def _parse_node(i: int, item: dict) -> ScheduleStep:
    """将单个 YAML 步骤字典解析为 ScheduleStep 节点"""
    if not isinstance(item, dict):
        raise ValueError(f"Step {i}: must be a dict, got {type(item).__name__}")

    node_id = str(item.get("id", ""))
    is_selector = bool(item.get("selector", False))

    if "expert" in item:
        expert_name = str(item["expert"])
        instr_map = {}
        ext_configs = {}
        if "instruction" in item:
            instr_map[expert_name] = str(item["instruction"])
        if "api_url" in item or "headers" in item or "model" in item:
            ext_configs[expert_name] = _extract_external_config(item)
        return ScheduleStep(
            step_type=StepType.EXPERT,
            node_id=node_id,
            expert_names=[expert_name],
            instructions=instr_map,
            external_configs=ext_configs,
            is_selector=is_selector,
        )

    elif "parallel" in item:
        names = []
        instr_map = {}
        ext_configs = {}
        for sub in item["parallel"]:
            if isinstance(sub, dict) and "expert" in sub:
                ename = str(sub["expert"])
                names.append(ename)
                if "instruction" in sub:
                    instr_map[ename] = str(sub["instruction"])
                if "api_url" in sub or "headers" in sub or "model" in sub:
                    ext_configs[ename] = _extract_external_config(sub)
            elif isinstance(sub, str):
                names.append(sub)
            else:
                raise ValueError(f"Step {i}: parallel entries must have 'expert' key")
        if not names:
            raise ValueError(f"Step {i}: parallel list is empty")
        return ScheduleStep(
            step_type=StepType.PARALLEL,
            node_id=node_id,
            expert_names=names,
            instructions=instr_map,
            external_configs=ext_configs,
        )

    elif "all_experts" in item:
        return ScheduleStep(
            step_type=StepType.ALL,
            node_id=node_id,
        )

    elif "manual" in item:
        m = item["manual"]
        if not isinstance(m, dict) or "content" not in m:
            raise ValueError(f"Step {i}: manual must have 'content'")
        return ScheduleStep(
            step_type=StepType.MANUAL,
            node_id=node_id,
            manual_author=str(m.get("author", "主持人")),
            manual_content=str(m["content"]),
            manual_reply_to=m.get("reply_to"),
        )

    else:
        raise ValueError(f"Step {i}: unknown step type, keys={list(item.keys())}")


def parse_schedule(yaml_content: str) -> Schedule:
    """将 YAML 调度字符串解析为 Schedule（图）对象

    支持三种 YAML 格式：
      1. 新图格式（version: 2）：nodes + edges + conditional_edges
      2. 旧版 DAG（version: 1，步骤有 'id' + 'depends_on'）：自动转换
      3. 旧版线性（version: 1，无 id）：自动转换为顺序图

    格式无效时抛出 ValueError。
    """
    data = yaml.safe_load(yaml_content)
    if not isinstance(data, dict) or "plan" not in data:
        raise ValueError("Schedule YAML must contain a 'plan' key")

    plan = data["plan"]
    if not isinstance(plan, list):
        raise ValueError("'plan' must be a list of steps")

    repeat = bool(data.get("repeat", False))
    discussion = bool(data.get("discussion", False))
    version = int(data.get("version", 1))

    # 解析所有节点
    nodes: list[ScheduleStep] = []
    for i, item in enumerate(plan):
        node = _parse_node(i, item)
        nodes.append(node)

    edges: list[Edge] = []
    conditional_edges: list[ConditionalEdge] = []
    selector_edges: list[SelectorEdge] = []

    if version >= 2 or "edges" in data or "conditional_edges" in data or "selector_edges" in data:
        # ── 新图格式：显式边 ──
        # 确保所有节点都有ID
        for i, n in enumerate(nodes):
            if not n.node_id:
                raise ValueError(f"Step {i}: all nodes must have 'id' in graph mode (version >= 2)")

        # 解析固定边
        raw_edges = data.get("edges", [])
        if isinstance(raw_edges, list):
            for ei, e in enumerate(raw_edges):
                if isinstance(e, list) and len(e) == 2:
                    edges.append(Edge(source=str(e[0]), target=str(e[1])))
                elif isinstance(e, dict):
                    edges.append(Edge(
                        source=str(e.get("source", "")),
                        target=str(e.get("target", "")),
                    ))
                else:
                    raise ValueError(f"Edge {ei}: must be [source, target] or {{source, target}}")

        # 解析条件边
        raw_cond = data.get("conditional_edges", [])
        if isinstance(raw_cond, list):
            for ci, ce in enumerate(raw_cond):
                if not isinstance(ce, dict):
                    raise ValueError(f"ConditionalEdge {ci}: must be a dict")
                conditional_edges.append(ConditionalEdge(
                    source=str(ce.get("source", "")),
                    condition=str(ce.get("condition", "")),
                    then_target=str(ce.get("then", "")),
                    else_target=str(ce.get("else", "")),
                ))

        # 解析选择器边
        selector_edges: list[SelectorEdge] = []
        raw_sel = data.get("selector_edges", [])
        if isinstance(raw_sel, list):
            for si, se in enumerate(raw_sel):
                if not isinstance(se, dict):
                    raise ValueError(f"SelectorEdge {si}: must be a dict")
                choices_raw = se.get("choices", {})
                choices: dict[int, str] = {}
                for k, v in choices_raw.items():
                    choices[int(k)] = str(v)
                selector_edges.append(SelectorEdge(
                    source=str(se.get("source", "")),
                    choices=choices,
                ))

    else:
        # ── 旧版格式：自动转换为图 ──
        has_any_id = any(n.node_id for n in nodes)
        has_depends_on = any(
            item.get("depends_on") for item in plan if isinstance(item, dict)
        )

        if has_any_id or has_depends_on:
            # 旧版 DAG 模式：将 depends_on 转换为边
            for i, (node, item) in enumerate(zip(nodes, plan)):
                if not node.node_id:
                    node.node_id = f"_step_{i}"

                depends_on_raw = item.get("depends_on", []) if isinstance(item, dict) else []
                if isinstance(depends_on_raw, str):
                    depends_on_raw = [depends_on_raw]
                elif not isinstance(depends_on_raw, list):
                    depends_on_raw = []

                for dep in depends_on_raw:
                    edges.append(Edge(source=str(dep), target=node.node_id))

        else:
            # 旧版线性模式：自动生成 ID 和顺序边
            for i, node in enumerate(nodes):
                node.node_id = f"_step_{i}"

            # 创建顺序链：_step_0 → _step_1 → ... → _step_N → END
            for i in range(len(nodes) - 1):
                edges.append(Edge(source=nodes[i].node_id, target=nodes[i + 1].node_id))
            if nodes:
                edges.append(Edge(source=nodes[-1].node_id, target=END))

    # 计算 max_repeat（向后兼容）
    max_repeat = 1
    if repeat:
        # 旧版模式下，max_repeat 来自引擎的 max_rounds
        # 我们将其存为提示；引擎将处理实际的重复逻辑
        max_repeat = int(data.get("max_repeat", 0))  # 0 = 使用引擎默认值

    schedule = Schedule(
        nodes=nodes,
        edges=edges,
        conditional_edges=conditional_edges,
        selector_edges=selector_edges,
        repeat=repeat,
        max_repeat=max_repeat,
        discussion=discussion,
    )

    # 验证并构建索引
    _validate_graph(schedule)
    schedule.build_indexes()

    return schedule


def _validate_graph(schedule: Schedule) -> None:
    """验证图：检查引用，检测不可达节点"""
    id_set = {n.node_id for n in schedule.nodes}

    # 检查重复 ID
    if len(id_set) != len(schedule.nodes):
        seen = set()
        for n in schedule.nodes:
            if n.node_id in seen:
                raise ValueError(f"Duplicate node ID: '{n.node_id}'")
            seen.add(n.node_id)

    # 有效目标包括所有节点 ID + END
    valid_targets = id_set | {END}

    # 验证固定边
    for e in schedule.edges:
        if e.source not in id_set:
            raise ValueError(f"Edge source '{e.source}' is not a valid node ID")
        if e.target not in valid_targets:
            raise ValueError(f"Edge target '{e.target}' is not a valid node ID")

    # 验证条件边
    for ce in schedule.conditional_edges:
        if ce.source not in id_set:
            raise ValueError(f"ConditionalEdge source '{ce.source}' is not a valid node ID")
        if not ce.condition:
            raise ValueError(f"ConditionalEdge from '{ce.source}' has no condition")
        if not ce.then_target:
            raise ValueError(f"ConditionalEdge from '{ce.source}' has no 'then' target")
        if ce.then_target not in valid_targets:
            raise ValueError(f"ConditionalEdge then_target '{ce.then_target}' is not a valid node ID")
        if ce.else_target and ce.else_target not in valid_targets:
            raise ValueError(f"ConditionalEdge else_target '{ce.else_target}' is not a valid node ID")

    # 验证选择器边
    for se in schedule.selector_edges:
        if se.source not in id_set:
            raise ValueError(f"SelectorEdge source '{se.source}' is not a valid node ID")
        src_node = {n.node_id: n for n in schedule.nodes}.get(se.source)
        if src_node and not src_node.is_selector:
            raise ValueError(f"SelectorEdge source '{se.source}' must have selector: true")
        if not se.choices:
            raise ValueError(f"SelectorEdge from '{se.source}' has no choices")
        for choice_num, target in se.choices.items():
            if target not in valid_targets:
                raise ValueError(f"SelectorEdge choice {choice_num} target '{target}' is not a valid node ID")


def load_schedule_file(path: str) -> Schedule:
    """从 YAML 文件路径加载并解析调度计划"""
    with open(path, "r", encoding="utf-8") as f:
        return parse_schedule(f.read())


def extract_expert_names(schedule: Schedule) -> list[str]:
    """从调度计划中提取所有唯一的专家名称（保持顺序）

    扫描 EXPERT 和 PARALLEL 节点的 expert_names。
    ALL 和 MANUAL 节点不引用特定专家，因此跳过。
    返回按首次出现顺序去重的列表。
    """
    seen: set[str] = set()
    result: list[str] = []
    for node in schedule.nodes:
        if node.step_type in (StepType.EXPERT, StepType.PARALLEL):
            for name in node.expert_names:
                if name not in seen:
                    seen.add(name)
                    result.append(name)
    return result


def collect_external_configs(schedule: Schedule) -> dict[str, dict]:
    """从调度节点收集所有外部代理配置

    返回 dict：expert_name → {api_url, api_key?, model?}
    如果同一专家在多个节点出现不同配置，以第一个为准。
    """
    configs: dict[str, dict] = {}
    for node in schedule.nodes:
        for name, cfg in node.external_configs.items():
            if name not in configs:
                configs[name] = cfg
    return configs
