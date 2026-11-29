#!/usr/bin/env python3
"""归档与选样命令行入口。

隔离模式（python3 -I）不自动加入脚本目录，这里按文件位置显式登记
仓库根目录，使读取不可信资料目录时也不会被其中的同名模块劫持。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from archive.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
