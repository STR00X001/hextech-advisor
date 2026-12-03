"""分辨率无关的版式：所有坐标都存成窗口比例，按实际客户区换算。

参考分辨率 1920×1080，存 (x0/W, y0/H, x1/W, y1/H)。这样 1080p / 2K / 4K /
带鱼屏只要换算一次，同一套区域就能复用；窗口大小变了也不用重新标定。
"""
from __future__ import annotations

from dataclasses import dataclass

REF_W, REF_H = 1920, 1080


def detect_aspect(w: int, h: int) -> str:
    r = w / max(1, h)
    if abs(r - 16 / 9) < 0.03:
        return "16:9"
    if abs(r - 16 / 10) < 0.03:
        return "16:10"
    if abs(r - 21 / 9) < 0.05:
        return "21:9"
    return "custom"


def ui_factor(h: int) -> float:
    """界面缩放基准：以 1080p 为 1.0，4K 约 2.0，限制在 0.8~2.2。"""
    return max(0.8, min(2.2, h / REF_H))


def margin(h: int, base_px: int = 118) -> int:
    """右下角留白按高度等比缩放，避免 4K 下浮窗压住小地图。"""
    return int(round(base_px * h / REF_H))


@dataclass
class Layout:
    name: str
    boxes: dict[str, list[tuple[float, float, float, float]]]

    def px(self, key: str, w: int, h: int) -> list[tuple[int, int, int, int]]:
        out = []
        for x0, y0, x1, y1 in self.boxes.get(key, []):
            out.append((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
        return out


# 选人界面（客户端窗口，不是游戏窗口）：我方 5 行，比例来自 1920×1080 的实测版式
CHAMP_SELECT = Layout("champ_select", {
    # 左侧我方 5 个圆形头像 + 旁边英雄名
    "team_icon": [(85 / REF_W, (160 + 120 * i) / REF_H, 171 / REF_W, (246 + 120 * i) / REF_H) for i in range(5)],
    "team_name": [(188 / REF_W, (176 + 120 * i) / REF_H, 330 / REF_W, (206 + 120 * i) / REF_H) for i in range(5)],
    # 顶部可选英雄栏
    "bench": [((528 + 88 * i) / REF_W, 16 / REF_H, (600 + 88 * i) / REF_W, 88 / REF_H) for i in range(10)],
})

# 读条界面：10 个头像 + 名字，两行或两列；用「名字条」的粗框，交给 OCR 后按坐标分组
LOADING = Layout("loading", {
    "name_rows": [((100 + i * 176) / REF_W, (760) / REF_H, (250 + i * 176) / REF_W, (800) / REF_H) for i in range(5)]
                  + [((100 + i * 176) / REF_W, (980) / REF_H, (250 + i * 176) / REF_W, (1020) / REF_H) for i in range(5)],
})
