import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { App } from "./App";


const availableModels = [
  {
    id: "gpt-5.5",
    enabled: true,
    manual: false,
    removed: false,
    sourceCount: 1,
    enabledSourceCount: 1,
    updatedAt: 1,
    sources: [{ upstreamId: "upstream-1", enabled: true, discovered: true }]
  },
  {
    id: "claude-sonnet-4",
    enabled: true,
    manual: false,
    removed: false,
    sourceCount: 1,
    enabledSourceCount: 1,
    updatedAt: 1,
    sources: [{ upstreamId: "upstream-1", enabled: true, discovered: true }]
  }
];


const availableUpstream = {
  id: "upstream-1",
  alias: "主上游",
  baseUrl: "https://api.example.com",
  maskedKey: "sk-***",
  enabled: true,
  maxConcurrency: 3,
  currentConcurrency: 0,
  status: "available",
  lastError: null,
  cooldownUntil: null
};


function installChatFetch(
  capturedBodies: Array<Record<string, unknown>> = [],
  modelItems = availableModels,
  upstreamItems: typeof availableUpstream[] = [],
  defaultModel = "gpt-5.5"
) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url === "/v1/chat/completions") {
      capturedBodies.push(JSON.parse(String(init?.body || "{}")) as Record<string, unknown>);
      return new Response(
        'data: {"choices":[{"delta":{"content":"你好，我收到了"}}]}\n\ndata: [DONE]\n\n',
        { headers: { "content-type": "text/event-stream" } }
      );
    }
    if (url.includes("/admin/upstreams")) {
      return new Response(JSON.stringify({ upstreams: upstreamItems, globalCurrentConcurrency: 0, waitingQueueSize: 0 }));
    }
    if (url.includes("/admin/models")) {
      return new Response(JSON.stringify({ models: modelItems }));
    }
    if (url.includes("/admin/dashboard")) {
      return new Response(JSON.stringify({ totalRequests: 0, successfulRequests: 0, successRate: 0, totalTokens: 0, averageDurationMs: 0, models: [], recentRequests: [] }));
    }
    if (url.includes("/admin/logs")) {
      return new Response(JSON.stringify({ items: [], count: 0 }));
    }
    if (url.includes("/admin/config")) {
      return new Response(JSON.stringify({
        server: { host: "127.0.0.1", port: 1219 },
        api: { local_api_key_configured: false },
        tokenhub: {
          default_model: defaultModel,
          timeout_seconds: 120,
          stream_idle_timeout_seconds: 300,
          model_refresh_interval_seconds: 900,
          model_request_defaults: {}
        },
        upstreams: { store_path: ".tokenhub" },
        concurrency: { global_max: null, queue_timeout_seconds: 600 },
        usage: { enabled: true, path: ".tokenhub-usage/usage.jsonl" }
      }));
    }
    return new Response(JSON.stringify({ status: "ok" }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}


afterEach(() => {
  vi.unstubAllGlobals();
});


test("控制台保留参考布局并展示 TokenHub 页面", async () => {
  // 使用完整管理接口快照，测试只关注导航和产品语义。
  installChatFetch();

  render(<App />);

  expect(await screen.findByText("TokenHub API Service")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "API Key" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "模型配置" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "上游负载" })).toBeInTheDocument();
  expect(screen.queryByText("OAuth 账号")).not.toBeInTheDocument();
});


test("发送后显示用户气泡并把流式内容写入助手气泡", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  installChatFetch(bodies);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const input = await screen.findByPlaceholderText("输入消息");
  fireEvent.change(input, { target: { value: "测试用户消息" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));

  expect(await screen.findByText("测试用户消息", { selector: ".message.user p" })).toBeInTheDocument();
  expect(await screen.findByText("你好，我收到了")).toBeInTheDocument();
  await waitFor(() => expect(bodies).toHaveLength(1));
  expect(bodies[0].messages).toEqual([{ role: "user", content: "测试用户消息" }]);
});


test("普通 Enter 直接发送消息", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  installChatFetch(bodies);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const input = await screen.findByPlaceholderText("输入消息");
  fireEvent.change(input, { target: { value: "回车发送" } });
  fireEvent.keyDown(input, { key: "Enter" });

  await waitFor(() => expect(bodies).toHaveLength(1));
  expect(await screen.findByText("回车发送", { selector: ".message.user p" })).toBeInTheDocument();
});


