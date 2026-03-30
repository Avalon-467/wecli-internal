"""
OASIS Forum - 线程安全的讨论论坛（带持久化）

提供帖子发布、投票、浏览等操作，支持多专家并发访问。
"""

import asyncio
import inspect
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

# 持久化存储目录（相对于项目根目录）
_this_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(_this_dir)
DISCUSSIONS_DIR = os.path.join(_project_root, "data", "oasis_discussions")


@dataclass
class TimelineEvent:
    """讨论生命周期中的带时间戳事件"""
    elapsed: float   # 距离讨论开始的秒数
    event: str       # 事件类型，如 "start", "agent_call", "agent_done", "round", "conclude"
    agent: str = ""  # 关联的专家名称（如适用）
    detail: str = "" # 附加信息
    seq: int = 0     # topic 内事件序号，便于增量 GraphRAG 同步

    def to_dict(self) -> dict:
        return {"seq": self.seq, "elapsed": round(self.elapsed, 2), "event": self.event,
                "agent": self.agent, "detail": self.detail}

    @classmethod
    def from_dict(cls, d: dict) -> "TimelineEvent":
        return cls(**d)


@dataclass
class Post:
    """讨论线程中的单个帖子/回复"""
    id: int                      # 帖子ID
    author: str                  # 作者名称
    content: str                 # 内容
    reply_to: int | None = None  # 回复的目标帖子ID
    upvotes: int = 0            # 点赞数
    downvotes: int = 0          # 点踩数
    timestamp: float = field(default_factory=time.time)  # 发布时间戳
    elapsed: float = 0.0         # 距离讨论开始的秒数
    voters: dict[str, str] = field(default_factory=dict)   # 投票者 -> "up"/"down"
    round_num: int = 0           # 发布时所在的轮次

    def to_dict(self) -> dict:
        return {
            "id": self.id, "author": self.author, "content": self.content,
            "reply_to": self.reply_to, "upvotes": self.upvotes,
            "downvotes": self.downvotes, "timestamp": self.timestamp,
            "elapsed": round(self.elapsed, 2),
            "voters": self.voters,
            "round_num": self.round_num,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Post":
        d2 = dict(d)
        d2.setdefault("elapsed", 0.0)
        d2.setdefault("round_num", 0)
        return cls(**d2)


class DiscussionForum:
    """
    线程安全的单主题共享讨论板。
    所有专家通过此实例并发读写。
    """

    def __init__(self, topic_id: str, question: str, user_id: str = "anonymous", max_rounds: int = 5):
        self.topic_id = topic_id           # 主题ID
        self.question = question           # 讨论问题
        self.user_id = user_id             # 用户ID
        self.max_rounds = max_rounds       # 最大轮数
        self.current_round = 0             # 当前轮次
        self.posts: list[Post] = []        # 帖子列表
        self.timeline: list[TimelineEvent] = []  # 时间线事件
        self.conclusion: str | None = None  # 最终结论
        self.status = "pending"            # 状态
        self.discussion: bool = True       # True=讨论模式, False=执行模式
        self.schedule_yaml: str | None = None  # 原始 workflow/schedule，供 world refresh 使用
        self.team: str = ""                # 关联 Team
        self.swarm_mode: str = ""          # swarm blueprint mode，例如 prediction
        self.swarm: dict[str, Any] | None = None  # 自动生成的 swarm / GraphRAG 蓝图
        self.created_at = time.time()      # 创建时间
        self._start_time: float = 0.0      # 讨论实际开始时间（T=0）
        self._lock = asyncio.Lock()       # 异步锁
        self._changed = asyncio.Condition(self._lock)  # 条件变量
        self._counter = 0                 # 帖子ID计数器
        self._event_counter = 0           # timeline 事件计数器
        self._post_hooks: list = []       # 运行时 hooks，不持久化
        self._event_hooks: list = []

    def start_clock(self):
        """标记讨论开始时间（T=0，用于所有 elapsed 计算）"""
        self._start_time = time.time()
        self.log_event("start", detail="Discussion started")

    def elapsed(self) -> float:
        """返回从 start_clock() 起的秒数，未开始则返回 0"""
        if self._start_time <= 0:
            return 0.0
        return time.time() - self._start_time

    def log_event(self, event: str, agent: str = "", detail: str = ""):
        """向时间线追加带时间戳的事件"""
        self._event_counter += 1
        ev = TimelineEvent(
            seq=self._event_counter,
            elapsed=self.elapsed(),
            event=event,
            agent=agent,
            detail=detail,
        )
        self.timeline.append(ev)
        print(f"  [OASIS] ⏱ T+{ev.elapsed:.1f}s  {event}"
              + (f"  [{agent}]" if agent else "")
              + (f"  {detail}" if detail else ""))
        self._dispatch_event_hooks(ev)

    def register_post_hook(self, callback):
        if callback not in self._post_hooks:
            self._post_hooks.append(callback)

    def register_event_hook(self, callback):
        if callback not in self._event_hooks:
            self._event_hooks.append(callback)

    async def _run_post_hooks(self, post: "Post"):
        for callback in list(self._post_hooks):
            try:
                result = callback(self, post)
                if inspect.isawaitable(result):
                    await result
            except Exception as exc:
                print(f"[OASIS] ⚠️ post hook failed: {exc}")

    def _dispatch_event_hooks(self, event: TimelineEvent):
        if not self._event_hooks:
            return

        async def _runner():
            for callback in list(self._event_hooks):
                try:
                    result = callback(self, event)
                    if inspect.isawaitable(result):
                        await result
                except Exception as exc:
                    print(f"[OASIS] ⚠️ event hook failed: {exc}")

        try:
            asyncio.get_running_loop().create_task(_runner())
        except RuntimeError:
            return

    # ── 序列化 ──

    def to_dict(self) -> dict:
        return {
            "topic_id": self.topic_id,
            "question": self.question,
            "user_id": self.user_id,
            "max_rounds": self.max_rounds,
            "current_round": self.current_round,
            "posts": [p.to_dict() for p in self.posts],
            "timeline": [e.to_dict() for e in self.timeline],
            "conclusion": self.conclusion,
            "status": self.status,
            "discussion": self.discussion,
            "schedule_yaml": self.schedule_yaml,
            "team": self.team,
            "swarm_mode": self.swarm_mode,
            "swarm": self.swarm,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "DiscussionForum":
        forum = cls(
            topic_id=d["topic_id"],
            question=d["question"],
            user_id=d.get("user_id", "anonymous"),
            max_rounds=d.get("max_rounds", 5),
        )
        forum.current_round = d.get("current_round", 0)
        forum.conclusion = d.get("conclusion")
        forum.status = d.get("status", "concluded")
        forum.discussion = d.get("discussion", True)
        forum.schedule_yaml = d.get("schedule_yaml")
        forum.team = d.get("team", "")
        forum.swarm_mode = d.get("swarm_mode", "")
        forum.swarm = d.get("swarm")
        forum.created_at = d.get("created_at", 0)
        forum.posts = [Post.from_dict(p) for p in d.get("posts", [])]
        forum.timeline = [TimelineEvent.from_dict(e) for e in d.get("timeline", [])]
        forum._counter = max((p.id for p in forum.posts), default=0)
        forum._event_counter = max((e.seq for e in forum.timeline), default=0)
        return forum

    # ── 持久化 ──

    def _storage_path(self) -> str:
        user_dir = os.path.join(DISCUSSIONS_DIR, self.user_id)
        os.makedirs(user_dir, exist_ok=True)
        return os.path.join(user_dir, f"{self.topic_id}.json")

    def save(self):
        """将当前状态持久化到磁盘"""
        path = self._storage_path()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def load_all(cls) -> dict[str, "DiscussionForum"]:
        """从磁盘加载所有已持久化的讨论。返回 {topic_id: forum}"""
        result: dict[str, DiscussionForum] = {}
        if not os.path.isdir(DISCUSSIONS_DIR):
            return result
        for user_dir_name in os.listdir(DISCUSSIONS_DIR):
            user_dir = os.path.join(DISCUSSIONS_DIR, user_dir_name)
            if not os.path.isdir(user_dir):
                continue
            for fname in os.listdir(user_dir):
                if not fname.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(user_dir, fname), "r", encoding="utf-8") as f:
                        data = json.load(f)
                    forum = cls.from_dict(data)
                    result[forum.topic_id] = forum
                except Exception as e:
                    print(f"[OASIS] ⚠️ 加载 {fname} 失败: {e}")
        return result

    async def publish(self, author: str, content: str, reply_to: int | None = None) -> Post:
        """向论坛发布新帖子（线程安全）"""
        async with self._changed:
            self._counter += 1
            post = Post(
                id=self._counter,
                author=author,
                content=content,
                reply_to=reply_to,
                elapsed=self.elapsed(),
                round_num=self.current_round,
            )
            self.posts.append(post)
            self._changed.notify_all()
            await self._run_post_hooks(post)
            return post

    async def vote(self, voter: str, post_id: int, direction: str):
        """对帖子投票。每个投票者每帖只能投一次，不能给自己的帖子投票"""
        async with self._changed:
            post = self._find(post_id)
            if post and voter != post.author and voter not in post.voters:
                post.voters[voter] = direction
                if direction == "up":
                    post.upvotes += 1
                else:
                    post.downvotes += 1
                self._changed.notify_all()

    async def browse(
        self,
        viewer: str | None = None,
        exclude_self: bool = False,
        visible_authors: set[str] | None = None,
        from_round: int | None = None,
    ) -> list[Post]:
        """浏览帖子，支持可选的可见性过滤

        Args:
            viewer: 当前查看者名称
            exclude_self: 是否排除查看者自己的帖子
            visible_authors: 如果设置，只包含这些作者的帖子（执行模式DAG）
            from_round: 如果设置，只包含此轮及之后的帖子（执行模式非DAG）
        """
        async with self._lock:
            result = list(self.posts)
            if exclude_self and viewer:
                result = [p for p in result if p.author != viewer]
            if visible_authors is not None:
                result = [p for p in result if p.author in visible_authors]
            if from_round is not None:
                result = [p for p in result if p.round_num >= from_round]
            return result

    async def get_top_posts(self, n: int = 3) -> list[Post]:
        """获取按净点赞数排名前N的帖子"""
        async with self._lock:
            return sorted(
                self.posts,
                key=lambda p: p.upvotes - p.downvotes,
                reverse=True,
            )[:n]

    async def get_post_count(self) -> int:
        """获取帖子总数"""
        async with self._lock:
            return len(self.posts)

    async def count_posts_by_author(self, author: str, round_num: int | None = None) -> int:
        """统计特定作者的帖子数，可选限制为某一轮"""
        async with self._lock:
            return sum(
                1
                for p in self.posts
                if p.author == author and (round_num is None or p.round_num == round_num)
            )

    async def wait_for_author_post(
        self,
        author: str,
        *,
        round_num: int,
        min_count: int,
        timeout: float,
    ) -> bool:
        """等待作者在新目标轮次发布帖子，或超时返回False"""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(timeout, 0.0)

        def _predicate() -> bool:
            return sum(
                1
                for p in self.posts
                if p.author == author and p.round_num == round_num
            ) >= min_count

        async with self._changed:
            while True:
                if _predicate():
                    return True
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return False
                try:
                    await asyncio.wait_for(self._changed.wait(), timeout=remaining)
                except asyncio.TimeoutError:
                    return _predicate()

    def _find(self, post_id: int) -> Post | None:
        """根据ID查找帖子（调用者须持有锁）"""
        return next((p for p in self.posts if p.id == post_id), None)
