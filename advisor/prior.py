"""统计先验：读 aramhex-data 的「英雄 × 海克斯 → 装备」胜率表。

用法：
    prior = load()
    delta, conf, n = prior.item_delta(hero_id, ["秘术冲拳"], item_id)
    # delta = 相对该类样本 baseline 的胜率百分点差，conf = 样本可信度 0~1

数据不是我们造的，来源与协议见 data/prior.json 的 source 字段（CC BY-NC 4.0）。
没有样本时返回 (0.0, 0.0, 0)，调用方不要把这当成「不推荐」。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .paths import data_dir

DATA = data_dir() / "prior.json"
MIN_SAMPLE = 200


@dataclass(frozen=True)
class Prior:
    raw: dict

    def augment_id(self, name_zh: str) -> str | None:
        return (self.raw.get("augment_ids") or {}).get(name_zh)

    def item_delta(self, hero_id: int | None, aug_names: list[str],
                   item_id: int) -> tuple[float, float, int]:
        """返回 (胜率百分点差, 置信度, 样本数)。多条海克斯按样本量加权平均。"""
        if hero_id is None:
            return 0.0, 0.0, 0
        hid = str(hero_id)
        iid = str(item_id)
        rows = self.raw.get("hero_augment_items", {}).get(hid, {})
        total_n = 0.0
        acc = 0.0
        for name in aug_names or []:
            aid = self.augment_id(name)
            if not aid:
                continue
            rec = (rows.get(aid) or {}).get(iid)
            if not rec:
                continue
            bn, bw = rec.get("bn") or 0, rec.get("bw") or 0
            n, w = rec.get("n") or 0, rec.get("w") or 0
            if n < MIN_SAMPLE or bn <= 0:
                continue
            delta = (w / n - bw / bn) * 100.0
            acc += delta * n
            total_n += n
        if total_n:
            delta = acc / total_n
            conf = total_n / (total_n + 1500.0)
            return delta, conf, int(total_n)

        # 没有「该海克斯下」的样本，退回该英雄的装备整体表现
        hero = self.raw.get("hero_items", {}).get(hid, {})
        rec = hero.get(iid)
        if not rec or rec["n"] < MIN_SAMPLE:
            return 0.0, 0.0, 0
        vals = [r["w"] / r["n"] for r in hero.values() if r["n"] >= MIN_SAMPLE]
        if not vals:
            return 0.0, 0.0, 0
        base = sum(vals) / len(vals)
        delta = (rec["w"] / rec["n"] - base) * 100.0
        return delta, rec["n"] / (rec["n"] + 1500.0), int(rec["n"])


@lru_cache(maxsize=1)
def load() -> Prior:
    try:
        return Prior(json.loads(DATA.read_text(encoding="utf-8")))
    except Exception:
        return Prior({})
