"""资源路径：开发时在仓库里，打包后（PyInstaller）在 _MEIPASS 里。

网吧电脑没有 Python，只能跑打包后的 exe；exe 里 data/ 被解到临时目录，
所以所有读数据的地方都必须走这里，不能写死 __file__ 的上一级。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundled_root() -> Path:
    if frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    return bundled_root() / "data"


def user_dir() -> Path:
    """可写目录：Windows 用 %APPDATA%\\HextechAdvisor，其他平台用 ~/.hextech-advisor。"""
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) / "HextechAdvisor" if appdata else Path.home() / ".hextech-advisor"
    base.mkdir(parents=True, exist_ok=True)
    return base


def user_file(name: str) -> Path:
    return user_dir() / name
