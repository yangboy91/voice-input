"""把最终文本输出到当前光标处：写剪贴板 + 模拟 Cmd+V 粘贴。

为什么用粘贴而不是逐字"打字"：中文逐字输入会触发输入法、又慢又乱，
直接粘贴最稳。粘贴后恢复用户原来的剪贴板内容，避免污染。
恢复用 NSPasteboard 做完整快照——图片、文件等非文本内容也能原样还回；
pyobjc 不可用时退化为只恢复文本。
"""
import time

import pyperclip
from pynput.keyboard import Controller, Key

_kbd = Controller()


def _save_clipboard():
    """快照整个剪贴板（含非文本类型）。返回 (pasteboard, snapshot)，失败返回 None。"""
    try:
        from AppKit import NSPasteboard

        pb = NSPasteboard.generalPasteboard()
        snapshot = []
        for item in pb.pasteboardItems() or []:
            types = []
            for t in item.types() or []:
                data = item.dataForType_(t)
                if data is not None:
                    types.append((t, data))
            if types:
                snapshot.append(types)
        return pb, snapshot
    except Exception:
        return None


def _restore_clipboard(saved):
    """把 _save_clipboard 拿到的快照写回剪贴板。"""
    try:
        from AppKit import NSPasteboardItem

        pb, snapshot = saved
        pb.clearContents()
        items = []
        for types in snapshot:
            item = NSPasteboardItem.alloc().init()
            for t, data in types:
                item.setData_forType_(data, t)
            items.append(item)
        if items:
            pb.writeObjects_(items)
    except Exception:
        pass


def paste_text(text: str, restore_clipboard: bool = True):
    text = text.strip()
    if not text:
        return

    # 完整快照优先（能保留富内容）；不行就退化为只记文本
    saved = _save_clipboard() if restore_clipboard else None
    old_clip = None
    if restore_clipboard and saved is None:
        try:
            old_clip = pyperclip.paste()
        except Exception:
            old_clip = None

    pyperclip.copy(text)
    time.sleep(0.05)  # 给剪贴板写入一点时间

    # 模拟 Cmd+V
    with _kbd.pressed(Key.cmd):
        _kbd.press("v")
        _kbd.release("v")

    if restore_clipboard:
        time.sleep(0.2)  # 等粘贴完成再恢复
        if saved is not None:
            _restore_clipboard(saved)
        elif old_clip is not None:
            try:
                pyperclip.copy(old_clip)
            except Exception:
                pass
