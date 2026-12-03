"""整局路线规划：首个海克斯 → 后续海克斯优先级 → 出装顺序 → 对面登记后的改线。

三层信号：
  1. 英雄专属胜率（aramhex-data 的 hero_augments，按样本量向英雄基线收缩）
  2. 英雄适配（定位 × 海克斯影响的属性，来自 synergy 权重表）
  3. 已有海克斯的联动/冲突（人工规则表 + 属性重叠）

出装顺序用 engine 逐步贪心：每买一件就重算一次「下一件」，所以顺序会随等级、
对面装备与海克斯变化，而不是一张死表。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import data as D
from . import engine as E
from . import prior as P
from . import synergy

from .paths import data_dir

RAW = data_dir() / "raw_aramhex"
SHRINK = 800.0        # 经验贝叶斯收缩系数：样本越少越靠近英雄基线


@lru_cache(maxsize=1)
def _raw() -> dict:
    try:
        return json.loads((RAW / "hero_augments.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


@lru_cache(maxsize=1)
def _meta() -> dict:
    try:
        return json.loads((RAW / "augments.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def baseline(hero_id: int | None) -> float:
    """英雄的海克斯整体胜率基线（按样本量加权）。"""
    rows = (_raw().get(str(hero_id)) or {}) if hero_id else {}
    g = sum(r.get("games", 0) for r in rows.values())
    w = sum(r.get("wins", 0) for r in rows.values())
    return (w / g) if g else 0.5


# 定位 → 属性偏好（用于「这条海克斯跟这个英雄合不合」）
AFFINITY = {
    "Marksman": {"ad": 1.0, "as_pct": 0.8, "crit": 1.0, "pen": 0.7, "onhit": 0.7, "ap": 0.1},
    "Mage": {"ap": 1.0, "ah": 0.8, "mana": 0.6, "pen": 0.7, "hp": 0.3, "ad": 0.05},
    "Assassin": {"ad": 1.0, "pen": 0.8, "crit": 0.7, "ah": 0.6, "ap": 0.4, "hp": 0.2},
    "Fighter": {"ad": 1.0, "hp": 0.7, "as_pct": 0.6, "crit": 0.5, "ah": 0.4, "armor": 0.4},
    "Tank": {"hp": 1.0, "armor": 0.9, "mr": 0.9, "ah": 0.5, "ap": 0.3, "ad": 0.2},
    "Support": {"heal_shield": 1.0, "ap": 0.6, "ah": 0.6, "mana": 0.5, "hp": 0.4},
}

# 明确写出「这两条一起拿更好 / 别一起拿」
PAIRS_GOOD = [
    ("珠光护手", "珠光手镯", 0.55),
    ("面包和黄油", "面包和奶酪", 0.35),
    ("面包和黄油", "面包和果酱", 0.35),
    ("面包和奶酪", "面包和果酱", 0.35),
    ("暴击律动", "珠光护手", 0.30),
    ("暴击律动", "灵魂虹吸", 0.25),
    ("尤里卡", "大法师", 0.30),
    ("坦克引擎", "歌利亚巨人", 0.30),
    ("回归基本功", "循环往复", 0.20),
    ("虚幻武器", "双刀流", 0.25),
    ("神射法师", "尤里卡", 0.20),
]
PAIRS_BAD = [
    ("魔法转物理", "物理转魔法", -0.50),
    ("玻璃大炮", "星界躯体", -0.30),
    ("回归基本功", "终极循环往复", -0.15),
]


def augment_tags(name_zh: str) -> set[str]:
    """从 synergy 权重表反推这条海克斯在「吃哪些属性」。"""
    return set(synergy.MY_WEIGHTS.get(name_zh, {}).keys())


def fit_score(champ: D.Champion, name_zh: str) -> float:
    arch = E.archetype(champ)["name"]
    aff = AFFINITY.get(arch, {})
    tags = augment_tags(name_zh)
    if not tags:
        return 0.0
    return sum(aff.get(t, 0.0) for t in tags) / max(1, len(tags))


def pair_score(owned: list[str], name_zh: str) -> float:
    s = 0.0
    for a, b, v in PAIRS_GOOD:
        if (a in owned and b == name_zh) or (b in owned and a == name_zh):
            s += v
    for a, b, v in PAIRS_BAD:
        if (a in owned and b == name_zh) or (b in owned and a == name_zh):
            s += v
    tags_owned: set[str] = set()
    for o in owned:
        tags_owned |= augment_tags(o)
    overlap = len(tags_owned & augment_tags(name_zh))
    s += 0.05 * min(3, overlap)
    return s


@dataclass
class AugRank:
    name_zh: str
    name_en: str
    tier: str
    games: int
    winrate: float
    delta: float
    fit: float
    pair: float
    score: float
    reasons: list[str] = field(default_factory=list)


def rank_augments(champ: D.Champion, owned: list[str] | None = None,
                  offer: list[str] | None = None, top_n: int = 8) -> list[AugRank]:
    """给海克斯排序；传 offer 就只在三选一里排（这就是「首抢推荐」）。"""
    owned = owned or []
    rows = _raw().get(str(champ.id)) or {}
    base = baseline(champ.id)
    known = {a["name_zh"]: a for a in D.augments()}

    id_by_name = {v.get("name"): k for k, v in _meta().items() if v}
    names = [n for n in (offer or []) if n] or list(known)
    out: list[AugRank] = []
    for name in names:
        aid = id_by_name.get(name)
        rec = rows.get(aid or "", {})
        n = int(rec.get("games") or 0)
        w = int(rec.get("wins") or 0)
        wr = (w / n) if n else base
        # 经验贝叶斯：样本少就往英雄基线收
        smoothed = (w + SHRINK * base) / (n + SHRINK) if n or base else 0.5
        delta = (smoothed - base) * 100.0
        fit = fit_score(champ, name)
        pair = pair_score(owned, name)
        score = delta + fit * 1.2 + pair * 10.0
        reasons = []
        if n:
            reasons.append(f"该英雄 {n} 局，胜率 {wr * 100:.1f}%（基线 {base * 100:.1f}% → {delta:+.1f}）")
        else:
            reasons.append("无该英雄样本，只按适配度估")
        if fit >= 0.5:
            reasons.append(f"定位适配 {E.archetype(champ)['name']}")
        for a, b, v in PAIRS_GOOD:
            if v > 0 and ((a in owned and b == name) or (b in owned and a == name)):
                reasons.append(f"与「{a if b == name else b}」联动")
        meta = known.get(name) or {}
        out.append(AugRank(name, meta.get("name_en", ""), meta.get("tier", ""), n,
                           wr, delta, fit, pair, score, reasons[:3]))
    out.sort(key=lambda r: -r.score)
    return out[:top_n]


@dataclass
class BuildStep:
    slot: int
    item: D.Item
    score: float
    ttk_gain: float
    ehp_gain: float
    alt: str
    reason: str


def build_path(champ: D.Champion, level: int, owned_items: list[D.Item],
               augments: list[str], enemies: list[E.Enemy], steps: int = 5,
               prior: P.Prior | None = None) -> list[BuildStep]:
    """贪心出装：每买一件重算一次下一件，所以路线会随战况变。"""
    prior = prior or P.load()
    items = list(owned_items)
    out: list[BuildStep] = []
    weights = synergy.my_weights(augments)
    for slot in range(1, steps + 1):
        mine = E.totals(champ, level, items, weights)
        sugg = E.recommend(mine, champ, level, enemies, items,
                           my_augments=augments, prior=prior, top_n=3)
        if not sugg:
            break
        best = sugg[0]
        alt = sugg[1].item.name if len(sugg) > 1 else ""
        reason = "；".join(best.reasons[:2]) or "综合收益最高"
        out.append(BuildStep(slot, best.item, best.score, best.ttk_gain, best.ehp_gain, alt, reason))
        items.append(best.item)
    return out


@dataclass
class Route:
    champ: D.Champion
    level: int
    first: list[AugRank]
    next_augments: list[AugRank]
    build: list[BuildStep]
    notes: list[str]
    by_tier: dict[str, list[AugRank]] = field(default_factory=dict)


def plan_route(champ: D.Champion, level: int = 1,
               owned_items: list[D.Item] | None = None,
               augments: list[str] | None = None,
               enemies: list[E.Enemy] | None = None,
               offer: list[str] | None = None) -> Route:
    augments = augments or []
    enemies = enemies or []
    first = rank_augments(champ, augments, offer=offer, top_n=3 if offer else 6)
    pool = [a["name_zh"] for a in D.augments() if a.get("in_pool") == "是"]
    owned_after = augments + ([first[0].name_zh] if first else [])
    nexts = rank_augments(champ, owned_after, offer=pool, top_n=8)
    by_tier: dict[str, list[AugRank]] = {}
    for tier in ("银色", "金色", "棱彩"):
        sub = [a["name_zh"] for a in D.augments()
               if a.get("in_pool") == "是" and a.get("tier") == tier]
        by_tier[tier] = rank_augments(champ, owned_after, offer=sub, top_n=3)
    build = build_path(champ, level, owned_items or [], augments + ([first[0].name_zh] if first else []), enemies)
    notes = []
    if first and first[0].games < 500:
        notes.append(f"「{first[0].name_zh}」样本只有 {first[0].games} 局，推荐置信度偏低")
    if not enemies:
        notes.append("对面还没登记：出装先按「战士+法师」参照体估，登记后会自动重排")
    return Route(champ, level, first, nexts, build, notes, by_tier)
