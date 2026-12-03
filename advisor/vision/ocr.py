"""OCR 封装（RapidOCR + onnxruntime）。

延迟导入：没装依赖时其余功能照常跑，doctor 命令会告诉你缺什么。
Python 3.14 目前没有 onnxruntime 预编译轮子，建议单独建 3.11/3.12 虚拟环境：
    py -3.12 -m venv .venv-ocr
    .venv-ocr\\Scripts\\pip install rapidocr-onnxruntime
然后：
    .venv-ocr\\Scripts\\python run.py doctor
"""
from __future__ import annotations

import difflib
from functools import lru_cache

import numpy as np


@lru_cache(maxsize=1)
def engine():
    try:
        from rapidocr_onnxruntime import RapidOCR
        return RapidOCR()
    except Exception:
        return None


def available() -> bool:
    return engine() is not None


def read(img: np.ndarray) -> list[dict]:
    """返回 [{'text','score','box'}]；没装 OCR 时返回空列表。"""
    eng = engine()
    if eng is None or img is None or getattr(img, "size", 0) == 0:
        return []
    result, _ = eng(img)
    out = []
    for box, text, score in result or []:
        out.append({"text": str(text), "score": float(score), "box": box})
    return out


def match_augment(text: str, limit: float = 0.6) -> str | None:
    from .. import data as D
    names = []
    for a in D.augments():
        for n in (a.get("name_zh") or "", a.get("name_en") or ""):
            if n:
                names.append(n)
    hit = difflib.get_close_matches(text, names, n=1, cutoff=limit)
    return hit[0] if hit else None


def read_cards(frame: np.ndarray) -> list[str]:
    """三选一卡面：先按三张卡分别裁名字区（字更大更准），再退回整条中间带。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return []
    h, w = frame.shape[:2]
    found: list[str] = []

    def collect(img):
        # 小图标/小字先放大 2 倍再 OCR，识别率明显更好
        try:
            from PIL import Image
            hh, ww = img.shape[:2]
            if hh and ww:
                img = np.asarray(Image.fromarray(img).resize((ww * 2, hh * 2), Image.LANCZOS))
        except Exception:
            pass
        for item in read(img):
            name = match_augment(item["text"])
            if name and name not in found:
                found.append(name)

    # 优先用卡片边框定位（和版式检测同一套），分辨率无关
    ranges = []
    try:
        from . import screens
        edges = screens._card_edges(frame.astype(np.float32))
        if len(edges) == 6:
            for i in range(0, 6, 2):
                ranges.append((edges[i][0], edges[i + 1][1]))
    except Exception:
        ranges = []
    if ranges:
        for x0, x1 in ranges:
            collect(frame[int(0.50 * h):int(0.72 * h), max(0, x0):min(w, x1)])
    # 三张卡的横向中心（比例）：左/中/右；名字条在卡片下半部
    for cx in ([0.275, 0.5, 0.725] if not ranges else []):
        x0, x1 = int((cx - 0.11) * w), int((cx + 0.11) * w)
        collect(frame[int(0.52 * h):int(0.70 * h), max(0, x0):min(w, x1)])
    if len(found) < 3:
        collect(frame[int(0.25 * h):int(0.70 * h), int(0.15 * w):int(0.85 * w)])
    return found


def doctor() -> dict:
    try:
        import onnxruntime  # noqa: F401
        ort = getattr(__import__("onnxruntime"), "__version__", "?")
    except Exception:
        ort = None
    try:
        import rapidocr_onnxruntime  # noqa: F401
        rp = getattr(__import__("rapidocr_onnxruntime"), "__version__", "?")
    except Exception:
        rp = None
    return {"rapidocr": rp, "onnxruntime": ort, "ready": available()}
