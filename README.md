# tokenhub-api-service

[English README](README_en.md)

本项目完全参考 codex-api-service 的工程结构和 Web UI，把上游认证替换为多组 API Key + Base URL，并对外提供 OpenAI、Anthropic、Gemini 原生格式。

## 支持的接口

OpenAI：

- GET /v1/models
- POST /v1/chat/completions
- POST /v1/responses

Anthropic：

- POST /v1/messages
- POST /anthropic/v1/messages
- POST /anthropic/messages
- GET /anthropic/v1/models

Gemini：

- GET /v1beta/models
- POST /v1beta/models/{model}:generateContent
- POST /v1beta/models/{model}:streamGenerateContent

三种协议均透明转发上游响应。Gemini 不提供 /gemini/... 兼容别名。

## 安装

~~~bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
npm --prefix frontend ci
npm --prefix frontend run build
~~~

## 配置

复制配置示例：

~~~bash
cp config_example.yaml config.yaml
~~~

如需对外开放模型 API：

~~~yaml
server:
  host: 0.0.0.0
  port: 1219

api:
  local_api_key: local-service-secret
~~~

也可以使用环境变量：

~~~bash
export TOKENHUB_API_SERVICE_KEY=local-service-secret
~~~

这里的本地服务访问 Key 与上游 Key 完全分离。外部客户端只能使用本地服务访问 Key；真正的上游 Key 由服务调度后注入。

## 启动

安装项目后会同时提供 `tokenhub-api-service` 前台命令和 `tokenhub` 后台管理命令：

~~~bash
pip install -e ".[dev]"
~~~

前台启动：

~~~bash
source .venv/bin/activate
python -m tokenhub_api_service.app
~~~

也可以使用：

~~~bash
tokenhub-api-service
~~~

打印脱敏后的有效配置：

~~~bash
python -m tokenhub_api_service.app --print-config
~~~

默认地址：

- 模型 API：http://127.0.0.1:1219/v1
- 本地控制台：http://127.0.0.1:1219/ui
- 健康检查：http://127.0.0.1:1219/health

## Web UI

Web UI 保持参考项目的布局和视觉风格，包含看板、聊天、请求日志、配置、模型配置、上游状态、API Key 和上游负载。

/ui、/assets/* 和 /admin/* 仅允许回环地址访问。即使模型 API 监听 0.0.0.0，远程用户也不能访问管理界面。

### 添加上游

在“API Key”页添加别名、Base URL、API Key 和可选并发上限。

Base URL 可以填写 https://example.com、https://example.com/v1 或带部署子路径的地址。服务会移除末尾协议版本段，再按请求协议拼接标准路径。

列表默认只显示 Key 掩码。点击眼睛按钮后，前端单独请求明文；闭眼、切换页面或浏览器失焦后立即从页面内存清除。

### 模型目录

服务从每个上游的 OpenAI GET /v1/models 动态拉取模型并合并。支持搜索、单个和批量启停、全局与来源级开关，以及手动补充模型。

同步失败时保留上次成功结果。上游不再返回的模型会标记为已移除，不会丢失人工状态。

## 调度规则

- 所有启用且健康的上游固定等权轮询。
- 并发上限只控制容量，不参与权重。
- 达到上限的上游暂时退出候选池，释放槽位后自动恢复。
- 只选择支持请求模型且来源开关已启用的上游。
- 401/403 将上游标记为认证失败。
- 429 按 Retry-After 或默认冷却时间暂停调度。
- 临时连接错误和 502/503/504 只在尚未输出响应时切换上游。
- 流式响应开始后不会拼接另一上游的内容。

## 客户端鉴权

OpenAI 使用 Authorization: Bearer <本地服务访问 Key>。

Anthropic 使用 x-api-key，并携带 anthropic-version。

Gemini 使用 x-goog-api-key，也兼容 key 查询参数。

转发上游前会删除客户端凭据并注入当前被调度上游的 Key。

## 后台服务

推荐直接使用内置的跨平台后台命令。命令默认把当前工作目录作为项目根目录，并读取其中的 `config.yaml`：

~~~bash
# 后台启动，两个命令等价
tokenhub run
tokenhub start

# 查看状态和全部接口地址
tokenhub status

# 重启
tokenhub restart

# 停止，两个命令等价
tokenhub stop
tokenhub end
~~~

需要使用其他配置文件时，在命令后添加 `--config path/to/config.yaml`。相对路径以当前项目目录为基准。

启动、重启和状态命令会打印 OpenAI、Anthropic、Gemini、本地控制台及健康检查地址。若配置 `server.public_base_url`，还会打印外部三协议地址；未配置且监听 `0.0.0.0` 时，会自动使用检测到的局域网 IPv4。外部地址不会包含仅限本机访问的 Web UI。

后台运行状态保存在 `.tokenhub/runtime.json`，标准输出和错误日志分别写入 `logs/tokenhub.out.log` 与 `logs/tokenhub.err.log`。重复启动保持幂等；停止前会联合校验 PID、项目目录和启动命令，避免结束无关进程。

以下系统服务安装方式继续保留，适合需要登录后自动拉起的场景。

macOS：

~~~bash
bash scripts/install_launchd_service.sh
~~~

服务名为 com.tokenhub-api-service.local。

Ubuntu：

~~~bash
bash scripts/install_systemd_user_service.sh
~~~

服务名为 tokenhub-api-service.service。

Windows PowerShell：

~~~powershell
powershell -ExecutionPolicy Bypass -File scripts\install_windows_task.ps1
~~~

计划任务名为 TokenHubApiService。

## 私有数据

config.yaml、.tokenhub/、.tokenhub-usage/、logs/ 和前端构建产物默认加入 .gitignore。

上游注册信息保存在 .tokenhub/registry.json，Key 明文保存在权限受限的 .tokenhub/keys/ 文件中，模型状态保存在 .tokenhub/state.sqlite3。

## 测试

~~~bash
pytest -q
npm --prefix frontend test
npm --prefix frontend run build
~~~
