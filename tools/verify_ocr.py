"""CI 用：验证 OCR 真的能读出三选一卡面。

没有 OCR 依赖时以退出码 3 结束（CI 里说明是环境问题，不算失败）。
"""
from __future__ import annotations

import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from advisor.vision import ocr, pipeline  # noqa: E402


def main() -> None:
    info = ocr.doctor()
    print("ocr:", info)
    if not info["ready"]:
        print("OCR 不可用，跳过（环境没装 rapidocr）")
        raise SystemExit(3)
    best = []
    for name in ("cards_20.jpg", "cards_249.jpg", "cards_full.jpg", "frame_252.jpg"):
        path = ROOT / "tests" / "fixtures" / name
        if not path.exists():
            continue
        frame = np.asarray(Image.open(path).convert("RGB"))
        cards = pipeline.scan_cards(frame)
        print(f"{name}: {frame.shape[1]}x{frame.shape[0]} -> {cards}")
        if len(cards) > len(best):
            best = cards
    cards = best
    if not cards:
        print("没读到卡面文字")
        raise SystemExit(1)
    print("OCR OK, matched", len(cards), "augment names")


if __name__ == "__main__":
    main()
