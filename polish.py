"""把口语转写清洗成干净书面文本。

后端可选：DeepSeek 云端，或本地 Ollama——两者都是 OpenAI 兼容接口，
只是 base_url/model/key 不同。任何失败/超时都回退原始文本，保证不影响输入。

English: Polish spoken transcript into clean text. Backend is pluggable
(DeepSeek cloud or local Ollama) via config.POLISH_BACKEND.
"""
from openai import OpenAI

import config

_clients = {}


def _client_and_model():
    """按 config.POLISH_BACKEND 返回 (OpenAI client, model 名)，按后端缓存。"""
    backend = config.POLISH_BACKEND
    if backend not in _clients:
        if backend == "ollama":
            _clients[backend] = (
                OpenAI(api_key="ollama", base_url=config.OLLAMA_BASE_URL,
                       timeout=config.POLISH_TIMEOUT),
                config.OLLAMA_MODEL,
            )
        else:  # deepseek（默认）
            _clients[backend] = (
                OpenAI(api_key=config.DEEPSEEK_API_KEY, base_url=config.DEEPSEEK_BASE_URL,
                       timeout=config.POLISH_TIMEOUT),
                config.DEEPSEEK_MODEL,
            )
    return _clients[backend]


def polish(raw_text, preceding_text=None, recent=None, style=None, extra_vocab=None,
           app_name=None):
    """清洗本次口述。可选上下文（正在输入的应用、光标前文字、最近口述）会一并
    喂给模型，帮它理解语义、自然衔接上文、统一术语、贴合场景——全部塞进这
    一次调用，不增加额外往返。"""
    raw_text = raw_text.strip()
    if not raw_text:
        return ""

    system = config.build_polish_prompt(style=style, extra_vocab=extra_vocab)

    parts = []
    has_ctx = False
    if app_name:
        parts.append("【我正在输入的应用（仅供贴合场景语气）】\n" + app_name)
        has_ctx = True
    if preceding_text:
        parts.append("【光标前已有的文字（仅供理解上下文，绝不要重复或包含它）】\n" + preceding_text)
        has_ctx = True
    if recent:
        joined = "\n".join(t[:200] for t in recent if t)
        if joined:
            parts.append("【我最近几次的口述（仅供统一术语/语气）】\n" + joined)
            has_ctx = True
    parts.append("【需要整理的本次口述】\n" + raw_text)
    user = "\n\n".join(parts)

    if has_ctx:
        system += (
            "\n注意：用户可能附带【我正在输入的应用】【光标前已有的文字】和【最近的口述】作为上下文，"
            "只为帮你理解语义、自然衔接上文、统一术语、让语气贴合当前应用场景；"
            "你只需输出对【需要整理的本次口述】的整理结果，"
            "让它能顺畅接在光标前文字之后，但绝不要重复或包含任何上下文内容。"
        )

    client, model = _client_and_model()
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.2,
            max_tokens=2048,
        )
        cleaned = resp.choices[0].message.content.strip()
        return cleaned or raw_text
    except Exception as e:
        print(f"[polish] 清洗失败({config.POLISH_BACKEND})，回退原始文本: {e}")
        return raw_text
