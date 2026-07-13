import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Eye,
  EyeOff,
  Gauge,
  KeyRound,
  MessageSquare,
  Moon,
  Plus,
  RefreshCw,
  Search,
  Settings,
  SlidersHorizontal,
  Sun,
  Trash2,
  Users
} from "lucide-react";

import {
  createManualModel,
  createUpstream,
  deleteUpstream,
  getConfig,
  getDashboard,
  getLogs,
  getModels,
  getUpstreams,
  refreshUpstreamModels,
  refreshAllModels,
  revealUpstreamKey,
  updateModel,
  updateModelsBatch,
  updateModelSource,
  updateConfig,
  updateUpstream
} from "./api";
import { ModelCombobox } from "./ModelCombobox";
import { ConfirmDialog, Dialog } from "./Dialog";
import type {
  ChatMessage,
  Dashboard,
  ModelItem,
  RequestLogItem,
  SafeConfig,
  Tab,
  UpstreamSnapshot
} from "./types";


const emptyDashboard: Dashboard = {
  totalRequests: 0,
  successfulRequests: 0,
  failedRequests: 0,
  successRate: 0,
  totalTokens: 0,
  averageDurationMs: 0,
  models: [],
  recentRequests: []
};


const emptyUpstreams: UpstreamSnapshot = {
  upstreams: [],
  globalCurrentConcurrency: 0,
  globalMaxConcurrency: null,
  waitingQueueSize: 0
};


const navItems: Array<{ tab: Tab; label: string; icon: typeof Activity }> = [
  { tab: "dashboard", label: "看板", icon: BarChart3 },
  { tab: "chat", label: "聊天", icon: MessageSquare },
  { tab: "logs", label: "请求日志", icon: Activity },
  { tab: "config", label: "配置", icon: Settings },
  { tab: "models", label: "模型配置", icon: SlidersHorizontal },
  { tab: "status", label: "上游状态", icon: Gauge },
  { tab: "upstreams", label: "API Key", icon: Users },
  { tab: "load", label: "上游负载", icon: Activity }
];


interface ConfigEditorState {
  localApiKey: string;
  clearLocalApiKey: boolean;
  defaultModel: string;
  timeoutSeconds: string;
  streamIdleTimeoutSeconds: string;
  modelRefreshIntervalSeconds: string;
  globalMax: string;
  queueTimeoutSeconds: string;
  usageEnabled: boolean;
  error: string;
}


interface UpstreamEditorState {
  id: string;
  alias: string;
  baseUrl: string;
  maxConcurrency: string;
  saving: boolean;
  error: string;
}


interface KeyEditorState {
  id: string;
  alias: string;
  apiKey: string;
  saving: boolean;
  error: string;
}


type ConfirmState = {
  kind: "delete-upstream";
  id: string;
  alias: string;
  busy: boolean;
  error: string;
} | {
  kind: "batch-models";
  ids: string[];
  enabled: boolean;
  busy: boolean;
  error: string;
};


function createConfigEditor(config: SafeConfig): ConfigEditorState {
  return {
    localApiKey: "",
    clearLocalApiKey: false,
    defaultModel: config.tokenhub.default_model,
    timeoutSeconds: String(config.tokenhub.timeout_seconds),
    streamIdleTimeoutSeconds: String(config.tokenhub.stream_idle_timeout_seconds),
    modelRefreshIntervalSeconds: String(config.tokenhub.model_refresh_interval_seconds),
    globalMax: config.concurrency.global_max == null ? "" : String(config.concurrency.global_max),
    queueTimeoutSeconds: String(config.concurrency.queue_timeout_seconds),
    usageEnabled: config.usage.enabled,
    error: ""
  };
}


function positiveInteger(value: string, label: string): number {
  const numberValue = Number(value);
  if (!/^\d+$/.test(value) || numberValue <= 0) {
    throw new Error(label + "必须是正整数");
  }
  return numberValue;
}


let chatMessageSequence = 0;


function createChatMessage(role: ChatMessage["role"], content: string): ChatMessage {
  // 单页会话内的递增 ID 足以稳定定位对应的流式消息。
  chatMessageSequence += 1;
  return { id: role + "-" + chatMessageSequence, role, content };
}