test("Shift加Enter只换行不发送", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  installChatFetch(bodies);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const input = await screen.findByPlaceholderText("输入消息");
  fireEvent.change(input, { target: { value: "需要换行" } });
  fireEvent.keyDown(input, { key: "Enter", shiftKey: true });

  expect(bodies).toHaveLength(0);
});


test("输入法组合期间按Enter不发送", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  installChatFetch(bodies);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const input = await screen.findByPlaceholderText("输入消息");
  fireEvent.change(input, { target: { value: "输入法选词" } });
  fireEvent.keyDown(input, { key: "Enter", isComposing: true });

  expect(bodies).toHaveLength(0);
});


test("模型输入按包含关系忽略大小写过滤下拉项", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  fireEvent.change(modelInput, { target: { value: "SON" } });

  expect(await screen.findByRole("option", { name: "claude-sonnet-4" })).toBeInTheDocument();
  expect(screen.queryByRole("option", { name: "gpt-5.5" })).not.toBeInTheDocument();

  fireEvent.change(modelInput, { target: { value: "不存在的模型" } });
  expect(await screen.findByText("没有匹配模型")).toBeInTheDocument();
});


test("模型下拉支持方向键和Enter选择", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  fireEvent.change(modelInput, { target: { value: "son" } });
  fireEvent.keyDown(modelInput, { key: "ArrowDown" });
  fireEvent.keyDown(modelInput, { key: "Enter" });

  expect(modelInput).toHaveValue("claude-sonnet-4");
  expect(screen.queryByRole("option")).not.toBeInTheDocument();
});


test("模型下拉支持点击选择", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  fireEvent.change(modelInput, { target: { value: "sonnet" } });
  fireEvent.click(await screen.findByRole("option", { name: "claude-sonnet-4" }));

  expect(modelInput).toHaveValue("claude-sonnet-4");
});


test("默认模型重新打开下拉时展示全部模型", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  fireEvent.focus(modelInput);

  expect(await screen.findByRole("option", { name: "gpt-5.5" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "claude-sonnet-4" })).toBeInTheDocument();
});


test("直接点击选择模型后重新打开仍展示全部模型", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  fireEvent.focus(modelInput);
  fireEvent.click(await screen.findByRole("option", { name: "claude-sonnet-4" }));
  fireEvent.mouseDown(document.body);
  fireEvent.focus(modelInput);

  expect(await screen.findByRole("option", { name: "gpt-5.5" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "claude-sonnet-4" })).toBeInTheDocument();
});


test("手动输入模型后关闭重开仍保留输入过滤", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  fireEvent.change(modelInput, { target: { value: "son" } });
  fireEvent.mouseDown(document.body);
  fireEvent.focus(modelInput);

  expect(modelInput).toHaveValue("son");
  expect(await screen.findByRole("option", { name: "claude-sonnet-4" })).toBeInTheDocument();
  expect(screen.queryByRole("option", { name: "gpt-5.5" })).not.toBeInTheDocument();
});


test("后续聊天请求携带完整对话历史", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  installChatFetch(bodies);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const input = await screen.findByPlaceholderText("输入消息");
  fireEvent.change(input, { target: { value: "第一问" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(bodies).toHaveLength(1));
  await screen.findByText("你好，我收到了");

  fireEvent.change(input, { target: { value: "第二问" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(bodies).toHaveLength(2));

  expect(bodies[1].messages).toEqual([
    { role: "user", content: "第一问" },
    { role: "assistant", content: "你好，我收到了" },
    { role: "user", content: "第二问" }
  ]);
});


test("自由输入的无效模型不能发送", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  installChatFetch(bodies);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  fireEvent.change(modelInput, { target: { value: "任意自由文本" } });
  fireEvent.change(screen.getByPlaceholderText("输入消息"), { target: { value: "不能发送" } });

  expect(screen.getByRole("button", { name: "发送" })).toBeDisabled();
  expect(bodies).toHaveLength(0);
});


test("新建消息清空聊天和未发送输入但保留模型", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  const messageInput = screen.getByPlaceholderText("输入消息");
  fireEvent.change(messageInput, { target: { value: "第一条消息" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("你好，我收到了");
  fireEvent.change(messageInput, { target: { value: "尚未发送的内容" } });
  fireEvent.click(screen.getByRole("button", { name: "新建消息" }));

  expect(screen.queryByText("第一条消息")).not.toBeInTheDocument();
  expect(screen.queryByText("你好，我收到了")).not.toBeInTheDocument();
  expect(messageInput).toHaveValue("");
  expect(modelInput).toHaveValue("gpt-5.5");
  expect(await screen.findByText("开始一次测试对话")).toBeInTheDocument();
});


test("流式生成期间禁用新建消息", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue("gpt-5.5"));
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => undefined)));
  fireEvent.change(screen.getByPlaceholderText("输入消息"), { target: { value: "持续生成" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));

  expect(await screen.findByRole("button", { name: "新建消息" })).toBeDisabled();
});


