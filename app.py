"""语音输入 — macOS 菜单栏原型。

按住热键(默认右 Option)说话 → 松开 → Paraformer 转写 → DeepSeek 清洗 → 粘贴到光标处。

运行: python app.py
需要授予：麦克风权限 + 辅助功能(Accessibility)权限。
"""
import threading
import time

import rumps
import sounddevice as sd
from pynput import keyboard

import config
import context
from polish import polish
from output import paste_text


def make_asr_session():
    """按 config.ASR_BACKEND 返回对应的识别会话（云 Paraformer / 本地 Whisper）。"""
    if config.ASR_BACKEND == "local":
        from asr_local import LocalWhisperSession
        return LocalWhisperSession()
    from asr import ParaformerSession
    return ParaformerSession()

def keycode_of(key):
    """从 pynput 的按键对象里取出 macOS 键码(keycode)。
    特殊键(Option/Cmd 等)在 key.value.vk，普通字符键在 key.vk。"""
    val = getattr(key, "value", None)
    if val is not None and getattr(val, "vk", None) is not None:
        return val.vk
    return getattr(key, "vk", None)


def run_on_main(fn):
    """AppKit 的 UI 更新必须在主线程执行。本 app 的回调跑在 pynput 监听线程
    和后台工作线程上，改菜单栏图标/菜单一律经这里派发，避免偶发崩溃。"""
    try:
        from Foundation import NSOperationQueue
        NSOperationQueue.mainQueue().addOperationWithBlock_(fn)
    except Exception:
        fn()


IDLE_TITLE = "🎤"
REC_TITLE = "🔴"
BUSY_TITLE = "⏳"


