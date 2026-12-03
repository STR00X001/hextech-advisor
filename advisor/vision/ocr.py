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


def read_cards(frame: np.ndarray, crop: tuple[float, float, float, float] = (0.15, 0.25, 0.85, 0.75)) -> list[str]:
    """三选一卡面：裁中间区域 → OCR → 匹配海克斯名，返回去重后的名字。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return []
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = crop
    sub = frame[int(h * y0):int(h * y1), int(w * x0):int(w * x1)]
    found = []
    for item in read(sub):
        name = match_augment(item["text"])
        if name and name not in found:
            found.append(name)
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
