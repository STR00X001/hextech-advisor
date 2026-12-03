"""海克斯符文的「数值权重」规则表。

这里不重复海克斯的文案，只把「这条海克斯会让我更看重哪些属性」写成权重，
供 engine 在算装备收益时乘上去。权重是人工规则，不是统计拟合值，改这里就能调倾向。
"""
from __future__ import annotations

# 我方海克斯 → {属性: 权重倍率}
# 属性名与 engine.Totals 字段一致：ad / ap / hp / armor / mr / as_pct / crit / ah / mana /
# lifesteal / heal_shield / pen / onhit
MY_WEIGHTS: dict[str, dict[str, float]] = {
    "尤里卡": {"ap": 1.25},
    "没法力，没问题": {"mana": 1.6},
    "由心及物": {"mana": 1.4},
    "物理转魔法": {"ap": 1.35, "ad": 0.55},
    "魔法转物理": {"ad": 1.35, "ap": 0.55},
    "珠光护手": {"crit": 1.8, "ap": 1.1},
    "珠光手镯": {"crit": 1.7},
    "暴击律动": {"crit": 1.35, "as_pct": 1.1},
    "灵魂虹吸": {"crit": 1.3},
    "会心治疗": {"crit": 1.25, "heal_shield": 1.15},
    "易损": {"crit": 1.35},
    "牙仙子": {"crit": 1.25},
    "关键暴击": {"crit": 1.4},
    "会心防御": {"crit": 1.15, "armor": 1.1},
    "回归基本功": {"ah": 1.2},
    "大法师": {"ah": 1.15},
    "循环往复": {"ah": 1.15},
    "无限循环往复": {"ah": 1.15},
    "穿针引线": {"pen": 1.3},
    "坦克引擎": {"hp": 1.2},
    "歌利亚巨人": {"hp": 1.15, "ad": 1.05, "ap": 1.05},
    "星界躯体": {"hp": 1.1},
    "狂徒豪气": {"armor": 1.2, "mr": 1.2},
    "坚不可破": {"armor": 1.25},
    "秘术卫士": {"mr": 1.25},
    "超坚定风采": {"armor": 1.15, "mr": 1.15},
    "蛋白粉奶昔": {"heal_shield": 1.35},
    "全心为你": {"heal_shield": 1.2},
    "风语者的祝福": {"heal_shield": 1.2},
    "急救用具": {"heal_shield": 1.2},
    "会心治疗": {"heal_shield": 1.15, "crit": 1.2},
    "虚幻武器": {"onhit": 1.3, "as_pct": 1.15},
    "双刀流": {"onhit": 1.25, "as_pct": 1.15},
    "台风": {"onhit": 1.2},
    "神射法师": {"ap": 1.2},
    "术士果汁盒": {"ap": 1.1, "heal_shield": 1.1},
    "生命值": {},
}

# 敌方海克斯 → 威胁修正
# dmg: 输出倍率；hp: 血量倍率；hp_flat: 额外血量；resist: 双抗倍率；shield: 护盾额外值
ENEMY_THREAT: dict[str, dict[str, float]] = {
    "玻璃大炮": {"dmg": 1.3, "hp": 0.7},
    "回归基本功": {"dmg": 1.2},
    "珠光护手": {"dmg": 1.12},
    "尤里卡": {"dmg": 1.1},
    "星界躯体": {"hp_flat": 1500, "dmg": 0.95},
    "歌利亚巨人": {"hp": 1.35, "dmg": 1.05},
    "坦克引擎": {"hp": 1.15},
    "坚不可破": {"resist": 1.25},
    "秘术卫士": {"resist": 1.25},
    "狂徒豪气": {"resist": 1.15},
    "大法师": {"dmg": 1.1},
    "秘术冲拳": {"dmg": 1.15},
    "生命汲取": {"hp": 1.1},
    "会心治疗": {"shield": 200},
    "全心为你": {"shield": 150},
}


def my_weights(augment_names: list[str]) -> dict[str, float]:
    """把多条海克斯的权重合成：同类属性相乘（叠乘体现协同），上限 2.5 防止爆表。"""
    w: dict[str, float] = {}
    for name in augment_names:
        for stat, mult in MY_WEIGHTS.get(name, {}).items():
            w[stat] = min(w.get(stat, 1.0) * mult, 2.5)
    return w


def enemy_mods(augment_names: list[str]) -> dict[str, float]:
    m = {"dmg": 1.0, "hp": 1.0, "hp_flat": 0.0, "resist": 1.0, "shield": 0.0}
    for name in augment_names:
        for k, v in ENEMY_THREAT.get(name, {}).items():
            m[k] = m[k] * v if k in ("dmg", "hp", "resist") else m[k] + v
    m["hp"] = min(m["hp"], 2.0)
    m["resist"] = min(m["resist"], 2.0)
    return m
