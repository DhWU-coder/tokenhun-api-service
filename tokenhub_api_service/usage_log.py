"""统一解析并写入三种协议的 Token 用量。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


def normalize_usage(protocol: str, usage: dict[str, Any] | None) -> dict[str, int]:
    """把 OpenAI、Anthropic、Gemini usage 转换为统一字段。"""
    value = usage if isinstance(usage, dict) else {}
    if protocol == "anthropic":
        input_tokens = _integer(value.get("input_tokens"))
        output_tokens = _integer(value.get("output_tokens"))
        reasoning_tokens = _integer(value.get("thinking_tokens"))
        total_tokens = input_tokens + output_tokens + reasoning_tokens
    elif protocol == "gemini":
        input_tokens = _integer(value.get("promptTokenCount"))
        output_tokens = _integer(value.get("candidatesTokenCount"))
        reasoning_tokens = _integer(value.get("thoughtsTokenCount"))
        total_tokens = _integer(value.get("totalTokenCount")) or (
            input_tokens + output_tokens + reasoning_tokens
        )
    else:
        input_tokens = _integer(value.get("prompt_tokens") or value.get("input_tokens"))
        output_tokens = _integer(value.get("completion_tokens") or value.get("output_tokens"))
        details = value.get("completion_tokens_details")
        reasoning_tokens = _integer(details.get("reasoning_tokens")) if isinstance(details, dict) else 0
        total_tokens = _integer(value.get("total_tokens")) or input_tokens + output_tokens
    return {
        "input": input_tokens,
        "output": output_tokens,
        "reasoning": reasoning_tokens,
        "total": total_tokens,
    }


class UsageLog:
    """把成功请求的统一 usage 追加到 JSONL。"""

    def __init__(self, path: Path | str, *, enabled: bool = True) -> None:
        """保存日志路径和启停状态。"""
        self.path = Path(path)
        self.enabled = enabled

    def append(self, entry: dict[str, Any]) -> None:
        """追加一条带时间戳的记录。"""
        if not self.enabled:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"timestamp": time.time(), **entry}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")


def _integer(value: Any) -> int:
    """把非负数值安全转换为整数。"""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0
