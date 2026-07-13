from pathlib import Path

from tokenhub_api_service.request_log import RequestLog


def test_request_log_追加读取并脱敏(tmp_path: Path) -> None:
    """日志不得保存已知 API Key。"""
    log = RequestLog(tmp_path / "requests.jsonl")

    log.append(
        {
            "endpoint": "/v1/chat/completions",
            "status": 401,
            "error": "upstream rejected secret-key",
        },
        secrets=["secret-key"],
    )

    entries = log.list(limit=10)
    assert entries[0]["error"] == "upstream rejected [REDACTED]"
    assert "secret-key" not in (tmp_path / "requests.jsonl").read_text(encoding="utf-8")
