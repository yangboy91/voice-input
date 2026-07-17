"""py2app 的固定入口外壳 / Fixed py2app entry shell.

它本身几乎不变，所以打包出的 .app 签名 hash 稳定，授过的权限一直有效。
真正的应用代码在源码目录下，运行时动态加载——改代码只需重启，无需重新打包。
(用 importlib 动态导入，py2app 的 modulegraph 不会把这些源码打进 bundle，
 从而保证它们始终从外部目录读取。第三方依赖仍打进 bundle，见 setup.py。)

English: A stable shell whose code never changes, so the bundle's signature
stays constant and granted permissions persist. The real app code lives in the
source directory and is loaded at runtime via importlib (so modulegraph does not
bundle it) — edit code and just restart, no rebuild needed.

源码目录解析顺序 / Source dir resolution order:
  1. 环境变量 VOICEINPUT_SRC / env var VOICEINPUT_SRC
  2. build.sh 写的指针文件 / pointer file written by build.sh
  3. 兜底 ~/语音输入 / fallback ~/语音输入
"""
import os
import sys
import importlib

_POINTER = os.path.expanduser("~/Library/Application Support/voiceinput/src_path")


def _read_pointer():
    try:
        with open(_POINTER) as f:
            d = f.read().strip()
            return d if d and os.path.isdir(d) else None
    except Exception:
        return None


PROJECT_DIR = (
    os.environ.get("VOICEINPUT_SRC")
    or _read_pointer()
    or os.path.expanduser("~/语音输入")
)

if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

try:
    app_module = importlib.import_module("app")
except Exception:
    # 源码是运行时动态加载的，用户改出语法错误时 .app 会无声退出——
    # 记日志 + 弹窗，免得无从排查。
    import subprocess
    import traceback

    msg = traceback.format_exc()
    log = os.path.expanduser("~/Library/Application Support/voiceinput/boot_error.log")
    try:
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a") as f:
            f.write(msg + "\n")
    except Exception:
        pass
    last = msg.strip().splitlines()[-1][:200]
    dialog = f"语音输入启动失败：{last}\n详情见 {log}"
    dialog = dialog.replace("\\", "\\\\").replace('"', '\\"')
    try:
        subprocess.run(
            ["osascript", "-e",
             f'display dialog "{dialog}" buttons {{"OK"}} default button 1 with icon stop'],
            check=False,
        )
    except Exception:
        pass
    raise

app_module.VoiceInputApp().run()
