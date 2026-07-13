from pathlib import Path
import re


def test_web_ui不使用浏览器默认弹窗() -> None:
    # 默认弹窗会破坏控制台的统一视觉和错误反馈体验。
    source_dir = Path(__file__).resolve().parents[1] / "frontend" / "src"
    source = "\n".join(path.read_text(encoding="utf-8") for path in source_dir.glob("*.tsx"))

    assert "window.prompt" not in source
    assert "window.confirm" not in source
    assert "window.alert" not in source


def test_配置工具栏操作按钮保留明确间距() -> None:
    # 取消和保存是相邻操作，需要稳定间距以降低误触概率。
    styles = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "styles.css").read_text(encoding="utf-8")
    rule = re.search(r"\.toolbar-actions\s*\{(?P<body>[^}]*)\}", styles)

    assert rule is not None
    assert re.search(r"gap:\s*12px", rule.group("body"))


def test_模型下拉项使用细分隔线而不是独立粗框() -> None:
    # 大量模型应呈现为连续列表，不能继承浏览器默认按钮外框。
    styles = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "styles.css").read_text(encoding="utf-8")
    item_rule = re.search(r"\.model-combobox-list button\s*\{(?P<body>[^}]*)\}", styles)
    separator_rule = re.search(r"\.model-combobox-list button \+ button\s*\{(?P<body>[^}]*)\}", styles)

    assert item_rule is not None
    item_body = item_rule.group("body")
    assert re.search(r"display:\s*flex", item_body)
    assert re.search(r"border:\s*0", item_body)
    assert re.search(r"font:\s*inherit", item_body)
    assert re.search(r"text-align:\s*left", item_body)
    assert separator_rule is not None
    assert re.search(r"border-top:\s*1px", separator_rule.group("body"))
