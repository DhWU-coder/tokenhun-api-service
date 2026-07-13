"""组装 TokenHub 多上游 API 服务。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import AppConfig, load_config
from .admin import patch_config_file
from .model_catalog import ModelCatalog
from .proxy import Protocol, build_upstream_request
from .request_log import RequestLog
from .dashboard_summary import summarize_requests
from .scheduler import (
    Candidate,
    QueueWaitTimeout,
    UpstreamScheduler,
    UpstreamUnavailable,
)
from .security import is_loopback_client, require_client_api_key
from .upstream_store import UpstreamRecord, UpstreamStore
from .urls import build_service_urls, format_service_banner


class Gateway:
    """协调模型目录、调度器和三协议透明转发。"""

    def __init__(
        self,
        *,
        config: AppConfig,
        store: UpstreamStore,
        catalog: ModelCatalog,
        scheduler: UpstreamScheduler,
        transport: httpx.AsyncBaseTransport | None,
    ) -> None:
        """初始化运行时状态。"""
        self.config = config
        self.store = store
        self.catalog = catalog
        self.scheduler = scheduler
        self.transport = transport
        self.statuses: dict[str, str] = {}
        self.last_errors: dict[str, str] = {}
        self.cooldown_until: dict[str, float] = {}

    def refresh_scheduler(self) -> None:
        """根据仓库和健康状态刷新调度候选。"""
        now = time.time()
        for upstream_id, until in list(self.cooldown_until.items()):
            if until <= now:
                self.statuses[upstream_id] = "available"
                self.cooldown_until.pop(upstream_id, None)
        self.scheduler.update_candidates(
            [
                Candidate(
                    upstream_id=record.id,
                    enabled=record.enabled,
                    status=self.statuses.get(record.id, "available"),
                    max_concurrency=record.max_concurrency,
                )
                for record in self.store.list()
            ]
        )

    async def proxy(self, request: Request, *, protocol: Protocol, path: str) -> Response:
        """选择支持模型的上游并透明返回其响应。"""
        body = await request.body()
        model_id = _extract_model(protocol, path, body, self.config.tokenhub.default_model)
        if not model_id:
            return _error(400, "model_required", "Request model is required")
        allowed = self.catalog.available_upstream_ids(model_id)
        if not allowed:
            return _error(404, "model_not_found", f"Model {model_id} is not available")

        self.refresh_scheduler()
        excluded: set[str] = set()
        last_response: tuple[int, bytes, dict[str, str]] | None = None
        while excluded != allowed:
            try:
                lease = await self.scheduler.acquire(
                    allowed_upstream_ids=allowed,
                    excluded_upstream_ids=excluded,
                )
            except QueueWaitTimeout:
                return _error(503, "queue_timeout", "Upstream concurrency queue timed out")
            except UpstreamUnavailable:
                break
            upstream_id = lease.upstream_id
            record = self.store.get(upstream_id)
            try:
                response, client = await self._send(
                    request=request,
                    body=body,
                    protocol=protocol,
                    path=path,
                    record=record,
                )
            except (httpx.TimeoutException, httpx.TransportError) as error:
                await lease.release()
                excluded.add(upstream_id)
                self.last_errors[upstream_id] = str(error)
                continue

            if response.status_code in {401, 403, 429, 502, 503, 504}:
                response_body = await response.aread()
                response_headers = _response_headers(response.headers)
                await response.aclose()
                await client.aclose()
                await lease.release()
                last_response = (response.status_code, response_body, response_headers)
                excluded.add(upstream_id)
                self._record_failure(upstream_id, response)
                self.refresh_scheduler()
                continue

            self.statuses[upstream_id] = "available"
            self.last_errors.pop(upstream_id, None)
            if _wants_stream(protocol, path, body):
                return StreamingResponse(
                    self._stream_body(response, client, lease),
                    status_code=response.status_code,
                    headers=_response_headers(response.headers),
                    media_type=response.headers.get("content-type"),
                )
            response_body = await response.aread()
            headers = _response_headers(response.headers)
            await response.aclose()
            await client.aclose()
            await lease.release()
            return Response(
                content=response_body,
                status_code=response.status_code,
                headers=headers,
                media_type=response.headers.get("content-type"),
            )

        if last_response is not None:
            status_code, response_body, headers = last_response
            return Response(content=response_body, status_code=status_code, headers=headers)
        return _error(503, "upstream_unavailable", "No healthy upstream is currently available")

    async def refresh_models(self, upstream_id: str) -> list[str]:
        """从指定上游的 OpenAI 模型接口刷新目录。"""
        record = self.store.get(upstream_id)
        request = build_upstream_request(
            protocol=Protocol.OPENAI,
            base_url=record.base_url,
            path="/v1/models",
            query_items=[],
            headers={"accept": "application/json"},
            upstream_key=self.store.reveal_key(record.id),
        )
        async with httpx.AsyncClient(
            timeout=self.config.tokenhub.timeout_seconds,
            transport=self.transport,
        ) as client:
            response = await client.get(request.url, headers=request.headers)
            response.raise_for_status()
            payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        models = [
            str(item["id"])
            for item in data or []
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        ]
        self.catalog.replace_discovered(upstream_id, models)
        return models

    async def refresh_all_models(self) -> dict[str, str]:
        """并发刷新所有启用上游，单个失败不覆盖旧缓存。"""
        enabled = [record for record in self.store.list() if record.enabled]
        results = await asyncio.gather(
            *(self.refresh_models(record.id) for record in enabled),
            return_exceptions=True,
        )
        errors: dict[str, str] = {}
        for record, result in zip(enabled, results, strict=True):
            if isinstance(result, BaseException):
                message = str(result)
                self.last_errors[record.id] = message
                errors[record.id] = message
        return errors

    async def _send(
        self,
        *,
        request: Request,
        body: bytes,
        protocol: Protocol,
        path: str,
        record: UpstreamRecord,
    ) -> tuple[httpx.Response, httpx.AsyncClient]:
        """创建并发送一次可流式读取的上游请求。"""
        upstream = build_upstream_request(
            protocol=protocol,
            base_url=record.base_url,
            path=path,
            query_items=list(request.query_params.multi_items()),
            headers=dict(request.headers),
            upstream_key=self.store.reveal_key(record.id),
        )
        timeout = httpx.Timeout(
            self.config.tokenhub.timeout_seconds,
            connect=30,
            read=self.config.tokenhub.stream_idle_timeout_seconds,
        )
        client = httpx.AsyncClient(timeout=timeout, transport=self.transport)
        outbound = client.build_request(request.method, upstream.url, headers=upstream.headers, content=body)
        try:
            response = await client.send(outbound, stream=True)
        except Exception:
            await client.aclose()
            raise
        return response, client

    async def _stream_body(
        self,
        response: httpx.Response,
        client: httpx.AsyncClient,
        lease: Any,
    ) -> AsyncIterator[bytes]:
        """逐块转发上游内容并在断开时可靠释放资源。"""
        try:
            if response.is_stream_consumed:
                # MockTransport 等内存传输会预先缓冲正文，不能再次迭代原始流。
                if response.content:
                    yield response.content
            else:
                async for chunk in response.aiter_raw():
                    yield chunk
        finally:
            await response.aclose()
            await client.aclose()
            await lease.release()

    def _record_failure(self, upstream_id: str, response: httpx.Response) -> None:
        """把认证和限流错误转换成调度状态。"""
        self.last_errors[upstream_id] = f"HTTP {response.status_code}"
        if response.status_code in {401, 403}:
            self.statuses[upstream_id] = "auth_error"
        elif response.status_code == 429:
            retry_after = response.headers.get("retry-after", "60")
            try:
                delay = max(1.0, float(retry_after))
            except ValueError:
                delay = 60.0
            self.statuses[upstream_id] = "cooldown"
            self.cooldown_until[upstream_id] = time.time() + delay


def create_app(
    *,
    project_root: Path | str | None = None,
    config_path: Path | str | None = None,
    upstream_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """创建可测试、可注入上游传输层的 FastAPI 应用。"""
    config = load_config(project_root=project_root, config_path=config_path)
    store = UpstreamStore(config.upstreams.store_path)
    catalog = ModelCatalog(config.upstreams.store_path / "state.sqlite3")
    scheduler = UpstreamScheduler(
        global_max=config.concurrency.global_max,
        queue_timeout_seconds=config.concurrency.queue_timeout_seconds,
    )
    gateway = Gateway(
        config=config,
        store=store,
        catalog=catalog,
        scheduler=scheduler,
        transport=upstream_transport,
    )
    gateway.refresh_scheduler()
    request_log = RequestLog(config.project_root / "logs" / "requests.jsonl")

    app = FastAPI(title="TokenHub API Service")
    app.state.config = config
    app.state.upstream_store = store
    app.state.model_catalog = catalog
    app.state.scheduler = scheduler
    app.state.gateway = gateway
    app.state.request_log = request_log
    app.state.refresh_scheduler = gateway.refresh_scheduler
    refresh_task: asyncio.Task[None] | None = None

    async def periodic_model_refresh() -> None:
        """按配置间隔刷新模型目录，失败时保留缓存。"""
        try:
            while True:
                await gateway.refresh_all_models()
                await asyncio.sleep(config.tokenhub.model_refresh_interval_seconds)
        except asyncio.CancelledError:
            return

    async def start_background_tasks() -> None:
        """服务启动时创建模型同步任务。"""
        nonlocal refresh_task
        refresh_task = asyncio.create_task(periodic_model_refresh())

    async def stop_background_tasks() -> None:
        """服务停止时取消后台任务并等待清理。"""
        if refresh_task is None:
            return
        refresh_task.cancel()
        await refresh_task

    # FastAPI 当前版本通过路由器注册生命周期回调。
    app.router.add_event_handler("startup", start_background_tasks)
    app.router.add_event_handler("shutdown", stop_background_tasks)

    @app.middleware("http")
    async def record_public_request(request: Request, call_next: Any) -> Response:
        """记录公开模型 API 的状态和首包前耗时。"""
        if not (
            request.url.path.startswith("/v1/")
            or request.url.path.startswith("/v1beta/")
            or request.url.path.startswith("/anthropic/")
        ):
            return await call_next(request)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as error:
            request_log.append(
                {
                    "method": request.method,
                    "endpoint": request.url.path,
                    "status": 500,
                    "durationMs": round((time.perf_counter() - started) * 1000, 2),
                    "error": str(error),
                },
                secrets=[config.api.local_api_key or ""],
            )
            raise
        request_log.append(
            {
                "method": request.method,
                "endpoint": request.url.path,
                "status": response.status_code,
                "durationMs": round((time.perf_counter() - started) * 1000, 2),
            },
            secrets=[config.api.local_api_key or ""],
        )
        return response

    @app.middleware("http")
    async def restrict_local_management(request: Request, call_next: Any) -> Response:
        """管理接口和 UI 静态资源只允许本机连接。"""
        protected = (
            request.url.path.startswith("/admin")
            or request.url.path.startswith("/ui")
            or request.url.path.startswith("/assets")
        )
        if protected and not is_loopback_client(request):
            return _error(403, "local_access_only", "This endpoint is only available locally")
        return await call_next(request)

    @app.get("/health")
    async def health() -> dict[str, str]:
        """提供无敏感信息的进程健康检查。"""
        return {"status": "ok", "service": "tokenhub-api-service"}

    ui_root = Path(__file__).parent / "static" / "ui"
    if (ui_root / "assets").exists():
        # Vite 使用根路径 assets，管理中间件会继续限制为本机访问。
        app.mount("/assets", StaticFiles(directory=ui_root / "assets"), name="ui-assets")

    @app.get("/ui")
    @app.get("/ui/")
    async def local_ui() -> Response:
        """返回构建后的本地 React 控制台。"""
        index_path = ui_root / "index.html"
        if not index_path.exists():
            return _error(404, "ui_not_built", "Run npm --prefix frontend run build first")
        return FileResponse(index_path)

    @app.get("/admin/health")
    async def admin_health() -> dict[str, Any]:
        """提供控制台状态摘要。"""
        gateway.refresh_scheduler()
        return {
            "status": "ok",
            "service": "tokenhub-api-service",
            "upstreams": len(store.list()),
            "models": len(catalog.snapshot()),
            **scheduler.snapshot(),
        }

    @app.get("/admin/upstreams")
    async def list_upstreams() -> dict[str, Any]:
        """返回脱敏上游列表和实时负载。"""
        gateway.refresh_scheduler()
        runtime = scheduler.snapshot()
        active = runtime["upstreamConcurrency"]
        return {
            "upstreams": [
                _upstream_snapshot(
                    record,
                    status=gateway.statuses.get(record.id, "available"),
                    current_concurrency=int(active.get(record.id, 0)),
                    last_error=gateway.last_errors.get(record.id),
                    cooldown_until=gateway.cooldown_until.get(record.id),
                )
                for record in store.list()
            ],
            **runtime,
        }

    @app.post("/admin/upstreams", status_code=201)
    async def create_upstream(request: Request) -> dict[str, Any]:
        """新增一条 API Key 与 Base URL 记录。"""
        payload = await request.json()
        try:
            record = store.create(
                alias=payload.get("alias"),
                base_url=payload.get("base_url"),
                api_key=payload.get("api_key"),
                max_concurrency=payload.get("max_concurrency"),
                enabled=payload.get("enabled", True),
            )
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        gateway.refresh_scheduler()
        return _upstream_snapshot(record)

    @app.patch("/admin/upstreams/{upstream_id}")
    async def update_upstream(upstream_id: str, request: Request) -> dict[str, Any]:
        """按白名单字段修改上游。"""
        payload = await request.json()
        kwargs: dict[str, Any] = {}
        for request_name, argument_name in (
            ("alias", "alias"),
            ("base_url", "base_url"),
            ("api_key", "api_key"),
            ("enabled", "enabled"),
            ("max_concurrency", "max_concurrency"),
        ):
            if request_name in payload:
                kwargs[argument_name] = payload[request_name]
        try:
            record = store.update(upstream_id, **kwargs)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="upstream not found") from error
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if "api_key" in kwargs:
            gateway.statuses[upstream_id] = "available"
            gateway.last_errors.pop(upstream_id, None)
        gateway.refresh_scheduler()
        return _upstream_snapshot(record)

    @app.delete("/admin/upstreams/{upstream_id}")
    async def delete_upstream(upstream_id: str) -> dict[str, bool]:
        """删除指定上游和密钥文件。"""
        try:
            store.delete(upstream_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="upstream not found") from error
        gateway.statuses.pop(upstream_id, None)
        gateway.last_errors.pop(upstream_id, None)
        gateway.cooldown_until.pop(upstream_id, None)
        gateway.refresh_scheduler()
        return {"deleted": True}

    @app.get("/admin/upstreams/{upstream_id}/key")
    async def reveal_upstream_key(upstream_id: str) -> JSONResponse:
        """仅在用户主动点击眼睛按钮时返回明文 Key。"""
        try:
            api_key = store.reveal_key(upstream_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="upstream not found") from error
        return JSONResponse({"apiKey": api_key}, headers={"Cache-Control": "no-store"})

    @app.post("/admin/upstreams/{upstream_id}/refresh-models")
    async def refresh_upstream_models(upstream_id: str) -> dict[str, Any]:
        """立即从指定上游刷新模型目录。"""
        try:
            models = await gateway.refresh_models(upstream_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="upstream not found") from error
        except httpx.HTTPError as error:
            gateway.last_errors[upstream_id] = str(error)
            raise HTTPException(status_code=502, detail="model sync failed") from error
        return {"upstreamId": upstream_id, "models": models, "count": len(models)}

    @app.get("/admin/models")
    async def admin_models() -> dict[str, Any]:
        """返回模型目录和两级开关。"""
        return {"models": catalog.snapshot()}

    @app.post("/admin/models/refresh-all")
    async def refresh_all_models() -> dict[str, Any]:
        """刷新全部启用上游的模型目录。"""
        enabled_count = sum(1 for record in store.list() if record.enabled)
        errors = await gateway.refresh_all_models()
        return {
            "refreshed": enabled_count - len(errors),
            "failed": len(errors),
            "errors": errors,
            "models": catalog.snapshot(),
        }

    @app.post("/admin/models/manual", status_code=201)
    async def create_manual_model(request: Request) -> dict[str, Any]:
        """为无法自动列出模型的上游手动补充关联。"""
        payload = await request.json()
        model_id = payload.get("model_id")
        upstream_ids = payload.get("upstream_ids")
        if not isinstance(model_id, str) or not isinstance(upstream_ids, list):
            raise HTTPException(status_code=422, detail="invalid manual model")
        known_ids = {item.id for item in store.list()}
        selected = [str(item) for item in upstream_ids]
        if not selected or any(item not in known_ids for item in selected):
            raise HTTPException(status_code=422, detail="invalid upstream_ids")
        catalog.add_manual(model_id, selected)
        return {"models": catalog.snapshot()}

    @app.patch("/admin/models/{model_id}")
    async def update_model(model_id: str, request: Request) -> dict[str, Any]:
        """更新模型全局开关。"""
        payload = await request.json()
        if not isinstance(payload.get("enabled"), bool):
            raise HTTPException(status_code=422, detail="enabled must be a boolean")
        try:
            catalog.set_global_enabled(model_id, payload["enabled"])
        except KeyError as error:
            raise HTTPException(status_code=404, detail="model not found") from error
        return {"models": catalog.snapshot()}

    @app.post("/admin/models/batch")
    async def update_models_batch(request: Request) -> dict[str, Any]:
        """批量更新调用方选中的模型。"""
        payload = await request.json()
        model_ids = payload.get("model_ids")
        enabled = payload.get("enabled")
        if not isinstance(model_ids, list) or not isinstance(enabled, bool):
            raise HTTPException(status_code=422, detail="invalid batch model update")
        catalog.set_global_enabled_many([str(item) for item in model_ids], enabled)
        return {"models": catalog.snapshot()}

    @app.patch("/admin/model-sources")
    async def update_model_source_by_body(request: Request) -> dict[str, Any]:
        """通过请求体更新来源状态，完整支持含斜杠的模型 ID。"""
        payload = await request.json()
        model_id = payload.get("model_id")
        upstream_id = payload.get("upstream_id")
        enabled = payload.get("enabled")
        if (
            not isinstance(model_id, str)
            or not model_id
            or not isinstance(upstream_id, str)
            or not upstream_id
            or not isinstance(enabled, bool)
        ):
            raise HTTPException(status_code=422, detail="invalid model source update")
        try:
            catalog.set_source_enabled(model_id, upstream_id, enabled)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="model source not found") from error
        return {"models": catalog.snapshot()}

    @app.patch("/admin/models/{model_id}/sources/{upstream_id}")
    async def update_model_source(model_id: str, upstream_id: str, request: Request) -> dict[str, Any]:
        """更新模型在单个上游上的启停状态。"""
        payload = await request.json()
        if not isinstance(payload.get("enabled"), bool):
            raise HTTPException(status_code=422, detail="enabled must be a boolean")
        try:
            catalog.set_source_enabled(model_id, upstream_id, payload["enabled"])
        except KeyError as error:
            raise HTTPException(status_code=404, detail="model source not found") from error
        return {"models": catalog.snapshot()}

    @app.get("/admin/config")
    async def admin_config() -> dict[str, Any]:
        """返回不包含任何密钥明文的安全配置快照。"""
        return {
            "server": {"host": config.server.host, "port": config.server.port},
            "api": {"local_api_key_configured": bool(config.api.local_api_key)},
            "tokenhub": {
                "default_model": config.tokenhub.default_model,
                "timeout_seconds": config.tokenhub.timeout_seconds,
                "stream_idle_timeout_seconds": config.tokenhub.stream_idle_timeout_seconds,
                "model_refresh_interval_seconds": config.tokenhub.model_refresh_interval_seconds,
                "model_request_defaults": config.tokenhub.model_request_defaults,
            },
            "upstreams": {"store_path": str(config.upstreams.store_path)},
            "concurrency": {
                "global_max": config.concurrency.global_max,
                "queue_timeout_seconds": config.concurrency.queue_timeout_seconds,
            },
            "usage": {"enabled": config.usage.enabled, "path": str(config.usage.path)},
        }

    @app.patch("/admin/config")
    async def update_admin_config(request: Request) -> dict[str, Any]:
        """保存白名单配置并热更新不需要重启的运行时字段。"""
        nonlocal config
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="config patch must be an object")
        target_path = Path(config_path) if config_path is not None else config.project_root / "config.yaml"
        try:
            patch_config_file(target_path, payload)
            next_config = load_config(project_root=config.project_root, config_path=target_path)
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        restart_required = next_config.server != config.server or next_config.upstreams != config.upstreams
        config = next_config
        gateway.config = next_config
        scheduler.global_max = next_config.concurrency.global_max
        app.state.config = next_config
        return {
            "applied": not restart_required,
            "restartRequired": restart_required,
            "localApiKeyConfigured": bool(next_config.api.local_api_key),
        }

    @app.get("/admin/logs")
    async def admin_logs(limit: int = 200) -> dict[str, Any]:
        """返回最近脱敏请求日志。"""
        safe_limit = max(1, min(limit, 5000))
        entries = request_log.list(limit=safe_limit)
        return {"items": entries, "count": len(entries)}

    @app.get("/admin/dashboard")
    async def admin_dashboard(limit: int = 5000) -> dict[str, Any]:
        """返回看板聚合和近期请求。"""
        entries = request_log.list(limit=max(1, min(limit, 20000)))
        return {**summarize_requests(entries), "recentRequests": entries[:20]}

    @app.get("/v1/models")
    async def openai_models(request: Request) -> JSONResponse:
        """按请求头返回 OpenAI 或 Anthropic 模型目录。"""
        protocol = (
            Protocol.ANTHROPIC
            if request.headers.get("x-api-key") and request.headers.get("anthropic-version")
            else Protocol.OPENAI
        )
        require_client_api_key(request, protocol, config.api.local_api_key)
        models = _available_models(catalog)
        if protocol is Protocol.ANTHROPIC:
            return JSONResponse(
                {
                    "data": [
                        {"id": model_id, "type": "model", "display_name": model_id, "created_at": ""}
                        for model_id in models
                    ],
                    "has_more": False,
                    "first_id": models[0] if models else None,
                    "last_id": models[-1] if models else None,
                }
            )
        return JSONResponse(
            {
                "object": "list",
                "data": [
                    {"id": model_id, "object": "model", "created": 0, "owned_by": "tokenhub"}
                    for model_id in models
                ],
            }
        )

    @app.get("/anthropic/v1/models")
    async def anthropic_models(request: Request) -> JSONResponse:
        """为参考项目客户端保留 Anthropic 模型别名。"""
        require_client_api_key(request, Protocol.ANTHROPIC, config.api.local_api_key)
        models = _available_models(catalog)
        return JSONResponse(
            {
                "data": [
                    {"id": model_id, "type": "model", "display_name": model_id, "created_at": ""}
                    for model_id in models
                ],
                "has_more": False,
            }
        )

    @app.get("/v1beta/models")
    async def gemini_models(request: Request) -> JSONResponse:
        """返回 Gemini 原生模型目录。"""
        require_client_api_key(request, Protocol.GEMINI, config.api.local_api_key)
        return JSONResponse(
            {
                "models": [
                    {
                        "name": f"models/{model_id}",
                        "version": "1",
                        "displayName": model_id,
                        "supportedGenerationMethods": ["generateContent", "streamGenerateContent"],
                    }
                    for model_id in _available_models(catalog)
                ]
            }
        )

    async def proxy_route(request: Request, protocol: Protocol) -> Response:
        """统一执行公开模型请求认证和代理。"""
        require_client_api_key(request, protocol, config.api.local_api_key)
        return await gateway.proxy(request, protocol=protocol, path=request.url.path)

    @app.post("/v1/chat/completions")
    async def openai_chat(request: Request) -> Response:
        return await proxy_route(request, Protocol.OPENAI)

    @app.post("/v1/responses")
    async def openai_responses(request: Request) -> Response:
        return await proxy_route(request, Protocol.OPENAI)

    @app.post("/v1/messages")
    async def anthropic_messages(request: Request) -> Response:
        return await proxy_route(request, Protocol.ANTHROPIC)

    @app.post("/anthropic/v1/messages")
    async def anthropic_messages_compat(request: Request) -> Response:
        return await proxy_route(request, Protocol.ANTHROPIC)

    @app.post("/anthropic/messages")
    async def anthropic_messages_legacy(request: Request) -> Response:
        return await proxy_route(request, Protocol.ANTHROPIC)

    @app.post("/v1beta/models/{model_action}")
    async def gemini_generate(model_action: str, request: Request) -> Response:
        """代理 Gemini generateContent 与 streamGenerateContent。"""
        if ":" not in model_action or model_action.rsplit(":", 1)[1] not in {
            "generateContent",
            "streamGenerateContent",
        }:
            raise HTTPException(status_code=404, detail="Not found")
        return await proxy_route(request, Protocol.GEMINI)

    return app


def _extract_model(protocol: Protocol, path: str, body: bytes, default_model: str) -> str:
    """从协议路径或 JSON 请求体提取模型 ID。"""
    if protocol is Protocol.GEMINI:
        tail = path.split("/models/", 1)[-1]
        return tail.rsplit(":", 1)[0]
    try:
        payload = json.loads(body) if body else {}
    except json.JSONDecodeError:
        return ""
    model = payload.get("model") if isinstance(payload, dict) else None
    return str(model or default_model).strip()


def _wants_stream(protocol: Protocol, path: str, body: bytes) -> bool:
    """判断客户端是否要求流式响应。"""
    if protocol is Protocol.GEMINI:
        return path.endswith(":streamGenerateContent")
    try:
        payload = json.loads(body) if body else {}
    except json.JSONDecodeError:
        return False
    return bool(payload.get("stream")) if isinstance(payload, dict) else False


def _available_models(catalog: ModelCatalog) -> list[str]:
    """返回至少拥有一个启用来源的全局启用模型。"""
    return [
        str(item["id"])
        for item in catalog.snapshot()
        if item["enabled"] and item["enabledSourceCount"] > 0 and not item["removed"]
    ]


def _response_headers(headers: httpx.Headers) -> dict[str, str]:
    """过滤由 ASGI 服务器重新计算的响应头。"""
    blocked = {"content-length", "connection", "transfer-encoding", "content-encoding"}
    return {key: value for key, value in headers.items() if key.lower() not in blocked}


def _upstream_snapshot(
    record: UpstreamRecord,
    *,
    status: str = "available",
    current_concurrency: int = 0,
    last_error: str | None = None,
    cooldown_until: float | None = None,
) -> dict[str, Any]:
    """转换成前端使用的驼峰命名脱敏快照。"""
    return {
        "id": record.id,
        "alias": record.alias,
        "baseUrl": record.base_url,
        "maskedKey": record.masked_key,
        "enabled": record.enabled,
        "maxConcurrency": record.max_concurrency,
        "currentConcurrency": current_concurrency,
        "status": status,
        "lastError": last_error,
        "cooldownUntil": cooldown_until,
    }


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    """生成稳定的结构化错误响应。"""
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def main() -> None:
    """解析命令行参数并启动 Uvicorn。"""
    parser = argparse.ArgumentParser(description="TokenHub API Service")
    parser.add_argument("--print-config", action="store_true")
    parser.add_argument(
        "--project-root",
        help="项目根目录；默认使用当前工作目录",
    )
    parser.add_argument(
        "--config",
        help="配置文件路径；相对路径以项目根目录为基准",
    )
    args = parser.parse_args()
    project_root = Path(args.project_root or Path.cwd()).expanduser().resolve()
    config_path: Path | None = None
    if args.config:
        candidate = Path(args.config).expanduser()
        config_path = candidate.resolve() if candidate.is_absolute() else (project_root / candidate).resolve()
    config = load_config(project_root=project_root, config_path=config_path)
    if args.print_config:
        print(
            json.dumps(
                {
                    "server": {
                        "host": config.server.host,
                        "port": config.server.port,
                        "public_base_url": config.server.public_base_url,
                    },
                    "api": {"local_api_key_configured": bool(config.api.local_api_key)},
                    "upstreams": {"store_path": str(config.upstreams.store_path)},
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    print(
        format_service_banner(
            build_service_urls(config),
            status="running (foreground)",
            pid=None,
            logs_path=project_root / "logs",
        )
    )
    uvicorn.run(
        create_app(project_root=project_root, config_path=config_path),
        host=config.server.host,
        port=config.server.port,
    )


if __name__ == "__main__":
    main()
