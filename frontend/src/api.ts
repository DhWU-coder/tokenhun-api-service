import type {
  Dashboard,
  ModelItem,
  RequestLogItem,
  SafeConfig,
  Upstream,
  UpstreamSnapshot
} from "./types";


async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  // 所有管理请求只在本机发出，错误正文用于控制台提示。
  const response = await fetch(url, init);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || "HTTP " + response.status);
  }
  return response.json() as Promise<T>;
}


export function getHealth(): Promise<Record<string, unknown>> {
  return requestJson("/admin/health");
}


export function getDashboard(): Promise<Dashboard> {
  return requestJson("/admin/dashboard");
}


export async function getLogs(): Promise<RequestLogItem[]> {
  const result = await requestJson<{ items: RequestLogItem[] }>("/admin/logs?limit=1000");
  return result.items;
}


export function getConfig(): Promise<SafeConfig> {
  return requestJson("/admin/config");
}


export function updateConfig(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return requestJson("/admin/config", {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload)
  });
}


export function getUpstreams(): Promise<UpstreamSnapshot> {
  return requestJson("/admin/upstreams");
}


export function createUpstream(payload: {
  alias: string;
  base_url: string;
  api_key: string;
  max_concurrency: number | null;
}): Promise<Upstream> {
  return requestJson("/admin/upstreams", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload)
  });
}


export function updateUpstream(id: string, payload: Record<string, unknown>): Promise<Upstream> {
  return requestJson("/admin/upstreams/" + encodeURIComponent(id), {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload)
  });
}


export function deleteUpstream(id: string): Promise<{ deleted: boolean }> {
  return requestJson("/admin/upstreams/" + encodeURIComponent(id), { method: "DELETE" });
}


export async function revealUpstreamKey(id: string): Promise<string> {
  const result = await requestJson<{ apiKey: string }>(
    "/admin/upstreams/" + encodeURIComponent(id) + "/key",
    { cache: "no-store" }
  );
  return result.apiKey;
}


export function refreshUpstreamModels(id: string): Promise<{ count: number; models: string[] }> {
  return requestJson("/admin/upstreams/" + encodeURIComponent(id) + "/refresh-models", {
    method: "POST"
  });
}


export function refreshAllModels(): Promise<{ refreshed: number; failed: number; models: ModelItem[] }> {
  return requestJson("/admin/models/refresh-all", { method: "POST" });
}


export async function getModels(): Promise<ModelItem[]> {
  const result = await requestJson<{ models: ModelItem[] }>("/admin/models");
  return result.models;
}


export async function createManualModel(modelId: string, upstreamIds: string[]): Promise<ModelItem[]> {
  const result = await requestJson<{ models: ModelItem[] }>("/admin/models/manual", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ model_id: modelId, upstream_ids: upstreamIds })
  });
  return result.models;
}


export async function updateModel(id: string, enabled: boolean): Promise<ModelItem[]> {
  const result = await requestJson<{ models: ModelItem[] }>(
    "/admin/models/" + encodeURIComponent(id),
    {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ enabled })
    }
  );
  return result.models;
}


export async function updateModelSource(
  modelId: string,
  upstreamId: string,
  enabled: boolean
): Promise<ModelItem[]> {
  const result = await requestJson<{ models: ModelItem[] }>(
    "/admin/models/" + encodeURIComponent(modelId) + "/sources/" + encodeURIComponent(upstreamId),
    {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ enabled })
    }
  );
  return result.models;
}


export async function updateModelsBatch(modelIds: string[], enabled: boolean): Promise<ModelItem[]> {
  const result = await requestJson<{ models: ModelItem[] }>("/admin/models/batch", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ model_ids: modelIds, enabled })
  });
  return result.models;
}
