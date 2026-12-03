"""tkinter 界面：游戏上的悬浮窗 + 登记面板。

只依赖标准库 tkinter，不需要装 Qt。悬浮窗是无边框、置顶、半透明的，
Windows 下额外设成「不接受焦点」，避免点它的时候把游戏切到后台。
"""
from __future__ import annotations

import json
import queue
import sys
import time
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import ttk

from . import data as D
from . import engine as E
from . import horses
from . import stats_view as stat
from .vision import layout as _layout
from . import prior as P
from . import route as R
from . import synergy

IS_WIN = sys.platform == "win32"
STATE_FILE = None  # 运行时由 paths.user_file 决定

BG = "#0f1116"
FG = "#e8eaf0"
DIM = "#8a90a0"
ACCENT = "#6ea8fe"
WARN = "#f5a524"
OK = "#3ddc97"


@dataclass
class EnemyState:
    champ: str = ""
    items: list[str] = field(default_factory=lambda: [""] * 6)
    augments: list[str] = field(default_factory=list)
    kda: str = "0/0/0"


@dataclass
class AllyState:
    champ: str = ""
    kda: str = "0/0/0"


@dataclass
class AdviceState:
    champ: str = ""
    level: int = 13
    items: list[str] = field(default_factory=lambda: [""] * 6)
    augments: list[str] = field(default_factory=list)
    kda: str = "0/0/0"
    offers: list[str] = field(default_factory=list)
    allies: list[AllyState] = field(default_factory=lambda: [AllyState() for _ in range(4)])
    enemies: list[EnemyState] = field(default_factory=lambda: [EnemyState() for _ in range(5)])

    def to_dict(self) -> dict:
        return {
            "champ": self.champ, "level": self.level, "kda": self.kda,
            "offers": self.offers,
            "allies": [{"champ": a.champ, "kda": a.kda} for a in self.allies],
            "items": self.items, "augments": self.augments,
            "enemies": [{"champ": e.champ, "items": e.items, "augments": e.augments, "kda": e.kda} for e in self.enemies],
        }

    @classmethod
    def load(cls) -> "AdviceState":
        from .paths import user_file
        try:
            raw = json.loads(user_file("state.json").read_text(encoding="utf-8"))
            st = cls(champ=raw.get("champ", ""), level=int(raw.get("level", 13)),
                     kda=str(raw.get("kda") or "0/0/0"), offers=list(raw.get("offers") or []),
                     items=list(raw.get("items") or [""] * 6), augments=list(raw.get("augments") or []))
            for i, a in enumerate((raw.get("allies") or [])[:4]):
                st.allies[i] = AllyState(champ=a.get("champ", ""), kda=a.get("kda", "0/0/0"))
            st.items = (st.items + [""] * 6)[:6]
            for i, e in enumerate((raw.get("enemies") or [])[:5]):
                st.enemies[i] = EnemyState(champ=e.get("champ", ""), kda=e.get("kda", "0/0/0"),
                                           items=(list(e.get("items") or [""] * 6) + [""] * 6)[:6],
                                           augments=list(e.get("augments") or []))
            return st
        except Exception:
            return cls()

    def save(self) -> None:
        from .paths import user_file
        user_file("state.json").write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1),
                                           encoding="utf-8")


# ---------------------------------------------------------------- 计算入口

def _parse_kda(text: str) -> tuple[int, int, int]:
    try:
        k, d, a = [int(x) for x in str(text).replace(" ", "").split("/")[:3]]
        return k, d, a
    except Exception:
        return 0, 0, 0


def compute(state: AdviceState) -> list[E.Suggestion]:
    me = D.find_champion(state.champ) if state.champ else None
    if me is None:
        return []
    items = [i for i in (D.find_item(n) for n in state.items if n) if i]
    enemies: list[E.Enemy] = []
    for e in state.enemies:
        c = D.find_champion(e.champ) if e.champ else None
        if c is None:
            continue
        its = [i for i in (D.find_item(n) for n in e.items if n) if i]
        enemies.append(E.Enemy(champ=c, level=state.level, items=its, augments=e.augments))
    if not enemies:
        return []
    weights = synergy.my_weights(state.augments)
    mine = E.totals(me, state.level, items, weights)
    return E.recommend(mine, me, state.level, enemies, items,
                       my_augments=state.augments, prior=P.load())


# ---------------------------------------------------------------- 悬浮窗


