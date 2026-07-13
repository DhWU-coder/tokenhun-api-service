"""提供脱敏的本地请求 JSONL 日志。"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

from .security import redact_text


class RequestLog:
    """追加和分页读取请求日志。"""

    def __init__(self, path: Path | str) -> None:
        """保存日志路径。"""
        self.path = Path(path)

    def append(self, entry: dict[str, Any], *, secrets: Iterable[str] = ()) -> dict[str, Any]:
        """递归脱敏后追加一条日志。"""
        payload = _redact_value(
            {
                "id": uuid.uuid4().hex,
                "timestamp": time.time(),
                **entry,
            },
            secrets=list(secrets),
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
        return payload

    def list(self, *, limit: int = 200) -> list[dict[str, Any]]:
        """从新到旧返回最近记录。"""
        if not self.path.exists():
            return []
        entries: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                entries.append(value)
        return list(reversed(entries[-max(1, limit) :]))


def _redact_value(value: Any, *, secrets: list[str]) -> Any:
    """递归替换字符串中的已知密钥。"""
    if isinstance(value, str):
        return redact_text(value, secrets)
    if isinstance(value, list):
        return [_redact_value(item, secrets=secrets) for item in value]
    if isinstance(value, dict):
        return {key: _redact_value(item, secrets=secrets) for key, item in value.items()}
    return value
