from pathlib import Path

import httpx
import pytest

from tokenhub_api_service.app import create_app


@pytest.mark.asyncio
async def test_admin_管理上游并按需查看明文(tmp_path: Path) -> None:
    """列表只返回掩码，明文接口禁止缓存。"""
    app = create_app(project_root=tmp_path)
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1000))
    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        created = await client.post(
            "/admin/upstreams",
            json={
                "alias": "主线路",
                "base_url": "https://example.com/v1",
                "api_key": "sk-secret-abcd",
                "max_concurrency": 4,
            },
        )
        upstream_id = created.json()["id"]
        listed = await client.get("/admin/upstreams")
        revealed = await client.get(f"/admin/upstreams/{upstream_id}/key")

    assert created.status_code == 201
    assert listed.json()["upstreams"][0]["maskedKey"] == "sk-****abcd"
    assert "apiKey" not in listed.json()["upstreams"][0]
    assert revealed.json() == {"apiKey": "sk-secret-abcd"}
    assert revealed.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_admin_支持模型全局与来源级启停(tmp_path: Path) -> None:
    """管理接口必须暴露设计确认的两级模型开关。"""
    app = create_app(project_root=tmp_path)
    first = app.state.upstream_store.create(
        alias="一",
        base_url="https://one.example",
        api_key="one",
    )
    second = app.state.upstream_store.create(
        alias="二",
        base_url="https://two.example",
        api_key="two",
    )
    app.state.model_catalog.replace_discovered(first.id, ["shared"])
    app.state.model_catalog.replace_discovered(second.id, ["shared"])
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        source_disabled = await client.patch(
            f"/admin/models/shared/sources/{second.id}",
            json={"enabled": False},
        )
        globally_disabled = await client.patch(
            "/admin/models/shared",
            json={"enabled": False},
        )
        models = await client.get("/admin/models")

    assert source_disabled.status_code == 200
    assert globally_disabled.status_code == 200
    model = models.json()["models"][0]
    assert model["enabled"] is False
    assert {item["upstreamId"]: item["enabled"] for item in model["sources"]} == {
        first.id: True,
        second.id: False,
    }


@pytest.mark.asyncio
async def test_admin_支持筛选结果的批量启停(tmp_path: Path) -> None:
    """批量接口只修改请求体明确列出的模型。"""
    app = create_app(project_root=tmp_path)
    upstream = app.state.upstream_store.create(
        alias="线路",
        base_url="https://one.example",
        api_key="one",
    )
    app.state.model_catalog.replace_discovered(upstream.id, ["a", "b", "c"])
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        response = await client.post(
            "/admin/models/batch",
            json={"model_ids": ["a", "c"], "enabled": False},
        )

    assert response.status_code == 200
    states = {item["id"]: item["enabled"] for item in response.json()["models"]}
    assert states == {"a": False, "b": True, "c": False}


@pytest.mark.asyncio
async def test_admin_支持含斜杠模型_id_的全局与来源启停(tmp_path: Path) -> None:
    """模型 ID 必须通过请求体完整传递，不能依赖单段 URL 路径。"""
    app = create_app(project_root=tmp_path)
    upstream = app.state.upstream_store.create(
        alias="线路",
        base_url="https://one.example",
        api_key="one",
    )
    model_id = "vendor/model-name"
    app.state.model_catalog.replace_discovered(upstream.id, [model_id])
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        source_disabled = await client.patch(
            "/admin/model-sources",
            json={"model_id": model_id, "upstream_id": upstream.id, "enabled": False},
        )
        globally_disabled = await client.post(
            "/admin/models/batch",
            json={"model_ids": [model_id], "enabled": False},
        )
        models = await client.get("/admin/models")

    assert source_disabled.status_code == 200
    assert globally_disabled.status_code == 200
    model = models.json()["models"][0]
    assert model["id"] == model_id
    assert model["enabled"] is False
    assert model["sources"][0]["enabled"] is False


@pytest.mark.asyncio
async def test_admin_配置页可更新访问_key_和默认模型(tmp_path: Path) -> None:
    """参考项目配置页的核心字段应支持热更新。"""
    app = create_app(project_root=tmp_path)
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        updated = await client.patch(
            "/admin/config",
            json={
                "api": {"local_api_key": "new-local-key"},
                "tokenhub": {"default_model": "gpt-4o"},
            },
        )
        snapshot = await client.get("/admin/config")

    assert updated.status_code == 200
    assert snapshot.json()["api"]["local_api_key_configured"] is True
    assert snapshot.json()["tokenhub"]["default_model"] == "gpt-4o"
    assert "new-local-key" not in snapshot.text


@pytest.mark.asyncio
async def test_admin_可以手动补充模型和来源(tmp_path: Path) -> None:
    """不支持模型查询的上游仍可由 UI 手动关联模型。"""
    app = create_app(project_root=tmp_path)
    upstream = app.state.upstream_store.create(
        alias="线路",
        base_url="https://one.example",
        api_key="one",
    )
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        response = await client.post(
            "/admin/models/manual",
            json={"model_id": "manual-model", "upstream_ids": [upstream.id]},
        )

    assert response.status_code == 201
    assert app.state.model_catalog.available_upstream_ids("manual-model") == {upstream.id}


@pytest.mark.asyncio
async def test_admin_可以刷新全部上游模型(tmp_path: Path) -> None:
    """模型页应提供一次刷新所有已启用上游的入口。"""
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "dynamic-model"}]})

    app = create_app(project_root=tmp_path, upstream_transport=httpx.MockTransport(handler))
    first = app.state.upstream_store.create(
        alias="一",
        base_url="https://one.example",
        api_key="one",
    )
    second = app.state.upstream_store.create(
        alias="二",
        base_url="https://two.example",
        api_key="two",
    )
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1000))

    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        response = await client.post("/admin/models/refresh-all")

    assert response.status_code == 200
    assert response.json()["refreshed"] == 2
    assert app.state.model_catalog.available_upstream_ids("dynamic-model") == {first.id, second.id}
