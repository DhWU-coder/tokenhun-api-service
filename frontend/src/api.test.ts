import { afterEach, expect, test, vi } from "vitest";

import { revealUpstreamKey, updateModelsBatch } from "./api";


afterEach(() => {
  vi.unstubAllGlobals();
});


test("明文 Key 使用独立管理接口按需读取", async () => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ apiKey: "secret" })));
  vi.stubGlobal("fetch", fetchMock);

  await expect(revealUpstreamKey("up-1")).resolves.toBe("secret");
  expect(fetchMock).toHaveBeenCalledWith(
    "/admin/upstreams/up-1/key",
    expect.objectContaining({ cache: "no-store" })
  );
});


test("批量模型接口只提交选中的模型", async () => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ models: [] })));
  vi.stubGlobal("fetch", fetchMock);

  await updateModelsBatch(["a", "c"], false);

  expect(fetchMock).toHaveBeenCalledWith(
    "/admin/models/batch",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ model_ids: ["a", "c"], enabled: false })
    })
  );
});
