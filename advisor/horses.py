"""上等马 / 中等马 / 下等马 / 劣马 —— 局内综合评级。

评分口径（可解释）：
    分数 = 相对本英雄基准的强度（等级/装备/海克斯）× 战损修正
    强度用 winrate.player_power 的 relative 值，含义是「这个玩家被强化了多少」；
    战损修正用 (K+A)/D 的对数，限制在 0.85~1.20。

分档：在「除我以外」的已登记玩家中按分数排名取四分位。
对面分到「劣马」的那个，就是当前最好击杀的目标。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import data as D
from . import engine as E
from . import winrate as W

TIERS = ("上等马", "中等马", "下等马", "劣马")


@dataclass
class HorsePlayer:
    name: str
    champ: D.Champion
    level: int
    items: list[D.Item] = field(default_factory=list)
    augments: list[str] = field(default_factory=list)
    kda: tuple[int, int, int] = (0, 0, 0)
    ally: bool = True
    is_me: bool = False


@dataclass
class HorseRating:
    name: str
    champ: D.Champion
    tier: str
    score: float
    rank: int
    ally: bool
    is_me: bool
    reason: str
    low_data: bool = False


# 助攻的权重：坦克/辅助的开团与承伤体现在助攻上，不该只看人头
ASSIST_WEIGHT = {"Tank": 1.5, "Support": 1.8, "Fighter": 1.0, "Mage": 1.0,
                 "Marksman": 0.8, "Assassin": 0.8}


def _score(p: HorsePlayer, ref: list[E.Enemy]) -> float:
    arch = E.archetype(p.champ)["name"]
    view = W.PlayerView(p.champ, p.level, p.items, list(p.augments), (0, 0, 0))
    base_power = W.player_power(view, ref)["relative"]      # 不含战损，避免重复计入
    return base_power * W._kda_mult(p.kda, ASSIST_WEIGHT.get(arch, 1.0))


def rate(players: list[HorsePlayer], ref: list[E.Enemy] | None = None) -> list[HorseRating]:
    ref = ref or E.reference_enemies(13)
    scored = [(p, _score(p, ref)) for p in players]
    ranked = sorted(scored, key=lambda x: -x[1])
    others = [x for x in ranked if not x[0].is_me]
    n = max(1, len(others))
    out = []
    for i, (p, s) in enumerate(ranked):
        if p.is_me:
            out.append(HorseRating(p.name, p.champ, "—", s, 0, p.ally, True, "我"))
            continue
        pos = [j for j, (q, _) in enumerate(others) if q is p][0]
        q = pos / n   # 用 n 而不是 n-1：人数少时也能把最弱的排到下一档
        tier = TIERS[0] if q < 0.25 else TIERS[1] if q < 0.5 else TIERS[2] if q < 0.75 else TIERS[3]
        k, d, a = p.kda
        bits = []
        if not p.items and not p.augments:
            bits.append("未登记装备/海克斯，评级仅供参考")
        if d >= k + 2:
            bits.append(f"死亡 {d} 次偏多")
        if k + a >= 8 and d <= 3:
            bits.append(f"{k}/{d}/{a} 战损好")
        if not p.items:
            bits.append("无装备登记")
        out.append(HorseRating(p.name, p.champ, tier, s, pos + 1, p.ally, False,
                               "；".join(bits) or "装备与战损综合",
                               low_data=(not p.items and not p.augments)))
    return out


def best_target(ratings: list[HorseRating]) -> HorseRating | None:
    enemies = [r for r in ratings if not r.ally and not r.is_me]
    if not enemies:
        return None
    return min(enemies, key=lambda r: r.score)


def summary(ratings: list[HorseRating]) -> str:
    allies = [r for r in ratings if r.ally and not r.is_me]
    parts = []
    for t in TIERS:
        names = [r.name for r in allies if r.tier == t]
        if names:
            parts.append(f"{t} {'、'.join(names)}")
    return "队友评级：" + " · ".join(parts) if parts else "队友评级：未登记"
