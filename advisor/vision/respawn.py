"""复活倒计时解析。

第二、三段录像暴露的问题：不同地图的死亡画面不一样。
第一段（嚎哭深渊）是紫色滤镜；后两段的死亡状态没有紫色，画面正常，
只有屏幕中部一个「返回手 · 倒计时」提示。所以死亡不能只靠颜色判定，
要靠 OCR 出来的这行字（配合计时器）。

本模块只做「OCR 行 → 是否死亡 + 剩余秒数」，接 OCR 的地方把 (text, y) 传进来即可。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DEATH_WORDS = ("返回手", "重生", "复活倒计时", "剩余复活", "等待复活")
ALIVE_WORDS = ("已复活", "你已复活")

NUM = re.compile(r"(\d{1,2})\s*(?:秒|s)?")


@dataclass
class RespawnInfo:
    dead: bool = False
    seconds: int | None = None
    source: str = ""


def parse(lines: list[str] | list[tuple[str, float]]) -> RespawnInfo:
    texts = [str(t[0]) if isinstance(t, tuple) else str(t) for t in lines if t]
    for t in texts:
        if any(w in t for w in ALIVE_WORDS):
            return RespawnInfo(False, None, t[:20])
    for i, t in enumerate(texts):
        if any(w in t for w in DEATH_WORDS):
            nums = [int(m.group(1)) for m in NUM.finditer(t)]
            if not nums:
                # 倒计时常常单独一行，往上下一两行找
                for j in (i + 1, i - 1, i + 2, i - 2):
                    if 0 <= j < len(texts):
                        nums = [int(m.group(1)) for m in NUM.finditer(texts[j])]
                        if nums:
                            break
            nums = [n for n in nums if 0 <= n <= 120]
            return RespawnInfo(True, nums[0] if nums else None, t[:20])
    return RespawnInfo(False, None, "")
