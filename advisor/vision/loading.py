"""读条界面：拿双方 10 个英雄。

客户端选人只能看到自己家 5 个；对面是进读条才出现的。所以流程应该是：
  选人（读我方 5 人）→ 读条（读双方 10 人，补上对面）
读条版式有两种：两行 5 列（上我方下对面）或两列 5 行（左我右敌），
这里不写死，按 OCR 框的分布自动判断切分轴，再用「上/左 = 我方」作为默认。
"""
from __future__ import annotations

from dataclasses import dataclass

from . import champselect


@dataclass
class LoadingResult:
    allies: list[str]
    enemies: list[str]
    axis: str          # "y" = 上下两行；"x" = 左右两列
    ok: bool


def _center(box) -> tuple[float, float]:
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]
    return sum(xs) / len(xs), sum(ys) / len(ys)


def _max_gap(items: list[tuple[str, object]], axis: str) -> tuple[float, int]:
    pts = sorted((_center(b)[1 if axis == "y" else 0], i) for i, (_, b) in enumerate(items))
    gaps = [(pts[i + 1][0] - pts[i][0], i + 1) for i in range(len(pts) - 1)]
    return max(gaps) if gaps else (0.0, len(pts) // 2)


def group_by_axis(items: list[tuple[str, object]], axis: str) -> tuple[list, list]:
    """在「相邻中心距最大」的地方切一刀，两组各自按另一轴排序。"""
    _, cut = _max_gap(items, axis)
    pts = sorted((_center(b)[1 if axis == "y" else 0], i) for i, (_, b) in enumerate(items))
    first = [items[i] for _, i in pts[:cut]]
    second = [items[i] for _, i in pts[cut:]]
    if axis == "y":
        first.sort(key=lambda t: _center(t[1])[0])
        second.sort(key=lambda t: _center(t[1])[0])
    else:
        first.sort(key=lambda t: _center(t[1])[1])
        second.sort(key=lambda t: _center(t[1])[1])
    return first, second


def read(frame, reader=None) -> LoadingResult:
    """reader(frame) -> [{'text','box'}]；不传就用 ocr.read。"""
    from . import ocr
    reader = reader or ocr.read
    blocks = [b for b in reader(frame) if b.get("box") is not None]
    named = []
    for b in blocks:
        name = champselect.read_names([b["text"]])
        if name:
            named.append((name[0], b["box"]))
    if len(named) < 6:
        return LoadingResult([], [], "", False)

    # 哪种轴上的「最大间隔」更大，就按哪种轴切（两行布局看 y，两列布局看 x）
    gy, _ = _max_gap(named, "y")
    gx, _ = _max_gap(named, "x")
    axis = "y" if gy >= gx else "x"
    first, second = group_by_axis(named, axis)
    allies = [n for n, _ in first][:5]
    enemies = [n for n, _ in second][:5]
    return LoadingResult(allies, enemies, axis, bool(allies and enemies))


def parse_texts(texts: list[str]) -> LoadingResult:
    """没有截图时也能用：直接喂 10 行文本（前 5 我、后 5 敌）。"""
    names = champselect.read_names(texts)
    if len(names) < 6:
        return LoadingResult([], [], "", False)
    half = min(5, len(names) // 2) if len(names) < 10 else 5
    return LoadingResult(names[:half], names[half:half * 2], "text", True)
