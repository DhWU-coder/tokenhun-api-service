from pathlib import Path

import pytest

from tokenhub_api_service import app


def test_pyproject_提供_tokenhub_启动入口() -> None:
    """项目必须提供约定的命令行启动入口。"""
    content = Path("pyproject.toml").read_text(encoding="utf-8")

    assert 'tokenhub-api-service = "tokenhub_api_service.app:main"' in content
    assert 'tokenhub = "tokenhub_api_service.cli:main"' in content


def test_前台入口_接受项目和配置参数并打印地址(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """前台入口必须与后台命令使用同一配置和地址横幅。"""
    (tmp_path / "custom.yaml").write_text(
        "server:\n"
        "  host: 0.0.0.0\n"
        "  port: 8765\n"
        "  public_base_url: https://api.example.com/tokenhub\n",
        encoding="utf-8",
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        app.uvicorn,
        "run",
        lambda application, **kwargs: captured.update(application=application, **kwargs),
    )
    monkeypatch.setattr(
        app.sys,
        "argv",
        [
            "tokenhub-api-service",
            "--project-root",
            str(tmp_path),
            "--config",
            "custom.yaml",
        ],
    )

    app.main()

    output = capsys.readouterr().out
    assert captured["host"] == "0.0.0.0"
    assert captured["port"] == 8765
    assert "http://127.0.0.1:8765/v1" in output
    assert "https://api.example.com/tokenhub/v1" in output
