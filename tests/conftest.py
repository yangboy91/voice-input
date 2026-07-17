"""让测试能 import 仓库根目录的模块（config/hotwords/...）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
