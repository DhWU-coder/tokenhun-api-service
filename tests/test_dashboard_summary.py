from tokenhub_api_service.dashboard_summary import summarize_requests


def test_summarize_requests_聚合请求和_token() -> None:
    """看板摘要应统计请求、成功率和 Token。"""
    summary = summarize_requests(
        [
            {"status": 200, "durationMs": 100, "usage": {"total": 10}, "model": "a"},
            {"status": 500, "durationMs": 300, "usage": {"total": 0}, "model": "a"},
        ]
    )

    assert summary["totalRequests"] == 2
    assert summary["successfulRequests"] == 1
    assert summary["successRate"] == 50
    assert summary["totalTokens"] == 10
    assert summary["averageDurationMs"] == 200
