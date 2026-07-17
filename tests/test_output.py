"""output.paste_text 的测试：剪贴板/键盘全部打桩，验证调用序列。"""
import pytest

import output


class _Clip:
    def __init__(self):
        self.copied = []

    def copy(self, text):
        self.copied.append(text)

    def paste(self):
        return ""


class _Pressed:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _Kbd:
    def __init__(self):
        self.events = []

    def pressed(self, key):
        self.events.append(("pressed", key))
        return _Pressed()

    def press(self, key):
        self.events.append(("press", key))

    def release(self, key):
        self.events.append(("release", key))


@pytest.fixture
def _stubbed(monkeypatch):
    clip, kbd = _Clip(), _Kbd()
    monkeypatch.setattr(output, "pyperclip", clip)
    monkeypatch.setattr(output, "_kbd", kbd)
    return clip, kbd


def test_empty_text_is_noop(_stubbed):
    clip, kbd = _stubbed
    output.paste_text("")
    output.paste_text("   ")
    assert clip.copied == []
    assert kbd.events == []


def test_copy_then_cmd_v(_stubbed):
    clip, kbd = _stubbed
    output.paste_text("  你好，世界  ", restore_clipboard=False)

    assert clip.copied == ["你好，世界"]  # 去掉了首尾空白
    kinds = [e[0] for e in kbd.events]
    assert kinds == ["pressed", "press", "release"]  # 按住 cmd → v → 松开
