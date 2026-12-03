"""读按键状态（不注入、不拦截）。

为什么需要：计分板和商店在视觉上都是「一块深色面板」，单靠像素分不开
（录像里 696 帧的商店被当成了计分板）。用 Tab 键是否按下做仲裁最稳：
  Tab 按下 + 面板 → 计分板
  没按 Tab + 面板 + 紫色滤镜 → 商店/死亡
只读状态，不 hook、不发送按键。
"""
from __future__ import annotations

import ctypes
import sys

IS_WIN = sys.platform == "win32"
VK_TAB = 0x09


def tab_down() -> bool:
    if not IS_WIN:
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(VK_TAB) & 0x8000)
    except Exception:
        return False
