# tokenhub-api-service

This service follows the architecture and Web UI of codex-api-service, replacing Codex OAuth with a pool of API Key + Base URL upstreams.

It exposes native OpenAI, Anthropic, and Gemini endpoints, supports JSON and streaming responses, dynamically merges upstream model catalogs, and routes each request only to enabled upstreams that advertise the requested model.

## Quick start

~~~bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp config_example.yaml config.yaml
npm --prefix frontend ci
npm --prefix frontend run build
python -m tokenhub_api_service.app
~~~

The API defaults to http://127.0.0.1:1219/v1. The local-only console is available at http://127.0.0.1:1219/ui.

## Background CLI

The editable install provides a cross-platform `tokenhub` process manager:

~~~bash
# Start in the background (aliases)
tokenhub run
tokenhub start

# Show status and endpoint URLs
tokenhub status

# Restart
tokenhub restart

# Stop (aliases)
tokenhub stop
tokenhub end
~~~

Commands use the current directory as the project root and read `config.yaml`. Add `--config path/to/config.yaml` to use another file. Start, restart, and status output includes all local protocol URLs. Set `server.public_base_url` to print external OpenAI, Anthropic, and Gemini URLs; when listening on `0.0.0.0`, TokenHub can fall back to the detected LAN address.

Runtime state is stored in `.tokenhub/runtime.json`; background stdout and stderr are written to `logs/tokenhub.out.log` and `logs/tokenhub.err.log`. The local-only Web UI is never advertised as an external endpoint.

## Native endpoints

- OpenAI: /v1/models, /v1/chat/completions, /v1/responses
- Anthropic: /v1/messages plus compatibility aliases
- Gemini: /v1beta/models and /v1beta/models/{model}:generateContent or :streamGenerateContent

The public API uses one local service key. Upstream keys are stored separately and are never returned by list or config endpoints. The UI and all /admin/* endpoints only accept loopback clients.

See [README.md](README.md) for complete configuration, routing, UI, deployment, and security details.
