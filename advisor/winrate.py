"""本局动态胜率（模型值，不是统计真值）。

思路是可解释的「强度比 → 胜率」：
  每个玩家的强度 = 输出^0.55 × 等效血量^0.35 × (1+功能)^0.30 × 战损修正
  队伍强度 = 五个玩家强度之和（按定位微调权重）
  胜率 = 1 / (1 + exp(-k × ln(我方强度 / 对方强度)))

每个玩家自己的输出/等效血量仍然来自 engine 的模拟（英雄技能表 + 装备 + 等级 + 海克斯权重），
战损来自计分板的 K/D/A。这是启发式，不是用真实对局拟合出来的概率——
所以要把它当「强度差读数」看，界面里也会写清楚。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

from . import data as D
from . import engine as E
from . import synergy

# 逻辑回归斜率：强度比 1.3 倍 ≈ 56%，2 倍 ≈ 65%，2.8 倍 ≈ 72%
# 取 0.9 是刻意保守——模型用的面板是估算值，太陡会给出虚高的「必胜」。
K_DEFAULT = 0.9
ROLE_WEIGHT = {"Tank": 0.95, "Support": 0.9, "Mage": 1.05, "Marksman": 1.1,
               "Assassin": 1.05, "Fighter": 1.0}


@dataclass
class PlayerView:
    champ: D.Champion
    level: int
    items: list[D.Item]
    augments: list[str] = field(default_factory=list)
    kda: tuple[int, int, int] = (0, 0, 0)
    measured: dict[str, float] | None = None   # 从左上角面板 OCR 到的真实面板，有就优先用


def _kda_mult(kda: tuple[int, int, int], assist_weight: float = 1.0) -> float:
    """战损修正：以 (K+助攻)/D = 1 为中性，好坏都能体现。

    旧版只加不减（1 + 0.06·ln(1+ratio)），1/7/3 这种烂战绩也能拿到 1.03，
    所以阿木木会被高估。现在改成以 1 为中立点，限制在 0.80~1.25。
    """
    k, d, a = kda
    if k + d + a == 0:
        return 1.0
    ratio = (k + a * assist_weight) / max(1, d)
    return max(0.80, min(1.25, 1.0 + 0.12 * math.log(max(0.05, ratio))))


@lru_cache(maxsize=512)
def _baseline_power(champ_key: str, level: int, ref_key: str) -> float:
    """同英雄、同等级、空装备空海克斯的基准强度，用来把「英雄本身强」从胜率里扣掉。"""
    champ = next((c for c in D.champions() if c.key == champ_key), None)
    if champ is None:
        return 1.0
    ref = E.reference_enemies(level)
    t = E.totals(champ, level, [], {})
    dps = sum(E.damage_profile(t, champ, level, e.totals())["total"] for e in ref) / max(1, len(ref))
    ehp = sum(E.effective_hp(t, 0.6, 0.4) for _ in ref) / max(1, len(ref))
    return (max(1.0, dps) ** 0.55) * (max(1.0, ehp) ** 0.35)


def player_power(v: PlayerView, ref_targets: list[E.Enemy]) -> dict:
    weights = synergy.my_weights(v.augments)
    t = E.totals(v.champ, v.level, v.items, weights)
    if v.measured:
        for k in ("ad", "ap", "hp", "armor", "mr", "atk_speed", "crit", "ah"):
            if k in v.measured:
                setattr(t, k, float(v.measured[k]))
    dps = sum(E.damage_profile(t, v.champ, v.level, e.totals())["total"]
              for e in ref_targets) / max(1, len(ref_targets))
    ehp = sum(E.effective_hp(t, 0.6, 0.4) for _ in ref_targets) / max(1, len(ref_targets))
    util = (t.ah / 100.0) * 0.3 + t.lifesteal * 0.5 + t.heal_shield * 0.5
    kda = _kda_mult(v.kda)
    arch = E.archetype(v.champ)["name"]
    power = (max(1.0, dps) ** 0.55) * (max(1.0, ehp) ** 0.35) * (1.0 + util) ** 0.30 * kda
    base = _baseline_power(v.champ.key, v.level, "ref") or 1.0
    return {
        "power": power * ROLE_WEIGHT.get(arch, 1.0),
        "relative": power / base * ROLE_WEIGHT.get(arch, 1.0),
        "dps": dps, "ehp": ehp, "util": util, "kda": kda,
        "measured": bool(v.measured),
    }


@dataclass
class WinProb:
    prob: float
    my_power: float
    enemy_power: float
    ratio: float
    mine: list[dict]
    theirs: list[dict]


def team_win_prob(mine: list[PlayerView], theirs: list[PlayerView],
                  k: float = K_DEFAULT,
                  reference: list[E.Enemy] | None = None) -> WinProb:
    """两边必须打在同一个参照体上，否则「我打坦克」和「他打脆皮」不可比。"""
    ref = reference or E.reference_enemies(13)
    m = [player_power(v, ref) for v in mine]
    t = [player_power(v, ref) for v in theirs]
    # 用「相对各自英雄基准的人均强度」：这样比的是谁被装备/等级/海克斯强化得更多，
    # 不会因为「亚索天生比盖伦能打」就把胜率判给亚索。
    mp = sum(x["relative"] for x in m) / max(1, len(m))
    tp = sum(x["relative"] for x in t) / max(1, len(t))
    if mp <= 0 or tp <= 0:
        return WinProb(0.5, mp, tp, 1.0, m, t)
    ratio = mp / tp
    prob = 1.0 / (1.0 + math.exp(-k * math.log(ratio)))
    prob = max(0.05, min(0.95, prob))
    return WinProb(prob, mp, tp, ratio, m, t)


def six_item_enemies(views: list[PlayerView]) -> list[str]:
    """六神装：一件鞋 + 五件大件，或者六件大件（这里按「6 个已登记格子」近似）。"""
    out = []
    for v in views:
        slots = [i for i in v.items if i]
        if len(slots) >= 6:
            out.append(v.champ.short)
    return out


def should_prompt_tab(levels: list[int], threshold: int = 15) -> bool:
    """双方都到阈值后就不再提示按 Tab：海克斯在 15 级（初始+7+11+15）就选完了。

    想等满级再停就把 threshold 调成 18。
    """
    lv = [x for x in levels if x > 0]
    if len(lv) < 2:
        return True
    return min(lv) < threshold
