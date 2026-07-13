"""生成启动、重启和状态命令展示的服务地址。"""

from __future__ import annotations

import socket
from pathlib import Path

from .config import AppConfig


def detect_lan_host() -> str | None:
    """利用系统路由表检测最可能的局域网 IPv4。"""
    try:
        # UDP connect 不发送业务数据，只让系统选择出口网卡。
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            host = str(sock.getsockname()[0])
    except OSError:
        return None
    return None if not host or host.startswith("127.") else host


def build_service_urls(
    config: AppConfig,
    *,
    lan_host: str | None = None,
) -> dict[str, str]:
    """根据监听地址、公开根地址和局域网地址生成协议入口。"""
    display_host = _display_host(config.server.host)
    local_root = f"http://{display_host}:{config.server.port}"
    urls = {
        "local_openai": f"{local_root}/v1",
        "local_anthropic": f"{local_root}/v1/messages",
        "local_gemini": f"{local_root}/v1beta",
        "local_ui": f"{local_root}/ui",
        "health": f"{local_root}/health",
    }
    external_root = config.server.public_base_url
    if external_root is None and config.server.host in {"0.0.0.0", "::"}:
        detected = lan_host if lan_host is not None else detect_lan_host()
        if detected:
            external_root = f"http://{detected}:{config.server.port}"
    if external_root:
        urls.update(
            {
                "external_openai": f"{external_root}/v1",
                "external_anthropic": f"{external_root}/v1/messages",
                "external_gemini": f"{external_root}/v1beta",
            }
        )
    return urls


def format_service_banner(
    urls: dict[str, str],
    *,
    status: str,
    pid: int | None,
    logs_path: Path | str,
) -> str:
    """把运行状态和地址格式化成终端友好的多行文本。"""
    lines = [f"TokenHub API Service {status}"]
    if pid is not None:
        lines.append(_line("PID:", str(pid)))
    lines.extend(
        [
            _line("Local OpenAI:", urls["local_openai"]),
            _line("Local Anthropic:", urls["local_anthropic"]),
            _line("Local Gemini:", urls["local_gemini"]),
            _line("Local UI:", urls["local_ui"]),
            _line("Health:", urls["health"]),
        ]
    )
    if "external_openai" in urls:
        lines.extend(
            [
                _line("External OpenAI:", urls["external_openai"]),
                _line("External Anthropic:", urls["external_anthropic"]),
                _line("External Gemini:", urls["external_gemini"]),
            ]
        )
    lines.append(_line("Logs:", str(Path(logs_path))))
    return "\n".join(lines)


def _display_host(host: str) -> str:
    """把通配监听地址转换为本机可访问地址。"""
    if host == "0.0.0.0":
        return "127.0.0.1"
    if host == "::":
        return "[::1]"
    return host


def _line(label: str, value: str) -> str:
    """统一对齐终端地址字段。"""
    return f"  {label:<18}{value}"
