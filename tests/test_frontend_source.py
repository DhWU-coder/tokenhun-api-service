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
