"""数据视图：英雄胜率、按英雄的海克斯胜率、按英雄的装备榜。

数据来自 aramhex-data（CC BY-NC 4.0）的 16.23 全体样本，
只做「读 + 相对基线算差值」，不改变原始口径。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .paths import data_dir

DATA = data_dir()


@dataclass
class HeroStat:
    name: str
    title: str
    games: int
    win_rate: float
    pick_rate: float
    rank: int


BANDS = {"全体": None, "娱乐": "casual", "中分": "mid", "前5%": "high", "顶尖": "top"}
_band: dict[str, str | None] = {"name": None}


def set_band(label: str) -> None:
    _band["name"] = BANDS.get(label, None)
    heroes.cache_clear()


def current_band() -> str | None:
    return _band["name"]


@lru_cache(maxsize=8)
def heroes() -> dict[str, HeroStat]:
    band = _band["name"]
    path = (DATA / "bands" / f"{band}_heroes.json") if band else (DATA / "heroes.json")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for hid, r in raw.items():
        out[str(hid)] = HeroStat(r.get("name", ""), r.get("title", ""), int(r.get("games") or 0),
                                 float(r.get("win_rate") or 0), float(r.get("pick_rate") or 0),
                                 int(r.get("rank") or 0))
    return out


def hero_stat(hero_id: int | None) -> HeroStat | None:
    return heroes().get(str(hero_id)) if hero_id else None


@lru_cache(maxsize=1)
def _hero_augments() -> dict:
    try:
        return json.loads((DATA / "raw_aramhex" / "hero_augments.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


@lru_cache(maxsize=1)
def _augment_names() -> dict[str, str]:
    try:
        raw = json.loads((DATA / "raw_aramhex" / "augments.json").read_text(encoding="utf-8"))
        return {str(k): (v or {}).get("name", "") for k, v in raw.items()}
    except Exception:
        return {}


def top_items(hero_id: int | None, n: int = 5) -> list[dict]:
    """该英雄的装备数据榜：相对该英雄所有装备平均胜率的差值。"""
    try:
        raw = json.loads((DATA / "prior.json").read_text(encoding="utf-8"))
    except Exception:
        return []
    rows = (raw.get("hero_items") or {}).get(str(hero_id), {})
    if not rows:
        return []
    vals = [r["w"] / r["n"] for r in rows.values() if r.get("n", 0) >= 200]
    if not vals:
        return []
    base = sum(vals) / len(vals)
    ids = {str(i.id): i.name for i in __import__("advisor.data", fromlist=["items"]).items()}
    out = []
    for iid, r in rows.items():
        if r.get("n", 0) < 200:
            continue
        wr = r["w"] / r["n"]
        out.append({"id": iid, "name": ids.get(iid, iid), "win_rate": wr,
                    "delta": (wr - base) * 100, "games": r["n"]})
    out.sort(key=lambda r: -r["delta"])
    return out[:n]


def hero_baseline(hero_id: int | None) -> float:
    rows = _hero_augments().get(str(hero_id), {}) if hero_id else {}
    g = sum(int(r.get("games") or 0) for r in rows.values())
    w = sum(int(r.get("wins") or 0) for r in rows.values())
    return (w / g) if g else (hero_stat(hero_id).win_rate if hero_stat(hero_id) else 0.5)


def augment_rows(hero_id: int | None, names: list[str]) -> list[dict]:
    """返回 [(name, win_rate, delta_pct, games)]，按 delta 降序。"""
    rows = _hero_augments().get(str(hero_id), {}) if hero_id else {}
    by_name = {}
    for aid, meta_name in _augment_names().items():
        by_name.setdefault(meta_name, []).append(aid)
    base = hero_baseline(hero_id)
    out = []
    for name in names:
        ids = by_name.get(name) or []
        rec = None
        for aid in ids:
            if aid in rows:
                rec = rows[aid]
                break
        if not rec:
            out.append({"name": name, "win_rate": None, "delta": None, "games": 0})
            continue
        g = int(rec.get("games") or 0)
        w = int(rec.get("wins") or 0)
        wr = (w / g) if g else None
        out.append({"name": name, "win_rate": wr,
                    "delta": (wr - base) * 100 if wr is not None else None, "games": g})
    out.sort(key=lambda r: -(r["delta"] if r["delta"] is not None else -999))
    return out