export function App() {
  const [activeTab, setActiveTab] = useState<Tab>("dashboard");
  const [theme, setTheme] = useState<"light" | "dark">("dark");
  const [apiKey, setApiKey] = useState(() => sessionStorage.getItem("tokenhub-api-key") || "");
  const [dashboard, setDashboard] = useState<Dashboard>(emptyDashboard);
  const [upstreams, setUpstreams] = useState<UpstreamSnapshot>(emptyUpstreams);
  const [models, setModels] = useState<ModelItem[]>([]);
  const [logs, setLogs] = useState<RequestLogItem[]>([]);
  const [config, setConfig] = useState<SafeConfig | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [visibleKeys, setVisibleKeys] = useState<Record<string, string>>({});
  const [modelSearch, setModelSearch] = useState("");
  const [selectedModels, setSelectedModels] = useState<Set<string>>(new Set());
  const [newUpstream, setNewUpstream] = useState({
    alias: "",
    baseUrl: "",
    apiKey: "",
    maxConcurrency: ""
  });
  const [chatInput, setChatInput] = useState("");
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [chatModel, setChatModel] = useState("");
  const [chatSending, setChatSending] = useState(false);
  const [manualModelId, setManualModelId] = useState("");
  const [manualUpstreamId, setManualUpstreamId] = useState("");
  const [configEditor, setConfigEditor] = useState<ConfigEditorState | null>(null);
  const [configSavedNote, setConfigSavedNote] = useState("");
  const [upstreamEditor, setUpstreamEditor] = useState<UpstreamEditorState | null>(null);
  const [keyEditor, setKeyEditor] = useState<KeyEditorState | null>(null);
  const [confirmState, setConfirmState] = useState<ConfirmState | null>(null);
  const chatStreamRef = useRef<HTMLDivElement>(null);

  const run = useCallback(async (operation: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await operation();
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : String(nextError));
    } finally {
      setBusy(false);
    }
  }, []);

  const loadAll = useCallback(async () => {
    const [nextDashboard, nextUpstreams, nextModels, nextLogs, nextConfig] = await Promise.all([
      getDashboard(),
      getUpstreams(),
      getModels(),
      getLogs(),
      getConfig()
    ]);
    setDashboard(nextDashboard);
    setUpstreams(nextUpstreams);
    setModels(nextModels);
    setLogs(nextLogs);
    setConfig(nextConfig);
    const availableModelIds = nextModels
      .filter((item) => item.enabled && item.enabledSourceCount > 0)
      .map((item) => item.id);
    setChatModel((current) => {
      if (availableModelIds.includes(current)) return current;
      if (availableModelIds.includes(nextConfig.tokenhub.default_model)) {
        return nextConfig.tokenhub.default_model;
      }
      return availableModelIds[0] || "";
    });
  }, []);

  useEffect(() => {
    void run(loadAll);
  }, [loadAll, run]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    sessionStorage.setItem("tokenhub-api-key", apiKey);
  }, [apiKey]);

  useEffect(() => {
    // 页面失焦时立即清除内存中的明文 Key。
    const hideKeys = () => setVisibleKeys({});
    window.addEventListener("blur", hideKeys);
    return () => window.removeEventListener("blur", hideKeys);
  }, []);

  useEffect(() => {
    // 离开 Key 页面时不保留任何明文。
    if (activeTab !== "upstreams") setVisibleKeys({});
  }, [activeTab]);

  useEffect(() => {
    if (activeTab !== "load") return;
    const timer = window.setInterval(() => {
      void getUpstreams().then(setUpstreams).catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [activeTab]);

  useEffect(() => {
    // 新消息和流式增量到达时把视图保持在最新内容处。
    if (chatStreamRef.current) {
      chatStreamRef.current.scrollTop = chatStreamRef.current.scrollHeight;
    }
  }, [chatMessages]);

  const filteredModels = useMemo(() => {
    const query = modelSearch.trim().toLowerCase();
    return models.filter((item) => !query || item.id.toLowerCase().includes(query));
  }, [modelSearch, models]);

  const availableChatModels = useMemo(
    () => models.filter((item) => item.enabled && item.enabledSourceCount > 0).map((item) => item.id),
    [models]
  );

  const upstreamNames = useMemo(
    () => Object.fromEntries(upstreams.upstreams.map((item) => [item.id, item.alias])),
    [upstreams]
  );

  const switchTab = (tab: Tab) => {
    setActiveTab(tab);
    if (tab === "dashboard" || tab === "logs" || tab === "models" || tab === "upstreams") {
      void run(loadAll);
    }
  };

  const submitUpstream = () => void run(async () => {
    await createUpstream({
      alias: newUpstream.alias,
      base_url: newUpstream.baseUrl,
      api_key: newUpstream.apiKey,
      max_concurrency: newUpstream.maxConcurrency ? Number(newUpstream.maxConcurrency) : null
    });
    setNewUpstream({ alias: "", baseUrl: "", apiKey: "", maxConcurrency: "" });
    setUpstreams(await getUpstreams());
  });

  const editUpstream = (id: string) => {
    const current = upstreams.upstreams.find((item) => item.id === id);
    if (!current) return;
    setUpstreamEditor({
      id,
      alias: current.alias,
      baseUrl: current.baseUrl,
      maxConcurrency: current.maxConcurrency == null ? "" : String(current.maxConcurrency),
      saving: false,
      error: ""
    });
  };

  const saveUpstreamEditor = async () => {
    if (!upstreamEditor) return;
    const alias = upstreamEditor.alias.trim();
    const baseUrl = upstreamEditor.baseUrl.trim();
    try {
      if (!alias) throw new Error("上游别名不能为空");
      if (!baseUrl) throw new Error("Base URL 不能为空");
      const maxConcurrency = upstreamEditor.maxConcurrency
        ? positiveInteger(upstreamEditor.maxConcurrency, "并发上限")
        : null;
      setUpstreamEditor({ ...upstreamEditor, saving: true, error: "" });
      await updateUpstream(upstreamEditor.id, {
        alias,
        base_url: baseUrl,
        max_concurrency: maxConcurrency
      });
      setUpstreams(await getUpstreams());
      setUpstreamEditor(null);
    } catch (nextError) {
      const message = nextError instanceof Error ? nextError.message : String(nextError);
      setUpstreamEditor((current) => current ? { ...current, saving: false, error: message } : current);
    }
  };

  const replaceKey = (id: string) => {
    const current = upstreams.upstreams.find((item) => item.id === id);
    if (!current) return;
    setKeyEditor({ id, alias: current.alias, apiKey: "", saving: false, error: "" });
  };

  const saveKeyEditor = async () => {
    if (!keyEditor) return;
    const apiKeyValue = keyEditor.apiKey.trim();
    try {
      if (!apiKeyValue) throw new Error("新的 API Key 不能为空");
      setKeyEditor({ ...keyEditor, saving: true, error: "" });
      await updateUpstream(keyEditor.id, { api_key: apiKeyValue });
      setVisibleKeys({});
      setUpstreams(await getUpstreams());
      setKeyEditor(null);
    } catch (nextError) {
      const message = nextError instanceof Error ? nextError.message : String(nextError);
      setKeyEditor((current) => current ? { ...current, saving: false, error: message } : current);
    }
  };

  const toggleKeyVisibility = (id: string) => void run(async () => {
    if (visibleKeys[id]) {
      setVisibleKeys((current) => {
        const next = { ...current };
        delete next[id];
        return next;
      });
      return;
    }
    const value = await revealUpstreamKey(id);
    setVisibleKeys((current) => ({ ...current, [id]: value }));
  });

  const batchModels = (enabled: boolean) => {
    const ids = Array.from(selectedModels);
    if (!ids.length) return;
    setConfirmState({ kind: "batch-models", ids, enabled, busy: false, error: "" });
  };

  const confirmPendingAction = async () => {
    if (!confirmState) return;
    setConfirmState({ ...confirmState, busy: true, error: "" });
    try {
      if (confirmState.kind === "batch-models") {
        setModels(await updateModelsBatch(confirmState.ids, confirmState.enabled));
        setSelectedModels(new Set());
      } else {
        await deleteUpstream(confirmState.id);
        setUpstreams(await getUpstreams());
      }
      setConfirmState(null);
    } catch (nextError) {
      const message = nextError instanceof Error ? nextError.message : String(nextError);
      setConfirmState((current) => current ? { ...current, busy: false, error: message } : current);
    }
  };

  const beginConfigEdit = () => {
    if (!config) return;
    setConfigSavedNote("");
    setConfigEditor(createConfigEditor(config));
  };

  const saveConfigEditor = async () => {
    if (!configEditor) return;
    try {
      const timeoutSeconds = positiveInteger(configEditor.timeoutSeconds, "请求超时");
      const streamIdleTimeoutSeconds = positiveInteger(configEditor.streamIdleTimeoutSeconds, "流空闲超时");
      const modelRefreshIntervalSeconds = positiveInteger(configEditor.modelRefreshIntervalSeconds, "模型刷新间隔");
      const queueTimeoutSeconds = positiveInteger(configEditor.queueTimeoutSeconds, "队列等待超时");
      const globalMax = configEditor.globalMax
        ? positiveInteger(configEditor.globalMax, "全局并发上限")
        : null;
      const payload: Record<string, unknown> = {
        tokenhub: {
          default_model: configEditor.defaultModel,
          timeout_seconds: timeoutSeconds,
          stream_idle_timeout_seconds: streamIdleTimeoutSeconds,
          model_refresh_interval_seconds: modelRefreshIntervalSeconds
        },
        concurrency: {
          global_max: globalMax,
          queue_timeout_seconds: queueTimeoutSeconds
        },
        usage: { enabled: configEditor.usageEnabled }
      };
      if (configEditor.clearLocalApiKey) {
        payload.api = { local_api_key: "" };
      } else if (configEditor.localApiKey.trim()) {
        payload.api = { local_api_key: configEditor.localApiKey.trim() };
      }
      setBusy(true);
      await updateConfig(payload);
      setConfig(await getConfig());
      setConfigEditor(null);
      setConfigSavedNote("配置已保存并已应用");
    } catch (nextError) {
      const message = nextError instanceof Error ? nextError.message : String(nextError);
      setConfigEditor((current) => current ? { ...current, error: message } : current);
    } finally {
      setBusy(false);
    }
  };

  const addManualModel = () => void run(async () => {
    if (!manualModelId.trim() || !manualUpstreamId) return;
    setModels(await createManualModel(manualModelId.trim(), [manualUpstreamId]));
    setManualModelId("");
  });

  const startNewChat = () => {
    if (chatSending) return;
    setChatMessages([]);
    setChatInput("");
    setError("");
  };

  const sendChat = async () => {
    const text = chatInput.trim();
    if (!text || !chatModel || chatSending) return;
    const userMessage = createChatMessage("user", text);
    const assistantMessage = createChatMessage("assistant", "");
    const requestMessages = [...chatMessages, userMessage];
    setChatMessages((current) => [...current, userMessage, assistantMessage]);
    setChatInput("");
    setChatSending(true);
    setError("");
    try {
      const response = await fetch("/v1/chat/completions", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          ...(apiKey ? { authorization: "Bearer " + apiKey } : {})
        },
        body: JSON.stringify({
          model: chatModel,
          stream: true,
          messages: requestMessages.map((message) => ({
            role: message.role,
            content: message.content
          }))
        })
      });
      if (!response.ok) throw new Error(await response.text());
      if (!response.body) {
        const content = await response.text();
        setChatMessages((current) => current.map((message) =>
          message.id === assistantMessage.id ? { ...message, content } : message
        ));
        return;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const result = await reader.read();
        if (result.done) break;
        buffer += decoder.decode(result.value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        for (const line of lines) {
          if (!line.startsWith("data:")) continue;
          const data = line.slice(5).trim();
          if (!data || data === "[DONE]") continue;
          try {
            const event = JSON.parse(data);
            const delta = event.choices?.[0]?.delta?.content;
            if (typeof delta === "string") {
              setChatMessages((current) => current.map((message) =>
                message.id === assistantMessage.id
                  ? { ...message, content: message.content + delta }
                  : message
              ));
            }
          } catch {
            // 非 JSON SSE 行保持透明，不中断后续事件解析。
          }
        }
      }
    } catch (nextError) {
      const message = nextError instanceof Error ? nextError.message : String(nextError);
      setError(message);
      setChatMessages((current) => current.map((item) =>
        item.id === assistantMessage.id
          ? { ...item, content: "请求失败：" + message }
          : item
      ));
    } finally {
      setChatSending(false);
    }
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-block">
          <div className="brand-mark">T</div>
          <div>
            <h1>TokenHub API Service</h1>
            <p>{window.location.host || "127.0.0.1:1219"}</p>
          </div>
          <button
            className="theme-toggle"
            aria-label={theme === "dark" ? "切换到浅色模式" : "切换到深色模式"}
            onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
          >
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
          </button>
        </div>

        <div className={"runtime-summary " + (error ? "attention" : "ok")}>
          <span className="runtime-summary-label">服务状态</span>
          <strong>{error ? "需要检查" : "运行正常"}</strong>
          <small>
            {upstreams.upstreams.filter((item) => item.enabled && item.status === "available").length}
            /{upstreams.upstreams.length} 个上游可调度
          </small>
        </div>

        <nav className="nav-tabs" aria-label="主导航">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.tab}
                className={activeTab === item.tab ? "active" : ""}
                onClick={() => switchTab(item.tab)}
              >
                <Icon size={18} />
                {item.label}
              </button>
            );
          })}
        </nav>

        <label className="api-key-field">
          <span><KeyRound size={15} />访问密钥</span>
          <input
            type="password"
            value={apiKey}
            onChange={(event) => setApiKey(event.target.value)}
            placeholder="Bearer token"
          />
        </label>
      </aside>

      <main className="workspace">
        {error ? <div className="banner error"><AlertTriangle size={18} />{error}</div> : null}
        {busy ? <div className="loading-line">正在处理…</div> : null}

        {activeTab === "dashboard" ? (
          <section className="usage-dashboard" aria-label="数据看板">
            <header className="usage-topbar">
              <div><h2>TokenHub API Service Usage</h2><p>多协议请求与 Token 使用概览</p></div>
              <button className="secondary-button" onClick={() => void run(loadAll)}><RefreshCw size={16} />刷新</button>
            </header>
            <div className="usage-metrics">
              <Metric label="总请求" value={dashboard.totalRequests} />
              <Metric label="成功率" value={dashboard.successRate + "%"} />
              <Metric label="Token" value={dashboard.totalTokens} />
              <Metric label="平均耗时" value={dashboard.averageDurationMs + " ms"} />
            </div>
            <div className="usage-main-grid">
              <section className="usage-panel">
                <div className="usage-panel-heading"><h3>模型请求分布</h3><span>动态模型目录</span></div>
                {dashboard.models.length ? dashboard.models.map((item) => (
                  <div className="distribution-row" key={item.model}><strong>{item.model}</strong><span>{item.requests} 次</span></div>
                )) : <Empty title="暂无请求数据" text="调用任一模型后，这里会显示聚合统计。" />}
              </section>
              <section className="usage-panel">
                <div className="usage-panel-heading"><h3>运行摘要</h3><span>实时状态</span></div>
                <div className="usage-status-grid">
                  <span>上游总数<strong>{upstreams.upstreams.length}</strong></span>
                  <span>启用模型<strong>{models.filter((item) => item.enabled).length}</strong></span>
                  <span>当前并发<strong>{upstreams.globalCurrentConcurrency}</strong></span>
                  <span>等待队列<strong>{upstreams.waitingQueueSize}</strong></span>
                </div>
              </section>
            </div>
          </section>
        ) : null}

        {activeTab === "chat" ? (
          <section className="chat-layout">
            <div className="toolbar">
              <div><h2>聊天</h2><p>通过 OpenAI Chat Completions 流式验证上游。</p></div>
              <button className="secondary-button" disabled={chatSending} onClick={startNewChat}><Plus size={16} />新建消息</button>
            </div>
            <div className="chat-stream" ref={chatStreamRef}>
              {chatMessages.length ? chatMessages.map((message) => (
                <article className={"message " + message.role} key={message.id}>
                  <div className="message-role">{message.role === "user" ? "你" : "assistant"}</div>
                  <p>{message.content || (message.role === "assistant" ? "正在生成…" : "")}</p>
                </article>
              )) : <Empty title="开始一次测试对话" text="选择动态模型并输入消息。" />}
            </div>
            <div className="composer">
              <ModelCombobox
                options={availableChatModels}
                value={chatModel}
                onChange={setChatModel}
                disabled={chatSending}
              />
              <textarea
                value={chatInput}
                onChange={(event) => setChatInput(event.target.value)}
                onKeyDown={(event) => {
                  // 中文等输入法确认候选词时不能误触发发送。
                  if (event.nativeEvent.isComposing) return;
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void sendChat();
                  }
                }}
                placeholder="输入消息"
              />
              <div className="composer-actions"><button className="primary-button" disabled={chatSending || !chatInput.trim() || !chatModel} onClick={() => void sendChat()}>{chatSending ? "发送中…" : "发送"}</button></div>
            </div>
          </section>
        ) : null}

        {activeTab === "logs" ? (
          <section className="panel">
            <div className="toolbar"><div><h2>请求日志</h2><p>查看协议、状态、耗时和脱敏错误。</p></div><button className="secondary-button" onClick={() => void run(async () => setLogs(await getLogs()))}><RefreshCw size={16} />刷新</button></div>
            <div className="request-table" role="table">
              <div className="request-row request-header" role="row"><span>时间</span><span>接口</span><span>状态</span><span>耗时</span><span>模型</span></div>
              {logs.map((item, index) => (
                <div className="request-row" role="row" key={item.id || index}>
                  <span>{item.timestamp ? new Date(item.timestamp * 1000).toLocaleString() : "-"}</span>
                  <span>{item.endpoint || "-"}</span>
                  <span className={"status-badge " + ((item.status || 0) < 400 ? "ok" : "warning")}>{item.status || "-"}</span>
                  <span>{item.durationMs ?? "-"} ms</span>
                  <span>{item.model || "-"}</span>
                </div>
              ))}
            </div>
            {!logs.length ? <Empty title="暂无请求日志" text="成功或失败的模型请求会显示在这里。" /> : null}
          </section>
        ) : null}

        {activeTab === "config" ? (
          <section className="panel">
            <div className="toolbar">
              <div><h2>配置</h2><p>全局服务与私有数据目录的安全快照。</p></div>
              {configEditor ? (
                <div className="toolbar-actions">
                  <button className="secondary-button" onClick={() => setConfigEditor(null)}>取消</button>
                  <button className="primary-button" disabled={busy} onClick={() => void saveConfigEditor()}>{busy ? "保存中…" : "保存"}</button>
                </div>
              ) : <button className="primary-button" onClick={beginConfigEdit}>编辑</button>}
            </div>
            {configSavedNote ? <div className="config-save-note">{configSavedNote}</div> : null}
            {configEditor?.error ? <div className="field-error config-editor-error">{configEditor.error}</div> : null}
            {config && configEditor ? <div className="config-grid config-editor-grid">
              <label><span>对外访问 Key</span><input aria-label="对外访问 Key" type="password" value={configEditor.localApiKey} disabled={configEditor.clearLocalApiKey} onChange={(event) => setConfigEditor({ ...configEditor, localApiKey: event.target.value, error: "" })} placeholder={config.api.local_api_key_configured ? "留空保持当前 Key" : "输入新的访问 Key"} /></label>
              <label className="config-checkbox"><input aria-label="清除对外访问 Key" type="checkbox" checked={configEditor.clearLocalApiKey} onChange={(event) => setConfigEditor({ ...configEditor, clearLocalApiKey: event.target.checked, localApiKey: "", error: "" })} /><span>清除已配置 Key</span></label>
              <label><span>默认模型</span><ModelCombobox ariaLabel="默认模型" options={availableChatModels} value={configEditor.defaultModel} onChange={(value) => setConfigEditor({ ...configEditor, defaultModel: value, error: "" })} /></label>
              <label><span>请求超时</span><input aria-label="请求超时" type="number" min="1" value={configEditor.timeoutSeconds} onChange={(event) => setConfigEditor({ ...configEditor, timeoutSeconds: event.target.value, error: "" })} /></label>
              <label><span>流空闲超时</span><input aria-label="流空闲超时" type="number" min="1" value={configEditor.streamIdleTimeoutSeconds} onChange={(event) => setConfigEditor({ ...configEditor, streamIdleTimeoutSeconds: event.target.value, error: "" })} /></label>
              <label><span>模型刷新间隔</span><input aria-label="模型刷新间隔" type="number" min="1" value={configEditor.modelRefreshIntervalSeconds} onChange={(event) => setConfigEditor({ ...configEditor, modelRefreshIntervalSeconds: event.target.value, error: "" })} /></label>
              <label><span>全局并发上限</span><input aria-label="全局并发上限" type="number" min="1" value={configEditor.globalMax} onChange={(event) => setConfigEditor({ ...configEditor, globalMax: event.target.value, error: "" })} placeholder="不限制" /></label>
              <label><span>队列等待超时</span><input aria-label="队列等待超时" type="number" min="1" value={configEditor.queueTimeoutSeconds} onChange={(event) => setConfigEditor({ ...configEditor, queueTimeoutSeconds: event.target.value, error: "" })} /></label>
              <label className="config-checkbox"><input aria-label="启用 Usage 日志" type="checkbox" checked={configEditor.usageEnabled} onChange={(event) => setConfigEditor({ ...configEditor, usageEnabled: event.target.checked, error: "" })} /><span>启用 Usage 日志</span></label>
              <label><span>监听地址</span><input readOnly value={config.server.host} /><small>请修改配置文件；变更后需要重启。</small></label>
              <label><span>端口</span><input readOnly value={config.server.port} /><small>请修改配置文件；变更后需要重启。</small></label>
              <label><span>上游私有目录</span><input readOnly value={config.upstreams.store_path} /><small>仅支持通过配置文件调整。</small></label>
              <label><span>Usage 日志路径</span><input readOnly value={config.usage.path} /><small>仅支持通过配置文件调整。</small></label>
            </div> : config ? <div className="config-grid">
              <label><span>监听地址</span><input readOnly value={config.server.host} /></label>
              <label><span>端口</span><input readOnly value={config.server.port} /></label>
              <label><span>对外访问 Key</span><input readOnly value={config.api.local_api_key_configured ? "已配置" : "未配置"} /></label>
              <label><span>默认模型</span><input readOnly value={config.tokenhub.default_model || "未配置"} /></label>
              <label><span>请求超时</span><input readOnly value={config.tokenhub.timeout_seconds + " 秒"} /></label>
              <label><span>流空闲超时</span><input readOnly value={config.tokenhub.stream_idle_timeout_seconds + " 秒"} /></label>
              <label><span>上游私有目录</span><input readOnly value={config.upstreams.store_path} /></label>
              <label><span>Usage 日志</span><input readOnly value={config.usage.enabled ? config.usage.path : "已关闭"} /></label>
            </div> : <Empty title="正在读取配置" text="配置中不会返回任何密钥明文。" />}
          </section>
        ) : null}

        {activeTab === "models" ? (
          <section className="panel">
            <div className="toolbar">
              <div><h2>模型配置</h2><p>搜索并管理全局和上游级模型状态。</p></div>
              <div className="toolbar-actions">
                <button className="secondary-button" onClick={() => void run(async () => setModels((await refreshAllModels()).models))}><RefreshCw size={15} />刷新全部模型</button>
                <button className="secondary-button" onClick={() => batchModels(true)}>批量启用</button>
                <button className="secondary-button" onClick={() => batchModels(false)}>批量禁用</button>
              </div>
            </div>
            <div className="config-grid manual-model-form">
              <label><span>手动模型 ID</span><input value={manualModelId} onChange={(event) => setManualModelId(event.target.value)} placeholder="不支持自动发现时使用" /></label>
              <label><span>所属上游</span><select value={manualUpstreamId} onChange={(event) => setManualUpstreamId(event.target.value)}><option value="">选择上游</option>{upstreams.upstreams.map((item) => <option value={item.id} key={item.id}>{item.alias}</option>)}</select></label>
              <button className="secondary-button" onClick={addManualModel}>添加手动模型</button>
            </div>
            <label className="search-field"><Search size={16} /><input aria-label="搜索模型" value={modelSearch} onChange={(event) => setModelSearch(event.target.value)} placeholder="搜索模型" /></label>
            <div className="model-config-list">
              <div className="model-config-header"><span>选择</span><span>模型</span><span>来源</span><span>全局状态</span></div>
              {filteredModels.map((item) => (
                <div className="model-config-row tokenhub-model-row" key={item.id}>
                  <input
                    type="checkbox"
                    aria-label={"选择模型 " + item.id}
                    checked={selectedModels.has(item.id)}
                    onChange={(event) => setSelectedModels((current) => {
                      const next = new Set(current);
                      event.target.checked ? next.add(item.id) : next.delete(item.id);
                      return next;
                    })}
                  />
                  <div className="model-config-name"><strong>{item.id}</strong><small>{item.removed ? "上游已移除" : item.manual ? "手动模型" : "自动发现"}</small></div>
                  <details>
                    <summary>{item.enabledSourceCount}/{item.sourceCount} 个来源启用</summary>
                    {item.sources.map((source) => (
                      <label key={source.upstreamId}>
                        <input type="checkbox" checked={source.enabled} onChange={() => void run(async () => setModels(await updateModelSource(item.id, source.upstreamId, !source.enabled)))} />
                        {upstreamNames[source.upstreamId] || source.upstreamId}
                      </label>
                    ))}
                  </details>
                  <button className={item.enabled ? "secondary-button" : "danger-button"} onClick={() => void run(async () => setModels(await updateModel(item.id, !item.enabled)))}>
                    {item.enabled ? "已启用" : "已禁用"}
                  </button>
                </div>
              ))}
            </div>
            {!filteredModels.length ? <Empty title="没有匹配模型" text="刷新上游模型或调整搜索条件。" /> : null}
          </section>
        ) : null}

        {activeTab === "upstreams" ? (
          <section className="panel">
            <div className="toolbar"><div><h2>API Key</h2><p>每条 Key 独立绑定 Base URL 和并发上限。</p></div></div>
            <div className="config-grid upstream-create-form">
              <label><span>别名</span><input value={newUpstream.alias} onChange={(event) => setNewUpstream({ ...newUpstream, alias: event.target.value })} /></label>
              <label><span>Base URL</span><input value={newUpstream.baseUrl} onChange={(event) => setNewUpstream({ ...newUpstream, baseUrl: event.target.value })} placeholder="https://example.com/v1" /></label>
              <label><span>API Key</span><input type="password" value={newUpstream.apiKey} onChange={(event) => setNewUpstream({ ...newUpstream, apiKey: event.target.value })} /></label>
              <label><span>并发上限</span><input type="number" min="1" value={newUpstream.maxConcurrency} onChange={(event) => setNewUpstream({ ...newUpstream, maxConcurrency: event.target.value })} placeholder="不限制" /></label>
            </div>
            <button className="primary-button" onClick={submitUpstream}><Plus size={16} />新增上游</button>
            <div className="upstream-account-list">
              {upstreams.upstreams.map((item) => (
                <article className="upstream-account-card" key={item.id}>
                  <div className="upstream-account-head">
                    <div><h3>{item.alias}</h3><p>{item.baseUrl}</p></div>
                    <span className={"status-badge " + (item.status === "available" ? "ok" : "warning")}>{item.enabled ? item.status : "已停用"}</span>
                  </div>
                  <div className="upstream-account-metrics">
                    <span><span className="metric-label">API Key</span><strong>{visibleKeys[item.id] || item.maskedKey}</strong></span>
                    <span><span className="metric-label">并发</span><strong>{item.currentConcurrency}/{item.maxConcurrency ?? "不限制"}</strong></span>
                    <span><span className="metric-label">模型</span><strong>{models.filter((model) => model.sources.some((source) => source.upstreamId === item.id)).length}</strong></span>
                  </div>
                  {item.lastError ? <div className="field-error">{item.lastError}</div> : null}
                  <div className="upstream-account-actions">
                    <button className="secondary-button" aria-label={visibleKeys[item.id] ? "隐藏明文 Key" : "查看明文 Key"} onClick={() => toggleKeyVisibility(item.id)}>{visibleKeys[item.id] ? <EyeOff size={15} /> : <Eye size={15} />}</button>
                    <button className="secondary-button" onClick={() => void run(async () => { await refreshUpstreamModels(item.id); setModels(await getModels()); })}>检测并刷新模型</button>
                    <button className="secondary-button" onClick={() => editUpstream(item.id)}>编辑</button>
                    <button className="secondary-button" onClick={() => replaceKey(item.id)}>替换 Key</button>
                    <button className="secondary-button" onClick={() => void run(async () => { await updateUpstream(item.id, { enabled: !item.enabled }); setUpstreams(await getUpstreams()); })}>{item.enabled ? "停用" : "启用"}</button>
                    <button className="danger-button" onClick={() => setConfirmState({ kind: "delete-upstream", id: item.id, alias: item.alias, busy: false, error: "" })}><Trash2 size={15} />删除</button>
                  </div>
                </article>
              ))}
            </div>
            {!upstreams.upstreams.length ? <Empty title="还没有 API Key" text="添加第一组 Base URL 和 API Key 后即可同步模型。" /> : null}
          </section>
        ) : null}

        {activeTab === "load" ? (
          <section className="panel">
            <div className="toolbar"><div><h2>上游负载</h2><p>每秒刷新当前并发、容量和等待队列。</p></div></div>
            <div className="account-load-page">
              <div className="account-load-summary">
                <div><span>全局当前并发</span><strong>{upstreams.globalCurrentConcurrency}</strong></div>
                <div><span>全局并发上限</span><strong>{upstreams.globalMaxConcurrency ?? "不限制"}</strong></div>
                <div><span>等待队列</span><strong>{upstreams.waitingQueueSize}</strong></div>
                <div><span>调度方式</span><strong>等权轮询</strong></div>
              </div>
              <div className="account-load-chart">
                {upstreams.upstreams.map((item) => {
                  const capacity = item.maxConcurrency || Math.max(item.currentConcurrency, 1);
                  const percent = Math.min(100, item.currentConcurrency / capacity * 100);
                  return <article className={"account-load-row " + (item.enabled ? "" : "disabled")} key={item.id}>
                    <div className="account-load-label"><strong>{item.alias}</strong><small>{item.status}</small></div>
                    <div className="account-load-scale"><div className="account-load-track"><span style={{ width: percent + "%" }} /></div></div>
                    <strong className="account-load-value">{item.currentConcurrency}/{item.maxConcurrency ?? "∞"}</strong>
                  </article>;
                })}
              </div>
            </div>
          </section>
        ) : null}

        {activeTab === "status" ? (
          <section className="panel">
            <div className="toolbar"><div><h2>上游状态</h2><p>集中展示健康和模型可用性。</p></div></div>
            <div className="upstream-account-list">
              {upstreams.upstreams.map((item) => (
                <article className="upstream-account-card" key={item.id}>
                  <div className="upstream-account-head"><div><h3>{item.alias}</h3><p>{item.baseUrl}</p></div><span className={"status-badge " + (item.status === "available" ? "ok" : "warning")}>{item.status}</span></div>
                  <div className="upstream-account-metrics">
                    <span><span className="metric-label">可用模型</span><strong>{models.filter((model) => model.enabled && model.sources.some((source) => source.upstreamId === item.id && source.enabled)).length}</strong></span>
                    <span><span className="metric-label">当前并发</span><strong>{item.currentConcurrency}</strong></span>
                    <span><span className="metric-label">冷却截止</span><strong>{item.cooldownUntil ? new Date(item.cooldownUntil * 1000).toLocaleTimeString() : "-"}</strong></span>
                  </div>
                  {item.status === "available" ? <div className="banner"><CheckCircle2 size={16} />上游可正常调度</div> : <div className="banner error"><AlertTriangle size={16} />{item.lastError || item.status}</div>}
                </article>
              ))}
            </div>
          </section>
        ) : null}
      </main>

      {upstreamEditor ? (
        <Dialog
          title="编辑上游"
          eyebrow="API Key 上游配置"
          busy={upstreamEditor.saving}
          onClose={() => setUpstreamEditor(null)}
          actions={(
            <>
              <button className="secondary-button" disabled={upstreamEditor.saving} onClick={() => setUpstreamEditor(null)}>取消</button>
              <button className="primary-button" disabled={upstreamEditor.saving} onClick={() => void saveUpstreamEditor()}>
                {upstreamEditor.saving ? "保存中…" : "保存上游"}
              </button>
            </>
          )}
        >
          <label className="app-dialog-field">
            <span>上游别名</span>
            <input autoFocus aria-label="上游别名" value={upstreamEditor.alias} onChange={(event) => setUpstreamEditor({ ...upstreamEditor, alias: event.target.value, error: "" })} />
          </label>
          <label className="app-dialog-field">
            <span>Base URL</span>
            <input aria-label="Base URL" value={upstreamEditor.baseUrl} onChange={(event) => setUpstreamEditor({ ...upstreamEditor, baseUrl: event.target.value, error: "" })} placeholder="https://example.com/v1" />
          </label>
          <label className="app-dialog-field">
            <span>并发上限</span>
            <input aria-label="并发上限" type="number" min="1" value={upstreamEditor.maxConcurrency} onChange={(event) => setUpstreamEditor({ ...upstreamEditor, maxConcurrency: event.target.value, error: "" })} placeholder="留空表示不限制" />
            <small>该上游达到并发上限后，将由其他可用上游继续承接请求。</small>
          </label>
          {upstreamEditor.error ? <div className="field-error app-dialog-error">{upstreamEditor.error}</div> : null}
        </Dialog>
      ) : null}

      {keyEditor ? (
        <Dialog
          title="替换 API Key"
          eyebrow={keyEditor.alias}
          busy={keyEditor.saving}
          onClose={() => setKeyEditor(null)}
          actions={(
            <>
              <button className="secondary-button" disabled={keyEditor.saving} onClick={() => setKeyEditor(null)}>取消</button>
              <button className="primary-button" disabled={keyEditor.saving} onClick={() => void saveKeyEditor()}>
                {keyEditor.saving ? "保存中…" : "保存 Key"}
              </button>
            </>
          )}
        >
          <label className="app-dialog-field">
            <span>新的 API Key</span>
            <input autoFocus aria-label="新的 API Key" type="password" value={keyEditor.apiKey} onChange={(event) => setKeyEditor({ ...keyEditor, apiKey: event.target.value, error: "" })} autoComplete="off" />
            <small>保存后旧 Key 会立即被替换，页面不会长期保留明文。</small>
          </label>
          {keyEditor.error ? <div className="field-error app-dialog-error">{keyEditor.error}</div> : null}
        </Dialog>
      ) : null}

      {confirmState ? (
        <ConfirmDialog
          title={confirmState.kind === "delete-upstream" ? "删除上游" : (confirmState.enabled ? "批量启用模型" : "批量禁用模型")}
          message={confirmState.kind === "delete-upstream"
            ? "确定删除上游“" + confirmState.alias + "”吗？该操作无法撤销。"
            : "确定" + (confirmState.enabled ? "启用" : "禁用") + "选中的 " + confirmState.ids.length + " 个模型吗？"}
          confirmLabel={confirmState.kind === "delete-upstream" ? "确认删除" : (confirmState.enabled ? "确认启用" : "确认禁用")}
          danger={confirmState.kind === "delete-upstream" || !confirmState.enabled}
          busy={confirmState.busy}
          error={confirmState.error}
          onClose={() => setConfirmState(null)}
          onConfirm={() => void confirmPendingAction()}
        />
      ) : null}
    </div>
  );
}


function Metric({ label, value }: { label: string; value: string | number }) {
  return <article className="usage-metric"><div className="usage-metric-icon"><Activity size={18} /></div><span>{label}</span><strong>{value}</strong><small>实时聚合</small></article>;
}


function Empty({ title, text }: { title: string; text: string }) {
  return <div className="empty-state"><Activity size={28} /><h3>{title}</h3><p>{text}</p></div>;
}
