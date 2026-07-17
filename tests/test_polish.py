"""polish.polish 的测试：用假 OpenAI client 验证成功、回退、上下文拼接。"""
import polish


def _client_returning(text, capture=None):
    class _Completions:
        def create(self, model=None, messages=None, temperature=None, max_tokens=None):
            if capture is not None:
                capture.update(model=model, messages=messages)

            class _Message:
                content = text

            class _Choice:
                message = _Message()

            class _Resp:
                choices = [_Choice()]

            return _Resp()

    class _Chat:
        completions = _Completions()

    class _Client:
        chat = _Chat()

    return _Client()


def _use_client(monkeypatch, client, model="test-model"):
    monkeypatch.setattr(polish, "_clients", {"deepseek": (client, model)})


def test_returns_cleaned_text(monkeypatch):
    _use_client(monkeypatch, _client_returning("整理后的文本"))
    assert polish.polish("原始转写") == "整理后的文本"


def test_empty_input_shortcut():
    assert polish.polish("   ") == ""


def test_failure_falls_back_to_raw(monkeypatch):
    class _BrokenCompletions:
        def create(self, **kwargs):
            raise RuntimeError("网络超时")

    class _Chat:
        completions = _BrokenCompletions()

    class _Client:
        chat = _Chat()

    _use_client(monkeypatch, _Client())
    assert polish.polish("原始转写") == "原始转写"


def test_empty_response_falls_back_to_raw(monkeypatch):
    _use_client(monkeypatch, _client_returning(""))
    assert polish.polish("原始转写") == "原始转写"


def test_vocab_and_context_in_messages(monkeypatch, ):
    import config

    monkeypatch.setattr(config, "VOCAB", ["Claude Code"])
    capture = {}
    _use_client(monkeypatch, _client_returning("ok", capture=capture))

    polish.polish(
        "说一下克劳德寇德",
        preceding_text="前文内容",
        recent=["上次口述"],
        app_name="微信",
    )

    system, user = capture["messages"][0]["content"], capture["messages"][1]["content"]
    # 词表进 system，清洗模型据此把音译错词还原成正确写法
    assert "Claude Code" in system
    # 上下文全部进 user，且本次口述也在
    assert "前文内容" in user
    assert "上次口述" in user
    assert "微信" in user
    assert "说一下克劳德寇德" in user
    # 附带上下文时，system 里追加了"不要重复上下文"的约束
    assert "绝不要重复或包含任何上下文内容" in system