class VoiceInputApp(rumps.App):
    def __init__(self):
        super().__init__("语音输入", title=IDLE_TITLE, quit_button="退出")
        self.polish_item = rumps.MenuItem("语义清洗 (DeepSeek)", callback=self.toggle_polish)
        self.polish_item.state = config.POLISH_ENABLED
        self.context_item = rumps.MenuItem("上下文感知", callback=self.toggle_context)
        self.context_item.state = config.CONTEXT_ENABLED
        self.status_item = rumps.MenuItem("就绪", callback=None)

        # 清洗风格子菜单：单选，点谁切到谁
        self._style_items = {}
        for name in config.POLISH_STYLES:
            item = rumps.MenuItem(name, callback=self.choose_style)
            item.state = (name == config.POLISH_STYLE)
            self._style_items[name] = item
        style_menu = rumps.MenuItem("清洗风格")
        style_menu.update(list(self._style_items.values()))

        self.menu = [self.status_item, None, self.polish_item, self.context_item, style_menu]

        self._recording = False
        self._lock = threading.Lock()
        self._session = None
        self._stream = None
        self._history = context.DictationHistory(
            config.HISTORY_SIZE, config.HISTORY_WINDOW_SEC
        )

        self._hotkey_codes = set(config.HOTKEY_KEYCODES)
        self._listener = keyboard.Listener(
            on_press=self._on_press, on_release=self._on_release
        )
        self._listener.start()
        print(f"[启动] 菜单栏已就绪，热键={config.HOTKEY_NAME} 键码{self._hotkey_codes}，监听中。按住该键说话。")

        # 后台准备热词表（命中缓存即用，否则后台建，不阻塞启动）
        import hotwords
        hotwords.prepare_async()

        self._check_keys()

    # ---------- 配置/状态 ----------
    def _check_keys(self):
        """按实际启用的后端检查 key——全本地(local + ollama)模式不需要任何 key。"""
        missing = []
        if config.ASR_BACKEND == "paraformer" and not config.DASHSCOPE_API_KEY:
            missing.append("DASHSCOPE_API_KEY")
        if (config.POLISH_ENABLED and config.POLISH_BACKEND == "deepseek"
                and not config.DEEPSEEK_API_KEY):
            missing.append("DEEPSEEK_API_KEY")
        if missing:
            self.status_item.title = "缺少: " + ", ".join(missing)
            self._notify("配置缺失", "请在 .env 填入: " + ", ".join(missing))

    def toggle_polish(self, sender):
        sender.state = not sender.state
        config.POLISH_ENABLED = bool(sender.state)

    def toggle_context(self, sender):
        sender.state = not sender.state
        config.CONTEXT_ENABLED = bool(sender.state)

    def choose_style(self, sender):
        config.POLISH_STYLE = sender.title
        for name, item in self._style_items.items():
            item.state = (name == sender.title)
        print(f"[风格] 切换为「{sender.title}」")

    # ---------- 热键 ----------
    def _on_press(self, key):
        code = keycode_of(key)
        if code in self._hotkey_codes and not self._recording:
            self._start_recording()

    def _on_release(self, key):
        code = keycode_of(key)
        if code in self._hotkey_codes and self._recording:
            self._stop_recording()

    # ---------- 录音 ----------
    def _open_input_stream(self):
        """打开麦克风音频流，自动重试瞬时 PortAudio 故障（-9986 等）。
        瞬时错误常见于睡眠唤醒、切音频设备、设备被momentarily占用。"""
        last_err = None
        for attempt in range(3):
            try:
                stream = sd.RawInputStream(
                    samplerate=config.SAMPLE_RATE,
                    blocksize=config.BLOCK_SIZE,
                    dtype=config.DTYPE,
                    channels=config.CHANNELS,
                    callback=self._audio_callback,
                )
                stream.start()
                return stream
            except Exception as e:
                last_err = e
                print(f"[录音] 打开音频流失败(第{attempt + 1}次)：{e}")
                time.sleep(0.15)
                if attempt == 1:
                    # 重置 PortAudio，清掉抖动状态后再试
                    try:
                        sd._terminate()
                        sd._initialize()
                    except Exception:
                        pass
        raise last_err

    def _start_recording(self):
        with self._lock:
            if self._recording:
                return
            session = None
            try:
                session = make_asr_session()
                session.start()
                stream = self._open_input_stream()
            except Exception as e:
                # 音频流没开成但 ASR 会话可能已 start——把它停掉，别泄漏云端连接
                if session is not None:
                    try:
                        session.stop()
                    except Exception:
                        pass
                print(f"[错误] 启动录音失败: {e}")
                self._notify("启动录音失败", str(e))
                return
            self._session = session
            self._stream = stream
            self._recording = True
        self._set_ui(REC_TITLE, "录音中…")
        print("[录音] 开始，说话中…")

    def _audio_callback(self, indata, frames, time_info, status):
        # 先取局部引用再判空：_stop_recording 随时可能把 self._session 置 None
        session = self._session
        if session is not None and self._recording:
            session.feed(bytes(indata))

    def _stop_recording(self):
        with self._lock:
            if not self._recording:
                return
            self._recording = False
            # 把本次的 stream/session 摘成局部变量——之后用户立刻再按热键开新
            # 录音，这边也不会误关/误停新录音的流和会话（修掉原来的竞态）
            stream, session = self._stream, self._session
            self._stream = self._session = None
        # 关麦克风流很快，直接在监听线程做（也避免和新录音的流同时占用设备）；
        # 慢的是 ASR 收尾（stop 要等云端最终句），放到后台线程。
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self._set_ui(BUSY_TITLE, "转写中…")
        threading.Thread(target=self._process, args=(session,), daemon=True).start()

    def _process(self, session):
        try:
            # 上下文先采集、再 stop：本地 Whisper 要在转写前拿到上下文做偏置；
            # 清洗用的也是这同一份，不加额外往返。
            preceding = recent = style = extra_vocab = app_name = None
            if config.CONTEXT_ENABLED:
                bundle_id, app_name = context.frontmost_app()
                profile = context.app_profile(bundle_id)
                style = profile.get("style")
                extra_vocab = profile.get("vocab")
                preceding = context.read_preceding_text(config.PRECEDING_CHARS)
                recent = self._history.recent()
                if session is not None:
                    try:
                        session.feed_context(preceding=preceding, recent=recent)
                    except Exception:
                        pass
                print(f"[上下文] app={app_name} 风格={style} 光标前={len(preceding or '')}字 历史={len(recent or [])}条")

            err = None
            if session is not None:
                text = session.stop()
                err = session.last_error
            else:
                text = ""
            print(f"[转写] {text!r}" + (f"  [错误] {err}" if err else ""))
            if not text:
                if not self._recording:
                    self._set_ui(IDLE_TITLE, "识别出错" if err else "没听到内容")
                return
            if config.POLISH_ENABLED:
                if not self._recording:
                    self._set_ui(status="清洗中…")
                text = polish(text, preceding_text=preceding, recent=recent,
                              style=style, extra_vocab=extra_vocab, app_name=app_name)
                print(f"[清洗] {text!r}")
            paste_text(text)
            self._history.add(text)
            preview = text[:20] + ("…" if len(text) > 20 else "")
            if not self._recording:
                self._set_ui(status="已输入: " + preview)
        except Exception as e:
            self._notify("处理失败", str(e))
            if not self._recording:
                self._set_ui(status="出错: " + str(e)[:30])
        finally:
            # 用户可能已经开始下一段录音——别把人家的 🔴 抹掉
            if not self._recording:
                self._set_ui(title=IDLE_TITLE)

    # ---------- 工具 ----------
    def _set_ui(self, title=None, status=None):
        """更新菜单栏图标/状态文案（自动派发到主线程）。"""
        def _apply():
            if title is not None:
                self.title = title
            if status is not None:
                self.status_item.title = status
        run_on_main(_apply)

    def _notify(self, title, msg):
        def _do():
            try:
                rumps.notification("语音输入", title, msg)
            except Exception:
                print(f"[{title}] {msg}")
        run_on_main(_do)


if __name__ == "__main__":
    VoiceInputApp().run()
