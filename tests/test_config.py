"""config.build_polish_prompt 的纯逻辑测试：风格选择 + VOCAB 注入。"""
import config


def test_style_selected():
    prompt = config.build_polish_prompt(style="口语")
    assert prompt.startswith(config.POLISH_STYLES["口语"])
    # 公共规则始终附加
    assert "只输出整理后的正文" in prompt


def test_unknown_style_falls_back_to_default():
    prompt = config.build_polish_prompt(style="不存在的风格")
    assert prompt.startswith(config.POLISH_STYLES[config.POLISH_STYLE])


def test_vocab_injected(monkeypatch):
    monkeypatch.setattr(config, "VOCAB", ["Claude Code", "张伟"])
    prompt = config.build_polish_prompt(style="书面")
    assert "Claude Code" in prompt
    assert "张伟" in prompt
    assert "原样保留" in prompt


def test_extra_vocab_merged(monkeypatch):
    monkeypatch.setattr(config, "VOCAB", ["Claude Code"])
    prompt = config.build_polish_prompt(style="书面", extra_vocab=["repo"])
    assert "Claude Code" in prompt
    assert "repo" in prompt


def test_empty_vocab_no_section(monkeypatch):
    monkeypatch.setattr(config, "VOCAB", [])
    prompt = config.build_polish_prompt(style="书面", extra_vocab=[])
    assert "专有名词" not in prompt
