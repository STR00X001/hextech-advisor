"""画面状态识别：对局 / 三选一卡片 / 死亡（含商店）/ 载入。

来自真实录像的结论（1280×720、含直播叠加）：
- 死亡画面在不同地图上长得不一样：嚎哭深渊是**紫色滤镜**（实测 0.30~0.76），
  另一张地图没有紫色、画面正常，只有「返回手 + 倒计时」提示（见 advisor/vision/respawn.py）。
  所以死亡判定 = 紫色滤镜 **或** OCR 到复活倒计时。
- 三选一卡片有非常规整的几何特征：6 条窄亮边（3 张卡各两条边）、等间距、卡间是暗背景。
  用这个几何判定比「亮不亮」稳得多——团战里的白色特效会被排除掉。
- 卡片上直接印着海克斯名字（大字号），所以 OCR 能直接读出三选一，不需要悬停。

只吃 numpy 数组，方便先用录像帧做单测。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


class Tracker:
    """把「卡片/面板」这类瞬时状态做时间平滑。

    三选一卡片会持续几秒，但中间可能被 tooltip、特效、卡面切换打断一帧两帧；
    而单帧的统计误判又会让对局里的暗场景闪成「卡片」。做法：只信几何判据，
    一旦命中就保持 hold 秒，避免抖动。
    """

    def __init__(self, hold: float = 0.8):
        self.hold = hold
        self._cards_at: float | None = None

    def update(self, state: "ScreenState", now: float) -> str:
        if state.kind == "cards":
            self._cards_at = now
            return "cards"
        if self._cards_at is not None and now - self._cards_at <= self.hold:
            return "cards"
        return state.kind


@dataclass
class ScreenState:
    kind: str            # game / cards / dead / loading
    confidence: float
    features: dict


def _purple_frac(a: np.ndarray) -> float:
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return float((((b > g + 18) & (r > g + 10))).mean())


def _card_edges(a: np.ndarray) -> list[tuple[int, int]]:
    """在中间高度带里找「亮边」：连续若干列几乎整列都很亮。"""
    h, w = a.shape[:2]
    strip = a[int(h * 0.28):int(h * 0.72)]
    col = (strip.max(axis=2) > 195).mean(axis=0)
    on = col > 0.30
    edges: list[tuple[int, int]] = []
    start, run = 0, 0
    for i, v in enumerate(on):
        if v and run == 0:
            start = i
        if v:
            run += 1
        elif run:
            if run >= 2:
                edges.append((start, i))
            run = 0
    if run >= 2:
        edges.append((start, len(on)))
    return edges


def _is_card_layout(a: np.ndarray, edges: list[tuple[int, int]]) -> bool:
    """三张卡：6 条窄边、宽度接近、卡间等距且是暗背景。"""
    if len(edges) != 6:
        return False
    widths = [b - x for x, b in edges]
    if max(widths) > 16 or min(widths) < 3:
        return False
    gaps = [edges[i + 1][0] - edges[i][1] for i in range(0, 5, 2)]
    if not gaps or min(gaps) < 40:
        return False
    mean_gap = sum(gaps) / len(gaps)
    if any(abs(g - mean_gap) > mean_gap * 0.25 for g in gaps):
        return False
    h = a.shape[0]
    strip = a[int(h * 0.28):int(h * 0.72)]
    for i in range(0, 5, 2):
        x0, x1 = edges[i][1], edges[i + 1][0]
        if x1 > x0 and strip[:, x0:x1].mean() > 80:   # 卡间应该暗
            return False
    return True


def _card_bodies(a: np.ndarray) -> bool:
    """三张卡=三块「等宽的暗色竖条」，卡间是更亮的背景。金色卡面/蓝色卡面都适用。"""
    h, w = a.shape[:2]
    strip = a[int(h * 0.30):int(h * 0.60)]
    col = strip.mean(axis=2).mean(axis=0)
    on = col < 58
    runs, start, n = [], 0, 0
    for i, v in enumerate(on):
        if v and n == 0:
            start = i
        if v:
            n += 1
        elif n:
            if 60 <= n <= 130 and start >= w * 0.10:
                runs.append((start, i, n))
            n = 0
    if n and 60 <= n <= 130 and start >= w * 0.10:
        runs.append((start, len(on), n))
    runs.sort(key=lambda r: r[0])
    for i in range(len(runs) - 2):
        trio = runs[i:i + 3]
        widths = [t[2] for t in trio]
        mean_w = sum(widths) / 3
        if any(abs(x - mean_w) > mean_w * 0.15 for x in widths):
            continue
        gaps = [trio[j + 1][0] - trio[j][1] for j in range(2)]
        if all(20 <= g <= 90 for g in gaps):
            return True
    return False


def classify(frame: np.ndarray) -> ScreenState:
    if frame is None or frame.size == 0:
        return ScreenState("loading", 0.0, {})
    a = frame.astype(np.float32)
    h, w = a.shape[:2]
    bright = float(a.mean())
    dark = float((a.max(axis=2) < 45).mean())
    purple = _purple_frac(a)
    edges = _card_edges(a)
    cc = a[int(h * 0.18):int(h * 0.72), int(w * 0.18):int(w * 0.82)]
    c_dark = float((cc.max(axis=2) < 42).mean())
    c_mean = float(cc.mean())
    c_bright = float((cc.max(axis=2) > 120).mean())
    feats = {"bright": round(bright, 1), "dark": round(dark, 2),
             "purple": round(purple, 2), "edges": len(edges),
             "c_dark": round(c_dark, 2), "c_mean": round(c_mean, 1)}

    if bright < 40 and dark > 0.55:
        return ScreenState("loading", 0.8, feats)
    if _is_card_layout(a, edges):
        return ScreenState("cards", 0.95, feats)
    if _card_bodies(a):
        return ScreenState("cards", 0.90, feats)
    # 计分板（按 Tab）：大块深色面板 + 整体偏暗 + 没有大片高亮；三选一更亮（mean 70 左右）
    if c_dark > 0.45 and c_mean < 58 and c_bright < 0.20 and purple < 0.35:
        return ScreenState("scoreboard", 0.85, feats)
    if purple >= 0.30:
        return ScreenState("dead", min(0.95, 0.5 + purple), feats)
    return ScreenState("game", 0.7, feats)