test("没有启用来源的默认模型不能作为有效选择", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  installChatFetch(bodies, [{ ...availableModels[0], enabledSourceCount: 0 }]);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "聊天" }));
  const modelInput = await screen.findByRole("combobox", { name: "选择模型" });
  await waitFor(() => expect(modelInput).toHaveValue(""));
  fireEvent.change(screen.getByPlaceholderText("输入消息"), { target: { value: "不能发送" } });

  expect(screen.getByRole("button", { name: "发送" })).toBeDisabled();
  expect(bodies).toHaveLength(0);
});


test("配置页在原位置进入编辑模式并可取消", async () => {
  installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "配置" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑" }));

  expect(await screen.findByRole("button", { name: "保存" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "取消" })).toBeInTheDocument();
  expect(screen.getByRole("spinbutton", { name: "请求超时" })).toHaveValue(120);

  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(await screen.findByRole("button", { name: "编辑" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存" })).not.toBeInTheDocument();
});


test("配置页保存全部白名单字段", async () => {
  const fetchMock = installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "配置" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
  fireEvent.change(screen.getByLabelText("对外访问 Key"), { target: { value: "new-service-key" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "请求超时" }), { target: { value: "180" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "流空闲超时" }), { target: { value: "400" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "模型刷新间隔" }), { target: { value: "600" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "全局并发上限" }), { target: { value: "5" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "队列等待超时" }), { target: { value: "60" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "启用 Usage 日志" }));
  fireEvent.click(screen.getByRole("button", { name: "保存" }));

  expect(await screen.findByText("配置已保存并已应用")).toBeInTheDocument();
  const patchCall = fetchMock.mock.calls.find(([input, init]) =>
    String(input) === "/admin/config" && init?.method === "PATCH"
  );
  expect(JSON.parse(String(patchCall?.[1]?.body))).toEqual({
    api: { local_api_key: "new-service-key" },
    tokenhub: {
      default_model: "gpt-5.5",
      timeout_seconds: 180,
      stream_idle_timeout_seconds: 400,
      model_refresh_interval_seconds: 600
    },
    concurrency: { global_max: 5, queue_timeout_seconds: 60 },
    usage: { enabled: false }
  });
});


test("配置页Key留空保持不变并支持明确清除", async () => {
  const fetchMock = installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "配置" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  await screen.findByText("配置已保存并已应用");
  let patchCalls = fetchMock.mock.calls.filter(([input, init]) =>
    String(input) === "/admin/config" && init?.method === "PATCH"
  );
  expect(JSON.parse(String(patchCalls[0][1]?.body))).not.toHaveProperty("api");

  fireEvent.click(screen.getByRole("button", { name: "编辑" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "清除对外访问 Key" }));
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  await waitFor(() => {
    patchCalls = fetchMock.mock.calls.filter(([input, init]) =>
      String(input) === "/admin/config" && init?.method === "PATCH"
    );
    expect(patchCalls).toHaveLength(2);
  });
  expect(JSON.parse(String(patchCalls[1][1]?.body))).toHaveProperty("api.local_api_key", "");
});


test("配置页拒绝非正整数", async () => {
  const fetchMock = installChatFetch();
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "配置" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
  fireEvent.change(screen.getByRole("spinbutton", { name: "请求超时" }), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "保存" }));

  const validationError = await screen.findByText("请求超时必须是正整数");
  const timeoutInput = screen.getByRole("spinbutton", { name: "请求超时" });
  expect(validationError.compareDocumentPosition(timeoutInput) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(fetchMock.mock.calls.some(([input, init]) => String(input) === "/admin/config" && init?.method === "PATCH")).toBe(false);
});


test("默认模型为空时仍可保存其他配置", async () => {
  const fetchMock = installChatFetch([], availableModels, [], "");
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "配置" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
  expect(screen.getByRole("combobox", { name: "默认模型" })).toHaveValue("");
  fireEvent.click(screen.getByRole("button", { name: "保存" }));

  expect(await screen.findByText("配置已保存并已应用")).toBeInTheDocument();
  const patchCall = fetchMock.mock.calls.find(([input, init]) =>
    String(input) === "/admin/config" && init?.method === "PATCH"
  );
  expect(JSON.parse(String(patchCall?.[1]?.body))).toHaveProperty("tokenhub.default_model", "");
});


test("编辑上游使用项目自有弹窗并支持Escape关闭", async () => {
  installChatFetch([], availableModels, [availableUpstream]);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "API Key" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑" }));

  const dialog = await screen.findByRole("dialog", { name: "编辑上游" });
  expect(dialog).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "上游别名" })).toHaveValue("主上游");
  fireEvent.keyDown(dialog, { key: "Escape" });
  expect(screen.queryByRole("dialog", { name: "编辑上游" })).not.toBeInTheDocument();
});


