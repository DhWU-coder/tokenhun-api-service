"""聚合 Web 看板需要的请求统计。"""

from __future__ import annotations

from collections import Counter
from typing import Any


def summarize_requests(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """计算请求量、成功率、耗时、Token 和模型分布。"""
    total = len(entries)
    successful = sum(1 for item in entries if 200 <= int(item.get("status", 0)) < 400)
    total_tokens = sum(
        int(usage.get("total", 0))
        for item in entries
        if isinstance((usage := item.get("usage")), dict)
    )
    durations = [float(item.get("durationMs", 0)) for item in entries]
    models = Counter(str(item.get("model") or "unknown") for item in entries)
    return {
        "totalRequests": total,
        "successfulRequests": successful,
        "failedRequests": total - successful,
        "successRate": round(successful / total * 100, 2) if total else 0,
        "totalTokens": total_tokens,
        "averageDurationMs": round(sum(durations) / total, 2) if total else 0,
        "models": [{"model": key, "requests": count} for key, count in models.most_common()],
    }
