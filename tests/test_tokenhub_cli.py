from pathlib import Path

import pytest

from tokenhub_api_service import cli
from tokenhub_api_service.service_manager import RuntimeState


class FakeManager:
    """记录 CLI 调用，避免测试创建真实后台进程。"""

    actions: list[str] = []

    def __init__(self, *, project_root: Path, config_path: str | None = None) -> None:
        self.project_root = Path(project_root).resolve()
        self.config_path = self.project_root / (config_path or "config.yaml")
        self.logs_path = self.project_root / "logs"
        self.config = cli.load_config(project_root=self.project_root, config_path=self.config_path)

    def start(self) -> RuntimeState:
        self.actions.append("start")
        return self._state()

    def restart(self) -> RuntimeState:
        self.actions.append("restart")
        return self._state()

    def stop(self) -> bool:
        self.actions.append("stop")
        return True

    def current_state(self) -> RuntimeState | None:
        self.actions.append("status")
        return self._state()

    def _state(self) -> RuntimeState:
        return RuntimeState(
            pid=123,
            project_root=str(self.project_root),
            config_path=str(self.config_path),
            started_at=1,
            command=["python"],
        )


@pytest.mark.parametrize("command", ["run", "start"])
def test_run和start_均后台启动并输出地址(
    command: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """两个启动别名应共享后台启动行为与完整地址横幅。"""
    FakeManager.actions = []
    monkeypatch.setattr(cli, "ServiceManager", FakeManager)

    assert cli.run_cli([command], project_root=tmp_path) == 0

    output = capsys.readouterr().out
    assert FakeManager.actions == ["start"]
    assert "TokenHub API Service started" in output
    assert "http://127.0.0.1:1219/v1" in output
    assert "http://127.0.0.1:1219/v1/messages" in output
    assert "http://127.0.0.1:1219/v1beta" in output


@pytest.mark.parametrize("command", ["stop", "end"])
def test_stop和end_均停止后台服务(
    command: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """两个停止别名应共享安全停止行为。"""
    FakeManager.actions = []
    monkeypatch.setattr(cli, "ServiceManager", FakeManager)

    assert cli.run_cli([command], project_root=tmp_path) == 0
    assert FakeManager.actions == ["stop"]


def test_restart_重启后输出外部接口(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """配置公开地址后，重启结果必须打印外部三协议入口。"""
    (tmp_path / "config.yaml").write_text(
        "server:\n  public_base_url: https://api.example.com/gateway\n",
        encoding="utf-8",
    )
    FakeManager.actions = []
    monkeypatch.setattr(cli, "ServiceManager", FakeManager)

    assert cli.run_cli(["restart"], project_root=tmp_path) == 0

    output = capsys.readouterr().out
    assert FakeManager.actions == ["restart"]
    assert "TokenHub API Service restarted" in output
    assert "https://api.example.com/gateway/v1" in output
    assert "https://api.example.com/gateway/v1/messages" in output
    assert "https://api.example.com/gateway/v1beta" in output


def test_status_显示当前运行状态(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """状态命令应复用服务横幅并显示 PID。"""
    FakeManager.actions = []
    monkeypatch.setattr(cli, "ServiceManager", FakeManager)

    assert cli.run_cli(["status"], project_root=tmp_path) == 0

    output = capsys.readouterr().out
    assert FakeManager.actions == ["status"]
    assert "TokenHub API Service running" in output
    assert "123" in output
