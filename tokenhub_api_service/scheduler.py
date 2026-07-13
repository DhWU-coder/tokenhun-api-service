"""提供等权上游轮询和两级并发控制。"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    """描述调度器需要的非敏感上游状态。"""

    upstream_id: str
    enabled: bool = True
    status: str = "available"
    max_concurrency: int | None = None


class QueueWaitTimeout(RuntimeError):
    """表示请求等待并发槽位超时。"""


class UpstreamUnavailable(RuntimeError):
    """表示当前不存在任何可调度上游。"""


class UpstreamLease:
    """表示一次请求持有的全局和上游并发槽位。"""

    def __init__(self, scheduler: "UpstreamScheduler", upstream_id: str) -> None:
        """保存租约所属调度器和上游。"""
        self._scheduler = scheduler
        self.upstream_id = upstream_id
        self._released = False
        self._release_lock = asyncio.Lock()

    async def release(self) -> None:
        """幂等释放并发槽位。"""
        async with self._release_lock:
            if self._released:
                return
            self._released = True
            await self._scheduler._release(self.upstream_id)

    async def __aenter__(self) -> "UpstreamLease":
        """允许使用异步上下文自动清理。"""
        return self

    async def __aexit__(self, *_args: object) -> None:
        """离开上下文时释放租约。"""
        await self.release()


class UpstreamScheduler:
    """在可用上游之间等权轮询，并原子管理并发。"""

    def __init__(self, *, global_max: int | None, queue_timeout_seconds: float = 600) -> None:
        """初始化调度状态。"""
        self.global_max = global_max
        self.queue_timeout_seconds = queue_timeout_seconds
        self._candidates: dict[str, Candidate] = {}
        self._order: list[str] = []
        self._cursor = 0
        self._active: dict[str, int] = {}
        self._global_active = 0
        self._waiters: deque[object] = deque()
        self._condition = asyncio.Condition()

    def update_candidates(self, candidates: list[Candidate]) -> None:
        """替换候选快照并保留已有并发计数。"""
        self._candidates = {item.upstream_id: item for item in candidates}
        self._order = [item.upstream_id for item in candidates]
        self._active = {key: self._active.get(key, 0) for key in self._candidates}
        if self._order:
            self._cursor %= len(self._order)
        else:
            self._cursor = 0

    async def acquire(
        self,
        *,
        allowed_upstream_ids: set[str] | None = None,
        excluded_upstream_ids: set[str] | None = None,
    ) -> UpstreamLease:
        """按 FIFO 等待，并从允许来源中等权选择槽位。"""
        allowed = allowed_upstream_ids
        excluded = excluded_upstream_ids or set()
        if not self._has_eligible_candidate(allowed, excluded):
            raise UpstreamUnavailable("no eligible upstream")
        token = object()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.queue_timeout_seconds
        async with self._condition:
            self._waiters.append(token)
            try:
                while True:
                    if self._waiters[0] is token:
                        upstream_id = self._choose(allowed, excluded)
                        if upstream_id is not None:
                            self._waiters.popleft()
                            self._global_active += 1
                            self._active[upstream_id] = self._active.get(upstream_id, 0) + 1
                            self._condition.notify_all()
                            return UpstreamLease(self, upstream_id)
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        raise QueueWaitTimeout("upstream concurrency queue timed out")
                    await asyncio.wait_for(self._condition.wait(), timeout=remaining)
            except asyncio.TimeoutError as error:
                raise QueueWaitTimeout("upstream concurrency queue timed out") from error
            finally:
                if token in self._waiters:
                    self._waiters.remove(token)
                    self._condition.notify_all()

    def snapshot(self) -> dict[str, object]:
        """返回 Web UI 所需的实时并发快照。"""
        return {
            "globalCurrentConcurrency": self._global_active,
            "globalMaxConcurrency": self.global_max,
            "waitingQueueSize": len(self._waiters),
            "upstreamConcurrency": dict(self._active),
        }

    def _choose(self, allowed: set[str] | None, excluded: set[str]) -> str | None:
        """从当前游标开始选择首个仍有槽位的候选。"""
        if self.global_max is not None and self._global_active >= self.global_max:
            return None
        for offset in range(len(self._order)):
            index = (self._cursor + offset) % len(self._order)
            upstream_id = self._order[index]
            candidate = self._candidates[upstream_id]
            if not self._eligible(candidate, allowed, excluded):
                continue
            if candidate.max_concurrency is not None and self._active.get(upstream_id, 0) >= candidate.max_concurrency:
                continue
            self._cursor = (index + 1) % len(self._order)
            return upstream_id
        return None

    def _has_eligible_candidate(self, allowed: set[str] | None, excluded: set[str]) -> bool:
        """判断是否存在符合静态条件的候选，满载候选仍可排队。"""
        return any(self._eligible(item, allowed, excluded) for item in self._candidates.values())

    @staticmethod
    def _eligible(candidate: Candidate, allowed: set[str] | None, excluded: set[str]) -> bool:
        """检查启停、健康和调用方来源约束。"""
        return (
            candidate.enabled
            and candidate.status == "available"
            and candidate.upstream_id not in excluded
            and (allowed is None or candidate.upstream_id in allowed)
        )

    async def _release(self, upstream_id: str) -> None:
        """释放计数并唤醒等待队首。"""
        async with self._condition:
            self._global_active = max(0, self._global_active - 1)
            self._active[upstream_id] = max(0, self._active.get(upstream_id, 0) - 1)
            self._condition.notify_all()
