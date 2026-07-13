export type Tab =
  | "dashboard"
  | "chat"
  | "logs"
  | "config"
  | "models"
  | "upstreams"
  | "load"
  | "status";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
}

export interface Upstream {
  id: string;
  alias: string;
  baseUrl: string;
  maskedKey: string;
  enabled: boolean;
  maxConcurrency: number | null;
  currentConcurrency: number;
  status: string;
  lastError: string | null;
  cooldownUntil: number | null;
}

export interface UpstreamSnapshot {
  upstreams: Upstream[];
  globalCurrentConcurrency: number;
  globalMaxConcurrency?: number | null;
  waitingQueueSize: number;
  upstreamConcurrency?: Record<string, number>;
}

export interface ModelSource {
  upstreamId: string;
  enabled: boolean;
  discovered: boolean;
}

export interface ModelItem {
  id: string;
  enabled: boolean;
  manual: boolean;
  removed: boolean;
  sourceCount: number;
  enabledSourceCount: number;
  updatedAt: number;
  sources: ModelSource[];
}

export interface Dashboard {
  totalRequests: number;
  successfulRequests: number;
  failedRequests?: number;
  successRate: number;
  totalTokens: number;
  averageDurationMs: number;
  models: Array<{ model: string; requests: number }>;
  recentRequests: RequestLogItem[];
}

export interface RequestLogItem {
  id?: string;
  timestamp?: number;
  method?: string;
  endpoint?: string;
  status?: number;
  durationMs?: number;
  model?: string;
  upstreamAlias?: string;
  protocol?: string;
  usage?: { input?: number; output?: number; reasoning?: number; total?: number };
  error?: string;
}

export interface SafeConfig {
  server: { host: string; port: number };
  api: { local_api_key_configured: boolean };
  tokenhub: {
    default_model: string;
    timeout_seconds: number;
    stream_idle_timeout_seconds: number;
    model_refresh_interval_seconds: number;
    model_request_defaults: Record<string, unknown>;
  };
  upstreams: { store_path: string };
  concurrency: { global_max: number | null; queue_timeout_seconds: number };
  usage: { enabled: boolean; path: string };
}
