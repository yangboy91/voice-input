"""asr._Collector 的流式文本拼接逻辑测试（不碰网络，用假结果对象）。"""
import pytest

import asr


class _FakeResult:
    """模拟 SDK 的 RecognitionResult：只需要 get_sentence()。"""

    def __init__(self, sentence):
        self._sentence = sentence

    def get_sentence(self):
        return self._sentence


@pytest.fixture
def _patch_sentence_end(monkeypatch):
    """用 dict 里的 "end" 键当句子结束标记，替换 SDK 的判定方法。"""
    monkeypatch.setattr(
        asr.RecognitionResult,
        "is_sentence_end",
        staticmethod(lambda s: bool(s.get("end"))),
    )


def test_partial_then_final(_patch_sentence_end):
    c = asr._Collector()
    c.on_event(_FakeResult({"text": "你好"}))
    assert c.full_text() == "你好"  # 未完结时走 partial

    c.on_event(_FakeResult({"text": "你好，世界", "end": True}))
    assert c.full_text() == "你好，世界"  # 完结后 partial 清空


def test_multiple_sentences_concat(_patch_sentence_end):
    c = asr._Collector()
    c.on_event(_FakeResult({"text": "第一句。", "end": True}))
    c.on_event(_FakeResult({"text": "第二句。", "end": True}))
    c.on_event(_FakeResult({"text": "还没完"}))
    assert c.full_text() == "第一句。第二句。还没完"


def test_list_shape_event(_patch_sentence_end):
    """realtime-v2 有时会返回 dict 列表。"""
    c = asr._Collector()
    c.on_event(_FakeResult([{"text": "甲", "end": True}, {"text": "乙", "end": True}]))
    assert c.full_text() == "甲乙"


def test_empty_and_bad_events_ignored(_patch_sentence_end):
    c = asr._Collector()
    c.on_event(_FakeResult(None))
    c.on_event(_FakeResult({"text": ""}))
    c.on_event(_FakeResult({"no_text": 1}))
    c.on_event(_FakeResult(["不是dict", 42]))
    assert c.full_text() == ""


def test_error_captured_without_str_bug():
    c = asr._Collector()
    c.on_error(object())  # 裸对象也不许抛错（SDK 的 __str__ 有 bug，不能调）
    assert c.error and "code=" in c.error
    assert c.running is False