test("编辑上游在弹窗内保存完整配置", async () => {
  const fetchMock = installChatFetch([], availableModels, [availableUpstream]);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "API Key" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
  const dialog = await screen.findByRole("dialog", { name: "编辑上游" });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "上游别名" }), { target: { value: "备用上游" } });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "Base URL" }), { target: { value: "https://backup.example.com/v1" } });
  fireEvent.change(within(dialog).getByRole("spinbutton", { name: "并发上限" }), { target: { value: "8" } });
  fireEvent.click(screen.getByRole("button", { name: "保存上游" }));

  await waitFor(() => expect(screen.queryByRole("dialog", { name: "编辑上游" })).not.toBeInTheDocument());
  const patchCall = fetchMock.mock.calls.find(([input, init]) =>
    String(input) === "/admin/upstreams/upstream-1" && init?.method === "PATCH"
  );
  expect(JSON.parse(String(patchCall?.[1]?.body))).toEqual({
    alias: "备用上游",
    base_url: "https://backup.example.com/v1",
    max_concurrency: 8
  });
});


test("替换Key使用项目自有弹窗并提交新Key", async () => {
  const fetchMock = installChatFetch([], availableModels, [availableUpstream]);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "API Key" }));
  fireEvent.click(await screen.findByRole("button", { name: "替换 Key" }));
  expect(await screen.findByRole("dialog", { name: "替换 API Key" })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("新的 API Key"), { target: { value: "sk-new-secret" } });
  fireEvent.click(screen.getByRole("button", { name: "保存 Key" }));

  await waitFor(() => expect(screen.queryByRole("dialog", { name: "替换 API Key" })).not.toBeInTheDocument());
  const patchCall = fetchMock.mock.calls.find(([input, init]) =>
    String(input) === "/admin/upstreams/upstream-1" && init?.method === "PATCH"
  );
  expect(JSON.parse(String(patchCall?.[1]?.body))).toEqual({ api_key: "sk-new-secret" });
});


test("删除上游需要在自有确认弹窗中二次确认", async () => {
  const fetchMock = installChatFetch([], availableModels, [availableUpstream]);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "API Key" }));
  fireEvent.click(await screen.findByRole("button", { name: "删除" }));
  expect(await screen.findByRole("dialog", { name: "删除上游" })).toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([input, init]) => String(input) === "/admin/upstreams/upstream-1" && init?.method === "DELETE")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));

  await waitFor(() => expect(fetchMock.mock.calls.some(([input, init]) =>
    String(input) === "/admin/upstreams/upstream-1" && init?.method === "DELETE"
  )).toBe(true));
});


test("批量禁用模型需要在自有确认弹窗中二次确认", async () => {
  const fetchMock = installChatFetch([], availableModels, [availableUpstream]);
  render(<App />);

  fireEvent.click(await screen.findByRole("button", { name: "模型配置" }));
  fireEvent.click(await screen.findByRole("checkbox", { name: "选择模型 gpt-5.5" }));
  fireEvent.click(screen.getByRole("button", { name: "批量禁用" }));
  expect(await screen.findByRole("dialog", { name: "批量禁用模型" })).toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([input, init]) => String(input) === "/admin/models/batch" && init?.method === "POST")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "确认禁用" }));

  await waitFor(() => expect(fetchMock.mock.calls.some(([input, init]) =>
    String(input) === "/admin/models/batch" && init?.method === "POST"
  )).toBe(true));
  const batchCall = fetchMock.mock.calls.find(([input, init]) =>
    String(input) === "/admin/models/batch" && init?.method === "POST"
  );
  expect(JSON.parse(String(batchCall?.[1]?.body))).toEqual({ model_ids: ["gpt-5.5"], enabled: false });
});
