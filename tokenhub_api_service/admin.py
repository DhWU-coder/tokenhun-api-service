"""提供 Web 配置页的白名单 YAML 更新。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def patch_config_file(path: Path, patch: dict[str, Any]) -> None:
    """只把控制台明确支持的字段写入配置文件。"""
    current = _read_yaml(path)
    if isinstance(patch.get("api"), dict) and "local_api_key" in patch["api"]:
        _section(current, "api")["local_api_key"] = _optional_text(patch["api"]["local_api_key"])
    if isinstance(patch.get("tokenhub"), dict):
        target = _section(current, "tokenhub")
        for field in (
            "default_model",
            "timeout_seconds",
            "stream_idle_timeout_seconds",
            "model_refresh_interval_seconds",
        ):
            if field in patch["tokenhub"]:
                target[field] = patch["tokenhub"][field]
    if isinstance(patch.get("concurrency"), dict):
        target = _section(current, "concurrency")
        for field in ("global_max", "queue_timeout_seconds"):
            if field in patch["concurrency"]:
                target[field] = patch["concurrency"][field]
    if isinstance(patch.get("usage"), dict) and "enabled" in patch["usage"]:
        _section(current, "usage")["enabled"] = bool(patch["usage"]["enabled"])
    path.write_text(
        yaml.safe_dump(current, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _read_yaml(path: Path) -> dict[str, Any]:
    """读取现有配置并保留未受 UI 管理的字段。"""
    if not path.exists():
        return {}
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    return value if isinstance(value, dict) else {}


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    """确保目标顶层字段是字典。"""
    value = data.get(name)
    if not isinstance(value, dict):
        value = {}
        data[name] = value
    return value


def _optional_text(value: Any) -> str | None:
    """把空输入写为 YAML null。"""
    text = str(value or "").strip()
    return text or None
