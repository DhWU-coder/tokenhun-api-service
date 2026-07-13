from pathlib import Path

from tokenhub_api_service.config import load_config
from tokenhub_api_service.urls import build_service_urls, format_service_banner


def test_build_service_urls_回环监听只返回本地地址(tmp_path: Path) -> None:
    """只监听本机时不应虚构外部地址。"""
    config = load_config(project_root=tmp_path)

    urls = build_service_urls(config)

    assert urls["local_openai"] == "http://127.0.0.1:1219/v1"
    assert urls["local_anthropic"] == "http://127.0.0.1:1219/v1/messages"
    assert urls["local_gemini"] == "http://127.0.0.1:1219/v1beta"
    assert urls["local_ui"] == "http://127.0.0.1:1219/ui"
    assert "external_openai" not in urls


def test_build_service_urls_优先使用_public_base_url(tmp_path: Path) -> None:
    """显式公网根地址优先于自动检测的局域网地址。"""
    (tmp_path / "config.yaml").write_text(
        "server:\n"
        "  host: 0.0.0.0\n"
        "  public_base_url: https://api.example.com/proxy/v1\n",
        encoding="utf-8",
    )
    config = load_config(project_root=tmp_path)

    urls = build_service_urls(config, lan_host="192.168.1.8")

    assert urls["external_openai"] == "https://api.example.com/proxy/v1"
    assert urls["external_anthropic"] == "https://api.example.com/proxy/v1/messages"
    assert urls["external_gemini"] == "https://api.example.com/proxy/v1beta"
    assert "external_ui" not in urls


def test_build_service_urls_通配监听回退到局域网地址(tmp_path: Path) -> None:
    """未配置公网地址时使用探测到的局域网 IPv4。"""
    (tmp_path / "config.yaml").write_text("server:\n  host: 0.0.0.0\n", encoding="utf-8")
    config = load_config(project_root=tmp_path)

    urls = build_service_urls(config, lan_host="10.0.0.9")

    assert urls["external_openai"] == "http://10.0.0.9:1219/v1"


def test_format_service_banner_包含_pid_协议地址和日志(tmp_path: Path) -> None:
    """启动与重启应输出可直接复制的完整入口。"""
    config = load_config(project_root=tmp_path)
    urls = build_service_urls(config)

    banner = format_service_banner(
        urls,
        status="started",
        pid=12345,
        logs_path=Path("/tmp/tokenhub-logs"),
    )

    assert "TokenHub API Service started" in banner
    assert "PID:              12345" in banner
    assert "Local OpenAI:     http://127.0.0.1:1219/v1" in banner
    assert "Local Anthropic:  http://127.0.0.1:1219/v1/messages" in banner
    assert "Local Gemini:     http://127.0.0.1:1219/v1beta" in banner
    assert "Logs:             /tmp/tokenhub-logs" in banner


def test_format_service_banner_外部地址使用协议名称(tmp_path: Path) -> None:
    """外部入口应明确标记 Anthropic，而不是客户端产品别名。"""
    (tmp_path / "config.yaml").write_text(
        "server:\n  public_base_url: https://api.example.com\n",
        encoding="utf-8",
    )
    config = load_config(project_root=tmp_path)

    banner = format_service_banner(
        build_service_urls(config),
        status="running",
        pid=1,
        logs_path=tmp_path / "logs",
    )

    assert "External Anthropic:" in banner
    assert "External Claude:" not in banner
