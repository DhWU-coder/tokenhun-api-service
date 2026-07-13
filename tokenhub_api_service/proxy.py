"""构造三种原生协议的安全上游请求。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlencode

from .config import normalize_base_url


class Protocol(str, Enum):
    """标识外部客户端使用的原生协议。"""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"


@dataclass(frozen=True)
class UpstreamRequest:
    """描述已经清理本地凭据的上游请求。"""

    url: str
    headers: dict[str, str]


_HOP_BY_HOP_HEADERS = {
    "connection",
    "content-length",
    "host",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}

_LOCAL_AUTH_HEADERS = {"authorization", "x-api-key", "x-goog-api-key"}


def build_upstream_request(
    *,
    protocol: Protocol,
    base_url: str,
    path: str,
    query_items: list[tuple[str, str]],
    headers: dict[str, str],
    upstream_key: str,
) -> UpstreamRequest:
    """清理客户端认证并构造协议原生上游地址和请求头。"""
    root = normalize_base_url(base_url)
    upstream_path = _canonical_path(protocol, path)
    filtered_query = [(key, value) for key, value in query_items if key.lower() != "key"]
    query = urlencode(filtered_query, doseq=True)
    url = f"{root}{upstream_path}"
    if query:
        url = f"{url}?{query}"

    cleaned_headers = {
        key.lower(): value
        for key, value in headers.items()
        if key.lower() not in _HOP_BY_HOP_HEADERS and key.lower() not in _LOCAL_AUTH_HEADERS
    }
    if protocol is Protocol.OPENAI:
        cleaned_headers["authorization"] = f"Bearer {upstream_key}"
    elif protocol is Protocol.ANTHROPIC:
        cleaned_headers["x-api-key"] = upstream_key
    else:
        cleaned_headers["x-goog-api-key"] = upstream_key
    return UpstreamRequest(url=url, headers=cleaned_headers)


def _canonical_path(protocol: Protocol, path: str) -> str:
    """把兼容别名映射到协议标准上游路径。"""
    if protocol is Protocol.ANTHROPIC and path in {
        "/anthropic/messages",
        "/anthropic/v1/messages",
        "/v1/messages",
    }:
        return "/v1/messages"
    if protocol is Protocol.ANTHROPIC and path == "/anthropic/v1/models":
        return "/v1/models"
    if protocol is Protocol.OPENAI:
        return path if path.startswith("/v1/") else f"/v1/{path.lstrip('/')}"
    if protocol is Protocol.GEMINI:
        return path if path.startswith("/v1beta/") else f"/v1beta/{path.lstrip('/')}"
    return path
