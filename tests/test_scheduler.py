import asyncio

import pytest

from tokenhub_api_service.scheduler import Candidate, QueueWaitTimeout, UpstreamScheduler


@pytest.mark.asyncio
async def test_scheduler_在可用上游间等权轮询() -> None:
    """所有上游固定等权并按稳定顺序轮询。"""
    scheduler = UpstreamScheduler(global_max=None)
    scheduler.update_candidates([Candidate("a"), Candidate("b"), Candidate("c")])

    selected = []
    for _ in range(6):
        lease = await scheduler.acquire()
        selected.append(lease.upstream_id)
        await lease.release()

    assert selected == ["a", "b", "c", "a", "b", "c"]


@pytest.mark.asyncio
async def test_scheduler_并发满载时退出候选() -> None:
    """达到独立并发上限的上游不能继续接收请求。"""
    scheduler = UpstreamScheduler(global_max=None)
    scheduler.update_candidates([Candidate("a", max_concurrency=1), Candidate("b")])

    first = await scheduler.acquire()
    second = await scheduler.acquire()

    assert first.upstream_id == "a"
    assert second.upstream_id == "b"
    await first.release()
    await second.release()


@pytest.mark.asyncio
async def test_scheduler_只选择调用方允许的来源() -> None:
    """模型目录给出的来源集合必须限制调度候选。"""
    scheduler = UpstreamScheduler(global_max=None)
    scheduler.update_candidates([Candidate("a"), Candidate("b")])

    lease = await scheduler.acquire(allowed_upstream_ids={"b"})

    assert lease.upstream_id == "b"
    await lease.release()


@pytest.mark.asyncio
async def test_scheduler_等待超时后清理队列() -> None:
    """超时等待不能残留队列或并发计数。"""
    scheduler = UpstreamScheduler(global_max=1, queue_timeout_seconds=0.01)
    scheduler.update_candidates([Candidate("a")])
    lease = await scheduler.acquire()

    with pytest.raises(QueueWaitTimeout):
        await scheduler.acquire()

    assert scheduler.snapshot()["waitingQueueSize"] == 0
    await lease.release()
    assert scheduler.snapshot()["globalCurrentConcurrency"] == 0


@pytest.mark.asyncio
async def test_scheduler_释放操作幂等() -> None:
    """异常清理重复调用时不能把计数减成负数。"""
    scheduler = UpstreamScheduler(global_max=1)
    scheduler.update_candidates([Candidate("a")])
    lease = await scheduler.acquire()

    await asyncio.gather(lease.release(), lease.release())

    assert scheduler.snapshot()["globalCurrentConcurrency"] == 0
