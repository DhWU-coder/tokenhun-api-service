"""加载 TokenHub API 服务的全局配置。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import yaml


@dataclass(frozen=True)
class ServerConfig:
    """描述 FastAPI 监听地址。"""

    host: str = "127.0.0.1"
    port: int = 1219
    public_base_url: str | None = None


@dataclass(frozen=True)
class ApiConfig:
    """描述对外模型接口的访问控制。"""

    local_api_key: str | None = None


@dataclass(frozen=True)
class TokenHubConfig:
    """描述上游请求及模型同步参数。"""

    default_model: str = ""
    timeout_seconds: int = 120
    stream_idle_timeout_seconds: int = 300
    model_refresh_interval_seconds: int = 900
    model_request_defaults: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class UpstreamsConfig:
    """描述私有上游仓库位置。"""

    store_path: Path


@dataclass(frozen=True)
class ConcurrencyConfig:
    """描述全局并发和等待队列。"""

    global_max: int | None = None
    queue_timeout_seconds: int = 600


@dataclass(frozen=True)
class UsageConfig:
    """描述统一 usage JSONL 日志。"""

    path: Path
    enabled: bool = True
    source: str = "tokenhub-api-service"
    channel: str = "TokenHub API Service"
    provider: str = "tokenhub"
    auth: str = "api-key"
    api_surface: str = "multi-protocol"


@dataclass(frozen=True)
class AppConfig:
    """聚合服务运行所需的全局配置。"""

    project_root: Path
    server: ServerConfig
    api: ApiConfig
    tokenhub: TokenHubConfig
    upstreams: UpstreamsConfig
    concurrency: ConcurrencyConfig
    usage: UsageConfig


def load_config(
    *,
    project_root: Path | str | None = None,
    config_path: Path | str | None = None,
) -> AppConfig:
    """读取 YAML 并与安全默认值合并。"""
    root = Path(project_root or Path.cwd()).expanduser().resolve()
    path = Path(config_path) if config_path is not None else root / "config.yaml"
    raw = _read_yaml(path)

    server = ServerConfig(
        host=str(_get(raw, "server", "host", default="127.0.0.1")),
        port=_positive_int(_get(raw, "server", "port", default=1219), field_name="server.port"),
        public_base_url=_optional_base_url(
            _get(raw, "server", "public_base_url", default=None)
        ),
    )
    api = ApiConfig(
        local_api_key=_optional_str(
            os.environ.get("TOKENHUB_API_SERVICE_KEY")
            or os.environ.get("LOCAL_API_KEY")
            or _get(raw, "api", "local_api_key", default=None)
        )
    )
    tokenhub = TokenHubConfig(
        default_model=str(_get(raw, "tokenhub", "default_model", default="") or "").strip(),
        timeout_seconds=_positive_int(
            _get(raw, "tokenhub", "timeout_seconds", default=120),
            field_name="tokenhub.timeout_seconds",
        ),
        stream_idle_timeout_seconds=_positive_int(
            _get(raw, "tokenhub", "stream_idle_timeout_seconds", default=300),
            field_name="tokenhub.stream_idle_timeout_seconds",
        ),
        model_refresh_interval_seconds=_positive_int(
            _get(raw, "tokenhub", "model_refresh_interval_seconds", default=900),
            field_name="tokenhub.model_refresh_interval_seconds",
        ),
        model_request_defaults=_mapping(
            _get(raw, "tokenhub", "model_request_defaults", default={}),
            field_name="tokenhub.model_request_defaults",
        ),
    )
    upstreams = UpstreamsConfig(
        store_path=_resolve_path(root, _get(raw, "upstreams", "store_path", default=".tokenhub"))
    )
    concurrency = ConcurrencyConfig(
        global_max=_positive_optional_int(
            _get(raw, "concurrency", "global_max", default=None),
            field_name="concurrency.global_max",
        ),
        queue_timeout_seconds=_positive_int(
            _get(raw, "concurrency", "queue_timeout_seconds", default=600),
            field_name="concurrency.queue_timeout_seconds",
        ),
    )
    usage = UsageConfig(
        path=_resolve_path(
            root,
            _get(raw, "usage", "path", default=".tokenhub-usage/usage.jsonl"),
        ),
        enabled=bool(_get(raw, "usage", "enabled", default=True)),
        source=str(_get(raw, "usage", "source", default="tokenhub-api-service")),
        channel=str(_get(raw, "usage", "channel", default="TokenHub API Service")),
        provider=str(_get(raw, "usage", "provider", default="tokenhub")),
        auth=str(_get(raw, "usage", "auth", default="api-key")),
        api_surface=str(_get(raw, "usage", "api_surface", default="multi-protocol")),
    )
    return AppConfig(
        project_root=root,
        server=server,
        api=api,
        tokenhub=tokenhub,
        upstreams=upstreams,
        concurrency=concurrency,
        usage=usage,
    )


def normalize_base_url(value: str) -> str:
    """规范化上游根地址，只移除末尾的协议版本段。"""
    text = str(value).strip().rstrip("/")
    parsed = urlsplit(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("base_url must be an absolute HTTP(S) URL")
    segments = [segment for segment in parsed.path.split("/") if segment]
    if segments and segments[-1].lower() in {"v1", "v1beta"}:
        segments.pop()
    path = "/" + "/".join(segments) if segments else ""
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _read_yaml(path: Path) -> dict[str, Any]:
    """读取可选 YAML 配置文件。"""
    if not path.exists():
        return {}
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"config file must contain a mapping: {path}")
    return value


def _get(data: dict[str, Any], section: str, key: str, *, default: Any) -> Any:
    """读取二级配置字段。"""
    section_value = data.get(section)
    if not isinstance(section_value, dict):
        return default
    return section_value.get(key, default)


def _optional_str(value: Any) -> str | None:
    """把空字符串规范化为 None。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_base_url(value: Any) -> str | None:
    """解析可选的公开服务根地址。"""
    text = _optional_str(value)
    return normalize_base_url(text) if text else None


def _resolve_path(root: Path, value: Any) -> Path:
    """把相对路径解析到项目根目录。"""
    path = Path(str(value)).expanduser()
    return (path if path.is_absolute() else root / path).resolve()


def _positive_optional_int(value: Any, *, field_name: str) -> int | None:
    """解析可选正整数。"""
    if value in (None, ""):
        return None
    return _positive_int(value, field_name=field_name)


def _positive_int(value: Any, *, field_name: str) -> int:
    """严格解析正整数。"""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field_name} must be a positive integer") from error
    if parsed <= 0 or str(parsed) != str(value).strip():
        raise ValueError(f"{field_name} must be a positive integer")
    return parsed


def _mapping(value: Any, *, field_name: str) -> dict[str, dict[str, Any]]:
    """校验按模型配置是字典。"""
    if not isinstance(value, dict):
        raise ValueError(f"{field_name} must be a mapping")
    return {str(key): dict(item) for key, item in value.items() if isinstance(item, dict)}
