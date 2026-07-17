"""context 的纯逻辑测试：口述历史滚动缓冲 + 按 app 套配置。"""
import types

import config
import context


def test_history_add_and_recent():
    h = context.DictationHistory(size=3, window_sec=180)
    h.add("  第一句  ")
    h.add("   ")   # 空白不入
    h.add("")
    h.add("第二句")
    assert h.recent() == ["第一句", "第二句"]


def test_history_maxlen_evicts_oldest():
    h = context.DictationHistory(size=2, window_sec=180)
    for i in range(3):
        h.add(f"第{i}句")
    assert h.recent() == ["第1句", "第2句"]


def test_history_window_expiry(monkeypatch):
    # 用可控的假时钟：add 之后把时间往前拨，超出窗口的条目应被丢掉
    clock = {"t": 1000.0}
    monkeypatch.setattr(context, "time", types.SimpleNamespace(time=lambda: clock["t"]))

    h = context.DictationHistory(size=5, window_sec=60)
    h.add("旧内容")
    clock["t"] += 61                      # 过了 61 秒，超出 60 秒窗口
    assert h.recent() == []

    h.add("新内容")
    clock["t"] += 30                      # 窗口内的保留
    assert h.recent() == ["新内容"]


def test_app_profile(monkeypatch):
    assert context.app_profile(None) == {}
    monkeypatch.setattr(config, "APP_PROFILES", {"com.apple.mail": {"style": "邮件"}})
    assert context.app_profile("com.apple.mail") == {"style": "邮件"}
    assert context.app_profile("com.unknown") == {}
