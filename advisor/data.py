"""静态资料库加载与检索：装备 / 英雄 / 海克斯。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .paths import data_dir

DATA = data_dir()


@dataclass(frozen=True)
class Item:
    id: int
    name: str
    cost: int
    tags: tuple[str, ...]
    desc: str
    ah: float
    ad: float = 0.0
    ap: float = 0.0
    hp: float = 0.0
    armor: float = 0.0
    mr: float = 0.0
    crit: float = 0.0
    as_pct: float = 0.0
    ms_pct: float = 0.0
    ms: float = 0.0
    mana: float = 0.0
    lifesteal: float = 0.0
    grievous: bool = False
    shieldbreak: bool = False
    armor_pen_pct: bool = False
    magic_pen_pct: bool = False
    onhit: bool = False
    spellblade: bool = False
    omnivamp: bool = False
    heal_shield_power: bool = False

    @property
    def is_legendary(self) -> bool:
        return self.cost >= 2000


@dataclass(frozen=True)
class Champion:
    key: str
    id: int | None
    name: str
    short: str
    tags: tuple[str, ...]
    roles: tuple[str, ...]
    hp: float
    hp_lvl: float
    mp: float
    mp_lvl: float
    ad: float
    ad_lvl: float
    armor: float
    armor_lvl: float
    mr: float
    mr_lvl: float
    as_: float
    as_pct_lvl: float
    ms: float
    range_: float


@lru_cache(maxsize=1)
def items() -> tuple[Item, ...]:
    raw = json.loads((DATA / "items.json").read_text(encoding="utf-8"))
    out = []
    seen_names: dict[str, Item] = {}
    for r in raw:
        fields = {f: r.get(f, 0.0) for f in (
            "ad", "ap", "hp", "armor", "mr", "crit", "as_pct", "ms_pct", "ms", "mana", "lifesteal")}
        out.append(Item(
            id=int(r["id"]), name=r["name"], cost=int(r["cost"]),
            tags=tuple(r.get("tags") or ()), desc=r.get("desc", ""), ah=float(r.get("ah") or 0),
            grievous=bool(r.get("grievous")), shieldbreak=bool(r.get("shieldbreak")),
            armor_pen_pct=bool(r.get("armor_pen_pct")), magic_pen_pct=bool(r.get("magic_pen_pct")),
            onhit=bool(r.get("onhit")), spellblade=bool(r.get("spellblade")),
            omnivamp=bool(r.get("omnivamp")), heal_shield_power=bool(r.get("heal_shield_power")),
            **fields))
        # 同名的模式版本（如 773031 无尽之刃 / 3031 无尽之刃）只保留 id 更小的标准版
        cur = seen_names.get(out[-1].name)
        if cur is None or out[-1].id < cur.id:
            seen_names[out[-1].name] = out[-1]
    return tuple(sorted(seen_names.values(), key=lambda i: (i.cost, i.id)))


@lru_cache(maxsize=1)
def champions() -> tuple[Champion, ...]:
    raw = json.loads((DATA / "champions.json").read_text(encoding="utf-8"))
    out = []
    for r in raw:
        out.append(Champion(
            key=r["key"], id=r.get("id"), name=r["name"], short=r.get("short") or r["name"],
            tags=tuple(r.get("tags") or ()),
            roles=tuple(r.get("roles") or ()), hp=r["hp"], hp_lvl=r["hp_lvl"], mp=r["mp"],
            mp_lvl=r["mp_lvl"], ad=r["ad"], ad_lvl=r["ad_lvl"], armor=r["armor"],
            armor_lvl=r["armor_lvl"], mr=r["mr"], mr_lvl=r["mr_lvl"], as_=r["as"],
            as_pct_lvl=r.get("as_pct_lvl", 2.0), ms=r["ms"], range_=r.get("range", 300)))
    return tuple(out)


@lru_cache(maxsize=1)
def kits() -> dict:
    return json.loads((DATA / "kits.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def augments() -> tuple[dict, ...]:
    raw = json.loads((DATA / "augments.json").read_text(encoding="utf-8"))
    return tuple(raw)


def find_champion(text: str) -> Champion | None:
    t = (text or "").strip().lower()
    if not t:
        return None
    for c in champions():
        if c.name == text or c.short == text or c.key.lower() == t:
            return c
    for c in champions():
        if t in c.name.lower() or t in c.short.lower() or t in c.key.lower():
            return c
    return None


def find_item(text: str) -> Item | None:
    t = (text or "").strip()
    if not t:
        return None
    for it in items():
        if it.name == t:
            return it
    for it in items():
        if t in it.name:
            return it
    return None


def find_augment(text: str) -> dict | None:
    t = (text or "").strip().lower()
    for a in augments():
        for name in (a.get("name_zh") or "", a.get("name_en") or ""):
            if name and name.lower() == t:
                return a
    for a in augments():
        for name in (a.get("name_zh") or "", a.get("name_en") or ""):
            if name and t and t in name.lower():
                return a
    return None


def search_augments(query: str, limit: int = 12) -> list[dict]:
    q = (query or "").strip().lower()
    if not q:
        return list(augments())[:limit]
    hits = []
    for a in augments():
        zh, en = (a.get("name_zh") or ""), (a.get("name_en") or "")
        if q in zh.lower() or q in en.lower() or q in (a.get("effect_zh") or "").lower():
            hits.append(a)
    hits.sort(key=lambda a: (0 if q in (a.get("name_zh") or "").lower() else 1, a.get("name_zh") or ""))
    return hits[:limit]


QUESTISH = ("铲铲", "巫师帽", "虚空献祭", "终极九头蛇", "海克斯科技枪刃·")


@lru_cache(maxsize=1)
def item_whitelist() -> frozenset[str]:
    """统计里真实出现过的装备名（用来挡掉老版本残留装备）。文件缺失时返回空集，不过滤。"""
    try:
        raw = json.loads((DATA / "prior.json").read_text(encoding="utf-8"))
        return frozenset(raw.get("item_whitelist") or ())
    except Exception:
        return frozenset()


def legendary_items() -> tuple[Item, ...]:
    """可进推荐池的成装：2000~3600 金、排除任务/奖励专属，同名只留标准版（id 小）。"""
    seen: dict[str, Item] = {}
    white = item_whitelist()
    for it in items():
        if it.cost < 2000 or it.cost > 3600:
            continue
        if white and it.name not in white:
            continue
        if any(k in it.name for k in QUESTISH):
            continue
        cur = seen.get(it.name)
        if cur is None or it.id < cur.id:
            seen[it.name] = it
    return tuple(sorted(seen.values(), key=lambda i: i.cost))
