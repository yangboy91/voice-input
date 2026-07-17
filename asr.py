"""阿里云 Paraformer 流式语音识别封装。

用法：
    session = ParaformerSession()
    session.start()
    session.feed(pcm_bytes)   # 在录音过程中不断喂 16k/16bit/mono 的 PCM
    ...
    text = session.stop()     # 返回最终整段文本
"""
import threading

import config  # 必须先导入：它在顶部给 ssl 打了 certifi 补丁，要早于 dashscope/aiohttp

import dashscope
from dashscope.audio.asr import Recognition, RecognitionCallback, RecognitionResult

dashscope.api_key = config.DASHSCOPE_API_KEY


def _safe(result, attr):
    """安全读取 SDK 结果对象的属性（它的 __getattr__ 对未知属性会抛错）。"""
    try:
        return getattr(result, attr, None)
    except Exception:
        return None


class _Collector(RecognitionCallback):
    """收集流式返回的句子，并安全捕获错误。"""

    def __init__(self):
        self.finalized = []   # 已确定的句子
        self.partial = ""     # 当前未结束的句子
        self.error = None     # 服务端错误信息（如有）
        self.running = True

    def on_close(self):
        self.running = False

    def on_complete(self):
        self.running = False

    def on_error(self, result):
        self.running = False
        # 不要用 str(result)：SDK 的 __str__ 有 headers 的 bug，会把真实信息吞掉
        code = _safe(result, "status_code") or _safe(result, "code")
        msg = _safe(result, "message")
        out = _safe(result, "output")
        self.error = f"code={code} | message={msg} | output={out}"
        print(f"[ASR错误] {self.error}")

    def on_event(self, result: RecognitionResult):
        sentence = result.get_sentence()
        if not sentence:
            return
        # realtime-v2 可能返回单个 dict，也可能返回 dict 列表
        sentences = sentence if isinstance(sentence, list) else [sentence]
        for s in sentences:
            if not isinstance(s, dict):
                continue
            text = s.get("text", "")
            if not text:
                continue
            if RecognitionResult.is_sentence_end(s):
                self.finalized.append(text)
                self.partial = ""
            else:
                self.partial = text

    def full_text(self) -> str:
        return "".join(self.finalized) + self.partial


class ParaformerSession:
    def __init__(self):
        self._collector = None
        self._recognition = None
        self.last_error = None

    def start(self):
        self._collector = _Collector()
        kwargs = dict(
            model=config.ASR_MODEL,
            format="pcm",
            sample_rate=config.SAMPLE_RATE,
            callback=self._collector,
        )
        # 热词偏置：把 VOCAB 建的热词表传进去，让名字/术语听得更准
        import hotwords
        vid = hotwords.get_paraformer_vocabulary_id()
        if vid:
            kwargs["vocabulary_id"] = vid
        self._recognition = Recognition(**kwargs)
        self._recognition.start()

    def feed(self, pcm_bytes: bytes):
        # 会话已被服务端关闭/出错后，不再喂，避免 send_audio_frame 抛 "has stopped"
        if self._recognition is None or self._collector is None:
            return
        if not self._collector.running:
            return
        try:
            self._recognition.send_audio_frame(pcm_bytes)
        except Exception:
            self._collector.running = False

    def feed_context(self, preceding=None, recent=None):
        """云端 Paraformer 流式没有逐会话的上下文接口——偏置已在 start 时通过
        热词表(vocabulary_id)生效。空实现，保持与本地后端一致的接口。"""

    def stop(self, timeout: float = 8.0) -> str:
        """结束识别并返回最终文本。
        stop() 内部要等服务端的完结回调，网络卡死时可能一直阻塞（界面卡在
        ⏳）——起个看门狗：超时就拿目前已收到的文本返回，保证不卡死。"""
        recognition = self._recognition
        collector = self._collector
        if recognition is None or collector is None:
            return ""
        done = threading.Event()

        def _finalize():
            try:
                recognition.stop()
            except Exception:
                pass
            finally:
                done.set()

        threading.Thread(target=_finalize, daemon=True).start()
        if not done.wait(timeout):
            collector.error = collector.error or f"识别服务响应超时({timeout:.0f}s)，仅返回已收到部分"
            print("[ASR] stop 超时，返回当前已识别文本")
        text = collector.full_text().strip()
        self.last_error = collector.error
        self._recognition = None
        self._collector = None
        return text
