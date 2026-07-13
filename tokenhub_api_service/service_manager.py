"""管理 TokenHub API Service 的后台进程和运行时状态。"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

from .config import AppConfig, load_config
from .urls import build_service_urls


class ServiceManagerError(RuntimeError):
    """后台服务管理的基础异常。"""


class PortInUseError(ServiceManagerError):
    """配置端口已被其他进程占用。"""


class StartFailedError(ServiceManagerError):
    """后台进程未能在超时前通过健康检查。"""


@dataclass(frozen=True)
class RuntimeState:
    """记录后台进程身份，避免误操作其他进程。"""

    pid: int
    project_root: str
    config_path: str
    started_at: float
    command: list[str]


class ServiceManager:
    """提供幂等启动、安全停止和重启能力。"""

    def __init__(
        self,
        *,
        project_root: Path | str | None = None,
        config_path: Path | str | None = None,
        python_executable: str | None = None,
        start_timeout: float = 15,
        stop_timeout: float = 10,
    ) -> None:
        self.project_root = Path(project_root or Path.cwd()).expanduser().resolve()
        raw_config_path = Path(config_path) if config_path is not None else Path("config.yaml")
        self.config_path = (
            raw_config_path.expanduser().resolve()
            if raw_config_path.is_absolute()
            else (self.project_root / raw_config_path).resolve()
        )
        self.config: AppConfig = load_config(
            project_root=self.project_root,
            config_path=self.config_path,
        )
        self.python_executable = python_executable or sys.executable
        self.start_timeout = start_timeout
        self.stop_timeout = stop_timeout
        self.runtime_path = self.config.upstreams.store_path / "runtime.json"
        self.logs_path = self.project_root / "logs"
        self.stdout_path = self.logs_path / "tokenhub.out.log"
        self.stderr_path = self.logs_path / "tokenhub.err.log"

    def save_runtime(self, state: RuntimeState) -> None:
        """以原子替换方式保存运行时状态。"""
        self.runtime_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix="runtime.", suffix=".tmp", dir=self.runtime_path.parent
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(asdict(state), handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary_path, 0o600)
            os.replace(temporary_path, self.runtime_path)
        finally:
            temporary_path.unlink(missing_ok=True)

    def load_runtime(self) -> RuntimeState | None:
        """读取运行时状态；损坏的记录会被视为无效。"""
        try:
            raw: Any = json.loads(self.runtime_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("运行时文件不是对象")
            return RuntimeState(
                pid=int(raw["pid"]),
                project_root=str(raw["project_root"]),
                config_path=str(raw["config_path"]),
                started_at=float(raw["started_at"]),
                command=[str(item) for item in raw["command"]],
            )
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            return None

    def clear_runtime(self) -> None:
        """删除本项目的后台进程记录。"""
        self.runtime_path.unlink(missing_ok=True)

    def current_state(self) -> RuntimeState | None:
        """返回身份匹配的存活进程，并清理过期记录。"""
        state = self.load_runtime()
        if state is None:
            self.clear_runtime()
            return None
        expected_root = str(self.project_root)
        expected_config = str(self.config_path)
        if (
            state.project_root != expected_root
            or state.config_path != expected_config
            or not self._is_managed_process(state)
        ):
            self.clear_runtime()
            return None
        return state

    def start(self) -> RuntimeState:
        """在后台启动服务并等待健康检查通过。"""
        existing = self.current_state()
        if existing is not None:
            return existing
        if self._port_is_open():
            raise PortInUseError(
                f"端口 {self.config.server.port} 已被其他进程占用，未启动 TokenHub"
            )
        command = [
            self.python_executable,
            "-m",
            "tokenhub_api_service.app",
            "--project-root",
            str(self.project_root),
            "--config",
            str(self.config_path),
        ]
        process = self._spawn(command)
        if not self._wait_for_health(process):
            self._terminate_pid(process.pid)
            self.clear_runtime()
            raise StartFailedError(
                f"服务未能在 {self.start_timeout:g} 秒内通过健康检查；请查看 {self.stderr_path}"
            )
        state = RuntimeState(
            pid=process.pid,
            project_root=str(self.project_root),
            config_path=str(self.config_path),
            started_at=time.time(),
            command=command,
        )
        self.save_runtime(state)
        return state

    def stop(self) -> bool:
        """仅停止身份验证通过的受管进程。"""
        state = self.current_state()
        if state is None:
            return False
        try:
            self._stop_pid(state.pid)
        finally:
            self.clear_runtime()
        return True

    def restart(self) -> RuntimeState:
        """停止现有进程后重新启动服务。"""
        self.stop()
        return self.start()

    def _spawn(self, command: list[str]) -> subprocess.Popen[bytes]:
        """创建脱离当前终端的后台子进程。"""
        self.logs_path.mkdir(parents=True, exist_ok=True)
        environment = os.environ.copy()
        environment["PYTHONUNBUFFERED"] = "1"
        stdout_handle = self.stdout_path.open("ab", buffering=0)
        stderr_handle = self.stderr_path.open("ab", buffering=0)
        kwargs: dict[str, Any] = {
            "cwd": self.project_root,
            "stdin": subprocess.DEVNULL,
            "stdout": stdout_handle,
            "stderr": stderr_handle,
            "env": environment,
        }
        if os.name == "nt":
            kwargs["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            )
        else:
            kwargs["start_new_session"] = True
        try:
            return subprocess.Popen(command, **kwargs)
        finally:
            # Popen 已复制文件描述符，父进程无需继续持有日志文件。
            stdout_handle.close()
            stderr_handle.close()

    def _wait_for_health(self, process: subprocess.Popen[bytes]) -> bool:
        """轮询健康端点，同时监视子进程是否提前退出。"""
        health_url = build_service_urls(self.config)["health"]
        deadline = time.monotonic() + self.start_timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                return False
            try:
                with urlopen(health_url, timeout=0.5) as response:
                    if response.status == 200:
                        payload = json.loads(response.read().decode("utf-8"))
                        if isinstance(payload, dict) and payload.get("status") == "ok":
                            return True
            except (OSError, URLError, ValueError, json.JSONDecodeError):
                pass
            time.sleep(0.1)
        return False

    def _port_is_open(self) -> bool:
        """检测配置端口是否已经接受 TCP 连接。"""
        host = self.config.server.host
        connect_host = "127.0.0.1" if host == "0.0.0.0" else "::1" if host == "::" else host
        try:
            with socket.create_connection((connect_host, self.config.server.port), timeout=0.3):
                return True
        except OSError:
            return False

    def _is_managed_process(self, state: RuntimeState) -> bool:
        """校验 PID 存活且命令行属于当前项目服务。"""
        if not self._pid_alive(state.pid):
            return False
        command_line = self._read_process_command(state.pid)
        if command_line is None:
            # 无法读取身份时采取保守策略，拒绝把该 PID 当作受管进程。
            return False
        return (
            "tokenhub_api_service.app" in command_line
            and state.config_path in command_line
            and state.project_root in command_line
        )

    def _read_process_command(self, pid: int) -> str | None:
        """跨平台读取指定进程的完整命令行。"""
        try:
            if os.name == "nt":
                script = (
                    f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine"
                )
                result = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", script],
                    capture_output=True,
                    text=True,
                    timeout=2,
                    check=False,
                )
            else:
                result = subprocess.run(
                    ["ps", "-p", str(pid), "-o", "command="],
                    capture_output=True,
                    text=True,
                    timeout=2,
                    check=False,
                )
        except (OSError, subprocess.SubprocessError):
            return None
        command_line = result.stdout.strip()
        return command_line if result.returncode == 0 and command_line else None

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        """判断 PID 是否仍然存在。"""
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def _stop_pid(self, pid: int) -> None:
        """先优雅退出，超时后再强制结束。"""
        self._terminate_pid(pid)
        deadline = time.monotonic() + self.stop_timeout
        while time.monotonic() < deadline:
            if not self._pid_alive(pid):
                return
            time.sleep(0.1)
        self._terminate_pid(pid, force=True)

    @staticmethod
    def _terminate_pid(pid: int, force: bool = False) -> None:
        """结束后台进程组，确保服务器工作进程一并退出。"""
        try:
            if os.name == "nt":
                command = ["taskkill", "/PID", str(pid), "/T"]
                if force:
                    command.append("/F")
                subprocess.run(command, capture_output=True, check=False, timeout=5)
                return
            termination_signal = signal.SIGKILL if force else signal.SIGTERM
            try:
                os.killpg(pid, termination_signal)
            except ProcessLookupError:
                return
            except OSError:
                os.kill(pid, termination_signal)
        except (OSError, subprocess.SubprocessError):
            return
