from pathlib import Path

import pytest

from tokenhub_api_service.config import load_config, normalize_base_url


def test_load_config_使用_tokenhub_默认值(tmp_path: Path) -> None:
    """缺少配置文件时仍应得到安全的可运行配置。"""
    config = load_config(project_root=tmp_path)

    assert config.server.host == "127.0.0.1"
    assert config.server.port == 1219
    assert config.tokenhub.timeout_seconds == 120
    assert config.upstreams.store_path == (tmp_path / ".tokenhub").resolve()
    assert config.usage.path == (tmp_path / ".tokenhub-usage" / "usage.jsonl").resolve()


def test_load_config_环境变量覆盖本地访问密钥(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """环境变量应优先于 YAML 中的本地访问密钥。"""
    (tmp_path / "config.yaml").write_text("api:\n  local_api_key: yaml-key\n", encoding="utf-8")
    monkeypatch.setenv("TOKENHUB_API_SERVICE_KEY", "env-key")

    config = load_config(project_root=tmp_path)

    assert config.api.local_api_key == "env-key"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://example.com", "https://example.com"),
        ("https://example.com/v1/", "https://example.com"),
        ("https://example.com/gateway/v1", "https://example.com/gateway"),
        ("https://example.com/gateway/v1beta", "https://example.com/gateway"),
    ],
)
def test_normalize_base_url_移除末尾协议版本(value: str, expected: str) -> None:
    """Base URL 只移除末尾版本段并保留部署子路径。"""
    assert normalize_base_url(value) == expected


def test_load_config_拒绝非正数并发(tmp_path: Path) -> None:
    """并发上限必须为空或正整数。"""
    (tmp_path / "config.yaml").write_text("concurrency:\n  global_max: 0\n", encoding="utf-8")

    with pytest.raises(ValueError, match="concurrency.global_max"):
        load_config(project_root=tmp_path)


def test_load_config_读取并规范化_public_base_url(tmp_path: Path) -> None:
    """公网根地址应移除末尾协议版本段。"""
    (tmp_path / "config.yaml").write_text(
        "server:\n  public_base_url: https://api.example.com/gateway/v1/\n",
        encoding="utf-8",
    )

    config = load_config(project_root=tmp_path)

    assert config.server.public_base_url == "https://api.example.com/gateway"
