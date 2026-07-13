import stat
from pathlib import Path

import pytest

from tokenhub_api_service.upstream_store import UpstreamStore


def test_upstream_store_新增记录时分离保存密钥(tmp_path: Path) -> None:
    """列表只能暴露掩码，明文应保存在权限受限的独立文件。"""
    store = UpstreamStore(tmp_path / ".tokenhub")

    record = store.create(
        alias="主线路",
        base_url="https://example.com/v1",
        api_key="sk-secret-abcd",
        max_concurrency=3,
    )

    assert record.base_url == "https://example.com"
    assert record.masked_key == "sk-****abcd"
    assert record.max_concurrency == 3
    assert "sk-secret-abcd" not in (tmp_path / ".tokenhub" / "registry.json").read_text(encoding="utf-8")
    key_path = tmp_path / ".tokenhub" / "keys" / f"{record.id}.json"
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    assert store.reveal_key(record.id) == "sk-secret-abcd"


def test_upstream_store_更新密钥后掩码同步变化(tmp_path: Path) -> None:
    """替换 Key 后旧明文不可再读取。"""
    store = UpstreamStore(tmp_path / ".tokenhub")
    record = store.create(alias="线路", base_url="https://one.example", api_key="old-key-1111")

    updated = store.update(record.id, api_key="new-key-9999", enabled=False)

    assert updated.masked_key.endswith("9999")
    assert updated.enabled is False
    assert store.reveal_key(record.id) == "new-key-9999"


def test_upstream_store_删除记录时删除密钥文件(tmp_path: Path) -> None:
    """删除上游必须同步清理对应密钥。"""
    store = UpstreamStore(tmp_path / ".tokenhub")
    record = store.create(alias="线路", base_url="https://one.example", api_key="secret")

    store.delete(record.id)

    assert store.list() == []
    with pytest.raises(KeyError):
        store.reveal_key(record.id)


def test_upstream_store_拒绝重复_base_url_和_key(tmp_path: Path) -> None:
    """完全相同的上游凭据不应被重复添加。"""
    store = UpstreamStore(tmp_path / ".tokenhub")
    store.create(alias="线路一", base_url="https://one.example", api_key="secret")

    with pytest.raises(ValueError, match="already exists"):
        store.create(alias="线路二", base_url="https://one.example/v1", api_key="secret")
