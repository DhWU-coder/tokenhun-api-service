from pathlib import Path

import pytest

from tokenhub_api_service.service_manager import (
    PortInUseError,
    RuntimeState,
    ServiceManager,
    StartFailedError,
)


def test_runtime_state_原子保存并读取(tmp_path: Path) -> None:
    """运行时文件应完整保存进程身份信息。"""
    manager = ServiceManager(project_root=tmp_path)
    state = RuntimeState(
        pid=123,
        project_root=str(tmp_path.resolve()),
        config_path=str((tmp_path / "config.yaml").resolve()),
        started_at=100.5,
        command=["python", "-m", "tokenhub_api_service.app"],
    )

    manager.save_runtime(state)

    assert manager.load_runtime() == state
    assert manager.runtime_path.parent.name == ".tokenhub"


def test_current_state_清理过期_pid_文件(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """PID 已不存在或身份不符时只能删除记录，不能终止进程。"""
    manager = ServiceManager(project_root=tmp_path)
    manager.save_runtime(
        RuntimeState(
            pid=999,
            project_root=str(tmp_path.resolve()),
            config_path=str((tmp_path / "config.yaml").resolve()),
            started_at=1,
            command=["python"],
        )
    )
    monkeypatch.setattr(manager, "_is_managed_process", lambda _state: False)

    assert manager.current_state() is None
    assert not manager.runtime_path.exists()


def test_start_后台启动并在健康后写入状态(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """启动命令必须使用当前解释器、项目目录和绝对配置路径。"""
    manager = ServiceManager(project_root=tmp_path, python_executable="/python")
    captured: dict[str, object] = {}

    class FakeProcess:
        pid = 321

        def poll(self) -> None:
            return None

    def fake_spawn(command: list[str]) -> FakeProcess:
        captured["command"] = command
        return FakeProcess()

    monkeypatch.setattr(manager, "_port_is_open", lambda: False)
    monkeypatch.setattr(manager, "_spawn", fake_spawn)
    monkeypatch.setattr(manager, "_wait_for_health", lambda _process: True)

    state = manager.start()

    assert state.pid == 321
    assert captured["command"] == [
        "/python",
        "-m",
        "tokenhub_api_service.app",
        "--project-root",
        str(tmp_path.resolve()),
        "--config",
        str((tmp_path / "config.yaml").resolve()),
    ]
    assert manager.load_runtime() == state


def test_start_已运行时保持幂等(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """重复 start 不应创建第二个服务进程。"""
    manager = ServiceManager(project_root=tmp_path)
    state = RuntimeState(
        pid=88,
        project_root=str(tmp_path.resolve()),
        config_path=str((tmp_path / "config.yaml").resolve()),
        started_at=1,
        command=["python", "-m", "tokenhub_api_service.app"],
    )
    manager.save_runtime(state)
    monkeypatch.setattr(manager, "_is_managed_process", lambda _state: True)
    monkeypatch.setattr(
        manager,
        "_spawn",
        lambda _command: (_ for _ in ()).throw(AssertionError("不应重复启动")),
    )

    assert manager.start() == state


def test_start_端口被非受管进程占用时报错(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """不能接管或终止占用配置端口的其他程序。"""
    manager = ServiceManager(project_root=tmp_path)
    monkeypatch.setattr(manager, "_port_is_open", lambda: True)

    with pytest.raises(PortInUseError):
        manager.start()


def test_start_健康检查失败时清理子进程和状态(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """启动失败不能残留后台进程或 runtime.json。"""
    manager = ServiceManager(project_root=tmp_path)
    terminated: list[int] = []

    class FakeProcess:
        pid = 444

        def poll(self) -> None:
            return None

    monkeypatch.setattr(manager, "_port_is_open", lambda: False)
    monkeypatch.setattr(manager, "_spawn", lambda _command: FakeProcess())
    monkeypatch.setattr(manager, "_wait_for_health", lambda _process: False)
    monkeypatch.setattr(manager, "_terminate_pid", lambda pid, force=False: terminated.append(pid))

    with pytest.raises(StartFailedError):
        manager.start()

    assert terminated == [444]
    assert not manager.runtime_path.exists()


def test_stop_优雅结束受管进程(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """stop/end 只终止身份匹配的受管进程。"""
    manager = ServiceManager(project_root=tmp_path)
    state = RuntimeState(
        pid=555,
        project_root=str(tmp_path.resolve()),
        config_path=str((tmp_path / "config.yaml").resolve()),
        started_at=1,
        command=["python", "-m", "tokenhub_api_service.app"],
    )
    manager.save_runtime(state)
    terminated: list[int] = []
    monkeypatch.setattr(manager, "_is_managed_process", lambda _state: True)
    monkeypatch.setattr(manager, "_stop_pid", lambda pid: terminated.append(pid))

    assert manager.stop() is True
    assert terminated == [555]
    assert not manager.runtime_path.exists()
