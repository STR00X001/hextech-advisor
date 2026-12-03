"""把「视觉触发 → 悬浮窗 → 登记 → 计算」串起来。

线程只有两个：
  · 截屏线程：每 200ms 截一帧，喂给 DeathDetector，事件丢进队列
  · 热键线程（Windows）：RegisterHotKey，不装键盘钩子
主线程跑 tkinter，所有 UI 更新都回到主线程做。
"""
from __future__ import annotations

import json
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

from . import review, timeline, ui
from .live import LiveEngine, Snapshot
from .vision import capture, keys, ocr, pipeline
from .vision import screens
from .vision.death import DeathConfig, DeathDetector

CONFIG = Path.home() / ".hextech-advisor" / "config.json"
IS_WIN = sys.platform == "win32"
DEFAULTS = {
    "fps": 5,
    "live_interval_ms": 400,
    "tab_stop_level": 15,        # 双方到这个等级后不再提示按 Tab（海克斯在 15 级选完；想等满级改 18）
    "auto_open_panel": False,     # 复活时是否直接把登记面板顶到前台
    "overlay_on_death": True,     # 死亡时就亮浮窗（提示还剩多少秒）
    "hotkey_panel": "ctrl+alt+h",
    "hotkey_calc": "ctrl+alt+j",
    "death": {"dead_ratio": 0.55, "alive_ratio": 0.85, "confirm_frames": 3,
              "alive_frames": 4, "min_dead_seconds": 1.5},
}


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        raw = json.loads(CONFIG.read_text(encoding="utf-8"))
        for k, v in raw.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except Exception:
        pass
    return cfg


class Watcher(threading.Thread):
    """截屏 + 死亡检测。事件：('death'|'respawn', t) / ('ratio', value) 放进队列。"""

    def __init__(self, q: "queue.Queue", cfg: dict):
        super().__init__(daemon=True)
        self.q = q
        self.cfg = cfg
        self.det = DeathDetector(DeathConfig(**cfg["death"]))   # 旧的饱和度判据，留作兜底
        self.stop_flag = threading.Event()
        self.calibrated = False
        self.prev_kind = "game"
        self._away = 0.0
        self._ended = False

    def _interval(self) -> float:
        """自适应频率：死亡/三选一/计分板时看快一点，平时省 CPU（借 aramhex 的观察循环思路）。"""
        base = 1.0 / max(1, int(self.cfg.get("fps", 5)))
        if self.prev_kind in ("dead", "cards", "scoreboard"):
            return min(base, 1.0 / 10.0)
        return max(base, 1.0 / 3.0)

    def run(self) -> None:
        interval = self._interval()
        calib: list = []
        while not self.stop_flag.is_set():
            # 游戏窗口消失 + 客户端还在 = 回大厅，本局结束
            if capture.IS_WIN and capture.game_rect() is None and capture.client_alive():
                self._away += 1.0 / max(1, int(self.cfg.get("fps", 5)))
                if self._away > 8 and not self._ended:
                    self.q.put(("game_end", time.time()))
                    self._ended = True
            else:
                self._away = 0.0
                self._ended = False
            frame = capture.grab()
            now = time.time()
            if frame is None:
                self.q.put(("status", "拿不到画面（独占全屏 / 权限 / 窗口未开）"))
                time.sleep(1.0)
                continue
            # 主判据：整屏版式分类（对局 / 三选一 / 死亡 / 载入）
            state = screens.classify(frame)
            self.q.put(("ratio", (state.features.get("purple", 0.0), state.kind)))
            kind = state.kind
            # 计分板和商店视觉上都像「深色面板」，用 Tab 键状态仲裁
            if kind == "scoreboard" and not keys.tab_down():
                kind = "dead" if state.features.get("purple", 0) >= 0.30 else "shop"
            if kind != self.prev_kind and kind in ("cards", "loading", "champselect") and ocr.available():
                try:
                    full = capture.grab(max_width=1280) or frame   # OCR 用高分辨率帧
                    self.q.put(("ocr", pipeline.scan(full, kind)))
                except Exception:
                    pass
            if kind != self.prev_kind:
                if kind == "cards":
                    self.q.put(("cards", now))
                    self.q.put(("death", now))
                elif kind == "scoreboard":
                    self.q.put(("scoreboard", now))
                elif kind == "dead":
                    self.q.put(("death", now))
                elif kind == "game" and self.prev_kind in ("dead", "cards"):
                    self.q.put(("respawn", now))
                self.prev_kind = kind
            time.sleep(self._interval())


