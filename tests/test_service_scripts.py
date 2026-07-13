from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "path",
    [
        "scripts/run_service.sh",
        "scripts/run_service.ps1",
        "scripts/install_launchd_service.sh",
        "scripts/uninstall_launchd_service.sh",
        "scripts/install_systemd_user_service.sh",
        "scripts/uninstall_systemd_user_service.sh",
        "scripts/install_windows_task.ps1",
        "scripts/uninstall_windows_task.ps1",
    ],
)
def test_service_scripts_统一使用_tokenhub_名称(path: str) -> None:
    """三平台脚本不能残留参考项目的包名和服务名。"""
    content = Path(path).read_text(encoding="utf-8")

    assert "tokenhub_api_service" in content or "tokenhub-api-service" in content or "TokenHubApiService" in content
    assert "codex_api_service" not in content
    assert "codex-api-service" not in content
    assert "CodexApiService" not in content
