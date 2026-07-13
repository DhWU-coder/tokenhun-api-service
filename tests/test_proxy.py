from tokenhub_api_service.proxy import Protocol, build_upstream_request


def test_build_upstream_request_openai_替换本地认证() -> None:
    """OpenAI 转发只能携带上游 Bearer Key。"""
    request = build_upstream_request(
        protocol=Protocol.OPENAI,
        base_url="https://example.com/gateway",
        path="/v1/chat/completions",
        query_items=[("trace", "1")],
        headers={"authorization": "Bearer local", "content-type": "application/json"},
        upstream_key="upstream-secret",
    )

    assert request.url == "https://example.com/gateway/v1/chat/completions?trace=1"
    assert request.headers["authorization"] == "Bearer upstream-secret"


def test_build_upstream_request_anthropic_使用原生_key_header() -> None:
    """Anthropic 应删除客户端凭据并注入 x-api-key。"""
    request = build_upstream_request(
        protocol=Protocol.ANTHROPIC,
        base_url="https://example.com",
        path="/anthropic/messages",
        query_items=[],
        headers={
            "authorization": "Bearer local",
            "x-api-key": "local",
            "anthropic-version": "2023-06-01",
        },
        upstream_key="upstream-secret",
    )

    assert request.url == "https://example.com/v1/messages"
    assert request.headers["x-api-key"] == "upstream-secret"
    assert "authorization" not in request.headers


def test_build_upstream_request_gemini_删除_query_key() -> None:
    """Gemini 本地 Key 查询参数不能泄漏到上游。"""
    request = build_upstream_request(
        protocol=Protocol.GEMINI,
        base_url="https://example.com/v1",
        path="/v1beta/models/gemini-pro:streamGenerateContent",
        query_items=[("key", "local"), ("alt", "sse")],
        headers={"x-goog-api-key": "local"},
        upstream_key="upstream-secret",
    )

    assert request.url == (
        "https://example.com/v1beta/models/gemini-pro:streamGenerateContent?alt=sse"
    )
    assert request.headers["x-goog-api-key"] == "upstream-secret"


def test_build_upstream_request_过滤逐跳请求头() -> None:
    """Host、长度和连接级请求头应由 httpx 重新生成。"""
    request = build_upstream_request(
        protocol=Protocol.OPENAI,
        base_url="https://example.com",
        path="/v1/responses",
        query_items=[],
        headers={"host": "localhost", "content-length": "99", "connection": "keep-alive"},
        upstream_key="secret",
    )

    assert "host" not in request.headers
    assert "content-length" not in request.headers
    assert "connection" not in request.headers