class Hotkeys(threading.Thread):
    """Windows 全局热键：Ctrl+Alt+H 打开登记，Ctrl+Alt+J 重新计算。"""

    def __init__(self, q: "queue.Queue", cfg: dict):
        super().__init__(daemon=True)
        self.q = q
        self.cfg = cfg
        self.stop_flag = threading.Event()

    @staticmethod
    def _parse(text: str):
        mods = 0x0002 | 0x0001   # Ctrl | Alt
        key = 0x48
        try:
            parts = [p.strip().lower() for p in text.split("+")]
            key = ord(parts[-1].upper())
        except Exception:
            pass
        return mods, key

    def run(self) -> None:
        if not IS_WIN:
            return
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        ids = {0x9001: "panel", 0x9002: "calc"}
        m1, k1 = self._parse(self.cfg.get("hotkey_panel", "ctrl+alt+h"))
        m2, k2 = self._parse(self.cfg.get("hotkey_calc", "ctrl+alt+j"))
        u.RegisterHotKey(None, 0x9001, m1, k1)
        u.RegisterHotKey(None, 0x9002, m2, k2)
        msg = wintypes.MSG()
        try:
            while not self.stop_flag.is_set():
                if u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    if msg.message == 0x0312:
                        self.q.put(("hotkey", ids.get(msg.wParam, "")))
                    u.TranslateMessage(ctypes.byref(msg))
                    u.DispatchMessageW(ctypes.byref(msg))
                else:
                    time.sleep(0.05)
        finally:
            u.UnregisterHotKey(None, 0x9001)
            u.UnregisterHotKey(None, 0x9002)


