"""提供 TokenHub 后台服务的统一命令行入口。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from collections.abc import Sequence

from .config import load_config
from .service_manager import ServiceManager, ServiceManagerError
from .urls import build_service_urls, format_service_banner


def build_parser() -> argparse.ArgumentParser:
    """创建后台服务命令解析器。"""
    parser = argparse.ArgumentParser(
        prog="tokenhub",
        description="管理 TokenHub API Service 后台进程",
    )
    parser.add_argument(
        "command",
        choices=("run", "start", "restart", "stop", "end", "status"),
        help="启动、重启、停止或查看服务状态",
    )
    parser.add_argument(
        "--config",
        help="配置文件路径；相对路径以当前项目目录为基准",
    )
    return parser


def run_cli(
    argv: Sequence[str] | None = None,
    *,
    project_root: Path | str | None = None,
) -> int:
    """执行后台管理命令并返回适合终端使用的退出码。"""
    args = build_parser().parse_args(argv)
    root = Path(project_root or Path.cwd()).expanduser().resolve()
    try:
        manager = ServiceManager(
            project_root=root,
            config_path=args.config,
        )
        if args.command in {"run", "start"}:
            state = manager.start()
            _print_banner(manager, status="started", pid=state.pid)
            return 0
        if args.command == "restart":
            state = manager.restart()
            _print_banner(manager, status="restarted", pid=state.pid)
            return 0
        if args.command in {"stop", "end"}:
            if manager.stop():
                print("TokenHub API Service stopped")
            else:
                print("TokenHub API Service is not running")
            return 0

        state = manager.current_state()
        if state is None:
            print("TokenHub API Service is not running")
            return 1
        _print_banner(manager, status="running", pid=state.pid)
        return 0
    except (ServiceManagerError, OSError, ValueError) as error:
        print(f"tokenhub: {error}", file=sys.stderr)
        return 1


def _print_banner(manager: ServiceManager, *, status: str, pid: int) -> None:
    """打印本地地址以及配置或自动检测到的外部地址。"""
    # 从管理器取同一份有效配置，避免横幅与实际监听参数不一致。
    config = manager.config
    print(
        format_service_banner(
            build_service_urls(config),
            status=status,
            pid=pid,
            logs_path=manager.logs_path,
        )
    )


def main() -> None:
    """作为 pyproject 控制台脚本入口退出。"""
    raise SystemExit(run_cli())


if __name__ == "__main__":
    main()
