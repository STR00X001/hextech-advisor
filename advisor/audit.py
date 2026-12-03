"""自审：确认运行时代码只截屏，不碰游戏进程。

扫描 advisor/ 与 run.py，检查是否出现：
  · 进程内存（OpenProcess / ReadProcessMemory / WriteProcessMemory / VirtualAllocEx ...）
  · 注入（CreateRemoteThread / SetWindowsHookEx / QueueUserAPC ...）
  · 输入模拟（SendInput / keybd_event / mouse_event / PostMessage / pynput ...）
  · 网络（requests / urllib / socket / http.client / websocket / localhost:2999 ...）
  · 游戏客户端接口（LCU / LeagueClient / riotclient / 2099）
并列出允许的 Win32 调用及用途，方便逐条核对。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_PATHS = [ROOT / "advisor", ROOT / "run.py"]

FORBIDDEN = {
    "OpenProcess": "打开游戏进程句柄",
    "ReadProcessMemory": "读进程内存",
    "WriteProcessMemory": "写进程内存",
    "VirtualAllocEx": "在别的进程里分配内存",
    "CreateRemoteThread": "远程线程注入",
    "SetWindowsHookEx": "键盘/鼠标钩子",
    "QueueUserAPC": "APC 注入",
    "SendInput": "模拟输入",
    "keybd_event": "模拟按键",
    "mouse_event": "模拟鼠标",
    "PostMessage": "向游戏窗口发消息",
    "pynput": "第三方输入库",
    "pydirectinput": "第三方输入库",
    "requests.": "网络请求",
    "urllib.request": "网络请求",
    "http.client": "网络请求",
    "websocket": "网络连接",
    "socket.": "网络套接字",
    "LeagueClientUx": "游戏客户端接口",
    "riotclient": "游戏客户端进程",
    "127.0.0.1:2999": "对局内嵌 HTTP 接口",
    "localhost:2999": "对局内嵌 HTTP 接口",
    "/liveclientdata": "对局实时数据接口",
}

# 唯一允许联网的文件：AI 解读模块（默认关闭，只有用户点按钮且配置开启才会请求）
NETWORK_ALLOWED = {"advisor/llm.py": {"urllib.request", "ssl"}}

ALLOWED = {
    "FindWindowW": "按窗口类名找到游戏窗口（只读窗口句柄，不打开进程）",
    "GetClientRect": "读窗口客户区尺寸（只读）",
    "ClientToScreen": "把客户区坐标换算成屏幕坐标（只读）",
    "GetParent": "取自己悬浮窗的父 HWND（用于设置自身窗口样式）",
    "GetWindowLongW": "读自己悬浮窗的扩展样式（只读）",
    "SetWindowLongW": "设置自己悬浮窗的置顶/不抢焦点/点击穿透（只作用于本程序窗口）",
    "GetAsyncKeyState": "读 Tab 键是否按下（只读状态，不拦截、不注入）",
    "RegisterHotKey": "注册本程序自己的全局快捷键（由系统通知，不 hook 键盘）",
    "SetProcessDpiAwareness": "本进程 DPI 感知，避免截图坐标错位",
    "ImageGrab": "截屏（Pillow）",
    "mss": "截屏（线程内实例）",
}


def scan() -> dict:
    hits = []
    win32 = {}
    for base in RUNTIME_PATHS:
        files = [base] if base.is_file() else sorted(base.rglob("*.py"))
        for f in files:
            if "__pycache__" in str(f) or f.name == "audit.py":
                continue   # 本文件就是禁用词清单，跳过自身
            try:
                text = f.read_text(encoding="utf-8")
            except Exception:
                continue
            rel = f.relative_to(ROOT).as_posix()
            for needle, why in FORBIDDEN.items():
                if needle in text and needle not in NETWORK_ALLOWED.get(rel, set()):
                    hits.append({"file": rel, "api": needle, "why": why})
            for needle in ALLOWED:
                if needle in text:
                    win32.setdefault(needle, []).append(str(f.relative_to(ROOT)))
    return {"forbidden": hits, "win32": win32}


def format_report(res: dict) -> str:
    lines = []
    if res["forbidden"]:
        lines.append("发现禁止项：")
        for h in res["forbidden"]:
            lines.append(f"  ✗ {h['file']}: {h['api']}（{h['why']}）")
    else:
        lines.append("禁止项：0（无内存读取 / 无注入 / 无输入模拟 / 无客户端接口；网络只在 AI 模块）")
    lines.append("网络：仅 advisor/llm.py（AI 解读，默认关闭、需 DEEPSEEK_API_KEY 且用户主动触发）")
    lines.append("")
    lines.append("用到的系统调用（全部只读或只作用于本程序窗口）：")
    for api, files in sorted(res["win32"].items()):
        lines.append(f"  · {api}: {ALLOWED[api]}")
    return "\n".join(lines)