class App:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        capture.enable_dpi_awareness()
        self.cfg = load_config()
        self.q: queue.Queue = queue.Queue()
        self.state = ui.AdviceState.load()
        self.session = timeline.Session()
        self._last_state_hash = ""
        import atexit
        atexit.register(self._finish)
        self.overlay = ui.Overlay(self.root, self.state, on_open_panel=self.open_panel,
                                  on_recompute=self.recompute)
        self.panel: ui.Panel | None = None
        self.live = LiveEngine(self.snapshot, lambda res: self.q.put(("live", res)),
                               interval_ms=int(self.cfg.get("live_interval_ms", 400)))
        self.live.start()
        self.watcher = Watcher(self.q, self.cfg)
        self.hotkeys = Hotkeys(self.q, self.cfg)
        self.watcher.start()
        self.hotkeys.start()
        self.overlay.show("正在校准画面…（保持存活 2 秒）", ui.DIM)
        self.root.after(200, self._pump)

    # -- 动作
    def _finish(self) -> None:
        try:
            self.session.log("app_exit")
            self.session.close()
            (self.session.dir / "review.md").write_text(
                review.read_session(self.session.path), encoding="utf-8")
        except Exception:
            pass

    def snapshot(self) -> Snapshot:
        st = self.state
        offer: tuple[str, ...] = ()
        if self.panel is not None:
            try:
                offer = tuple(c.get() for c in self.panel.offer_combos if c.get())
            except Exception:
                offer = ()
        return Snapshot(st.champ, st.level, tuple(st.items), tuple(st.augments),
                        tuple((e.champ, tuple(e.items), tuple(e.augments)) for e in st.enemies),
                        offer)

    def scan_now(self) -> None:
        frame = capture.grab()
        if frame is None:
            self.overlay.set_status("拿不到画面", ui.WARN)
            return
        kind = screens.classify(frame).kind
        res = pipeline.scan(frame, kind)
        self._handle("ocr", res)

    def open_panel(self) -> None:
        if self.panel is None:
            self.panel = ui.Panel(self.root, self.state, self.overlay,
                                  on_change=self.live.mark_dirty, on_scan=self.scan_now)
            self.panel._bind_controls()
        self.panel.show()
        self.live.mark_dirty()

    def recompute(self) -> None:
        self.live.mark_dirty()
        self.overlay.set_status("重算中…", ui.DIM)

    # -- 事件泵
    def _pump(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                self._handle(kind, payload)
        except queue.Empty:
            pass
        self.root.after(150, self._pump)

    def _handle(self, kind: str, payload) -> None:
        if kind == "calibrated":
            self.overlay.set_status(f"画面基线 {payload:.0f} · 等待死亡", ui.DIM)
        elif kind == "status":
            self.overlay.set_status(str(payload), ui.WARN)
        elif kind == "ratio":
            ratio, st = payload
            if st == "dead":
                self.overlay.set_status(f"死亡中（亮度 {ratio * 100:.0f}%）· 准备好买什么", ui.WARN)
            elif st == "suspect":
                self.overlay.set_status("画面变灰，确认中…", ui.DIM)
        elif kind == "game_end":
            self.session.log("game_end")
            try:
                (self.session.dir / "review.md").write_text(
                    review.read_session(self.session.path), encoding="utf-8")
            except Exception:
                pass
            self.overlay.set_status("本局结束，复盘已生成", ui.OK)
            self.session.close()
            self.session = timeline.Session()
            self._last_state_hash = ""
        elif kind in ("death", "cards", "respawn", "scoreboard"):
            self.session.log(kind)
            if kind == "cards":
                self.overlay.show("三选一 · 打开「路线」页填三个选项（自动识别待接 OCR）", ui.ACCENT)
            elif kind == "scoreboard":
                self.overlay.set_status("计分板已识别 · 可以开始扫对面装备与海克斯", ui.ACCENT)
            elif kind == "respawn":
                lv = int(self.state.level or 0)
                stop = int(self.cfg.get("tab_stop_level", 15))
                if lv >= stop:
                    self.overlay.show(f"Lv{lv} · 海克斯已选完，不用再按 Tab（看面板就够）", ui.OK)
                else:
                    self.overlay.show("已复活 · 按 Tab 看对面 → 点「登记」", ui.OK)
        elif kind == "ocr":
            if self.panel is not None:
                self.panel.apply_ocr(payload)
            else:
                self.overlay.set_status(f"识别结果：{payload.get('kind')}", ui.ACCENT)
            self.session.log("ocr", kind=payload.get("kind"))
        elif kind == "live":
            self.overlay.render(payload)
            if self.panel is not None:
                self.panel.update_live(payload)
            snap = self.snapshot()
            state_dict = {"champ": snap.champ, "level": snap.level, "items": list(snap.items),
                          "augments": list(snap.augments), "offer": list(snap.offer),
                          "enemies": [{"champ": c, "items": list(i), "augments": list(a)}
                                      for c, i, a in snap.enemies]}
            h = timeline._hash(state_dict)
            if h != self._last_state_hash:
                self.session.snapshot(state_dict, "live")
                self._last_state_hash = h
            self.session.live(payload, state_dict)
        elif kind == "hotkey":
            if payload == "panel":
                self.open_panel()
            elif payload == "calc":
                self.recompute()

    def run(self) -> None:
        self.root.mainloop()


def _ask_password() -> bool:
    """启动密码：三次机会，取消/失败直接退出。"""
    import tkinter as tk
    from tkinter import messagebox, simpledialog
    from . import auth
    root = tk.Tk()
    root.withdraw()
    try:
        for _ in range(3):
            pwd = simpledialog.askstring("海克斯助手", "请输入密码：", show="*", parent=root)
            if pwd is None:
                return False
            if auth.verify(pwd):
                return True
            messagebox.showerror("海克斯助手", "密码不对，再试一次", parent=root)
        return False
    finally:
        root.destroy()


def main() -> None:
    try:
        if not _ask_password():
            return
        App().run()
    except tk.TclError as e:
        print(f"没有可用的图形界面：{e}\n在无桌面环境里请用 `python run.py demo` 或 `selftest`。")


if __name__ == "__main__":
    main()
