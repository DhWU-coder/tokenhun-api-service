"""集中处理本地管理边界、客户端认证和敏感信息脱敏。"""

from __future__ import annotations

import hmac
import ipaddress
from typing import Iterable

from fastapi import HTTPException
from starlette.requests import Request

from .proxy import Protocol


def is_loopback_client(request: Request) -> bool:
    """只根据实际连接地址判断本机访问，不信任转发头。"""
    if request.client is None:
        return False
    try:
        return ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def extract_client_api_key(request: Request, protocol: Protocol) -> str | None:
    """按客户端原生协议读取本地服务访问 Key。"""
    authorization = request.headers.get("authorization", "")
    bearer = authorization[7:].strip() if authorization.lower().startswith("bearer ") else None
    if protocol is Protocol.ANTHROPIC:
        return request.headers.get("x-api-key") or bearer
    if protocol is Protocol.GEMINI:
        return request.headers.get("x-goog-api-key") or request.query_params.get("key") or bearer
    return bearer


def require_client_api_key(request: Request, protocol: Protocol, expected: str | None) -> None:
    """在已配置本地 Key 时执行常量时间比较。"""
    if expected is None:
        return
    actual = extract_client_api_key(request, protocol)
    if actual is None or not hmac.compare_digest(actual, expected):
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_api_key", "message": "Invalid API key"},
            headers={"WWW-Authenticate": "Bearer"},
        )


def redact_text(value: str, secrets: Iterable[str]) -> str:
    """把已知密钥从错误正文和日志文本中替换掉。"""
    redacted = value
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, "[REDACTED]")
    return redacted
