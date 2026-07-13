"""维护动态模型目录与全局、来源两级启停状态。"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable


class ModelCatalog:
    """使用 SQLite 持久化模型发现结果和人工覆盖。"""

    def __init__(self, path: Path | str) -> None:
        """初始化数据库结构。"""
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS models (
                    model_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    manual INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS model_sources (
                    model_id TEXT NOT NULL,
                    upstream_id TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    discovered INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (model_id, upstream_id)
                );
                """
            )

    def replace_discovered(self, upstream_id: str, model_ids: Iterable[str]) -> None:
        """替换单个上游的发现结果，同时保留历史开关。"""
        normalized = sorted({str(item).strip() for item in model_ids if str(item).strip()})
        now = time.time()
        with self._connect() as connection:
            connection.execute(
                "UPDATE model_sources SET discovered = 0, updated_at = ? WHERE upstream_id = ?",
                (now, upstream_id),
            )
            for model_id in normalized:
                connection.execute(
                    """
                    INSERT INTO models(model_id, enabled, manual, updated_at)
                    VALUES (?, 1, 0, ?)
                    ON CONFLICT(model_id) DO UPDATE SET updated_at = excluded.updated_at
                    """,
                    (model_id, now),
                )
                connection.execute(
                    """
                    INSERT INTO model_sources(model_id, upstream_id, enabled, discovered, updated_at)
                    VALUES (?, ?, 1, 1, ?)
                    ON CONFLICT(model_id, upstream_id)
                    DO UPDATE SET discovered = 1, updated_at = excluded.updated_at
                    """,
                    (model_id, upstream_id, now),
                )

    def add_manual(self, model_id: str, upstream_ids: Iterable[str]) -> None:
        """手动添加模型并关联指定上游。"""
        normalized = str(model_id).strip()
        if not normalized:
            raise ValueError("model_id must not be blank")
        now = time.time()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO models(model_id, enabled, manual, updated_at)
                VALUES (?, 1, 1, ?)
                ON CONFLICT(model_id) DO UPDATE SET manual = 1, updated_at = excluded.updated_at
                """,
                (normalized, now),
            )
            for upstream_id in {str(item).strip() for item in upstream_ids if str(item).strip()}:
                connection.execute(
                    """
                    INSERT INTO model_sources(model_id, upstream_id, enabled, discovered, updated_at)
                    VALUES (?, ?, 1, 0, ?)
                    ON CONFLICT(model_id, upstream_id)
                    DO UPDATE SET updated_at = excluded.updated_at
                    """,
                    (normalized, upstream_id, now),
                )

    def set_global_enabled(self, model_id: str, enabled: bool) -> None:
        """更新模型全局开关。"""
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE models SET enabled = ?, updated_at = ? WHERE model_id = ?",
                (int(enabled), time.time(), model_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(model_id)

    def set_global_enabled_many(self, model_ids: Iterable[str], enabled: bool) -> None:
        """批量更新调用方明确选择的模型。"""
        with self._connect() as connection:
            connection.executemany(
                "UPDATE models SET enabled = ?, updated_at = ? WHERE model_id = ?",
                [(int(enabled), time.time(), model_id) for model_id in model_ids],
            )

    def set_source_enabled(self, model_id: str, upstream_id: str, enabled: bool) -> None:
        """更新指定模型在单个来源上的开关。"""
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE model_sources
                SET enabled = ?, updated_at = ?
                WHERE model_id = ? AND upstream_id = ?
                """,
                (int(enabled), time.time(), model_id, upstream_id),
            )
            if cursor.rowcount == 0:
                raise KeyError((model_id, upstream_id))

    def available_upstream_ids(self, model_id: str) -> set[str]:
        """返回模型当前可调度的来源 ID。"""
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT source.upstream_id
                FROM model_sources AS source
                JOIN models AS model ON model.model_id = source.model_id
                WHERE source.model_id = ?
                  AND model.enabled = 1
                  AND source.enabled = 1
                  AND (source.discovered = 1 OR model.manual = 1)
                """,
                (model_id,),
            ).fetchall()
        return {str(row["upstream_id"]) for row in rows}

    def snapshot(self) -> list[dict[str, Any]]:
        """生成 Web UI 所需的合并模型快照。"""
        with self._connect() as connection:
            models = connection.execute(
                "SELECT model_id, enabled, manual, updated_at FROM models ORDER BY model_id"
            ).fetchall()
            sources = connection.execute(
                """
                SELECT model_id, upstream_id, enabled, discovered, updated_at
                FROM model_sources
                ORDER BY upstream_id
                """
            ).fetchall()
        grouped: dict[str, list[sqlite3.Row]] = {}
        for source in sources:
            grouped.setdefault(str(source["model_id"]), []).append(source)
        result: list[dict[str, Any]] = []
        for model in models:
            model_id = str(model["model_id"])
            model_sources = grouped.get(model_id, [])
            active_sources = [
                item
                for item in model_sources
                if bool(item["enabled"]) and (bool(item["discovered"]) or bool(model["manual"]))
            ]
            discovered_sources = [item for item in model_sources if bool(item["discovered"])]
            result.append(
                {
                    "id": model_id,
                    "enabled": bool(model["enabled"]),
                    "manual": bool(model["manual"]),
                    "removed": not bool(model["manual"]) and not discovered_sources,
                    "sourceCount": len(discovered_sources) if not bool(model["manual"]) else len(model_sources),
                    "enabledSourceCount": len(active_sources),
                    "updatedAt": float(model["updated_at"]),
                    "sources": [
                        {
                            "upstreamId": str(item["upstream_id"]),
                            "enabled": bool(item["enabled"]),
                            "discovered": bool(item["discovered"]),
                        }
                        for item in model_sources
                    ],
                }
            )
        return result

    def _connect(self) -> sqlite3.Connection:
        """创建带字典行访问的短连接。"""
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection
