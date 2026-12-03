"""官方数据快照：每个英雄的出装与技能加点（来自腾讯公开接口，一次落盘后离线用）。

data/official.json 由 tools/fetch_official.py 生成，结构：
  {hero_id: {"date", "builds": {"full": [...], "core": [...], "start": [...]},
             "skills": [{"max": ["Q","W","E"...], "games", "win", "sequences": [...]}],
             "augments": [{"id","rank","tier","pick","rarity"}]}}
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .paths import data_dir

DATA = data_dir() / "official.json"


@lru_cache(maxsize=1)
def _raw() -> dict:
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))
    except Exception:
        return {}


def available() -> bool:
    return bool(_raw())


def hero(hero_id: int | None) -> dict:
    return _raw().get(str(hero_id), {}) if hero_id else {}


def top_skill_order(hero_id: int | None) -> dict | None:
    rows = hero(hero_id).get("skills") or []
    if not rows:
        return None
    return max(rows, key=lambda r: r.get("games") or 0)


def core_build(hero_id: int | None) -> list[str]:
    builds = hero(hero_id).get("builds") or {}
    for row in (builds.get("core") or []):
        if row.get("items"):
            return list(row["items"])
    for row in (builds.get("full") or []):
        if row.get("items"):
            return list(row["items"])
    return []


def start_items(hero_id: int | None) -> list[str]:
    for row in (hero(hero_id).get("builds") or {}).get("start") or []:
        if row.get("items"):
            return list(row["items"])
    return []


def item_names(ids: list[str]) -> list[str]:
    from . import data as D
    by_id = {str(i.id): i.name for i in D.items()}
    return [by_id.get(str(i), str(i)) for i in ids]
