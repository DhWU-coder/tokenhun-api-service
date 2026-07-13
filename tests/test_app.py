from pathlib import Path

import httpx
import pytest

from tokenhub_api_service.app import create_app


def _write_config(root: Path) -> None:
    """写入测试服务的唯一外部访问 Key。"""
    (root / "config.yaml").write_text(
        "api:\n  local_api_key: local-secret\n",
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_admin_只允许本机访问(tmp_path: Path) -> None:
    """远端连接即使携带正确 Key 也不能访问管理接口。"""
    _write_config(tmp_path)
    app = create_app(project_root=tmp_path)
    local_transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1000))
    remote_transport = httpx.ASGITransport(app=app, client=("203.0.113.10", 1000))
    async with httpx.AsyncClient(transport=local_transport, base_url="http://service") as local:
        local_response = await local.get("/admin/health")
    async with httpx.AsyncClient(transport=remote_transport, base_url="http://service") as remote:
        remote_response = await remote.get("/admin/health")

    assert local_response.status_code == 200
    assert remote_response.status_code == 403


@pytest.mark.asyncio
async def test_ui_本机可访问且远端被拒绝(tmp_path: Path) -> None:
    """构建后的控制台只能从本机打开。"""
    app = create_app(project_root=tmp_path)
    local_transport = httpx.ASGITransport(app=app, client=("::1", 1000))
    remote_transport = httpx.ASGITransport(app=app, client=("203.0.113.10", 1000))
    async with httpx.AsyncClient(transport=local_transport, base_url="http://service") as local:
        local_response = await local.get("/ui")
    async with httpx.AsyncClient(transport=remote_transport, base_url="http://service") as remote:
        remote_response = await remote.get("/ui")

    assert local_response.status_code == 200
    assert "TokenHub API Console" in local_response.text
    assert remote_response.status_code == 403


@pytest.mark.asyncio
async def test_openai_models_校验访问_key_并返回聚合目录(tmp_path: Path) -> None:
    """模型列表只暴露全局和来源均启用的模型。"""
    _write_config(tmp_path)
    app = create_app(project_root=tmp_path)
    upstream = app.state.upstream_store.create(
        alias="线路",
        base_url="https://upstream.example",
        api_key="upstream-key",
    )
    app.state.model_catalog.replace_discovered(upstream.id, ["gpt-4o"])
    app.state.refresh_scheduler()
    transport = httpx.ASGITransport(app=app, client=("198.51.100.2", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        denied = await client.get("/v1/models")
        allowed = await client.get(
            "/v1/models",
            headers={"authorization": "Bearer local-secret"},
        )

    assert denied.status_code == 401
    assert allowed.status_code == 200
    assert [item["id"] for item in allowed.json()["data"]] == ["gpt-4o"]


@pytest.mark.asyncio
async def test_openai_chat_按模型转发并替换认证(tmp_path: Path) -> None:
    """公开聊天请求应只发送给支持模型的上游。"""
    _write_config(tmp_path)
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("authorization")
        captured["body"] = request.content
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "你好"}}],
            },
        )

    app = create_app(project_root=tmp_path, upstream_transport=httpx.MockTransport(handler))
    upstream = app.state.upstream_store.create(
        alias="线路",
        base_url="https://upstream.example/v1",
        api_key="upstream-key",
    )
    app.state.model_catalog.replace_discovered(upstream.id, ["gpt-4o"])
    app.state.refresh_scheduler()
    transport = httpx.ASGITransport(app=app, client=("198.51.100.2", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        response = await client.post(
            "/v1/chat/completions",
            headers={"authorization": "Bearer local-secret"},
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "你好"}]},
        )

    assert response.status_code == 200
    assert response.json()["id"] == "chatcmpl-1"
    assert captured["url"] == "https://upstream.example/v1/chat/completions"
    assert captured["authorization"] == "Bearer upstream-key"


@pytest.mark.asyncio
async def test_anthropic_标准路径透明转发(tmp_path: Path) -> None:
    """Anthropic 标准入口应使用上游 x-api-key。"""
    _write_config(tmp_path)
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers.get("x-api-key")
        return httpx.Response(200, json={"id": "msg-1", "type": "message", "content": []})

    app = create_app(project_root=tmp_path, upstream_transport=httpx.MockTransport(handler))
    upstream = app.state.upstream_store.create(
        alias="线路",
        base_url="https://upstream.example",
        api_key="upstream-key",
    )
    app.state.model_catalog.replace_discovered(upstream.id, ["claude-sonnet"])
    app.state.refresh_scheduler()
    transport = httpx.ASGITransport(app=app, client=("198.51.100.2", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        response = await client.post(
            "/v1/messages",
            headers={"x-api-key": "local-secret", "anthropic-version": "2023-06-01"},
            json={"model": "claude-sonnet", "max_tokens": 10, "messages": []},
        )

    assert response.status_code == 200
    assert captured == {
        "url": "https://upstream.example/v1/messages",
        "key": "upstream-key",
    }


@pytest.mark.asyncio
async def test_gemini_只提供标准路径(tmp_path: Path) -> None:
    """Gemini 标准入口可用，带 gemini 前缀的别名不存在。"""
    _write_config(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "upstream-key"
        return httpx.Response(200, json={"candidates": []})

    app = create_app(project_root=tmp_path, upstream_transport=httpx.MockTransport(handler))
    upstream = app.state.upstream_store.create(
        alias="线路",
        base_url="https://upstream.example",
        api_key="upstream-key",
    )
    app.state.model_catalog.replace_discovered(upstream.id, ["gemini-pro"])
    app.state.refresh_scheduler()
    transport = httpx.ASGITransport(app=app, client=("198.51.100.2", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        response = await client.post(
            "/v1beta/models/gemini-pro:generateContent?key=local-secret",
            json={"contents": []},
        )
        alias = await client.post(
            "/gemini/v1beta/models/gemini-pro:generateContent?key=local-secret",
            json={"contents": []},
        )

    assert response.status_code == 200
    assert alias.status_code == 404
