from starlette.requests import Request

from tokenhub_api_service.proxy import Protocol
from tokenhub_api_service.security import extract_client_api_key, is_loopback_client


def _request(*, client: tuple[str, int], headers: dict[str, str], query: str = "") -> Request:
    """构造最小 ASGI 请求供安全规则测试。"""
    raw_headers = [(key.lower().encode(), value.encode()) for key, value in headers.items()]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": query.encode(),
            "headers": raw_headers,
            "client": client,
            "scheme": "http",
            "server": ("localhost", 80),
        }
    )


def test_is_loopback_client_只接受真实回环地址() -> None:
    """伪造转发头不能让远端连接通过管理端限制。"""
    local = _request(client=("127.0.0.1", 1), headers={})
    remote = _request(client=("203.0.113.10", 1), headers={"x-forwarded-for": "127.0.0.1"})

    assert is_loopback_client(local) is True
    assert is_loopback_client(remote) is False


def test_extract_client_api_key_支持三协议位置() -> None:
    """本地访问 Key 应兼容三套客户端的常见传递方式。"""
    openai = _request(client=("127.0.0.1", 1), headers={"authorization": "Bearer openai-key"})
    anthropic = _request(client=("127.0.0.1", 1), headers={"x-api-key": "anthropic-key"})
    gemini = _request(client=("127.0.0.1", 1), headers={}, query="key=gemini-key")

    assert extract_client_api_key(openai, Protocol.OPENAI) == "openai-key"
    assert extract_client_api_key(anthropic, Protocol.ANTHROPIC) == "anthropic-key"
    assert extract_client_api_key(gemini, Protocol.GEMINI) == "gemini-key"
