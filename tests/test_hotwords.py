"""hotwords 的偏置逻辑测试：词条清洗、语种判断、哈希、缓存、热词表构建。

全部离线跑：建表路径用注入 sys.modules 的假 dashscope 验证，不发真实网络请求。
"""
import json
import sys
import time
import types

import pytest

import config
import hotwords


@pytest.fixture
def _clean_state(monkeypatch, tmp_path):
    """每个用例都用独立的小 VOCAB / 假 key / 临时缓存文件，并复位全局 _vocab_id。"""
    monkeypatch.setattr(config, "VOCAB", ["Claude Code", "张伟"])
    monkeypatch.setattr(config, "DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(config, "ASR_BACKEND", "paraformer")
    monkeypatch.setattr(config, "HOTWORDS_ENABLED", True)
    monkeypatch.setattr(hotwords, "_CACHE", str(tmp_path / "paraformer_vocab.json"))
    monkeypatch.setattr(hotwords, "_vocab_id", None)


def _fake_dashscope(monkeypatch, vid="vid-test", fail=False):
    """注入假 dashscope，记录 create/delete 调用；fail=True 时 create 抛错。"""
    calls = {}

    class FakeVocabularyService:
        def create_vocabulary(self, target_model, prefix, vocabulary):
            if fail:
                raise RuntimeError("不应该走到建表")
            calls["create"] = {
                "target_model": target_model,
                "prefix": prefix,
                "vocabulary": vocabulary,
            }
            return vid

        def delete_vocabulary(self, old_vid):
            calls.setdefault("deleted", []).append(old_vid)

    dash = types.ModuleType("dashscope")
    audio = types.ModuleType("dashscope.audio")
    asr_mod = types.ModuleType("dashscope.audio.asr")
    asr_mod.VocabularyService = FakeVocabularyService
    audio.asr = asr_mod
    dash.audio = audio
    monkeypatch.setitem(sys.modules, "dashscope", dash)
    monkeypatch.setitem(sys.modules, "dashscope.audio", audio)
    monkeypatch.setitem(sys.modules, "dashscope.audio.asr", asr_mod)
    return calls


def _wait_vid(timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        vid = hotwords.get_paraformer_vocabulary_id()
        if vid:
            return vid
        time.sleep(0.05)
    return None


# ---------- 纯函数 ----------

def test_items_strips_and_drops_empty(monkeypatch):
    monkeypatch.setattr(config, "VOCAB", [" Claude Code ", "", "  ", "Kimi"])
    assert hotwords._items() == ["Claude Code", "Kimi"]


def test_lang_by_word():
    assert hotwords._lang("Claude Code") == "en"   # 纯 ASCII 按英文注册
    assert hotwords._lang("Next.js") == "en"
    assert hotwords._lang("张伟") == "zh"
    assert hotwords._lang("月之暗面") == "zh"


def test_hash_sensitive_to_items_and_key(monkeypatch):
    monkeypatch.setattr(config, "DASHSCOPE_API_KEY", "key-a")
    h1 = hotwords._hash(["a"], "model")
    h2 = hotwords._hash(["b"], "model")
    monkeypatch.setattr(config, "DASHSCOPE_API_KEY", "key-b")
    h3 = hotwords._hash(["a"], "model")
    assert h1 != h2 and h1 != h3


def test_whisper_initial_prompt(monkeypatch):
    monkeypatch.setattr(config, "VOCAB", ["Claude Code", "张伟"])
    monkeypatch.setattr(config, "HOTWORDS_ENABLED", True)
    prompt = hotwords.whisper_initial_prompt()
    assert "Claude Code" in prompt and "张伟" in prompt

    monkeypatch.setattr(config, "HOTWORDS_ENABLED", False)
    assert hotwords.whisper_initial_prompt() is None

    monkeypatch.setattr(config, "HOTWORDS_ENABLED", True)
    monkeypatch.setattr(config, "VOCAB", [])
    assert hotwords.whisper_initial_prompt() is None


# ---------- prepare_async：短路 / 缓存命中 / 重建 ----------

def test_prepare_noop_when_not_paraformer(_clean_state, monkeypatch):
    monkeypatch.setattr(config, "ASR_BACKEND", "local")
    hotwords.prepare_async()
    assert hotwords.get_paraformer_vocabulary_id() is None


def test_prepare_noop_when_vocab_empty(_clean_state, monkeypatch):
    monkeypatch.setattr(config, "VOCAB", [])
    hotwords.prepare_async()
    assert hotwords.get_paraformer_vocabulary_id() is None


def test_prepare_uses_cache_without_network(_clean_state, monkeypatch):
    items = hotwords._items()
    h = hotwords._hash(items, config.ASR_MODEL)
    with open(hotwords._CACHE, "w") as f:
        json.dump({"hash": h, "vocabulary_id": "vid-cached"}, f)
    calls = _fake_dashscope(monkeypatch, fail=True)  # 命中缓存就不许碰网络

    hotwords.prepare_async()
    time.sleep(0.2)  # 给（不该存在的）后台线程一点时间
    assert hotwords.get_paraformer_vocabulary_id() == "vid-cached"
    assert "create" not in calls


def test_prepare_rebuilds_when_cache_stale(_clean_state, monkeypatch):
    calls = _fake_dashscope(monkeypatch, vid="vid-new")

    hotwords.prepare_async()
    assert _wait_vid() == "vid-new"

    created = calls["create"]
    assert created["target_model"] == config.ASR_MODEL
    assert created["prefix"] == config.HOTWORD_PREFIX
    vocab = {w["text"]: w for w in created["vocabulary"]}
    assert vocab["Claude Code"]["lang"] == "en"
    assert vocab["张伟"]["lang"] == "zh"
    assert all(w["weight"] == config.HOTWORD_WEIGHT for w in vocab.values())

    # 缓存落盘，下次启动直接命中
    with open(hotwords._CACHE) as f:
        saved = json.load(f)
    assert saved["vocabulary_id"] == "vid-new"
    assert saved["hash"] == hotwords._hash(hotwords._items(), config.ASR_MODEL)


def test_prepare_failure_stays_silent(_clean_state, monkeypatch):
    _fake_dashscope(monkeypatch, fail=True)

    hotwords.prepare_async()  # 建表失败只打印，不抛、不影响识别
    time.sleep(0.5)
    assert hotwords.get_paraformer_vocabulary_id() is None
