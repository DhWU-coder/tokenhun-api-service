from pathlib import Path

import httpx
import pytest

from tokenhub_api_service.app import create_app


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "headers", "body", "expected_auth_header"),
    [
        (
            "/v1/chat/completions",
            {"authorization": "Bearer local"},
            {"model": "shared-model", "stream": True, "messages": []},
            "authorization",
        ),
        (
            "/v1/messages",
            {"x-api-key": "local", "anthropic-version": "2023-06-01"},
            {"model": "shared-model", "stream": True, "max_tokens": 10, "messages": []},
            "x-api-key",
        ),
        (
            "/v1beta/models/shared-model:streamGenerateContent?key=local&alt=sse",
            {},
            {"contents": []},
            "x-goog-api-key",
        ),
    ],
)
async def test_三协议_sse_保持流式正文(
    tmp_path: Path,
    path: str,
    headers: dict[str, str],
    body: dict[str, object],
    expected_auth_header: str,
) -> None:
    """三种协议都应替换认证并完整返回 SSE。"""
    (tmp_path / "config.yaml").write_text("api:\n  local_api_key: local\n", encoding="utf-8")
    captured: dict[str, str] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["key"] = request.headers[expected_auth_header]
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b"data: {\"ok\":true}\n\ndata: [DONE]\n\n",
        )

    app = create_app(project_root=tmp_path, upstream_transport=httpx.MockTransport(handler))
    upstream = app.state.upstream_store.create(
        alias="线路",
        base_url="https://upstream.example/v1",
        api_key="upstream",
    )
    app.state.model_catalog.replace_discovered(upstream.id, ["shared-model"])
    app.state.refresh_scheduler()
    transport = httpx.ASGITransport(app=app, client=("198.51.100.1", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        response = await client.post(path, headers=headers, json=body)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == 'data: {"ok":true}\n\ndata: [DONE]\n\n'
    assert captured["key"].endswith("upstream")


@pytest.mark.asyncio
async def test_认证失败时切换到下一上游(tmp_path: Path) -> None:
    """未输出正文的认证错误应自动切换其他支持模型的上游。"""
    attempts: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request.url.host)
        if request.url.host == "bad.example":
            return httpx.Response(401, json={"error": "invalid key"})
        return httpx.Response(200, json={"id": "ok", "choices": []})

    app = create_app(project_root=tmp_path, upstream_transport=httpx.MockTransport(handler))
    bad = app.state.upstream_store.create(
        alias="失效",
        base_url="https://bad.example",
        api_key="bad",
    )
    good = app.state.upstream_store.create(
        alias="正常",
        base_url="https://good.example",
        api_key="good",
    )
    app.state.model_catalog.replace_discovered(bad.id, ["model"])
    app.state.model_catalog.replace_discovered(good.id, ["model"])
    app.state.refresh_scheduler()
    transport = httpx.ASGITransport(app=app, client=("198.51.100.1", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        response = await client.post(
            "/v1/chat/completions",
            json={"model": "model", "messages": []},
        )

    assert response.status_code == 200
    assert attempts == ["bad.example", "good.example"]
    assert app.state.gateway.statuses[bad.id] == "auth_error"
