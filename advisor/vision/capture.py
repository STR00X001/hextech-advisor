"""截屏与窗口定位。

只做「读屏幕」：不注入、不读进程、不连客户端。
Windows 用 Win32 找游戏客户区；macOS/Linux 退回整屏（这两个平台只用于开发调试）。
"""
from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass

import numpy as np

IS_WIN = sys.platform == "win32"
GAME_CLASS = "RiotWindowClass"
GAME_TITLE = "League of Legends (TM) Client"


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def tuple(self):
        return self.left, self.top, self.width, self.height


def enable_dpi_awareness() -> None:
    if not IS_WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


CLIENT_CLASS = "RCLIENT"


def client_alive() -> bool:
    """大厅/客户端窗口是否还在（用来判断「游戏结束回大厅」）。"""
    if not IS_WIN:
        return False
    try:
        return bool(ctypes.windll.user32.FindWindowW(CLIENT_CLASS, None))
    except Exception:
        return False


def game_rect() -> Rect | None:
    """返回游戏客户区在屏幕上的物理像素矩形；找不到窗口时返回 None。"""
    if not IS_WIN:
        return None
    u = ctypes.windll.user32
    hwnd = u.FindWindowW(GAME_CLASS, None) or u.FindWindowW(None, GAME_TITLE)
    if not hwnd:
        return None
    import ctypes.wintypes as wt
    rc = wt.RECT()
    if not u.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    pt = wt.POINT(0, 0)
    if not u.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    w, h = rc.right - rc.left, rc.bottom - rc.top
    if w < 320 or h < 240:
        return None
    return Rect(pt.x, pt.y, w, h)


_mss_local = {}


def _grab_mss(rect: Rect) -> np.ndarray:
    try:
        import mss  # type: ignore
    except Exception:
        return None
    inst = _mss_local.get("inst")
    if inst is None:
        inst = mss.mss()
        _mss_local["inst"] = inst
    shot = inst.grab({"left": rect.left, "top": rect.top, "width": rect.width, "height": rect.height})
    arr = np.asarray(shot)          # BGRA
    return np.ascontiguousarray(arr[:, :, :3][:, :, ::-1])   # → RGB


def _grab_pil(rect: Rect) -> np.ndarray:
    from PIL import ImageGrab
    box = (rect.left, rect.top, rect.left + rect.width, rect.top + rect.height)
    img = ImageGrab.grab(bbox=box, all_screens=True)
    return np.asarray(img.convert("RGB"))


def grab(rect: Rect | None = None, max_width: int = 640) -> np.ndarray | None:
    """截一帧 RGB。拿不到画面时返回 None（独占全屏、权限未给、窗口不在）。"""
    if rect is None:
        rect = game_rect()
        if rect is None:
            # 非 Windows：整屏
            try:
                from PIL import ImageGrab
                img = ImageGrab.grab(all_screens=True)
                arr = np.asarray(img.convert("RGB"))
                rect = Rect(0, 0, arr.shape[1], arr.shape[0])
                return _downscale(arr, max_width)
            except Exception:
                return None
    try:
        arr = _grab_mss(rect)
        if arr is None:
            arr = _grab_pil(rect)
    except Exception:
        return None
    if arr is None or arr.size == 0:
        return None
    return _downscale(arr, max_width)


def _downscale(arr: np.ndarray, max_width: int) -> np.ndarray:
    """按比例缩到固定宽度，而不是隔行抽样——4K 下抽样会漏掉细 UI 和文字。"""
    h, w = arr.shape[:2]
    if w <= max_width:
        return arr
    from PIL import Image
    new_h = max(1, round(h * max_width / w))
    return np.asarray(Image.fromarray(arr).resize((max_width, new_h), Image.BILINEAR))
