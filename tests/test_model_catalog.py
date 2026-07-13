from pathlib import Path

from tokenhub_api_service.model_catalog import ModelCatalog


def test_model_catalog_合并来源并输出启用模型(tmp_path: Path) -> None:
    """同名模型应合并，并保留所有来源。"""
    catalog = ModelCatalog(tmp_path / "state.sqlite3")
    catalog.replace_discovered("up-a", ["gpt-4o", "claude-sonnet"])
    catalog.replace_discovered("up-b", ["gpt-4o", "gemini-pro"])

    snapshot = catalog.snapshot()

    gpt = next(item for item in snapshot if item["id"] == "gpt-4o")
    assert gpt["sourceCount"] == 2
    assert gpt["enabledSourceCount"] == 2
    assert catalog.available_upstream_ids("gpt-4o") == {"up-a", "up-b"}


def test_model_catalog_全局禁用保留来源开关(tmp_path: Path) -> None:
    """全局禁用不应覆盖各来源原有设置。"""
    catalog = ModelCatalog(tmp_path / "state.sqlite3")
    catalog.replace_discovered("up-a", ["gpt-4o"])
    catalog.replace_discovered("up-b", ["gpt-4o"])
    catalog.set_source_enabled("gpt-4o", "up-b", False)

    catalog.set_global_enabled("gpt-4o", False)
    assert catalog.available_upstream_ids("gpt-4o") == set()
    catalog.set_global_enabled("gpt-4o", True)

    assert catalog.available_upstream_ids("gpt-4o") == {"up-a"}


def test_model_catalog_批量操作只修改指定模型(tmp_path: Path) -> None:
    """批量启停必须限制在调用方选择的模型集合。"""
    catalog = ModelCatalog(tmp_path / "state.sqlite3")
    catalog.replace_discovered("up-a", ["a", "b", "c"])

    catalog.set_global_enabled_many(["a", "c"], False)

    states = {item["id"]: item["enabled"] for item in catalog.snapshot()}
    assert states == {"a": False, "b": True, "c": False}


def test_model_catalog_同步消失模型时保留历史状态(tmp_path: Path) -> None:
    """上游不再返回的模型应标记移除而不是删除。"""
    catalog = ModelCatalog(tmp_path / "state.sqlite3")
    catalog.replace_discovered("up-a", ["old-model"])
    catalog.set_global_enabled("old-model", False)

    catalog.replace_discovered("up-a", ["new-model"])

    old_model = next(item for item in catalog.snapshot() if item["id"] == "old-model")
    assert old_model["enabled"] is False
    assert old_model["sourceCount"] == 0
    assert old_model["removed"] is True
