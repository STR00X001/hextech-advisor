"""OCR 管线：把「当前是什么界面」变成「状态里填什么」。

三种界面各自有明确的读取目标：
  · cards       三选一 → 三个海克斯名（自动填进路线页与悬浮窗）
  · loading     读条   → 双方 10 个英雄（补上对面）
  · champselect 选人   → 我方 5 个英雄

reader 可注入，方便没装 OCR 的机器上做单测。
"""
from __future__ import annotations

from . import champselect, layout, loading, ocr


def _reader(reader):
    return reader or ocr.read


def scan_cards(frame, reader=None) -> list[str]:
    return ocr.read_cards(frame, reader=reader) if reader else ocr.read_cards(frame)


def scan_loading(frame, reader=None) -> dict:
    r = loading.read(frame, reader=_reader(reader))
    return {"allies": r.allies, "enemies": r.enemies, "ok": r.ok, "axis": r.axis}


def scan_champselect(frame, reader=None) -> dict:
    """选人界面：按比例框裁出我方 5 行名字，OCR 后匹配英雄。"""
    h, w = frame.shape[:2]
    names = []
    for box in layout.CHAMP_SELECT.px("team_name", w, h):
        x0, y0, x1, y1 = box
        sub = frame[y0:y1, x0:x1]
        texts = [b["text"] for b in _reader(reader)(sub)]
        hit = champselect.read_names(texts)
        if hit:
            names.append(hit[0])
    return {"allies": names[:5], "ok": bool(names)}


def scan(frame, kind: str, reader=None) -> dict:
    try:
        if kind == "cards":
            return {"kind": kind, "cards": scan_cards(frame, reader)}
        if kind == "loading":
            return {"kind": kind, **scan_loading(frame, reader)}
        if kind == "champselect":
            return {"kind": kind, **scan_champselect(frame, reader)}
    except Exception as exc:
        return {"kind": kind, "error": f"{type(exc).__name__}: {exc}"}
    return {"kind": kind}