class Overlay:
    """半透明、可缩放、可拖动的悬浮窗。

    交互（对齐 aramhex 的浮窗习惯）：
      · 拖标题栏移动位置
      · 拖右下角小三角缩放（0.8x ~ 1.6x，字号一起变）
      · 「背景」按钮在 透 / 半 / 实 三档之间切；「穿透」切点击穿透
      · 位置、缩放、透明度记在 ~/.hextech-advisor/ui.json
    """

    OPACITIES = (0.55, 0.78, 0.93, 1.0)
    OP_LABEL = {0.55: "透", 0.78: "半", 0.93: "实", 1.0: "满"}
    MIN_SCALE, MAX_SCALE = 0.8, 1.6

    def __init__(self, root: tk.Tk, state: AdviceState, on_open_panel, on_recompute):
        self.state = state
        self.on_open_panel = on_open_panel
        self.on_recompute = on_recompute
        self.scale = 1.0
        self.opacity = 0.93
        self.pos: tuple[int, int] | None = None
        self.click_through = False
        self.offers: list[str] = []
        self._last = []

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.ui_scale = _layout.ui_factor(self.win.winfo_screenheight())
        self._load_ui()
        self.win.configure(bg=BG)
        self._build()
        self._place()

    # -- 字体与尺寸
    def _family(self) -> str:
        return "Microsoft YaHei UI" if IS_WIN else "PingFang SC"

    def _f(self, size: float, bold: bool = False):
        px = max(8, int(round(size * self.scale * self.ui_scale)))
        return (self._family(), px, "bold" if bold else "normal")

    def _fm(self, size: float):
        px = max(8, int(round(size * self.scale * self.ui_scale)))
        return ("Consolas" if IS_WIN else "Menlo", px)

    def _w(self) -> int:
        return int(340 * self.scale * self.ui_scale)

    # -- 持久化
    def _ui_path(self) -> Path:
        from .paths import user_file
        return user_file("ui.json")

    def _load_ui(self) -> None:
        try:
            raw = json.loads(self._ui_path().read_text(encoding="utf-8"))
            self.scale = min(self.MAX_SCALE, max(self.MIN_SCALE, float(raw.get("scale", 1.0))))
            self.opacity = float(raw.get("opacity", 0.93))
            if self.opacity not in self.OPACITIES:
                self.opacity = 0.93
            if isinstance(raw.get("x"), int) and isinstance(raw.get("y"), int):
                self.pos = (raw["x"], raw["y"])
        except Exception:
            pass
        self.win.attributes("-alpha", self.opacity)

    def save_ui(self) -> None:
        try:
            self._ui_path().parent.mkdir(parents=True, exist_ok=True)
            x, y = self.pos or (self.win.winfo_x(), self.win.winfo_y())
            self._ui_path().write_text(json.dumps(
                {"x": int(x), "y": int(y), "scale": round(self.scale, 2), "opacity": self.opacity},
                ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    # -- 构建
    def _build(self) -> None:
        for child in self.win.winfo_children():
            child.destroy()
        wrap = tk.Frame(self.win, bg=BG, padx=10, pady=8, highlightthickness=1,
                        highlightbackground="#242838")
        wrap.pack(fill="both", expand=True)
        self.wrap = wrap

        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        title = tk.Label(head, text="海克斯助手", bg=BG, fg=ACCENT, font=self._f(10, True))
        title.pack(side="left")
        for text, cmd in (("✕", self.hide), ("穿透", self.toggle_click_through),
                          (self.OP_LABEL.get(self.opacity, "实"), self.cycle_opacity)):
            tk.Button(head, text=text, command=cmd, bg=BG, fg=DIM, bd=0,
                      activebackground=BG, activeforeground=FG,
                      font=self._f(9)).pack(side="right", padx=2)
        for widget in (head, title):
            widget.bind("<ButtonPress-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)
            widget.bind("<ButtonRelease-1>", lambda e: self.save_ui())

        self.status = tk.Label(wrap, text="等待游戏画面…", bg=BG, fg=FG, anchor="w",
                               font=self._f(10))
        self.status.pack(fill="x", pady=(4, 0))
        self.hero = tk.Label(wrap, text="", bg=BG, fg=ACCENT, anchor="w", font=self._fm(9))
        self.hero.pack(fill="x")
        self.offers_lb = tk.Label(wrap, text="", bg=BG, fg=FG, anchor="w", justify="left",
                                  font=self._fm(9), wraplength=self._w() - 20)
        self.offers_lb.pack(fill="x")
        self.horse_lb = tk.Label(wrap, text="", bg=BG, fg=WARN, anchor="w", justify="left",
                                 font=self._f(9), wraplength=self._w() - 20)
        self.horse_lb.pack(fill="x")
        self.enemy_horse = tk.Label(wrap, text="", bg=BG, fg="#e08a8a", anchor="w", justify="left",
                                    font=self._f(9), wraplength=self._w() - 20)
        self.enemy_horse.pack(fill="x")
        self.meta = tk.Label(wrap, text="实时 · 待计算", bg=BG, fg=DIM, anchor="w", font=self._fm(8))
        self.meta.pack(fill="x")
        self.winrow = tk.Label(wrap, text="", bg=BG, fg=ACCENT, anchor="w", font=self._fm(9))
        self.winrow.pack(fill="x")
        self.alert = tk.Label(wrap, text="", bg=BG, fg=WARN, anchor="w",
                              font=self._f(9), wraplength=self._w() - 20)
        self.alert.pack(fill="x")

        tk.Frame(wrap, bg="#242838", height=1).pack(fill="x", pady=5)
        self.mine = tk.Label(wrap, text="我方：未登记", bg=BG, fg=FG, anchor="w", font=self._f(9))
        self.mine.pack(fill="x")
        self.enemy = tk.Label(wrap, text="对面：0/5 已登记", bg=BG, fg=DIM, anchor="w", font=self._f(9))
        self.enemy.pack(fill="x")

        chips = tk.Frame(wrap, bg=BG)
        chips.pack(fill="x", pady=(3, 0))
        self.chips = []
        for _ in range(5):
            lb = tk.Label(chips, text="—", bg="#151a24", fg=DIM, padx=5, pady=1, font=self._f(8))
            lb.pack(side="left", padx=(0, 4))
            self.chips.append(lb)

        self.results = tk.Frame(wrap, bg=BG)
        self.results.pack(fill="x", pady=(4, 0))
        self.rows: list[tk.Label] = []
        for _ in range(3):
            lb = tk.Label(self.results, text="", bg=BG, fg=FG, anchor="w", font=self._fm(9))
            lb.pack(fill="x")
            self.rows.append(lb)

        btns = tk.Frame(wrap, bg=BG)
        btns.pack(fill="x", pady=(5, 0))
        tk.Button(btns, text="登记对面", command=self.on_open_panel, bg="#1d2333", fg=FG, bd=0,
                  padx=int(10 * self.scale), pady=2, activebackground="#2a3348",
                  activeforeground=FG, font=self._f(9)).pack(side="left")
        tk.Button(btns, text="算下一件", command=self.on_recompute, bg="#1d2333", fg=FG, bd=0,
                  padx=int(10 * self.scale), pady=2, activebackground="#2a3348",
                  activeforeground=FG, font=self._f(9)).pack(side="left", padx=4)
        tk.Button(btns, text="隐藏", command=self.hide, bg=BG, fg=DIM, bd=0, padx=6,
                  activebackground=BG, activeforeground=FG, font=self._f(9)).pack(side="right")

        # 右下角缩放手柄
        grip = tk.Label(wrap, text="◢", bg=BG, fg="#4a5170", font=self._f(9))
        for cur in ("size_nw_se", "bottom_right_corner", "sizing"):
            try:
                grip.configure(cursor=cur)
                break
            except Exception:
                continue
        grip.place(relx=1.0, rely=1.0, anchor="se", x=2, y=2)
        grip.bind("<ButtonPress-1>", self._grip_start)
        grip.bind("<B1-Motion>", self._grip_move)
        grip.bind("<ButtonRelease-1>", lambda e: self.save_ui())

    def _place(self) -> None:
        self.win.update_idletasks()
        w = self._w()
        h = self.wrap.winfo_reqheight()
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        bottom = _layout.margin(sh)
        x, y = self.pos if self.pos else (sw - w - bottom // 5, sh - h - bottom)
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        if IS_WIN:
            self._win_style()

    # -- 拖动 / 缩放 / 透明度
    def _drag_start(self, e) -> None:
        self._drag_off = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _drag_move(self, e) -> None:
        x = e.x_root - self._drag_off[0]
        y = e.y_root - self._drag_off[1]
        self.win.geometry(f"+{x}+{y}")
        self.pos = (x, y)

    def _grip_start(self, e) -> None:
        self._grip_y = e.y_root
        self._grip_scale = self.scale

    def _grip_move(self, e) -> None:
        dy = e.y_root - self._grip_y
        scale = min(self.MAX_SCALE, max(self.MIN_SCALE, self._grip_scale + dy / 260.0))
        if abs(scale - self.scale) > 0.03:
            self.scale = round(scale, 2)
            self._build()
            self._place()
            self.refresh()

    def cycle_opacity(self) -> None:
        i = self.OPACITIES.index(self.opacity) if self.opacity in self.OPACITIES else 2
        self.opacity = self.OPACITIES[(i + 1) % len(self.OPACITIES)]
        self.win.attributes("-alpha", self.opacity)
        try:
            self._build()
            self._place()
        except Exception:
            pass
        self.save_ui()
        self.refresh()

    def _win_style(self) -> None:
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(self.win.winfo_id())
            GWL_EXSTYLE = -20
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style |= 0x08000000 | 0x00000080
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except Exception:
            pass

    def toggle_click_through(self) -> None:
        if not IS_WIN:
            self.click_through = not self.click_through
            return
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(self.win.winfo_id())
            GWL_EXSTYLE = -20
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style = style & ~0x00000020 if self.click_through else style | 0x00000020
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            self.click_through = not self.click_through
        except Exception:
            pass

    # -- 对外
    def show(self, status: str | None = None, color: str = FG) -> None:
        self.win.deiconify()
        self.win.attributes("-topmost", True)
        if status:
            self.status.configure(text=status, fg=color)

    def hide(self) -> None:
        self.save_ui()
        self.win.withdraw()

    def set_status(self, text: str, color: str = FG) -> None:
        self.status.configure(text=text, fg=color)

    def set_offers(self, names: list[str]) -> None:
        self.offers = [n for n in names if n]

    def _refresh_head(self) -> None:
        st = self.state
        me = D.find_champion(st.champ) if st.champ else None
        self.mine.configure(text=f"我方：{me.short if me else '未登记'} Lv{st.level} · "
                                 f"{len([i for i in st.items if i])} 件装备 · {len(st.augments)} 个海克斯")
        if me:
            hs = stat.hero_stat(me.id)
            if hs:
                self.hero.configure(text=f"英雄胜率 {hs.win_rate * 100:.1f}% · 排名 {hs.rank}/{len(stat.heroes())}")
            else:
                self.hero.configure(text="")
        else:
            self.hero.configure(text="")
        if self.offers and me:
            rows = stat.augment_rows(me.id, self.offers)
            parts = []
            for r in rows:
                if r["delta"] is None:
                    parts.append(f"{r['name']} —")
                else:
                    parts.append(f"{r['name']} {r['win_rate'] * 100:.1f}%({r['delta']:+.1f})")
            self.offers_lb.configure(text="三选一：" + "  ".join(parts))
        else:
            self.offers_lb.configure(text="")
        # 马评级：我 + 4 队友 + 对面，按相对强度×战损排名分四档
        try:
            players = []
            if me:
                players.append(horses.HorsePlayer("我", me, st.level, [i for i in (D.find_item(x) for x in st.items if x) if i],
                                                  list(st.augments), _parse_kda(st.kda), True, True))
            for a in st.allies:
                c = D.find_champion(a.champ) if a.champ else None
                if c:
                    players.append(horses.HorsePlayer(c.short, c, st.level, [], [], _parse_kda(a.kda), True, False))
            for e in st.enemies:
                c = D.find_champion(e.champ) if e.champ else None
                if c:
                    players.append(horses.HorsePlayer(c.short, c, st.level,
                                                      [i for i in (D.find_item(x) for x in e.items if x) if i],
                                                      list(e.augments), _parse_kda(e.kda), False, False))
            if len(players) > 1:
                ratings = horses.rate(players)
                line = horses.summary(ratings)
                tgt = horses.best_target(ratings)
                if tgt:
                    line += f"｜最弱：{tgt.name}（{tgt.tier}）"
                self.horse_lb.configure(text=line)
                enemies_r = [r for r in ratings if not r.ally]
                if enemies_r:
                    self.enemy_horse.configure(
                        text="对面评级：" + " · ".join(
                            f"{r.name} {r.tier}{'?' if r.low_data else ''}" for r in enemies_r))
                else:
                    self.enemy_horse.configure(text="")
                self._tiers = {r.name: r.tier for r in ratings}
            else:
                self.horse_lb.configure(text="")
                self.enemy_horse.configure(text="")
                self._tiers = {}
        except Exception:
            self.horse_lb.configure(text="")
        tiers = getattr(self, "_tiers", {})
        short_tier = {"上等马": "上", "中等马": "中", "下等马": "下", "劣马": "劣"}
        tier_color = {"上等马": "#3ddc97", "中等马": "#c8d0e0", "下等马": "#e0b060", "劣马": "#e06c6c"}
        for i, e in enumerate(st.enemies[:5]):
            c = D.find_champion(e.champ) if e.champ else None
            tier = tiers.get(c.short) if c else None
            label = f"{c.short}·{short_tier.get(tier, '')}" if (c and tier) else (c.short if c else "—")
            self.chips[i].configure(text=label, fg=tier_color.get(tier, FG) if c else DIM,
                                    bg="#232b3d" if (c and e.augments) else "#151a24")
        done = sum(1 for e in st.enemies if e.champ)
        self.enemy.configure(text=f"对面：{done}/5 已登记 · {sum(len(e.augments) for e in st.enemies)} 个对方海克斯")
    def refresh(self) -> None:
        self._refresh_head()
        for i, row in enumerate(self.rows):
            if i < len(self._last):
                s = self._last[i]
                row.configure(text=f"{i + 1}. {s.item.name[:8]:<8} {s.score:+.2f}  "
                                   f"击杀{s.ttk_gain * 100:+.0f}% 生存{s.ehp_gain * 100:+.0f}%",
                              fg=FG if i == 0 else DIM)
            else:
                row.configure(text="")

    def render(self, res) -> None:
        self._last = getattr(res, "suggestions", []) or []
        if getattr(res, "error", ""):
            self.meta.configure(text=f"实时 · {res.error}", fg=WARN)
            return
        self.meta.configure(text=f"实时 {res.elapsed_ms:.0f}ms", fg=DIM)
        if res.win_prob is not None:
            self.winrow.configure(text=f"模型胜率 {res.win_prob * 100:.0f}%  （人均强度比 {res.power_ratio:.2f}）")
        else:
            self.winrow.configure(text="")
        self.alert.configure(text=("⚠ 六神装：" + "、".join(res.six_items)) if res.six_items else "")
        self._refresh_head()
        for i, row in enumerate(self.rows):
            if i < len(self._last):
                s = self._last[i]
                row.configure(text=f"{i + 1}. {s.item.name[:8]:<8} {s.score:+.2f}  "
                                   f"击杀{s.ttk_gain * 100:+.0f}% 生存{s.ehp_gain * 100:+.0f}%",
                              fg=FG if i == 0 else DIM)
            else:
                row.configure(text="")


# ---------------------------------------------------------------- 登记面板


class Panel:
    def __init__(self, root: tk.Tk, state: AdviceState, overlay: Overlay, on_change=None, on_scan=None):
        self.root = root
        self.state = state
        self.overlay = overlay
        self.on_change = on_change or (lambda: None)
        self.on_scan = on_scan or (lambda: None)
        self.win = tk.Toplevel(root)
        self.win.title("海克斯助手 · 登记")
        self.win.geometry("980x720")
        self.win.configure(bg=BG)
        self.champ_names = [c.short for c in D.champions()]
        self.enemy_champs: list[ttk.Combobox] = []
        self.enemy_items_combo: list[list[ttk.Combobox]] = []
        self.item_names = [""] + [i.name for i in D.items()]
        self._build()
        self._load_state()

    # -- 通用控件
    def _champ_combo(self, parent, width=14) -> ttk.Combobox:
        cb = ttk.Combobox(parent, values=self.champ_names, width=width)
        return cb

    def _item_combo(self, parent, width=16) -> ttk.Combobox:
        return ttk.Combobox(parent, values=self.item_names, width=width)

    def _aug_list(self, parent, height=6) -> tk.Listbox:
        lb = tk.Listbox(parent, height=height, bg="#151a24", fg=FG, bd=0,
                        highlightthickness=1, highlightbackground="#242838",
                        selectbackground="#2a3348", activestyle="none")
        return lb

    def _aug_adder(self, parent, target: list[str], listbox: tk.Listbox) -> None:
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(4, 0))
        q = tk.Entry(row, bg="#151a24", fg=FG, insertbackground=FG, bd=0,
                     highlightthickness=1, highlightbackground="#242838")
        q.pack(side="left", fill="x", expand=True)
        hits = tk.Listbox(row, height=4, bg="#151a24", fg=FG, bd=0,
                          highlightthickness=1, highlightbackground="#242838")
        hits.pack(side="left", fill="both", expand=True, padx=4)

        def refresh(_=None):
            hits.delete(0, "end")
            for a in D.search_augments(q.get(), 8):
                hits.insert("end", a["name_zh"] or a["name_en"])

        def add(_=None):
            sel = hits.curselection()
            if not sel:
                return
            name = hits.get(sel[0])
            if name not in target:
                target.append(name)
                listbox.insert("end", name)
                self._changed()

        q.bind("<KeyRelease>", refresh)
        hits.bind("<Double-Button-1>", add)
        tk.Button(row, text="添加", command=add, bg="#1d2333", fg=FG, bd=0, padx=8,
                  activebackground="#2a3348", activeforeground=FG).pack(side="left")
        refresh()

    # -- 布局
    def _build(self) -> None:
        nb = ttk.Notebook(self.win)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.tab_mine = tk.Frame(nb, bg=BG)
        nb.add(self.tab_mine, text="我方")
        self.enemy_tabs = []
        for i in range(5):
            f = tk.Frame(nb, bg=BG)
            nb.add(f, text=f"敌{i + 1}")
            self.enemy_tabs.append(f)
        self.tab_result = tk.Frame(nb, bg=BG)
        nb.add(self.tab_result, text="结果")
        self.tab_route = tk.Frame(nb, bg=BG)
        nb.add(self.tab_route, text="路线")
        self.tab_settings = tk.Frame(nb, bg=BG)
        nb.add(self.tab_settings, text="设置")
        self._build_mine()
        for i, f in enumerate(self.enemy_tabs):
            self._build_enemy(i, f)
        self._build_result()
        self._build_route()
        self._build_settings()

    def _build_settings(self) -> None:
        f = self.tab_settings
        from . import llm
        tk.Label(f, text="DeepSeek API Key（可选，只用于 AI 解读；填一次存在本机）",
                 bg=BG, fg=DIM).pack(anchor="w", pady=(8, 2))
        row = tk.Frame(f, bg=BG)
        row.pack(fill="x")
        self.key_entry = tk.Entry(row, show="*", width=46, bg="#151a24", fg=FG,
                                  insertbackground=FG, bd=0,
                                  highlightthickness=1, highlightbackground="#242838")
        self.key_entry.pack(side="left")
        try:
            k = llm.api_key()
            if k:
                self.key_entry.insert(0, k)
        except Exception:
            pass
        tk.Button(row, text="保存", command=self._save_key, bg="#1d2333", fg=FG, bd=0,
                  padx=10, activebackground="#2a3348", activeforeground=FG,
                  font=self._f(9)).pack(side="left", padx=6)

        tk.Label(f, text="AI 开关：默认关闭；开启后只有点「AI 解读」才会联网。",
                 bg=BG, fg=DIM).pack(anchor="w", pady=(10, 2))
        self.ai_var2 = tk.BooleanVar(value=llm.enabled())
        tk.Checkbutton(f, text="启用 AI 解读", variable=self.ai_var2, command=self._toggle_ai2,
                       bg=BG, fg=FG, selectcolor="#1d2333", activebackground=BG,
                       activeforeground=FG, font=self._f(9)).pack(anchor="w")

        tk.Label(f, text="数据与配置目录（出问题时可把里面的文件发我）", bg=BG, fg=DIM).pack(anchor="w", pady=(14, 2))
        tk.Button(f, text="打开目录", command=self._open_data_dir, bg="#1d2333", fg=FG, bd=0,
                  padx=10, activebackground="#2a3348", activeforeground=FG,
                  font=self._f(9)).pack(anchor="w")
        tk.Label(f, text="版本 0.2 · 只截屏，不读内存、不连客户端", bg=BG, fg=DIM).pack(anchor="w", pady=(14, 2))

    def _save_key(self) -> None:
        from . import llm
        llm.set_api_key(self.key_entry.get())
        self.overlay.set_status("API Key 已保存到本机", OK)

    def _toggle_ai2(self) -> None:
        from . import llm
        llm.set_enabled(bool(self.ai_var2.get()))
        self.overlay.set_status("AI 解读：" + ("开" if self.ai_var2.get() else "关"), OK)

    def _open_data_dir(self) -> None:
        import subprocess, sys
        from .paths import user_dir
        d = str(user_dir())
        try:
            subprocess.Popen(["explorer", d]) if sys.platform == "win32" else subprocess.Popen(["open", d])
        except Exception:
            pass

    def _build_route(self) -> None:
        f = self.tab_route
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", pady=6)
        tk.Label(top, text="当前三选一（可留空，用当前英雄全池排）", bg=BG, fg=DIM).pack(anchor="w")
        row = tk.Frame(top, bg=BG)
        row.pack(fill="x", pady=3)
        self.offer_combos = []
        for _ in range(3):
            cb = ttk.Combobox(row, values=[a["name_zh"] for a in D.augments()], width=18)
            cb.pack(side="left", padx=4)
            self.offer_combos.append(cb)
        self.ai_var = tk.BooleanVar(value=False)
        try:
            from . import llm
            self.ai_var.set(llm.enabled())
        except Exception:
            pass
        tk.Checkbutton(top, text="AI 解读", variable=self.ai_var, command=self._toggle_ai,
                       bg=BG, fg=FG, selectcolor="#1d2333", activebackground=BG,
                       activeforeground=FG, font=self._f(9)).pack(side="left", padx=(10, 4))
        tk.Label(top, text="样本分段", bg=BG, fg=DIM).pack(side="left", padx=(10, 2))
        self.band_cb = ttk.Combobox(top, values=list(stat.BANDS.keys()), width=7, state="readonly")
        self.band_cb.set("全体")
        self.band_cb.pack(side="left", padx=2)
        self.band_cb.bind("<<ComboboxSelected>>", lambda e: self._set_band())
        tk.Button(top, text="生成路线", command=self.build_route, bg="#2a3348", fg=FG,
                  bd=0, padx=14, pady=4, activebackground="#3a4560",
                  activeforeground=FG).pack(anchor="w", pady=4)
        self.route_text = tk.Text(f, bg="#151a24", fg=FG, bd=0,
                                  highlightthickness=1, highlightbackground="#242838",
                                  font=("Microsoft YaHei UI", 9), wrap="word")
        self.route_text.pack(fill="both", expand=True)

    @staticmethod
    def route_lines(r) -> list[str]:
        lines = [f"{r.champ.short}  Lv{r.level}  路线", ""]
        lines.append("【首抢】")
        for i, a in enumerate(r.first, 1):
            lines.append(f"{i}. {a.name_zh}  {a.score:+.2f}  胜率 {a.winrate*100:.1f}%({a.games}局) "
                         f"适配{a.fit:+.2f} 联动{a.pair:+.2f}")
            lines.append("    " + "；".join(a.reasons))
        lines.append("")
        lines.append("【后续海克斯：按品质】")
        for tier, rows in (r.by_tier or {}).items():
            if rows:
                lines.append(f"{tier}：" + "  ".join(f"{a.name_zh}({a.score:+.1f})" for a in rows))
        lines.append("")
        lines.append("【出装顺序】")
        total = 0
        for stp in r.build:
            total += stp.item.cost
            lines.append(f"{stp.slot}. {stp.item.name} {stp.item.cost}金 累计{total}  "
                         f"分数{stp.score:+.2f} 击杀{stp.ttk_gain*100:+.0f}% 生存{stp.ehp_gain*100:+.0f}%")
            lines.append(f"    {stp.reason}" + (f"（备选 {stp.alt}）" if stp.alt else ""))
        from . import official as OFF
        core = OFF.core_build(r.champ.id)
        if core:
            lines.append("")
            lines.append("【官方出装】核心：" + " + ".join(OFF.item_names(core)))
        sk = OFF.top_skill_order(r.champ.id)
        if sk and sk.get("max"):
            lines.append(f"【官方加点】主升 {'>'.join(sk['max'])}（胜率 {sk.get('win', 0) * 100:.1f}%）")
            seqs = sk.get("sequences") or []
            if seqs:
                lines.append("　逐级：" + " ".join(seqs[0]["seq"]))
        tops = stat.top_items(r.champ.id, 5)
        if tops:
            lines.append("")
            lines.append("【数据榜出装】" + "  ".join(
                f"{t['name']}({t['win_rate'] * 100:.1f}%/{t['delta']:+.1f})" for t in tops))
        for n in r.notes:
            lines.append("注：" + n)
        return lines

    def update_live(self, res) -> None:
        if res.error:
            self.live_label.configure(text=f"实时 · {res.error}", fg=WARN)
            return
        self.live_label.configure(text=f"实时 {res.elapsed_ms:.0f}ms · {len(res.suggestions)} 候选")
        for row in self.tree.get_children():
            self.tree.delete(row)
        for i, s in enumerate(res.suggestions):
            stat = f"{s.stat_delta:+.1f}%（{s.stat_n}局）" if s.stat_n else "无样本"
            self.tree.insert("", "end", iid=str(i), values=(
                s.item.name, f"{s.score:+.3f}", f"{s.ttk_gain * 100:+.1f}%",
                f"{s.ehp_gain * 100:+.1f}%", f"{s.dps_gain * 100:+.1f}%", stat,
                "；".join(s.reasons)))
        if res.route:
            self.route_text.delete("1.0", "end")
            self.route_text.insert("1.0", "\n".join(self.route_lines(res.route)))

    def _toggle_ai(self) -> None:
        from . import llm
        on = bool(self.ai_var.get())
        if on and not llm.available():
            self.overlay.set_status("开了 AI 但没有 DEEPSEEK_API_KEY（环境变量）", WARN)
        llm.set_enabled(on)
        self.overlay.set_status("AI 解读：" + ("开" if on else "关"), OK if on else DIM)

    def apply_ocr(self, res: dict) -> None:
        st = self.state
        kind = res.get("kind")
        if kind == "cards" and res.get("cards"):
            st.offers = list(res["cards"])[:3]
            self.overlay.set_offers(st.offers)
            self.overlay.set_status("识别到三选一：" + "、".join(st.offers), OK)
        elif kind == "loading" and res.get("allies"):
            allies, enemies = res.get("allies", []), res.get("enemies", [])
            if allies:
                st.champ = allies[0]
            for i, n in enumerate(allies[1:5]):
                st.allies[i].champ = n
            for i, n in enumerate(enemies[:5]):
                st.enemies[i].champ = n
            self.overlay.set_status(f"读条识别：我方 {len(allies)} / 对面 {len(enemies)}", OK)
        elif kind == "champselect" and res.get("allies"):
            st.champ = res["allies"][0]
            for i, n in enumerate(res["allies"][1:5]):
                st.allies[i].champ = n
            self.overlay.set_status("选人识别：我方 " + "、".join(res["allies"]), OK)
        else:
            self.overlay.set_status("没识别到内容（OCR 不可用或画面不对）", DIM)
            return
        self._load_state()
        self._changed()

    def _set_band(self) -> None:
        stat.set_band(self.band_cb.get())
        self.overlay.refresh()
        self._changed()

    def build_route(self) -> None:
        self.sync_state()
        st = self.state
        champ = D.find_champion(st.champ) if st.champ else None
        if champ is None:
            self.route_text.delete("1.0", "end")
            self.route_text.insert("1.0", "先在上面「我方」里选英雄。")
            return
        offer = [c.get() for c in self.offer_combos if c.get()]
        enemies: list[E.Enemy] = []
        for e in st.enemies:
            c = D.find_champion(e.champ) if e.champ else None
            if c is None:
                continue
            enemies.append(E.Enemy(c, st.level,
                                   [i for i in (D.find_item(n) for n in e.items if n) if i],
                                   e.augments))
        owned = [i for i in (D.find_item(n) for n in st.items if n) if i]
        r = R.plan_route(champ, st.level, owned_items=owned, augments=st.augments,
                         enemies=enemies, offer=offer or None)
        lines = self.route_lines(r)
        try:
            ps = []
            if champ:
                ps.append(horses.HorsePlayer("我", champ, st.level,
                                             [i for i in (D.find_item(x) for x in st.items if x) if i],
                                             list(st.augments), _parse_kda(st.kda), True, True))
            for a in st.allies:
                c = D.find_champion(a.champ) if a.champ else None
                if c:
                    ps.append(horses.HorsePlayer(c.short, c, st.level, [], [], _parse_kda(a.kda), True, False))
            for e in st.enemies:
                c = D.find_champion(e.champ) if e.champ else None
                if c:
                    ps.append(horses.HorsePlayer(c.short, c, st.level,
                                                 [i for i in (D.find_item(x) for x in e.items if x) if i],
                                                 list(e.augments), _parse_kda(e.kda), False, False))
            if len(ps) > 1:
                lines.append("")
                lines.append("【马评级】" + "  ".join(
                    f"{x.name}:{x.tier}{'?' if x.low_data else ''}"
                    for x in horses.rate(ps) if x.tier != "—"))
        except Exception as exc:
            lines.append(f"（评级计算失败：{type(exc).__name__}）")
        self.route_text.delete("1.0", "end")
        self.route_text.insert("1.0", "\n".join(lines))
        if r.first:
            self.overlay.set_status(f"路线：首抢 {r.first[0].name_zh}", OK)

    def _build_mine(self) -> None:
        f = self.tab_mine
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", pady=6)
        tk.Label(top, text="英雄", bg=BG, fg=DIM).pack(side="left")
        self.my_champ = self._champ_combo(top, 16)
        self.my_champ.pack(side="left", padx=6)
        tk.Label(top, text="等级", bg=BG, fg=DIM).pack(side="left", padx=(12, 0))
        self.my_level = tk.Spinbox(top, from_=1, to=18, width=4, bg="#151a24", fg=FG,
                                   bd=0, buttonbackground="#1d2333", insertbackground=FG)
        self.my_level.pack(side="left", padx=6)
        tk.Label(top, text="我的KDA", bg=BG, fg=DIM).pack(side="left", padx=(10, 0))
        self.my_kda = tk.Entry(top, width=9, bg="#151a24", fg=FG, insertbackground=FG, bd=0,
                               highlightthickness=1, highlightbackground="#242838")
        self.my_kda.pack(side="left", padx=4)
        self.my_kda.insert(0, "0/0/0")

        quick = tk.Frame(f, bg=BG)
        quick.pack(fill="x", pady=(2, 4))
        tk.Label(quick, text="一键填对面 5 人（逗号分隔）", bg=BG, fg=DIM).pack(side="left")
        self.enemy_line = tk.Entry(quick, bg="#151a24", fg=FG, insertbackground=FG, bd=0,
                                   highlightthickness=1, highlightbackground="#242838", width=46)
        self.enemy_line.pack(side="left", padx=6)
        tk.Button(quick, text="扫描画面", command=self.on_scan, bg="#2a3348", fg=FG, bd=0,
                  padx=10, activebackground="#3a4560", activeforeground=FG).pack(side="left", padx=(6, 0))
        tk.Button(quick, text="填入", command=self.fill_enemies, bg="#1d2333", fg=FG, bd=0,
                  padx=10, activebackground="#2a3348",
                  activeforeground=FG).pack(side="left")

        items = tk.Frame(f, bg=BG)
        items.pack(fill="x", pady=6)
        tk.Label(items, text="装备（6 格，留空即可）", bg=BG, fg=DIM).pack(anchor="w")
        grid = tk.Frame(items, bg=BG)
        grid.pack(fill="x")
        self.my_items = []
        for i in range(6):
            cb = self._item_combo(grid, 18)
            cb.grid(row=i // 3, column=i % 3, padx=4, pady=3, sticky="w")
            self.my_items.append(cb)

        allies = tk.Frame(f, bg=BG)
        allies.pack(fill="x", pady=(2, 4))
        tk.Label(allies, text="队友（用于上等马/劣马评级，可留空）", bg=BG, fg=DIM).pack(anchor="w")
        self.ally_champs: list[ttk.Combobox] = []
        self.ally_kdas: list[tk.Entry] = []
        for i in range(4):
            row = tk.Frame(allies, bg=BG)
            row.pack(fill="x")
            cb = self._champ_combo(row, 14)
            cb.pack(side="left", padx=(0, 4), pady=1)
            kd = tk.Entry(row, width=9, bg="#151a24", fg=FG, insertbackground=FG, bd=0,
                          highlightthickness=1, highlightbackground="#242838")
            kd.pack(side="left")
            kd.insert(0, "0/0/0")
            self.ally_champs.append(cb)
            self.ally_kdas.append(kd)

        aug = tk.Frame(f, bg=BG)
        aug.pack(fill="both", expand=True, pady=6)
        tk.Label(aug, text="我的海克斯（搜索后双击添加，右键删除选中）", bg=BG, fg=DIM).pack(anchor="w")
        self.my_augs = self._aug_list(aug, 8)
        self.my_augs.pack(fill="both", expand=True, pady=4)
        self.my_augs.bind("<Button-3>", lambda e: self._remove_aug(self.my_augs, self.state.augments))
        self._aug_adder(aug, self.state.augments, self.my_augs)

    def fill_enemies(self) -> None:
        names = [n.strip() for n in self.enemy_line.get().replace("，", ",").split(",") if n.strip()]
        for i, name in enumerate(names[:5]):
            champ = D.find_champion(name)
            if champ is None:
                continue
            self.state.enemies[i].champ = champ.short
            self.enemy_champs[i].set(champ.short)
        self.overlay.set_status(f"已填入 {len(names[:5])} 个对手", OK)
        self._changed()

    def _build_enemy(self, idx: int, f: tk.Frame) -> None:
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", pady=6)
        tk.Label(top, text=f"敌{idx + 1} 英雄", bg=BG, fg=DIM).pack(side="left")
        cb = self._champ_combo(top, 16)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>",
                lambda e, i=idx, c=cb: setattr(self.state.enemies[i], "champ", c.get()))
        self.enemy_champs.append(cb)
        tk.Label(top, text="KDA", bg=BG, fg=DIM).pack(side="left", padx=(8, 0))
        kd = tk.Entry(top, width=8, bg="#151a24", fg=FG, insertbackground=FG, bd=0,
                      highlightthickness=1, highlightbackground="#242838")
        kd.pack(side="left")
        kd.insert(0, self.state.enemies[idx].kda)
        self.enemy_kdas = getattr(self, "enemy_kdas", [])
        self.enemy_kdas.append(kd)

        items = tk.Frame(f, bg=BG)
        items.pack(fill="x", pady=6)
        tk.Label(items, text="对方装备", bg=BG, fg=DIM).pack(anchor="w")
        grid = tk.Frame(items, bg=BG)
        grid.pack(fill="x")
        combos = []
        for i in range(6):
            c = self._item_combo(grid, 18)
            c.grid(row=i // 3, column=i % 3, padx=4, pady=3, sticky="w")
            combos.append(c)
        self.enemy_items_combo.append(combos)

        allies = tk.Frame(f, bg=BG)
        allies.pack(fill="x", pady=(2, 4))
        tk.Label(allies, text="队友（用于上等马/劣马评级，可留空）", bg=BG, fg=DIM).pack(anchor="w")
        self.ally_champs: list[ttk.Combobox] = []
        self.ally_kdas: list[tk.Entry] = []
        for i in range(4):
            row = tk.Frame(allies, bg=BG)
            row.pack(fill="x")
            cb = self._champ_combo(row, 14)
            cb.pack(side="left", padx=(0, 4), pady=1)
            kd = tk.Entry(row, width=9, bg="#151a24", fg=FG, insertbackground=FG, bd=0,
                          highlightthickness=1, highlightbackground="#242838")
            kd.pack(side="left")
            kd.insert(0, "0/0/0")
            self.ally_champs.append(cb)
            self.ally_kdas.append(kd)

        aug = tk.Frame(f, bg=BG)
        aug.pack(fill="both", expand=True, pady=6)
        tk.Label(aug, text="对方海克斯（Tab 看对面，逐个加进来）", bg=BG, fg=DIM).pack(anchor="w")
        lb = self._aug_list(aug, 8)
        lb.pack(fill="both", expand=True, pady=4)
        lb.bind("<Button-3>", lambda e, i=idx, l=lb: self._remove_aug(l, self.state.enemies[i].augments))
        self._aug_adder(aug, self.state.enemies[idx].augments, lb)
        setattr(self, f"enemy_augs_{idx}", lb)

    def _build_result(self) -> None:
        f = self.tab_result
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill="x", pady=6)
        tk.Button(bar, text="计算下一件", command=self.calculate, bg="#2a3348", fg=FG,
                  bd=0, padx=14, pady=5, activebackground="#3a4560",
                  activeforeground=FG).pack(side="left")
        tk.Button(bar, text="保存登记", command=self.save_state, bg="#1d2333", fg=FG,
                  bd=0, padx=12, pady=5, activebackground="#2a3348",
                  activeforeground=FG).pack(side="left", padx=8)

        cols = ("item", "score", "ttk", "ehp", "dps", "stat", "why")
        self.tree = ttk.Treeview(f, columns=cols, show="headings", height=14)
        for c, t, w in (("item", "装备", 130), ("score", "分数", 70), ("ttk", "击杀速度", 90),
                        ("ehp", "生存", 80), ("dps", "输出", 80), ("stat", "统计", 120),
                        ("why", "理由", 380)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True, pady=6)

        self.detail = tk.Text(f, height=8, bg="#151a24", fg=FG, bd=0,
                              highlightthickness=1, highlightbackground="#242838")
        self.detail.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", self._show_detail)
        self.live_label = tk.Label(bar, text="实时 · 待计算", bg=BG, fg=DIM,
                                   font=("Consolas", 9))
        self.live_label.pack(side="right")

    # -- 行为
    def _remove_aug(self, lb: tk.Listbox, target: list[str]) -> None:
        sel = lb.curselection()
        if not sel:
            return
        name = lb.get(sel[0])
        lb.delete(sel[0])
        if name in target:
            target.remove(name)

    def _bind_live(self, widget) -> None:
        widget.bind("<<ComboboxSelected>>", lambda e: self._changed(), add="+")
        widget.bind("<KeyRelease>", lambda e: self._changed(), add="+")
        widget.bind("<FocusOut>", lambda e: self._changed(), add="+")

    def _changed(self) -> None:
        try:
            self.sync_state()
            self.overlay.set_offers([c.get() for c in self.offer_combos if c.get()])
            self.overlay.refresh()
        except Exception:
            return
        self.on_change()

    def _bind_controls(self, parent=None) -> None:
        for child in (parent or self.win).winfo_children():
            if isinstance(child, (ttk.Combobox, tk.Spinbox)):
                child.bind("<<ComboboxSelected>>", lambda e: self._changed(), add="+")
                child.bind("<FocusOut>", lambda e: self._changed(), add="+")
                if isinstance(child, tk.Spinbox):
                    child.configure(command=self._changed)
            self._bind_controls(child)

    def _load_state(self) -> None:
        st = self.state
        self.my_champ.set(st.champ)
        self.my_level.delete(0, "end")
        self.my_level.insert(0, str(st.level))
        for cb, v in zip(self.my_items, st.items):
            cb.set(v)
        self.my_kda.delete(0, "end")
        self.my_kda.insert(0, st.kda)
        for cb, a in zip(self.ally_champs, st.allies):
            cb.set(a.champ)
        for kd, a in zip(self.ally_kdas, st.allies):
            kd.delete(0, "end")
            kd.insert(0, a.kda)
        for name in st.augments:
            self.my_augs.insert("end", name)
        for i, e in enumerate(st.enemies):
            self.enemy_champs[i].set(e.champ)
            for cb, v in zip(self.enemy_items_combo[i], e.items):
                cb.set(v)
            if hasattr(self, "enemy_kdas") and i < len(self.enemy_kdas):
                self.enemy_kdas[i].delete(0, "end")
                self.enemy_kdas[i].insert(0, e.kda)
            lb = getattr(self, f"enemy_augs_{i}")
            for name in e.augments:
                lb.insert("end", name)

    def sync_state(self) -> None:
        st = self.state
        st.champ = self.my_champ.get()
        try:
            st.level = int(self.my_level.get())
        except Exception:
            st.level = 13
        st.kda = self.my_kda.get().strip() or "0/0/0"
        st.items = [cb.get() for cb in self.my_items]
        for i, (cb, kd) in enumerate(zip(self.ally_champs, self.ally_kdas)):
            st.allies[i].champ = cb.get()
            st.allies[i].kda = kd.get().strip() or "0/0/0"
        st.augments = list(self.my_augs.get(0, "end"))
        for i, e in enumerate(st.enemies):
            e.champ = self.enemy_champs[i].get()
            e.items = [cb.get() for cb in self.enemy_items_combo[i]]
            e.augments = list(getattr(self, f"enemy_augs_{i}").get(0, "end"))
            e.kda = self.enemy_kdas[i].get().strip() or "0/0/0"

    def calculate(self) -> None:
        self.sync_state()
        sugg = compute(self.state)
        for row in self.tree.get_children():
            self.tree.delete(row)
        for i, s in enumerate(sugg):
            stat = f"{s.stat_delta:+.1f}%（{s.stat_n}局）" if s.stat_n else "无样本"
            self.tree.insert("", "end", iid=str(i), values=(
                s.item.name, f"{s.score:+.3f}", f"{s.ttk_gain * 100:+.1f}%",
                f"{s.ehp_gain * 100:+.1f}%", f"{s.dps_gain * 100:+.1f}%", stat,
                "；".join(s.reasons)))
        self.overlay.set_status("已计算 · 悬浮窗显示前三件", OK)
        self._changed()
        self.overlay.refresh()

    def _show_detail(self, _=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        sugg = compute(self.state)
        idx = int(sel[0])
        if idx >= len(sugg):
            return
        s = sugg[idx]
        lines = [f"{s.item.name}（{s.item.cost} 金）  分数 {s.score:+.3f}",
                 f"击杀速度 {s.ttk_gain * 100:+.1f}% | 等效血量 {s.ehp_gain * 100:+.1f}% | "
                 f"输出 {s.dps_gain * 100:+.1f}% | 功能 {s.utility:+.2f} | 克制 {s.counter:+.2f}",
                 f"统计先验 {s.stat_delta:+.1f}%（样本 {s.stat_n}）", ""]
        lines += [f"· {r}" for r in s.reasons]
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", "\n".join(lines))

    def save_state(self) -> None:
        self.sync_state()
        self.state.save()
        self.overlay.set_status("登记已保存", OK)

    def show(self) -> None:
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()
