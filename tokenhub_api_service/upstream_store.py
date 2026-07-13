"""持久化多组上游 Base URL 与 API Key。"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from .config import normalize_base_url


@dataclass(frozen=True)
class UpstreamRecord:
    """描述不包含 API Key 明文的上游记录。"""

    id: str
    alias: str
    base_url: str
    masked_key: str
    enabled: bool = True
    max_concurrency: int | None = None


class UpstreamStore:
    """使用注册表和独立权限文件保存上游。"""

    def __init__(self, root: Path | str) -> None:
        """初始化私有目录并收紧权限。"""
        self.root = Path(root).expanduser().resolve()
        self.keys_path = self.root / "keys"
        self.registry_path = self.root / "registry.json"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.keys_path.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)
        os.chmod(self.keys_path, 0o700)
        if not self.registry_path.exists():
            self._write_registry([])

    def list(self) -> list[UpstreamRecord]:
        """按注册表顺序返回全部上游。"""
        return [self._record_from_dict(item) for item in self._read_registry()]

    def get(self, upstream_id: str) -> UpstreamRecord:
        """读取单条上游，不暴露密钥明文。"""
        record = next((item for item in self.list() if item.id == upstream_id), None)
        if record is None:
            raise KeyError(upstream_id)
        return record

    def create(
        self,
        *,
        alias: str,
        base_url: str,
        api_key: str,
        max_concurrency: int | None = None,
        enabled: bool = True,
    ) -> UpstreamRecord:
        """创建上游并把密钥写入独立文件。"""
        normalized_url = normalize_base_url(base_url)
        normalized_key = self._validate_key(api_key)
        self._validate_concurrency(max_concurrency)
        for record in self.list():
            if record.base_url == normalized_url and self.reveal_key(record.id) == normalized_key:
                raise ValueError("upstream already exists")
        record = UpstreamRecord(
            id=uuid.uuid4().hex,
            alias=self._validate_alias(alias),
            base_url=normalized_url,
            masked_key=mask_api_key(normalized_key),
            enabled=bool(enabled),
            max_concurrency=max_concurrency,
        )
        self._write_key(record.id, normalized_key)
        self._write_registry([*self.list(), record])
        return record

    def update(
        self,
        upstream_id: str,
        *,
        alias: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        enabled: bool | None = None,
        max_concurrency: int | None | object = ...,
    ) -> UpstreamRecord:
        """按白名单字段更新上游。"""
        current = self.get(upstream_id)
        next_key = self._validate_key(api_key) if api_key is not None else None
        if max_concurrency is not ...:
            self._validate_concurrency(max_concurrency)
        updated = replace(
            current,
            alias=self._validate_alias(alias) if alias is not None else current.alias,
            base_url=normalize_base_url(base_url) if base_url is not None else current.base_url,
            masked_key=mask_api_key(next_key) if next_key is not None else current.masked_key,
            enabled=bool(enabled) if enabled is not None else current.enabled,
            max_concurrency=current.max_concurrency if max_concurrency is ... else max_concurrency,
        )
        if next_key is not None:
            self._write_key(upstream_id, next_key)
        self._write_registry([updated if item.id == upstream_id else item for item in self.list()])
        return updated

    def delete(self, upstream_id: str) -> None:
        """删除注册记录及对应密钥文件。"""
        self.get(upstream_id)
        self._write_registry([item for item in self.list() if item.id != upstream_id])
        self._key_path(upstream_id).unlink(missing_ok=True)

    def reveal_key(self, upstream_id: str) -> str:
        """按需读取单条密钥明文。"""
        path = self._key_path(upstream_id)
        if not path.exists():
            raise KeyError(upstream_id)
        data = json.loads(path.read_text(encoding="utf-8"))
        value = data.get("api_key") if isinstance(data, dict) else None
        if not isinstance(value, str) or not value:
            raise KeyError(upstream_id)
        return value

    def _read_registry(self) -> list[dict[str, Any]]:
        """读取注册表并容忍首次空文件。"""
        data = json.loads(self.registry_path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("upstream registry must be a list")
        return [item for item in data if isinstance(item, dict)]

    def _write_registry(self, records: list[UpstreamRecord] | list[dict[str, Any]]) -> None:
        """原子替换注册表，避免半写入。"""
        payload = [asdict(item) if isinstance(item, UpstreamRecord) else item for item in records]
        self._atomic_json(self.registry_path, payload, mode=0o600)

    def _write_key(self, upstream_id: str, api_key: str) -> None:
        """原子写入权限受限的密钥文件。"""
        self._atomic_json(self._key_path(upstream_id), {"api_key": api_key}, mode=0o600)

    @staticmethod
    def _atomic_json(path: Path, value: Any, *, mode: int) -> None:
        """在同目录写临时文件后原子替换目标。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary_path, mode)
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _record_from_dict(value: dict[str, Any]) -> UpstreamRecord:
        """把注册表字典转换成稳定数据类。"""
        return UpstreamRecord(
            id=str(value["id"]),
            alias=str(value["alias"]),
            base_url=str(value["base_url"]),
            masked_key=str(value["masked_key"]),
            enabled=bool(value.get("enabled", True)),
            max_concurrency=value.get("max_concurrency"),
        )

    def _key_path(self, upstream_id: str) -> Path:
        """返回上游密钥文件路径。"""
        return self.keys_path / f"{upstream_id}.json"

    @staticmethod
    def _validate_alias(value: str | None) -> str:
        """拒绝空别名。"""
        text = str(value or "").strip()
        if not text:
            raise ValueError("alias must not be blank")
        return text

    @staticmethod
    def _validate_key(value: str | None) -> str:
        """拒绝空 API Key。"""
        text = str(value or "").strip()
        if not text:
            raise ValueError("api_key must not be blank")
        return text

    @staticmethod
    def _validate_concurrency(value: object) -> None:
        """并发上限只允许空值或正整数。"""
        if value is None:
            return
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("max_concurrency must be a positive integer")


def mask_api_key(api_key: str) -> str:
    """显示 Key 的短前缀和末尾四位。"""
    if len(api_key) <= 4:
        return "****"
    return f"{api_key[:3]}****{api_key[-4:]}"
